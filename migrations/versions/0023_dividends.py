"""Dividend declarations and allocations.

Phase 3 Part 6a. Two tables:

  - dividend_declarations  — the board's resolution (ADR-0029 §D1)
  - dividend_allocations   — per-member entitlements (ADR-0029 §D5)

Both tables are tenant-scoped with strict RLS (ADR-0002, ADR-0018).

Revision ID: 0023_dividends
Revises: 0022_cash_variance_check
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP

revision = "0023_dividends"
down_revision = "0022_cash_variance_check"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # dividend_declarations
    # ------------------------------------------------------------------
    op.create_table(
        "dividend_declarations",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("declared_on", sa.Date, nullable=False),
        sa.Column("ex_date", sa.Date, nullable=False),
        sa.Column("paid_on", sa.Date, nullable=True),
        sa.Column("total_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("total_shares", sa.Integer, nullable=False),
        sa.Column("rate_per_share", sa.Numeric(18, 6), nullable=False),
        sa.Column(
            "status", sa.String(20),
            nullable=False, server_default="allocated",
        ),
        sa.Column(
            "declared_by_user_id", sa.BigInteger,
            sa.ForeignKey("users.id"),
            nullable=True,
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
        sa.CheckConstraint(
            "status IN ('allocated', 'paid', 'reversed')",
            name="ck_dividend_declarations_status",
        ),
        sa.CheckConstraint(
            "total_amount > 0",
            name="ck_dividend_declarations_total_positive",
        ),
        sa.CheckConstraint(
            "total_shares > 0",
            name="ck_dividend_declarations_total_shares_positive",
        ),
        sa.CheckConstraint(
            "ex_date >= declared_on",
            name="ck_dividend_declarations_dates",
        ),
        sa.CheckConstraint(
            "paid_on IS NULL OR paid_on >= ex_date",
            name="ck_dividend_declarations_paid_on",
        ),
    )
    op.create_index(
        "ix_dividend_declarations_tenant",
        "dividend_declarations", ["tenant_id"],
    )
    op.create_index(
        "ix_dividend_declarations_tenant_ex",
        "dividend_declarations", ["tenant_id", "ex_date"],
    )

    # ------------------------------------------------------------------
    # dividend_allocations
    # ------------------------------------------------------------------
    op.create_table(
        "dividend_allocations",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "declaration_id", sa.BigInteger,
            sa.ForeignKey(
                "dividend_declarations.id", ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "share_account_id", sa.BigInteger,
            sa.ForeignKey("share_accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger,
            sa.ForeignKey("members.id"),
            nullable=False,
        ),
        sa.Column("shares_at_ex_date", sa.Integer, nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "paid_at", TIMESTAMP(timezone=True), nullable=True,
        ),
        sa.Column(
            "created_at", TIMESTAMP(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at", TIMESTAMP(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "shares_at_ex_date >= 0",
            name="ck_dividend_allocations_shares_nonneg",
        ),
        sa.CheckConstraint(
            "amount >= 0",
            name="ck_dividend_allocations_amount_nonneg",
        ),
        sa.UniqueConstraint(
            "tenant_id", "declaration_id", "share_account_id",
            name="ux_dividend_allocations_tenant_declaration_account",
        ),
    )
    op.create_index(
        "ix_dividend_allocations_tenant",
        "dividend_allocations", ["tenant_id"],
    )
    op.create_index(
        "ix_dividend_allocations_declaration",
        "dividend_allocations", ["tenant_id", "declaration_id"],
    )
    op.create_index(
        "ix_dividend_allocations_member",
        "dividend_allocations", ["tenant_id", "member_id"],
    )

    # ------------------------------------------------------------------
    # RLS — strict, matching the pattern from 0019_shares.
    # ------------------------------------------------------------------
    for table in ("dividend_declarations", "dividend_allocations"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"USING "
            f"  (tenant_id = current_setting("
            f"'app.current_tenant')::bigint) "
            f"WITH CHECK "
            f"  (tenant_id = current_setting("
            f"'app.current_tenant')::bigint)"
        )


def downgrade() -> None:
    op.execute(
        "DROP POLICY dividend_allocations_tenant_isolation "
        "ON dividend_allocations"
    )
    op.execute(
        "DROP POLICY dividend_declarations_tenant_isolation "
        "ON dividend_declarations"
    )

    op.drop_index(
        "ix_dividend_allocations_member", "dividend_allocations",
    )
    op.drop_index(
        "ix_dividend_allocations_declaration", "dividend_allocations",
    )
    op.drop_index(
        "ix_dividend_allocations_tenant", "dividend_allocations",
    )
    op.drop_table("dividend_allocations")

    op.drop_index(
        "ix_dividend_declarations_tenant_ex", "dividend_declarations",
    )
    op.drop_index(
        "ix_dividend_declarations_tenant", "dividend_declarations",
    )
    op.drop_table("dividend_declarations")