"""Single source of truth for facts referenced in docs.

Every value here appears in multiple .md files. When a fact changes,
update it here (or let it be computed), then run:

    python ops/scripts/check_docs.py    # validate
    python ops/scripts/sync_docs.py     # rewrite (idempotent)
    python ops/scripts/sync_docs.py --dry-run   # preview
"""
from __future__ import annotations

from pathlib import Path


# --- Computed from the running system --------------------------------------

def migration_head() -> str:
    """The current alembic head, read from the DB."""
    from alembic.runtime.migration import MigrationContext
    from app import create_app
    from app.extensions import db

    app = create_app("dev")
    with app.app_context():
        ctx = MigrationContext.configure(db.engine.connect())
        heads = ctx.get_current_heads()
        if len(heads) != 1:
            raise RuntimeError(f"Multiple or zero heads: {heads}")
        return heads[0]


def test_summary() -> dict[str, int]:
    """Read the last pytest summary from a marker file.

    pytest does not write one by default. Add to pyproject.toml:

        [tool.pytest.ini_options]
        addopts = "--junit-xml=.pytest-last-run.xml"
    """
    import xml.etree.ElementTree as ET
    path = Path(".pytest-last-run.xml")
    if not path.exists():
        raise RuntimeError(
            ".pytest-last-run.xml missing. Run pytest once with "
            "--junit-xml=.pytest-last-run.xml (already in pyproject.toml)."
        )
    root = ET.parse(path).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    total = int(suite.get("tests", 0))
    failures = int(suite.get("failures", 0)) + int(suite.get("errors", 0))
    skipped = int(suite.get("skipped", 0))
    return {
        "total": total,
        "passed": total - failures - skipped,
        "failed": failures,
        "skipped": skipped,
    }


def test_summary_string() -> str:
    """The phrase the docs actually contain, e.g. '1019 passed, 1 skipped'."""
    s = test_summary()
    parts = [f"{s['passed']} passed"]
    if s["failed"]:
        parts.append(f"{s['failed']} failed")
    if s["skipped"]:
        parts.append(f"{s['skipped']} skipped")
    return ", ".join(parts)


# --- Static facts (change rarely) ------------------------------------------

CURRENT_PHASE = 4
CURRENT_PHASE_NAME = "Loans"
CURRENT_PHASE_STATUS = "Part 1 next"

ADR_COUNT = 15       # 0024..0040 minus gaps; see docs/adr/
DOC_FILE_COUNT = 14  # see ops/docs_facts.py DOC_FILES