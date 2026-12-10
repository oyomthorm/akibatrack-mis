"""Preflight check: assert the database schema is at the migration head.

Debt [90]: seeders used to silently fail mid-run when the dev DB was
behind head (e.g. "column approved_by_user_id does not exist"). This
preflight makes the failure clean and pre-seed.

Called by the 4 seeder commands in app/cli.py before any DB mutation:
  seed_demo_moneylender, demo_seed_editions, demo_reset, seed_demo_sacco
"""

from __future__ import annotations

import os

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.extensions import db

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ALEMBIC_INI = os.path.join(_ROOT, "alembic.ini")
_MIGRATIONS_DIR = os.path.join(_ROOT, "migrations")


def _get_current_rev() -> str | None:
    """Read alembic_version.version_num. None if table missing or empty."""
    try:
        row = db.session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        return None
    return row or None


def _get_head_revs() -> list[str]:
    """Return the head revision IDs from the alembic script directory."""
    cfg = Config(_ALEMBIC_INI)
    cfg.set_main_option("script_location", _MIGRATIONS_DIR)
    return list(ScriptDirectory.from_config(cfg).get_heads())


def _is_testing() -> bool:
    """True if running under pytest / Flask TESTING config.

    Returns False when called outside app context (e.g. from unit tests
    that exercise the strict path directly).
    """
    try:
        from flask import current_app

        return bool(current_app.config.get("TESTING", False))
    except RuntimeError:
        return False


def ensure_db_at_head() -> None:
    """Raise SystemExit(1) unless alembic_version matches the single head.

    Skipped automatically in TESTING mode: pytest test DBs build their
    schema from models via create_all() and do not carry an
    alembic_version table. Enforcing the check there would block the
    seed-demo-* fixtures used across the test suite. The strict path
    is still exercised on dev/prod, and the unit tests in
    tests/integration/test_seed_preflight.py call this function outside
    app context to prove the strict path fires.
    """
    if _is_testing():
        return
    heads = _get_head_revs()
    if len(heads) != 1:
        raise SystemExit(
            f"Refusing to seed: {len(heads)} migration heads found ({heads}).\n"
            f"Fix: flask --app app db merge -m 'merge heads' heads"
        )
    current = _get_current_rev()
    if current != heads[0]:
        raise SystemExit(
            f"Refusing to seed: DB schema is not at head.\n"
            f"  current: {current or '(none)'}\n"
            f"  head:    {heads[0]}\n"
            f"Fix: flask --app app db upgrade\n"
            f"Then re-run the seed command."
        )
