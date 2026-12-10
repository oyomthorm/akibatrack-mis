"""Structural invariant: every AUDITED_TABLES entry must be a real table.

Regression guard for [104] (closed s99). AUDITED_TABLES drives the SQLAlchemy
session listeners in app/core/security/audit.py. Historically it contained
three misspelled entries (groups_cycles / groups_meetings / groups_shareouts
vs the real group_*) which silently no-oped the listeners, plus two phantom
entries (payment_callbacks, consent_log) reserved pre-Phase 6 that were never
created as tables.

Invariant is table-name existence in db.metadata, not policy. It does NOT
assert every auditable table is listed -- only that every listed entry
resolves to a real table.
"""

from app.core.security.audit import AUDITED_TABLES
from app.extensions import db


def test_AUDITED_TABLES_all_exist_in_metadata(app):
    """app fixture (session scope) triggers create_app() which registers
    all models with db.metadata. Without it, db.metadata.tables is empty
    in isolation and the test would falsely report every entry as phantom.
    """
    with app.app_context():
        real = set(db.metadata.tables.keys())
        assert real, "db.metadata is empty -- app fixture did not register models"
        phantom = set(AUDITED_TABLES) - real
        assert not phantom, (
            f"AUDITED_TABLES contains {len(phantom)} name(s) with no matching "
            f"table in db.metadata: {sorted(phantom)}. Either correct the "
            f"misspelling or remove the phantom entry ([104], closed s99)."
        )
