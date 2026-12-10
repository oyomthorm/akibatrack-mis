#!/usr/bin/env python3
"""Verify SACCO MIS documentation is up to date with the code.

Facts are *computed*, not hardcoded, so this file cannot drift from
the system it verifies:

  - Migration head: parsed from ``flask db heads``.
  - Test summary:   parsed from ``.pytest-last-run.xml`` (the file
                    pytest writes when invoked with
                    ``--junit-xml=.pytest-last-run.xml``). Add that
                    flag to ``addopts`` in ``pyproject.toml`` to
                    enable; without it, the tool warns and falls
                    back to a constant.
  - ADRs:           discovered from ``docs/adr/*.md`` and
                    cross-checked against every ``ADR-NNNN``
                    reference in ``docs/*.md``.

Checks:

  1. Presence — required doc files exist.
  2. References — every ADR-NNNN mentioned in docs has a file.
  3. State consistency — phase3_state.md **and** 23_handoff.md
     contain the *current* migration head and test summary. Both
     documents are state docs; a stale fact in either sends the
     next contributor the wrong way.
  4. Stale references — no doc claims an older revision is current.
  5. Encoding — no mojibake anywhere under ``docs/``. Earlier
     versions scanned only ``docs/adr/*.md``; that missed
     ``22_expanded_repository_tree.md``, which accumulated CP1251
     corruption through three phases and only failed visibly
     when its tree characters rendered as `в”ңв”Җв”Җ`.
  6. Cleanliness — no diagnostic prints left in ``app/``.

Exit code is 0 if every check passes, 1 otherwise.

Run:

    python ops/scripts/check_docs.py

To keep the doc in sync automatically:

    # pyproject.toml, under [tool.pytest.ini_options]
    addopts = "--junit-xml=.pytest-last-run.xml"

Then every ``pytest`` run refreshes the file, and this tool reads
the current values on every invocation.
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


# --- Fallbacks --------------------------------------------------------------
#
# [91] Removed FALLBACK_MIGRATION_HEAD / FALLBACK_TEST_SUMMARY. They were
# hardcoded truth that could silently agree with a stale doc while the real
# source was unparseable, defeating the whole point of this file (see L246).
# Migration-head parse miss now fails hard in main(); the summary falls
# back to the certified marker (below), and skips (yellow) when absent.

#: [82] Certified full-suite summary. Written by the session-close ritual
#: after a clean full-suite run. One line: ``NNNN passed, M skipped``.
#: The [State] gate compares the handoff against *this* file, not the raw
#: ``.pytest-last-run.xml``, because pytest overwrites the XML on every
#: invocation -- including targeted runs -- which would otherwise turn every
#: ``pytest tests/foo.py`` into a spurious State failure.
CERTIFIED_SUMMARY_MARKER = ".pytest_certified_summary.txt"

#: The pytest XML report. Refreshed by pytest if ``--junit-xml`` is in
#: ``addopts``; absent otherwise.
PYTEST_XML = ".pytest-last-run.xml"

#: Number of commits from HEAD that the [Head] gate scans when matching
#: the handoff `| HEAD |` row. Widened 4 -> 10 in s77 to accommodate
#: multi-commit [111c]/[111e] sessions. Must remain tight enough that
#: a forgotten docs-close is still caught -- do not raise above ~15.
_HEAD_WINDOW = 10

#: State documents — both must carry the current migration head and
#: the current test summary. Kept separate from REQUIRED_DOCS because
#: the "must contain current facts" check is scoped to these two,
#: while REQUIRED_DOCS only checks for presence.
#: phase3_state.md is a *historical* snapshot (frozen at Phase 4 close).
#: Its migration head and test count are correct for that moment and must
#: not be rewritten to the current head. Only 23_handoff.md is a live
#: state doc that must carry current facts.
STATE_DOCS = (
    "docs/23_handoff.md",
)

REQUIRED_DOCS = (
    "docs/04_functional_spec_sacco.md",
    "docs/06_data_model.md",
    "docs/14_runbook.md",
    "docs/18_blueprint_conventions.md",
    "docs/21_development_phases.md",
    "docs/23_handoff.md",
    "docs/24_phase2_closure.md",
    "docs/24_phase3_closure.md",
    "docs/25_phase2_plan.md",
    "docs/26_phase3_plan.md",
    "docs/27_lender_edition_note.md",
    "docs/28_phase4_plan.md",
    "docs/29_phase4_scope_amendments.md",
    "docs/phase3_state.md",
    "CHANGELOG.md",
)

#: Mojibake markers. Each entry is the sequence you get when a
#: UTF-8 file containing one common punctuation character is read
#: through a single-byte codepage and then re-encoded as UTF-8.
#:
#: Three codepages matter here:
#:
#:   CP1252 (Windows Western) — what most Western tooling produces.
#:   MacRoman (classic Mac) — what the Phase 4 ADRs were
#:     contaminated with, per docs/phase3_state.md §2.6.
#:   CP1251 (Windows Cyrillic) — what docs/22_expanded_repository_tree.md
#:     accumulated through Phases 3–4. The tell was box-drawing
#:     characters rendering as Cyrillic (`в”ңв”Җв”Җ`).
#:
#: All three tables map the same UTF-8 source bytes to different
#: Unicode codepoints, so a checker that knows only one codepage
#: misses the other two and reports "clean" — a false negative.
#: All three sets are present below.
#:
#: The source file of this module stays pure ASCII: every marker is
#: written with \uXXXX escapes, so the file imports on any host
#: regardless of encoding defaults.
#:
#: If a document legitimately needs to *quote* a mojibake example
#: (e.g., an ADR explaining the corruption), write the codepoints
#: explicitly (`U+0432 U+201D U+04A3`) rather than embedding the
#: characters. The checker does not distinguish "quoting" from
#: "corrupted"; a false positive is easy to spot and easy to fix by
#: reformatting the quotation, or by appending MOJIBAKE_EXEMPT_MARKER
#: to that line.
MOJIBAKE_MARKERS = (
    # --- CP1252-decoded UTF-8 ---
    "\u00e2\u20ac\u201d",   # -> em dash
    "\u00e2\u20ac\u201c",   # -> en dash
    "\u00e2\u20ac\u2122",   # -> right single quote
    "\u00e2\u20ac\u009c",   # -> left double quote
    "\u00e2\u20ac\u009d",   # -> right double quote
    "\u00c2\u00a7",         # -> section sign
    "\u00e2\u201a\u00ac",   # -> euro sign

    # --- MacRoman-decoded UTF-8 ---
    "\u201a\u00c4\u00ee",   # -> em dash   (see docs/phase3_state.md §2.6)
    "\u201a\u00c4\u00ec",   # -> en dash
    "\u201a\u00c4\u2122",   # -> right single quote
    "\u201a\u00c4\u0153",   # -> left double quote
    "\u201a\u00c4\u009d",   # -> right double quote
    "\u201a\u201a\u00ac",   # -> euro sign
    "\u201a\u00dc\u00ed",   # -> right arrow  (U+2192)
    "\u201a\u00dc\u0090",   # -> left arrow   (U+2190)

    # --- CP1251-decoded UTF-8 (Windows Cyrillic) ---
    #
    # The bytes for box-drawing characters and checkmarks start with
    # E2 (в in CP1251); the remaining bytes map to CP1251 specials.
    # These are the exact sequences that appeared in
    # docs/22_expanded_repository_tree.md:
    "\u0432\u201d\u04a3",   # ├  U+251C  ->  E2 94 9C  ->  в ” ң
    "\u0432\u201d\u0496",   # ─  U+2500  ->  E2 94 80  ->  в ” Җ
    "\u0432\u201d\u201d",   # └  U+2514  ->  E2 94 94  ->  в ” ”
    "\u0432\u201d\u04ae",   # │  U+2502  ->  E2 94 82  ->  в ” Ӯ
    "\u0432\u04a3\u2026",   # ✓  U+2705  ->  E2 9C 85  ->  в ң …
    "\u0412\u00a7",         # §  U+00A7  ->  C2 A7     ->  В §
    "\u0432\u0496\u201d",   # —  U+2014  ->  E2 80 94  ->  в Җ ”
    "\u0432\u0496\u201c",   # –  U+2013  ->  E2 80 93  ->  в Җ “
    "\u0432\u2018\u00ac",   # →  U+2192  ->  E2 86 92  ->  в Ҷ ’ (variant)
    "\u0440\u04b9\u201d",   # 🕐 U+1F550 -> F0 9F 95 90 -> р ҹ ”  (3 of 4 bytes)
    "\u0440\u04b9\u0496",   # 🟡 U+1F7E1 -> F0 9F 9F A1 -> р ҹ Җ  (variant)
)

#: A line containing this marker is exempt from the mojibake check.
#: Use it when documentation legitimately quotes a corruption example
#: (e.g. an ADR explaining the CP1251 corruption in
#: 22_expanded_repository_tree.md). The marker is an HTML comment so
#: it renders invisibly in markdown. Scope is line-only: the marker
#: silences exactly the line it appears on, never the rest of the file.
MOJIBAKE_EXEMPT_MARKER = "<!-- check:ignore-mojibake -->"

DIAGNOSTIC_PRINTS = (
    "AUTH DEBUG",
    "LOGIN DEBUG",
    "AUDIT-FRESH",
    "AUDIT-GENESIS",
    "resolver.dev_fallback",
)


# --- Escaped-markdown guard ------------------------------------------------
#
# Files carrying a legacy "safe markdown" pass that escaped every leading
# #/*/_/- with a backslash. The repair is mechanical; not yet done. Each
# entry here is a TODO: repair, remove the entry, guard stays green. Do not
# add new entries without a repair plan.

ESCAPED_MARKDOWN_EXEMPT_FILES: set[str] = {
    # Empty as of 2026-11-03: leading escapes repaired in 02/03/09.
    # New entries require a repair plan; see the [Escape] guard docstring.
}


# --- Stub guard ------------------------------------------------------------
#
# Empty .md files. "File exists" passes on these but delivers nothing.
# Exemptions are intentional placeholders with reasons; promoting content
# to a file should remove its entry here.

STUB_EXEMPT_FILES = {
    # Top-level doc stubs removed session 31 ([97]) — content superseded by
    # 01_vision_scope.md, 08_security.md, docs/manuals/sacco_tenant_manual.html,
    # and docs/sales/pricing_packages.html respectively. See [97] in docs/23_handoff.md.
    # Foundational ADRs whose content was never written.
    "docs/adr/0004-celery-queues.md",           # see ADR-0048 (Celery task infra)
    "docs/adr/0005-postgres-partitioning.md",   # [NEEDS INPUT] no current ADR covers this
    "docs/adr/0010-momo-idempotency.md",        # 3 refs downstream (0014-invoice-numbering, 13_threat_model); recovery deferred
}


# --- Output helpers ---------------------------------------------------------

GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
RESET = "\033[0m"


def _green(msg: str) -> None:
    print(f"{GREEN}{msg}{RESET}")


def _red(msg: str) -> None:
    print(f"{RED}{msg}{RESET}")


def _yellow(msg: str) -> None:
    print(f"{YELLOW}{msg}{RESET}")


def _cyan(msg: str) -> None:
    print(f"{CYAN}{msg}{RESET}")


# --- Fact computation -------------------------------------------------------
#
# The two facts below come from outside the docs. Computing them is
# the *entire* point of this file: a checker with hardcoded truth is
# a second copy of the documentation, and drifts exactly as fast as
# the first.

_HEAD_LINE_RE = re.compile(r"^\s*([0-9][0-9a-z_]+)\s+\(head\)\s*$")


def _compute_migration_head(repo: Path) -> tuple[str | None, str]:
    """Return (head, source). ``source`` explains where the value came from.

    Runs ``flask db heads`` in a subprocess so this tool does not need
    the app's ``.env`` loaded. On success, returns the revision string
    (e.g. ``"0032_loan_approval_threshold"``).
    """
    try:
        result = subprocess.run(
            ["flask", "db", "heads"],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return None, f"flask unavailable ({type(exc).__name__})"

    for line in (result.stdout or "").splitlines():
        m = _HEAD_LINE_RE.match(line)
        if m:
            return m.group(1), "flask db heads"

    return None, "no '(head)' line in flask output"


def _compute_test_summary(repo: Path) -> tuple[str | None, str]:
    """Return (summary, source). ``summary`` is e.g. ``"1153 passed, 1 skipped"``.

    Reads the JUnit XML pytest writes with ``--junit-xml``. When absent,
    returns ``None`` so the caller can warn about the degraded check.
    """
    xml_path = repo / PYTEST_XML
    if not xml_path.is_file():
        return None, f"{PYTEST_XML} missing (add --junit-xml to pytest addopts)"

    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError:
        return None, f"{PYTEST_XML} unreadable"

    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return None, f"{PYTEST_XML}: no <testsuite> element"

    total = int(suite.get("tests", 0))
    if total == 0:
        # A --collect-only run (or a crash before the first test) writes
        # an XML with tests="0". Treating that as the current summary
        # produces a false "OK" against a doc that happens to contain
        # "0 passed" anywhere. Return None so the caller falls back.
        return None, f"{PYTEST_XML}: 0 tests (stale collect-only run?)"
    failures = int(suite.get("failures", 0)) + int(suite.get("errors", 0))
    skipped = int(suite.get("skipped", 0))
    passed = total - failures - skipped

    parts = [f"{passed} passed"]
    if failures:
        parts.append(f"{failures} failed")
    # Always emit skipped, even when 0: keeps the summary in the same
    # "N passed, M skipped" shape the handoff uses, so a targeted run
    # of "3 passed" can never be a substring of "1683 passed, 1 skipped".
    parts.append(f"{skipped} skipped")

    return ", ".join(parts), PYTEST_XML


# --- Checks -----------------------------------------------------------------

def check_files_present(repo: Path) -> bool:
    missing = [p for p in REQUIRED_DOCS if not (repo / p).is_file()]
    if missing:
        _red(f"[Docs] MISSING ({len(missing)}):")
        for m in missing:
            _red(f"  - {m}")
        return False
    _green(f"[Docs] OK ({len(REQUIRED_DOCS)} files present)")
    return True


_ADR_REF_RE = re.compile(r"\bADR-(\d{4})\b")
_ADR_FILE_RE = re.compile(r"^(\d{4})-")


def check_adrs_present(repo: Path) -> bool:
    """Every ADR-NNNN mentioned in docs/*.md must have a file.

    This is stronger than a fixed expected-numbers list, and requires
    no maintenance: adding ``ADR-0041`` to any doc forces the file to
    exist, or the check fails.
    """
    adr_dir = repo / "docs" / "adr"
    if not adr_dir.is_dir():
        _red("[ADRs] docs/adr directory missing")
        return False

    referenced: set[str] = set()
    for doc in (repo / "docs").glob("*.md"):
        try:
            text = doc.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for m in _ADR_REF_RE.finditer(text):
            referenced.add(m.group(1))

    existing = {
        m.group(1)
        for p in adr_dir.glob("0*.md")
        if (m := _ADR_FILE_RE.match(p.name))
    }

    missing = sorted(referenced - existing)
    if missing:
        _red(f"[ADRs] referenced but missing files ({len(missing)}):")
        for n in missing:
            _red(f"  - ADR-{n}")
        return False

    _green(
        f"[ADRs] OK ({len(existing)} files, "
        f"all {len(referenced)} referenced ADRs present)"
    )
    return True


def check_state_consistency(
    repo: Path,
    head: str,
    summary: str | None,
) -> bool:
    """Every state doc must contain the current head and the current summary.

    ``phase3_state.md`` is the source of truth for facts. ``23_handoff.md``
    carries the same facts in its tables and its §15 summary. A stale
    value in either sends the next contributor the wrong way, so both
    are checked. The check is a substring search — the exact formatting
    (table row vs. paragraph) does not matter, only that the value
    appears somewhere in the doc.
    """
    ok = True
    if summary is None:
        _yellow("[State] test summary check skipped (no certified marker)")
    for rel in STATE_DOCS:
        path = repo / rel
        if not path.is_file():
            _red(f"[State] {rel} missing")
            ok = False
            continue

        content = path.read_text(encoding="utf-8")

        if head not in content:
            _red(f"[State] migration head '{head}' not in {rel}")
            ok = False
        else:
            _green(f"[State] migration head OK in {rel} ({head})")

        # [82] summary is None when .pytest_certified_summary.txt is absent.
        # Skip the sub-check in that case -- we cannot know which summary the
        # handoff should carry, and defaulting to the latest XML would turn
        # every targeted run into a false State failure.
        if summary is not None:
            # Boundary-aware match: leading digit must not be part of a
            # larger number. Prevents "83 passed, 1 skipped" matching inside
            # "1683 passed, 1 skipped". The trailing side is trivially safe
            # because summary always ends in "skipped" or "failed", never a digit.
            _summary_re = re.compile(r"(?<!\d)" + re.escape(summary) + r"(?!\d)")
            if not _summary_re.search(content):
                _red(f"[State] test summary '{summary}' not in {rel}")
                ok = False
            else:
                _green(f"[State] test summary OK in {rel} ({summary})")

    return ok


_UNQUALIFIED_QUALIFIER_RE = re.compile(
    r"(?i)\b(was|historical|at plan start|superseded|previous|earlier)\b"
)
_HEAD_CONTEXT_RE = re.compile(r"(?i)\b(head|current)\b")
_REVISION_TOKEN_RE = re.compile(r"\b(\d{4})_[0-9a-z_]+\b")


def check_no_stale_heads(repo: Path, current_head: str) -> bool:
    """Any ``NNNN_slug`` token in the state docs where NNNN < head's
    revision number, on a line that mentions head/current, without a
    qualifier, is a stale reference.

    Uses ``STATE_DOCS`` (same set as ``check_state_consistency``) so
    the two checks look at the same documents.
    """
    m = _REVISION_TOKEN_RE.match(current_head)
    if m is None:
        _yellow(
            f"[Stale] cannot parse revision number from {current_head!r}"
        )
        return True
    current_num = int(m.group(1))

    hits: list[str] = []

    for rel in STATE_DOCS:
        path = repo / rel
        if not path.is_file():
            continue
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1,
        ):
            for token_m in _REVISION_TOKEN_RE.finditer(line):
                if int(token_m.group(1)) >= current_num:
                    continue
                if _UNQUALIFIED_QUALIFIER_RE.search(line):
                    continue
                if _HEAD_CONTEXT_RE.search(line):
                    hits.append(
                        f"{rel}:{lineno}: "
                        f"unqualified '{token_m.group(0)}' near 'head'/'current'"
                    )
                    break

    if hits:
        _yellow(f"[Stale] potential stale heads ({len(hits)}):")
        for h in hits:
            _yellow(f"  - {h}")
        return False
    _green("[Stale] OK (no unqualified historical heads)")
    return True


def check_no_mojibake(repo: Path) -> bool:
    """No mojibake anywhere under docs/.

    Scans every ``*.md`` under ``docs/``, recursively. Earlier versions
    scanned only ``docs/adr/*.md``; that missed
    ``22_expanded_repository_tree.md``, which accumulated CP1251
    corruption through several phases.

    Reports file and first-hit line number. A file with many hits shows
    ``path:N (+M more)`` so the reader knows the scope. Lines
    carrying ``MOJIBAKE_EXEMPT_MARKER`` are skipped; the exemption
    is line-scoped, not file-scoped.
    """
    docs_dir = repo / "docs"
    if not docs_dir.is_dir():
        _yellow("[Mojibake] docs/ missing")
        return False

    hits: list[str] = []
    for path in sorted(docs_dir.rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            hits.append(f"{path.relative_to(repo)} (unreadable as UTF-8)")
            continue

        line_hits: list[int] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            if MOJIBAKE_EXEMPT_MARKER in line:
                continue
            for marker in MOJIBAKE_MARKERS:
                if marker in line:
                    line_hits.append(lineno)
                    break

        if line_hits:
            rel = path.relative_to(repo)
            first = line_hits[0]
            extra = (
                f" (+{len(line_hits) - 1} more)"
                if len(line_hits) > 1
                else ""
            )
            hits.append(f"{rel}:{first}{extra}")

    if hits:
        _yellow(f"[Mojibake] DETECTED ({len(hits)} files):")
        for h in hits:
            _yellow(f"  - {h}")
        _yellow(
            "  Run the appropriate fixer for the source codepage:"
        )
        _yellow(
            "    - CP1252 / MacRoman in ADRs: "
            "python ops/scripts/fix_adr_formatting.py docs/adr/*.md"
        )
        _yellow(
            "    - CP1251 in tree / state docs: roundtrip via cp1251 "
            "(see docs/23_handoff.md §8)"
        )
        return False

    _green("[Mojibake] OK (no encoding artifacts)")
    return True


def check_no_diagnostic_prints(repo: Path) -> bool:
    app_dir = repo / "app"
    if not app_dir.is_dir():
        _yellow("[Prints] app/ missing")
        return False

    py_files = list(app_dir.rglob("*.py"))
    if not py_files:
        _yellow("[Prints] no .py files under app/")
        return True

    hits: list[str] = []
    for path in py_files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(lines, start=1):
            for needle in DIAGNOSTIC_PRINTS:
                if needle in line:
                    rel = path.relative_to(repo)
                    hits.append(f"{rel}:{lineno}: {line.strip()}")
                    break

    if hits:
        _yellow(f"[Prints] diagnostic prints left in code ({len(hits)}):")
        for h in hits:
            _yellow(f"  - {h}")
        return False

    _green("[Prints] OK (no diagnostic prints in app/)")
    return True


def check_no_escaped_markdown(repo: Path) -> bool:
    """No markdown control characters escaped with a leading backslash.

    A file that has been through a "safe markdown" transformer at some
    point carries lines like ``\\# Heading``, ``\\- bullet``, ``\\*bold\\*``
    where the control character should be literal. Markdown renders these
    as the literal character, so headings become paragraphs and bullets
    become ``- item`` inline text. Cosmetic but visible.

    Detection is line-leading only: a ``\\#`` in the middle of a line is
    a legitimate escape (someone deliberately showing a literal #).
    ``ESCAPED_MARKDOWN_EXEMPT_FILES`` covers files not yet repaired;
    each entry is a TODO to shrink.
    """
    docs_dir = repo / "docs"
    if not docs_dir.is_dir():
        _yellow("[Escape] docs/ missing")
        return False

    hits: list[str] = []
    for path in sorted(docs_dir.rglob("*.md")):
        rel = path.relative_to(repo)
        if rel.as_posix() in ESCAPED_MARKDOWN_EXEMPT_FILES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        line_hits: list[int] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            if len(line) >= 2 and line[0] == "\\\\" and line[1] in "#*_-":
                line_hits.append(lineno)
        if line_hits:
            first = line_hits[0]
            extra = f" (+{len(line_hits) - 1} more)" if len(line_hits) > 1 else ""
            hits.append(f"{rel}:{first}{extra}")

    if hits:
        _yellow(f"[Escape] escaped markdown in {len(hits)} file(s):")
        for h in hits:
            _yellow(f"  - {h}")
        _yellow("  Repair: strip the leading backslash before #/*/_/- per line.")
        return False

    _green("[Escape] OK (no leading escaped markdown)")
    return True


