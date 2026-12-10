"""Backfill GL accounts 1050 and 5051 for existing tenants.

Phase 4 pre-work (ADR-0039, docs/29_phase4_scope_amendments.md
§5.3). Two new codes are added to `DEFAULT_GL_ACCOUNTS` in code;
tenants created after that change get them from provisioning.
Tenants created before need this migration.

Uses the disable-RLS-then-re-enable pattern from
`0021_cash_gl_accounts`. The migration runs with no tenant context,
so the `WITH CHECK` clause on `gl_accounts` would reject the
inserts if RLS were enabled.

Idempotent: uses WHERE NOT EXISTS, so re-running is a no-op. Safe
to apply on a database where some tenants already have one or both
codes.

Reversible only manually — see `downgrade()`. The two accounts are
in use the moment a tenant posts to them, and deleting a used GL
account would orphan `journal_lines` rows.

Revision ID: 0027_backfill_bank_gl
Revises: 0026_bank_accounts
"""

from __future__ import annotations

from alembic import op


revision = "0027_backfill_bank_gl"
down_revision = "0026_bank_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        op.execute(
            "INSERT INTO gl_accounts (tenant_id, code, name, type) "
            "SELECT t.id, '1050', 'Bank - In Transit', 'asset' "
            "FROM tenants t "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM gl_accounts g "
            "  WHERE g.tenant_id = t.id AND g.code = '1050'"
            ")"
        )
        op.execute(
            "INSERT INTO gl_accounts (tenant_id, code, name, type) "
            "SELECT t.id, '5051', 'Bank Charges', 'expense' "
            "FROM tenants t "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM gl_accounts g "
            "  WHERE g.tenant_id = t.id AND g.code = '5051'"
            ")"
        )
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    raise NotImplementedError(
        "0027_backfill_bank_gl cannot be safely reversed: it would "
        "delete GL rows a tenant may already have posted to. To "
        "reverse manually: "
        "(1) ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY; "
        "(2) verify no journal_lines reference the accounts: "
        "SELECT COUNT(*) FROM journal_lines jl "
        "JOIN gl_accounts g ON g.id = jl.account_id "
        "WHERE g.code IN ('1050', '5051'); "
        "(3) if zero, DELETE FROM gl_accounts "
        "WHERE code IN ('1050', '5051') AND tenant_id = <id>; "
        "(4) ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY; "
        "(5) ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY; "
        "(6) flask db stamp 0026_bank_accounts."
    )