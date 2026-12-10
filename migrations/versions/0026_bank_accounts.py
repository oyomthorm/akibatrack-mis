"""Create bank_accounts table.

Reserves the schema for the bank integration feature (ADR-0039,
docs/29_phase4_scope_amendments.md §5.2). Schema only: no service,
no route, no UI. Phase 5 fills in the behaviour.

The table is tenant-scoped, strict RLS, matching every other
tenant business table (ADR-0002). It links to `gl_accounts` via
`gl_account_id`; the linked GL account is where the bank's balance
lives in the books.

See `docs/adr/0039-bank-accounts-and-integration-interfaces.md`.

Revision ID: 0026_bank_accounts
Revises: 0025_tenant_columns
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP


revision = "0026_bank_accounts"
down_revision = "0025_tenant_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bank_accounts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("bank_name", sa.String(120), nullable=False),
        sa.Column("branch_name", sa.String(120), nullable=True),
        sa.Column("account_name", sa.String(200), nullable=False),
        sa.Column("account_number", sa.String(40), nullable=False),
        sa.Column("account_type", sa.String(20), nullable=False),
        sa.Column(
            "currency", sa.String(3),
            nullable=False, server_default="UGX",
        ),
        sa.Column(
            "gl_account_id", sa.BigInteger,
            sa.ForeignKey("gl_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "opening_balance", sa.Numeric(18, 2),
            nullable=False, server_default="0",
        ),
        sa.Column("opening_balance_date", sa.Date, nullable=True),
        sa.Column(
            "current_balance", sa.Numeric(18, 2),
            nullable=False, server_default="0",
        ),
        sa.Column("current_balance_date", sa.Date, nullable=True),
        sa.Column(
            "active", sa.Boolean,
            nullable=False, server_default="true",
        ),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column(
            "created_at", TIMESTAMP(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at", TIMESTAMP(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "tenant_id", "bank_name", "account_number",
            name="ux_bank_accounts_tenant_bank_number",
        ),
        sa.CheckConstraint(
            "account_type IN "
            "('current', 'savings', 'fixed_deposit', 'loan', 'momo')",
            name="ck_bank_accounts_type",
        ),
        sa.CheckConstraint(
            "opening_balance >= 0",
            name="ck_bank_accounts_opening_nonneg",
        ),
    )
    op.create_index(
        "ix_bank_accounts_tenant", "bank_accounts", ["tenant_id"],
    )
    op.create_index(
        "ix_bank_accounts_tenant_active",
        "bank_accounts", ["tenant_id", "active"],
    )
    op.create_index(
        "ix_bank_accounts_gl", "bank_accounts", ["gl_account_id"],
    )

    # RLS — strict, matching the pattern used by every tenant table.
    op.execute("ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE bank_accounts FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY bank_accounts_tenant_isolation "
        "ON bank_accounts "
        "USING ("
        "  current_setting('app.is_platform_admin', true) = 'true' "
        "  OR tenant_id = NULLIF("
        "      current_setting('app.current_tenant', true), ''"
        "  )::bigint"
        ") "
        "WITH CHECK ("
        "  current_setting('app.is_platform_admin', true) = 'true' "
        "  OR tenant_id = NULLIF("
        "      current_setting('app.current_tenant', true), ''"
        "  )::bigint"
        ")"
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY bank_accounts_tenant_isolation ON bank_accounts"
    )
    op.drop_index("ix_bank_accounts_gl", "bank_accounts")
    op.drop_index("ix_bank_accounts_tenant_active", "bank_accounts")
    op.drop_index("ix_bank_accounts_tenant", "bank_accounts")
    op.drop_table("bank_accounts")