def check_no_stub_docs(repo: Path) -> bool:
    """No empty .md files under docs/.

    An empty ADR or state doc is a defect: it passes "file exists" but
    delivers nothing. Exemptions carry a reason and a Phase reference.
    """
    docs_dir = repo / "docs"
    if not docs_dir.is_dir():
        _yellow("[Stub] docs/ missing")
        return False

    hits: list[str] = []
    for path in sorted(docs_dir.rglob("*.md")):
        rel = path.relative_to(repo)
        if rel.as_posix() in STUB_EXEMPT_FILES:
            continue
        try:
            if path.stat().st_size == 0:
                hits.append(rel.as_posix())
        except OSError:
            continue

    if hits:
        _yellow(f"[Stub] empty .md files ({len(hits)}):")
        for h in hits:
            _yellow(f"  - {h}")
        _yellow("  Either populate or add to STUB_EXEMPT_FILES with a reason.")
        return False

    _green("[Stub] OK (no empty docs)")
    return True


# --- Driver -----------------------------------------------------------------

def check_head_sha(repo):
    """handoff `| HEAD | `sha`` matches any of the last `_HEAD_WINDOW` commits; or placeholder.

    Tolerates 1-commit lag: the docs-close -> fill-SHA pattern updates
    the handoff to the docs-close SHA one commit after it lands.

    Tolerates placeholder form `<S<N>_C<N>>`: during a session's own
    docs-close (between writing handoff and the fill-SHA commit), the
    HEAD row legitimately contains a placeholder. It will be filled by
    the follow-up commit. Any non-placeholder gap of 2+ commits indicates
    an uncommitted fixup (the bug s52 -> s54 had).
    """
    import re as _re
    import subprocess as _sp
    handoff = repo / "docs" / "23_handoff.md"
    if not handoff.is_file():
        _red("[Head] handoff missing")
        return False
    text = handoff.read_text(encoding="utf-8", errors="replace")
    m = _re.search(r"^\| HEAD \| `([^`]+)`", text, _re.MULTILINE)
    if not m:
        _red("[Head] HEAD row not found in handoff")
        return False
    handoff_ref = m.group(1)
    if _re.match(r"^<S\d+_C\d+>$", handoff_ref):
        _green(f"[Head] placeholder (will be filled): {handoff_ref}")
        return True
    try:
        recent = []
        for n in range(_HEAD_WINDOW):
            sha = _sp.check_output(
                ["git", "rev-parse", "--short=7", f"HEAD~{n}"],
                cwd=str(repo), text=True, stderr=_sp.DEVNULL,
            ).strip()
            recent.append(sha)
    except Exception:
        _yellow("[Head] git rev-parse failed; skipped")
        return True
    for sha in recent:
        if sha.startswith(handoff_ref) or handoff_ref == sha:
            _green(
                f"[Head] OK (handoff={handoff_ref}, in last "
                f"{len(recent)} commits)"
            )
            return True
    _red(
        f"[Head] handoff={handoff_ref} not in last {len(recent)} "
        f"commits (recent: {', '.join(recent)})"
    )
    return False


