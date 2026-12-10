"""Backfill cash over/short GL accounts for pre-Phase-3 tenants

Revision ID: 0021_cash_gl_accounts
Revises: 0020_cash
Create Date: 2026-10-15

Adds two GL accounts to every tenant that was provisioned before
Phase 3 Part 1 extended `DEFAULT_GL_ACCOUNTS`:

    4030  Cash Over   (income)
    5050  Cash Short  (expense)

Tenants provisioned during or after Phase 3 Part 1 already have
them. The insert is idempotent (`WHERE NOT EXISTS`), so the
migration is safe to run against a partially-populated database.

No tenant_id filter — this runs at the schema level, before RLS
context is relevant. The `WITH CHECK` clause on `gl_accounts` uses
the platform-admin path, which the migration's connection has by
virtue of running as the schema owner.
"""

from __future__ import annotations

from alembic import op

import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0021_cash_gl_accounts"
down_revision = "0020_cash"
branch_labels = None
depends_on = None


#: The two accounts ADR-0027 §D4 relies on.
_ACCOUNTS = (
    # (code, name, type)
    ("4030", "Cash Over", "income"),
    ("5050", "Cash Short", "expense"),
)


def upgrade() -> None:
    # gl_accounts has RLS enabled and forced. The migration runs with
    # no tenant context, so the WITH CHECK clause rejects every row.
    # Rather than fight the policy — or depend on how Alembic and
    # SQLAlchemy carry a SET LOCAL across statements — turn RLS off
    # for the seed and back on. This is the analogue of the
    # "seed before ENABLE" pattern in 0018_savings.
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        for code, name, gl_type in _ACCOUNTS:
            op.execute(f"""
                INSERT INTO gl_accounts
                    (tenant_id, code, name, type, active)
                SELECT t.id, '{code}', '{name}', '{gl_type}', TRUE
                FROM tenants t
                WHERE NOT EXISTS (
                    SELECT 1 FROM gl_accounts ga
                    WHERE ga.tenant_id = t.id AND ga.code = '{code}'
                );
            """)
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        for code, _name, _type in _ACCOUNTS:
            op.execute(f"DELETE FROM gl_accounts WHERE code = '{code}'")
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")