#!/usr/bin/env python3
"""Repair paste/format damage in docs/14_runbook.md.

Fixes, in order:

    1. Strip paste preamble ("markdown" line before "# Runbook").
    2. Strip paste trailer ("text" line at EOF).
    3. Repair corrupted $env:FLASK_* block in §9 (zero-width char, lost `$`).
    4. Fix "pycache" -> "__pycache__" (§4.10).
    5. Close the unterminated ```sql fence in §4.7. MUST run before
       fencing and header passes — otherwise the whole file after §4.7
       is treated as "inside code" and every downstream fix is skipped.
    6. Fence known shell blocks (§4.8, §4.9, §4.10, §4.11, §9 env, §9 python).
    7. Prefix numbered headers with ## / ###.
    8. Insert a blank line before any header that follows prose.
    9. Convert tab-separated tables (§5, §8) to pipe tables.

Idempotent: re-running on an already-fixed file produces no changes.

Usage:
    python ops/scripts/fix_runbook_md.py --dry-run docs/14_runbook.md
    python ops/scripts/fix_runbook_md.py docs/14_runbook.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Callable


# ---------------------------------------------------------------------------
# 1. Strip paste preamble
# ---------------------------------------------------------------------------

def strip_preamble(text: str) -> tuple[str, bool]:
    lines = text.split("\n")
    if lines and lines[0].strip() == "markdown":
        i = 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        return "\n".join(lines[i:]), True
    return text, False


# ---------------------------------------------------------------------------
# 2. Strip paste trailer
# ---------------------------------------------------------------------------

def strip_trailer(text: str) -> tuple[str, bool]:
    lines = text.split("\n")
    changed = False
    while lines and not lines[-1].strip():
        lines = lines[:-1]
        changed = True
    if lines and lines[-1].strip() in ("text", "markdown"):
        lines = lines[:-1]
        changed = True
    return "\n".join(lines) + "\n", changed


# ---------------------------------------------------------------------------
# 3. Repair corrupted $env block
# ---------------------------------------------------------------------------

_ENV_CORRUPTION = re.compile(r'^env:FLASK.*app:create_app"$', re.MULTILINE)


def fix_corrupted_env(text: str) -> tuple[str, bool]:
    replacement = (
        '$env:FLASK_ENV = "dev"\n'
        '$env:FLASK_APP = "app:create_app"'
    )
    new = _ENV_CORRUPTION.sub(replacement, text, count=1)
    return new, new != text


# ---------------------------------------------------------------------------
# 4. pycache -> __pycache__
# ---------------------------------------------------------------------------

def fix_pycache(text: str) -> tuple[str, bool]:
    new = text.replace("-Filter pycache ", "-Filter __pycache__ ")
    return new, new != text


# ---------------------------------------------------------------------------
# 5. Close unterminated SQL fence — MUST run before steps 6-8
# ---------------------------------------------------------------------------

_SQL_FENCE = re.compile(
    r'(```sql\n.*?\n[ \t]*\)[ \t]*\n)',
    re.DOTALL,
)


def close_sql_fence(text: str) -> tuple[str, bool]:
    m = _SQL_FENCE.search(text)
    if not m:
        return text, False
    after = text[m.end(1):m.end(1) + 30]
    if after.lstrip().startswith("```"):
        return text, False
    return text[:m.end(1)] + "```\n" + text[m.end(1):], True


# ---------------------------------------------------------------------------
# 6. Fence shell blocks
# ---------------------------------------------------------------------------

def _make_block_pattern(*lines: str) -> re.Pattern[str]:
    """Build a regex matching consecutive lines exactly (with re.escape)."""
    return re.compile(
        r"\n".join(re.escape(l) for l in lines),
        re.MULTILINE,
    )


_PSQL_48 = _make_block_pattern(
    'psql -U sacco -h localhost -p 5432 -d sacco_dev -c "SET app.current_tenant = 1; SELECT id, username FROM users;"',
)

_PSQL_49 = _make_block_pattern(
    'psql -U postgres -h localhost -p 5432 -d sacco_dev -c "SELECT id, username, tenant_id FROM users;"',
)

_PSQL_47_CONFIRM = _make_block_pattern(
    'psql -U sacco -h localhost -d sacco_dev -c "SELECT polname, pg_get_expr(polqual, polrelid) FROM pg_policy WHERE polrelid IN (\'loans\'::regclass, \'loan_schedule\'::regclass, \'loan_transactions\'::regclass);"',
)

_GETCHILD = _make_block_pattern(
    "Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue",
    "Get-ChildItem -Recurse -Include *.pyc | Remove-Item -Force -ErrorAction SilentlyContinue",
)

_GIT_BLOCK = _make_block_pattern(
    "git status",
    "git add .",
    'git commit -m "feat: describe change"',
    "git push",
)

_ENV_SHELL = _make_block_pattern(
    '$env:FLASK_ENV = "dev"',
    '$env:FLASK_APP = "app:create_app"',
    '$env:DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev"',
)

_PY_BLOCK = _make_block_pattern(
    "from app.platform.tenants.models import Tenant",
    "from app.extensions import db",
    "from app.core.tenancy.context import set_tenant",
    "from sqlalchemy import text",
    "",
    't = Tenant.query.filter_by(slug="demo").first()',
    "set_tenant(t)",
    'db.session.execute(text(f"SET LOCAL app.current_tenant = {int(t.id)}"))',
    "now queries return tenant-scoped data",
    "",
    "from app.tenants.identity.models import User",
    "print(User.query.count())",
)


def _fix_py_comment(body: str) -> str:
    return body.replace(
        "now queries return tenant-scoped data",
        "# now queries return tenant-scoped data",
    )


def wrap_if_not_fenced(
    text: str,
    pattern: re.Pattern[str],
    lang: str,
    transform: Callable[[str], str] | None = None,
) -> tuple[str, bool]:
    """Wrap each match of `pattern` in ```lang fences unless already fenced."""
    changed = False

    def repl(m: re.Match[str]) -> str:
        nonlocal changed
        before = text[:m.start()]
        fence_count = sum(1 for ln in before.split("\n") if ln.startswith("```"))
        if fence_count % 2 == 1:
            return m.group(0)
        body = m.group(0)
        if transform is not None:
            body = transform(body)
        changed = True
        return f"```{lang}\n{body}\n```"

    new = pattern.sub(repl, text)
    return new, changed