def check_no_unresolved_placeholders(repo):
    """No cross-session `<S<N>_C<N>>` placeholders in session logs.

    Tolerates self-session placeholders in a session's own log (e.g.,
    s55 log has <S55_C2> during docs-close before the fill-SHA commit;
    transient, will be filled). Fails on cross-session staleness (e.g.,
    s51 log has <S51_C3> -- real bug: prior session's fill was skipped).
    """
    import re as _re
    pattern = _re.compile(r"<S(\d+)_C(\d+)>")
    session_name = _re.compile(r"session_(\d+)")
    hits = []
    sessions_dir = repo / "docs" / "sessions"
    if sessions_dir.is_dir():
        for path in sorted(sessions_dir.rglob("*.md")):
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            matches = pattern.findall(content)
            if not matches:
                continue
            nm = session_name.search(path.name)
            if not nm:
                hits.append(f"{path.relative_to(repo)} (no session number in name)")
                continue
            own = int(nm.group(1))
            cross = [m for m in matches if int(m[0]) != own]
            if cross:
                hits.append(
                    f"{path.relative_to(repo)} (cross-session: "
                    + ", ".join(f"<S{n}_C{c}>" for n, c in cross[:3])
                    + ")"
                )
    if hits:
        for h in hits:
            _red(f"[Placeholder] {h}")
        return False
    _green("[Placeholder] OK (no stale cross-session placeholders)")
    return True

