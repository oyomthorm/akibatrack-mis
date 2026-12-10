"""Tests for the [State] gate in ops/scripts/check_docs.py.

Covers debt:
  [82] targeted test run in .pytest-last-run.xml must not false-positive
       against a full-suite handoff claim — fixed by reading
       .pytest_certified_summary.txt instead of the raw XML
  [91] migration-head parse miss must fail hard, not fall back to a
       stale hardcoded revision

Each test builds a minimal fixture tree under tmp_path plus a
``run_check_docs_shim.py`` entrypoint that imports check_docs,
monkeypatches ``_compute_migration_head`` to a fixed value, and calls
``main()``. This isolates the tests from ``_compute_migration_head``'s
subprocess mechanics (on Windows, subprocess.run with shell=False does
not honor PATHEXT, so a fake ``flask.bat`` is never found — the subprocess
layer is exercised separately by the real-repo check_docs run).

Other gate checks (files_present, adrs_present, mojibake, etc.) will fail
because the fixture does not include their required files — that is
expected and why assertions here are on *message content*, not exit code.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "ops" / "scripts"
CHECK_DOCS = SCRIPTS_DIR / "check_docs.py"


def _read_state_docs() -> list[str]:
    """Read STATE_DOCS from check_docs.py without importing it."""
    src = CHECK_DOCS.read_text(encoding="utf-8")
    m = re.search(
        r"^STATE_DOCS(?:\s*:\s*[^=]+)?\s*=\s*[\(\[](.*?)[\)\]]",
        src,
        re.MULTILINE | re.DOTALL,
    )
    assert m is not None, "STATE_DOCS constant not found in check_docs.py"
    docs = re.findall(r"[\"']([^\"']+)[\"']", m.group(1))
    assert docs, "STATE_DOCS parsed empty"
    return docs


STATE_DOCS = _read_state_docs()


# Shim: runs check_docs.main() with a controlled migration-head source.
# The monkeypatch targets only _compute_migration_head — the summary path
# reads .pytest_certified_summary.txt directly via the fixture.
SHIM_TEMPLATE = """\
import sys

sys.path.insert(0, {repo_root!r})
sys.path.insert(0, {scripts_dir!r})

import check_docs

def _fake_compute_migration_head(repo):
    return ({head_value!r}, {head_source!r})

check_docs._compute_migration_head = _fake_compute_migration_head

sys.exit(check_docs.main())
"""


def _write_minimal_repo(
    tmp_path: Path,
    *,
    handoff_head: str = "0068_escrow_retention_utc",
    handoff_summary: str = "2583 passed, 4 skipped",
    xml_tests: int = 2587,
    xml_skipped: int = 4,
    certified_marker: str | None = "2583 passed, 4 skipped",
    head_value: str | None = "0068_escrow_retention_utc",
    head_source: str = "test shim override",
) -> Path:
    """Build the [State]-gate fixture plus the shim entrypoint."""
    for rel in STATE_DOCS:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            f"# Handoff\n\nMigration head: {handoff_head}\n" f"Tests: {handoff_summary}\n",
            encoding="utf-8",
        )

    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuites>"
        f'<testsuite name="pytest" tests="{xml_tests}" '
        f'skipped="{xml_skipped}" failures="0" errors="0">'
        "</testsuite>"
        "</testsuites>"
    )
    (tmp_path / ".pytest-last-run.xml").write_text(xml, encoding="utf-8")

    if certified_marker is not None:
        (tmp_path / ".pytest_certified_summary.txt").write_text(
            certified_marker + "\n", encoding="utf-8"
        )

    shim = SHIM_TEMPLATE.format(
        repo_root=REPO_ROOT.as_posix(),
        scripts_dir=SCRIPTS_DIR.as_posix(),
        head_value=head_value,
        head_source=head_source,
    )
    (tmp_path / "run_check_docs_shim.py").write_text(shim, encoding="utf-8")
    return tmp_path


def _run_check_docs(cwd: Path) -> str:
    env = {"SYSTEMROOT": "C:\\Windows"}
    result = subprocess.run(
        [sys.executable, "run_check_docs_shim.py"],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return result.stdout + result.stderr


# ---------------------------------------------------------------------------
# [91] — migration head: fail hard on parse miss
# ---------------------------------------------------------------------------


def test_migration_head_parsed_succeeds(tmp_path):
    _write_minimal_repo(tmp_path, head_value="0068_escrow_retention_utc")
    out = _run_check_docs(tmp_path)
    assert "[State] migration head OK in" in out, out
    assert "0034_loans_hardening" not in out, f"stale FALLBACK_MIGRATION_HEAD leaked\n{out}"


def test_migration_head_parse_miss_fails_hard(tmp_path):
    _write_minimal_repo(
        tmp_path,
        head_value=None,
        head_source="flask unavailable (FileNotFoundError)",
    )
    out = _run_check_docs(tmp_path)
    assert "[Fact] migration head: flask unavailable" in out, out
    assert "0034_loans_hardening" not in out, f"stale FALLBACK_MIGRATION_HEAD leaked\n{out}"
    assert "[State] migration head OK" not in out, f"reported OK despite parse miss\n{out}"
    assert "1 check(s) failed" in out, out


# ---------------------------------------------------------------------------
# [82] — certified summary vs. targeted run
# ---------------------------------------------------------------------------


def test_full_suite_xml_with_marker_and_matching_handoff_green(tmp_path):
    _write_minimal_repo(
        tmp_path,
        xml_tests=2587,
        xml_skipped=4,
        certified_marker="2583 passed, 4 skipped",
        handoff_summary="2583 passed, 4 skipped",
    )
    out = _run_check_docs(tmp_path)
    assert "[Fact] test summary (certified): 2583 passed, 4 skipped" in out, out
    assert "[State] test summary OK" in out, out


def test_targeted_xml_with_marker_and_matching_handoff_green(tmp_path):
    """The exact [82] scenario: pytest tests/foo.py just ran, XML says 19,
    handoff cites the certified full-suite count. Must stay green."""
    _write_minimal_repo(
        tmp_path,
        xml_tests=19,
        xml_skipped=0,
        certified_marker="2583 passed, 4 skipped",
        handoff_summary="2583 passed, 4 skipped",
    )
    out = _run_check_docs(tmp_path)
    assert "[Fact] test summary (certified): 2583 passed, 4 skipped" in out, out
    assert "[State] test summary OK" in out, out
    assert "test summary '19 passed" not in out, f"raw targeted XML leaked into [State] gate\n{out}"


def test_targeted_xml_without_marker_degrades_to_yellow_skip(tmp_path):
    _write_minimal_repo(
        tmp_path,
        xml_tests=19,
        xml_skipped=0,
        certified_marker=None,
        handoff_summary="2583 passed, 4 skipped",
    )
    out = _run_check_docs(tmp_path)
    assert ".pytest_certified_summary.txt missing" in out, out
    assert "test-summary check skipped" in out, out


def test_full_suite_xml_with_marker_and_stale_handoff_red(tmp_path):
    _write_minimal_repo(
        tmp_path,
        xml_tests=2587,
        xml_skipped=4,
        certified_marker="2583 passed, 4 skipped",
        handoff_summary="2578 passed, 4 skipped",
    )
    out = _run_check_docs(tmp_path)
    assert "[Fact] test summary (certified): 2583 passed, 4 skipped" in out, out
    assert "[State] test summary '2583 passed, 4 skipped' not in" in out, out
