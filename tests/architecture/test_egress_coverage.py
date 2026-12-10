"""Architecture test: egress coverage (ADR-0055 D9 + R2).

Every outbound HTTP/HTTPS call from `app/` MUST go through
`app.core.egress`. This AST scan catches any new direct requests.*
call before it ships.

Allowlist: files with a documented reason to bypass the wrapper.
Empty after Turn 4 routed both known call sites (SMS, KYC) through
app.core.egress (ADR-0055 D3). Adding an entry requires:
  - a one-line justification comment naming the wrapper function
    that replaces them (per D9)
  - a reason why the wrapper cannot be used

The scan excludes app/core/egress/ — the wrapper's own internals
call requests.*; that is the intended capture point.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[2] / "app"
WRAPPER_DIR = APP_ROOT / "core" / "egress"

#: Files that may call requests.* directly. Key = path relative to repo
#: root (forward slashes). Value = one-line justification.
ALLOWLIST: dict[str, str] = {}

#: requests module HTTP methods + session factory. Any direct call to
#: one of these, on the `requests` module or an imported alias, is a
#: bypass of the wrapper.
_HTTP_CALLABLES = {
    "get",
    "post",
    "put",
    "delete",
    "patch",
    "head",
    "options",
    "request",
    "Session",
}


def _requests_aliases(tree):
    """Return (module_aliases, from_imports).

    module_aliases: names bound to the `requests` module itself
        (e.g. `import requests`, `import requests as req`).
    from_imports: {local_name: canonical_attr} for
        `from requests import <attr> [as <local>]`.
    """
    module_aliases: set[str] = set()
    from_imports: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                if n.name == "requests":
                    module_aliases.add(n.asname or "requests")
        elif isinstance(node, ast.ImportFrom) and node.module == "requests":
            for n in node.names:
                local = n.asname or n.name
                from_imports[local] = n.name
    return module_aliases, from_imports


def _find_direct_http_calls(pyfile: Path):
    try:
        tree = ast.parse(pyfile.read_text(encoding="utf-8"))
    except SyntaxError:
        # Let import-time errors surface via the normal test path.
        return []

    module_aliases, from_imports = _requests_aliases(tree)
    hits: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func

        # `requests.<method>(...)` or `req.<method>(...)`
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in module_aliases
            and func.attr in _HTTP_CALLABLES
        ):
            hits.append((node.lineno, f"<module>.{func.attr}"))
            continue

        # `from requests import post; post(...)`
        if (
            isinstance(func, ast.Name)
            and func.id in from_imports
            and from_imports[func.id] in _HTTP_CALLABLES
        ):
            hits.append((node.lineno, f"requests.{from_imports[func.id]} (imported)"))
            continue

    return hits


def test_no_direct_http_calls_outside_wrapper():
    violations = []
    for pyfile in APP_ROOT.rglob("*.py"):
        if WRAPPER_DIR in pyfile.parents:
            continue
        rel = str(pyfile.relative_to(APP_ROOT.parent)).replace("\\", "/")
        if rel in ALLOWLIST:
            continue
        for lineno, call in _find_direct_http_calls(pyfile):
            violations.append(f"{rel}:{lineno}  {call}(...)")

    if violations:
        pytest.fail(
            "Direct requests.* calls outside app/core/egress/ "
            "(ADR-0055 D9):\n  "
            + "\n  ".join(violations)
            + "\n\nRoute through app.core.egress. If wrapper-incompatible, "
            "add the file to ALLOWLIST in this test with a one-line "
            "justification."
        )


def test_allowlist_entries_exist():
    """A stale allowlist entry (file renamed/moved) fails loudly.

    Prevents drift: if the reason to bypass disappears, the entry
    must be removed in the same commit.
    """
    stale = []
    repo_root = APP_ROOT.parent
    for rel in ALLOWLIST:
        if not (repo_root / rel).exists():
            stale.append(rel)
    if stale:
        pytest.fail(
            "Stale ALLOWLIST entries (file missing): "
            + ", ".join(stale)
            + ". Remove in the same commit as the file move."
        )