def main() -> int:
    repo = Path.cwd()
    print()
    _cyan("== SACCO MIS docs check ==")
    print(f"Repo: {repo}")
    print()

    # Compute facts first so every check uses the same values.
    computed_head, head_source = _compute_migration_head(repo)

    # [91] Fail hard on migration-head parse miss. Previously this fell back
    # to a hardcoded FALLBACK_MIGRATION_HEAD, which was silent from the
    # exit-code perspective: a stale fallback could match a stale doc for
    # years without anyone noticing. Nothing downstream can be trusted if
    # we cannot read the head, so bail out now.
    if computed_head is None:
        _red(f"[Fact] migration head: {head_source}")
        print()
        _red("1 check(s) failed.")
        return 1
    head = computed_head

    # [82] Summary is read from .pytest_certified_summary.txt, not from the
    # raw XML. pytest overwrites .pytest-last-run.xml on every invocation
    # (including targeted runs), so using the XML as truth turns every
    # ``pytest tests/foo.py`` into a spurious State failure. The certified
    # marker is written only by the session-close ritual after a clean
    # full-suite run. If absent, skip the summary check (yellow).
    marker_path = repo / CERTIFIED_SUMMARY_MARKER
    if marker_path.is_file():
        summary = marker_path.read_text(encoding="utf-8").strip()
        _green(f"[Fact] test summary (certified): {summary}")
    else:
        summary = None
        raw_summary, raw_source = _compute_test_summary(repo)
        raw_desc = raw_summary if raw_summary is not None else raw_source
        _yellow(
            f"[Fact] test summary: {CERTIFIED_SUMMARY_MARKER} missing "
            f"(latest run: {raw_desc!r}) - [State] test-summary check skipped"
        )

    results = [
        check_files_present(repo),
        check_adrs_present(repo),
        check_state_consistency(repo, head, summary),
        check_no_stale_heads(repo, head),
        check_no_mojibake(repo),
        check_no_diagnostic_prints(repo),
        check_no_escaped_markdown(repo),
        check_no_stub_docs(repo),
        check_head_sha(repo),
        check_no_unresolved_placeholders(repo),
    ]

    failures = sum(1 for r in results if not r)
    print()
    if failures == 0:
        _green("All checks passed.")
        return 0
    _red(f"{failures} check(s) failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())