# ---------------------------------------------------------------------------
# 7. Add ## / ### prefixes
# ---------------------------------------------------------------------------

def add_missing_headers(text: str) -> tuple[str, int]:
    lines = text.split("\n")
    in_code = False
    count = 0
    sub_pat = re.compile(r"^\d+\.\d+ [A-Z]")
    top_pat = re.compile(r"^\d+\. [A-Z]")

    for i, line in enumerate(lines):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or line.startswith("#"):
            continue
        if sub_pat.match(line):
            lines[i] = "### " + line
            count += 1
        elif top_pat.match(line):
            lines[i] = "## " + line
            count += 1
    return "\n".join(lines), count


# ---------------------------------------------------------------------------
# 8. Blank line before headers
# ---------------------------------------------------------------------------

def ensure_blank_before_headers(text: str) -> tuple[str, int]:
    lines = text.split("\n")
    out: list[str] = []
    in_code = False
    added = 0

    for line in lines:
        if line.startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        if in_code:
            out.append(line)
            continue
        if line.startswith(("## ", "### ")) and out and out[-1].strip():
            out.append("")
            added += 1
        out.append(line)
    return "\n".join(out), added


# ---------------------------------------------------------------------------
# 9. Tab tables -> pipe tables
# ---------------------------------------------------------------------------

def convert_tab_tables(text: str) -> tuple[str, int]:
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    in_code = False
    count = 0

    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
            out.append(line)
            i += 1
            continue
        if in_code:
            out.append(line)
            i += 1
            continue
        if (
            "\t" in line
            and line.strip()
            and not line.startswith((" ", "\t"))
        ):
            rows: list[list[str]] = []
            while (
                i < len(lines)
                and "\t" in lines[i]
                and lines[i].strip()
                and not lines[i].startswith((" ", "\t"))
            ):
                rows.append([c.strip() for c in lines[i].split("\t")])
                i += 1
            width = max(len(r) for r in rows)
            for r in rows:
                while len(r) < width:
                    r.append("")
            if out and out[-1].strip() and not out[-1].startswith("|"):
                out.append("")
            out.append("| " + " | ".join(rows[0]) + " |")
            out.append("|" + "|".join(["---"] * width) + "|")
            for r in rows[1:]:
                out.append("| " + " | ".join(r) + " |")
            count += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out), count


# ---------------------------------------------------------------------------
# Orchestration — ORDER MATTERS
# ---------------------------------------------------------------------------

def apply_all(text: str) -> tuple[str, list[str]]:
    report: list[str] = []

    text, changed = strip_preamble(text)
    if changed:
        report.append("stripped paste preamble")

    text, changed = strip_trailer(text)
    if changed:
        report.append("stripped paste trailer")

    text, changed = fix_corrupted_env(text)
    if changed:
        report.append("repaired corrupted $env block in §9")

    text, changed = fix_pycache(text)
    if changed:
        report.append("restored '__pycache__' in §4.10")

    # CRITICAL: close the SQL fence before anything downstream reads
    # ``` parity. Otherwise §4.8 onward looks like it is inside a code
    # block and headers/fences are skipped.
    text, changed = close_sql_fence(text)
    if changed:
        report.append("closed unterminated ```sql fence in §4.7")

    for label, pattern, lang, transform in (
        ("§4.7 confirm psql", _PSQL_47_CONFIRM, "powershell", None),
        ("§4.8 psql", _PSQL_48, "powershell", None),
        ("§4.9 psql", _PSQL_49, "powershell", None),
        ("§4.10 Get-ChildItem", _GETCHILD, "powershell", None),
        ("§4.11 git", _GIT_BLOCK, "powershell", None),
        ("§9 env", _ENV_SHELL, "powershell", None),
        ("§9 python", _PY_BLOCK, "python", _fix_py_comment),
    ):
        text, changed = wrap_if_not_fenced(text, pattern, lang, transform)
        if changed:
            report.append(f"fenced {label} block")

    text, count = add_missing_headers(text)
    if count:
        report.append(f"added ##/### to {count} header(s)")

    text, count = ensure_blank_before_headers(text)
    if count:
        report.append(f"inserted blank line before {count} header(s)")

    text, count = convert_tab_tables(text)
    if count:
        report.append(f"converted {count} tab-separated table(s)")

    return text, report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.path.is_file():
        print(f"error: {args.path} not found", file=sys.stderr)
        return 1

    original = args.path.read_text(encoding="utf-8")
    new, report = apply_all(original)

    if new == original:
        print("No changes needed.")
        return 0

    if args.dry_run:
        print(f"[dry-run] {args.path} — {len(report)} change(s):")
        for r in report:
            print(f"  - {r}")
        return 0

    args.path.write_text(new, encoding="utf-8")
    print(f"Updated {args.path} — {len(report)} change(s):")
    for r in report:
        print(f"  - {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())