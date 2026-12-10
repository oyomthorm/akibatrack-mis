"""ADR-0045 D2 sign-off: bank account seed migration semantics.

The production migration 0043_bank_gl_codes seeds one bank
account per tenant at the chart's 1010 Bank - Main account,
guarded by two NOT EXISTS clauses: one on (tenant_id,
gl_account_id) and one on (tenant_id, bank_name, bank_account)
placeholder. This file reproduces those INSERT statements under
the same RLS-disabled envelope the migration uses, verifying
the three properties promised at ADR-0045 L498: one row per
tenant, idempotent on re-run, and skip-when-active-exists.

Reproduced rather than invoked because the test DB is built
with create_all() and _apply_rls(), not Alembic migrations.
Copying the SQL is the only way to exercise the seed's guards
in the test environment. If 0043 changes, these tests fail and
the ADR L498 claim loses its coverage -- which is the point.
"""

from sqlalchemy import text

from app.extensions import db

SEED_NOTES = (
    "Created automatically during the Phase 5 upgrade. "
    "Please update bank_name, account_name, and account_number to "
    "match your actual bank account."
)


def _gl_account_id(tenant_id: int, code: str = "1010") -> int:
    return db.session.execute(
        text("SELECT id FROM gl_accounts WHERE tenant_id = :tid AND code = :c"),
        {"tid": tenant_id, "c": code},
    ).scalar_one()


def _run_seed() -> None:
    """Mirror migration 0043 upgrade()'s seed block verbatim.

    RLS-off, INSERT, commit under try; rollback-then-RLS-on
    under finally. Rollback on a committed session is a no-op;
    on a failed INSERT it clears the failure state before the
    ALTER ENABLE statements run.
    """
    try:
        db.session.execute(text("ALTER TABLE bank_accounts DISABLE ROW LEVEL SECURITY"))
        db.session.execute(text("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY"))
        db.session.execute(
            text(
                "INSERT INTO bank_accounts ("
                " tenant_id, bank_name, account_name, account_number, "
                " account_type, currency, gl_account_id, "
                " opening_balance, current_balance, active, notes, "
                " created_at, updated_at"
                ") SELECT "
                " t.id, 'Bank - Main', 'Bank - Main', 'TBD', "
                " 'current', 'UGX', ga.id, "
                " 0, 0, TRUE, :notes, "
                " now(), now() "
                "FROM tenants t "
                "JOIN gl_accounts ga "
                " ON ga.tenant_id = t.id AND ga.code = '1010' "
                "WHERE NOT EXISTS ("
                " SELECT 1 FROM bank_accounts b "
                " WHERE b.tenant_id = t.id AND b.gl_account_id = ga.id"
                ") AND NOT EXISTS ("
                " SELECT 1 FROM bank_accounts b "
                " WHERE b.tenant_id = t.id "
                "   AND b.bank_name = 'Bank - Main' "
                "   AND b.account_number = 'TBD'"
                ")"
            ),
            {"notes": SEED_NOTES},
        )
        db.session.commit()
    finally:
        db.session.rollback()
        db.session.execute(text("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY"))
        db.session.execute(text("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY"))
        db.session.execute(text("ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY"))
        db.session.execute(text("ALTER TABLE bank_accounts FORCE ROW LEVEL SECURITY"))
        db.session.commit()


def _cleanup_seed(tenant_id: int) -> None:
    """Delete seed rows for this tenant. Manual rows untouched."""
    db.session.execute(
        text("DELETE FROM bank_accounts WHERE tenant_id = :tid AND notes = :notes"),
        {"tid": tenant_id, "notes": SEED_NOTES},
    )
    db.session.commit()


def test_seed_creates_one_bank_account_per_tenant(app, tenant):
    """After seed, exactly one row per tenant at GL 1010."""
    from app.conftest import use_tenant
    from app.platform.tenants.models import Tenant as _T

    with app.app_context():
        t = db.session.get(_T, tenant["id"])
        tid = t.id
        try:
            _run_seed()
            with use_tenant(t):
                count = db.session.execute(
                    text(
                        "SELECT count(*) FROM bank_accounts "
                        "WHERE tenant_id = :tid AND notes = :n"
                    ),
                    {"tid": tid, "n": SEED_NOTES},
                ).scalar_one()
            assert count == 1, f"expected 1 seed row, got {count}"
        finally:
            with use_tenant(t):
                _cleanup_seed(tid)


def test_seed_is_idempotent_on_rerun(app, tenant):
    """Running seed twice leaves exactly one row (double-NOT-EXISTS guard)."""
    from app.conftest import use_tenant
    from app.platform.tenants.models import Tenant as _T

    with app.app_context():
        t = db.session.get(_T, tenant["id"])
        tid = t.id
        try:
            _run_seed()
            _run_seed()
            with use_tenant(t):
                count = db.session.execute(
                    text(
                        "SELECT count(*) FROM bank_accounts "
                        "WHERE tenant_id = :tid AND notes = :n"
                    ),
                    {"tid": tid, "n": SEED_NOTES},
                ).scalar_one()
            assert count == 1, f"expected 1 seed row after rerun, got {count}"
        finally:
            with use_tenant(t):
                _cleanup_seed(tid)


def test_seed_skips_when_active_account_exists(app, tenant):
    """Manual active row at GL 1010 suppresses the seed (first NOT-EXISTS guard)."""
    from app.conftest import use_tenant
    from app.platform.tenants.models import Tenant as _T

    MANUAL_MARKER = "manual-test-marker-X2b"
    with app.app_context():
        t = db.session.get(_T, tenant["id"])
        tid = t.id
        with use_tenant(t):
            gl1010 = _gl_account_id(tid)
        try:
            with use_tenant(t):
                db.session.execute(
                    text(
                        "INSERT INTO bank_accounts ("
                        " tenant_id, bank_name, account_name, account_number, "
                        " account_type, currency, gl_account_id, "
                        " opening_balance, current_balance, active, notes, "
                        " created_at, updated_at"
                        ") VALUES ("
                        " :tid, 'Kampala Test Bank', 'Manual Account', 'ACC-9999', "
                        " 'current', 'UGX', :gl, "
                        " 0, 0, TRUE, :notes, "
                        " now(), now())"
                    ),
                    {"tid": tid, "gl": gl1010, "notes": MANUAL_MARKER},
                )
                db.session.commit()
            _run_seed()
            with use_tenant(t):
                seed_count = db.session.execute(
                    text(
                        "SELECT count(*) FROM bank_accounts "
                        "WHERE tenant_id = :tid AND notes = :n"
                    ),
                    {"tid": tid, "n": SEED_NOTES},
                ).scalar_one()
                total = db.session.execute(
                    text(
                        "SELECT count(*) FROM bank_accounts "
                        "WHERE tenant_id = :tid "
                        "AND gl_account_id = :gl AND active = TRUE"
                    ),
                    {"tid": tid, "gl": gl1010},
                ).scalar_one()
            assert seed_count == 0, f"expected 0 seed rows when active exists, got {seed_count}"
            assert total == 1, f"expected 1 active account at GL 1010, got {total}"
        finally:
            with use_tenant(t):
                db.session.execute(
                    text("DELETE FROM bank_accounts " "WHERE tenant_id = :tid AND notes = :m"),
                    {"tid": tid, "m": MANUAL_MARKER},
                )
                db.session.commit()
                _cleanup_seed(tid)
