"""Shares — products, accounts, transactions

Revision ID: 0019_shares
Revises: 0018_savings
Create Date: 2026-10-15

Creates three tables:

  - share_products        — product catalogue with par value and minimum
  - share_accounts        — one per member per product
  - share_transactions    — purchase, redeem, transfer, dividend, adjustment

All three are tenant-scoped, strict RLS (ADR-0002, ADR-0018).

Columns reflect the Phase 3 ADRs:

  - `share_products.minimum_shares` — ADR-0026 §D1. Non-negative
    integer; the smallest holding a member may have in this product
    while remaining a member in good standing.
  - `share_products.par_value` — one share's value in UGX.
  - `share_accounts.shares_held` — integer count. The column the
    minimum is measured against.
  - `share_transactions.overridden_by_user_id` / `override_reason` —
    ADR-0026 §D5. Manager override of the below-minimum refusal.
    Both set together or not at all.
  - `share_transactions.transfer_group_id` — identifies the two legs
    of one transfer. Plain integer, not a self-FK: either leg may be
    reversed independently and a self-FK would fight that.

No seeding. Shares products are created by a tenant admin on demand;
unlike savings, there is no universal default product.

Ordering note
-------------
RLS is enabled on all three tables after creation. There is no
cross-tenant seed, so the ordering is not load-bearing the way it is
in `0018_savings`; the pattern is kept for consistency.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0019_shares"
down_revision = "0018_savings"
branch_labels = None
depends_on = None


# --------------------------------------------------------------------------
# RLS policy template (ADR-0018) — identical to 0018_savings
# --------------------------------------------------------------------------

_RLS_TEMPLATE = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_tenant_isolation ON {table}
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
  )
  WITH CHECK (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
  );
"""

_RLS_TABLES = (
    "share_products",
    "share_accounts",
    "share_transactions",
)


def _enable_rls(table: str) -> None:
    op.execute(_RLS_TEMPLATE.format(table=table))


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


# --------------------------------------------------------------------------
# Upgrade
# --------------------------------------------------------------------------

def upgrade() -> None:
    # ------------------------------------------------------------------
    # share_products
    # ------------------------------------------------------------------
    op.create_table(
        "share_products",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),

        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),

        # ADR-0026 §D1: one share's UGX value. Positive; immutable
        # after creation.
        sa.Column("par_value", sa.Numeric(18, 2), nullable=False),
        # ADR-0026 §D1: smallest holding a member may retain. Zero
        # means "no minimum" for the product.
        sa.Column("minimum_shares", sa.Integer(), nullable=False,
                  server_default="0"),

        sa.Column("active", sa.Boolean(), nullable=False,
                  server_default=sa.true()),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("deleted_by", sa.BigInteger(), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_share_products_tenant",
        ),
        sa.UniqueConstraint(
            "tenant_id", "code",
            name="ux_share_products_tenant_code",
        ),
        sa.CheckConstraint(
            "par_value > 0",
            name="ck_share_products_par_value_positive",
        ),
        sa.CheckConstraint(
            "minimum_shares >= 0",
            name="ck_share_products_minimum_shares_nonneg",
        ),
    )
    op.create_index(
        "ix_share_products_tenant",
        "share_products", ["tenant_id"],
    )
    op.create_index(
        "ix_share_products_tenant_active",
        "share_products", ["tenant_id", "active"],
    )

    # ------------------------------------------------------------------
    # share_accounts
    # ------------------------------------------------------------------
    op.create_table(
        "share_accounts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),

        # Running share count. The minimum (share_products.minimum_shares)
        # is measured against this column.
        sa.Column("shares_held", sa.Integer(), nullable=False,
                  server_default="0"),

        sa.Column("opened_at", sa.DateTime(timezone=True),
                  nullable=False),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("deleted_by", sa.BigInteger(), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_share_accounts_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["members.id"],
            name="fk_share_accounts_member",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["share_products.id"],
            name="fk_share_accounts_product",
        ),
        sa.UniqueConstraint(
            "tenant_id", "member_id", "product_id",
            name="ux_share_accounts_tenant_member_product",
        ),
        sa.CheckConstraint(
            "shares_held >= 0",
            name="ck_share_accounts_shares_held_nonneg",
        ),
    )
    op.create_index(
        "ix_share_accounts_tenant",
        "share_accounts", ["tenant_id"],
    )
    op.create_index(
        "ix_share_accounts_member",
        "share_accounts", ["tenant_id", "member_id"],
    )
    op.create_index(
        "ix_share_accounts_product",
        "share_accounts", ["tenant_id", "product_id"],
    )

    # ------------------------------------------------------------------
    # share_transactions
    # ------------------------------------------------------------------
    op.create_table(
        "share_transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),

        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("shares", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),

        sa.Column("posted_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("posted_by_user_id", sa.BigInteger(),
                  nullable=True),

        # ADR-0026 §D5: manager override of the below-minimum
        # refusal. Both columns set together or not at all.
        sa.Column("overridden_by_user_id", sa.BigInteger(),
                  nullable=True),
        sa.Column("override_reason", sa.String(200), nullable=True),

        # Identifies the two legs of one transfer. Plain integer; no
        # self-FK, so either leg can be reversed independently.
        sa.Column("transfer_group_id", sa.BigInteger(), nullable=True),

        sa.Column("source_kind", sa.String(40), nullable=True),
        sa.Column("source_id", sa.BigInteger(), nullable=True),

        sa.Column("notes", sa.Text(), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_share_transactions_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["share_accounts.id"],
            name="fk_share_transactions_account",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["posted_by_user_id"], ["users.id"],
            name="fk_share_transactions_posted_by",
        ),
        sa.ForeignKeyConstraint(
            ["overridden_by_user_id"], ["users.id"],
            name="fk_share_transactions_overridden_by",
        ),
        sa.CheckConstraint(
            "kind IN ('purchase', 'redeem', 'transfer_out', "
            "'transfer_in', 'dividend', 'adjustment')",
            name="ck_share_transactions_kind",
        ),
        sa.CheckConstraint(
            "shares > 0",
            name="ck_share_transactions_shares_positive",
        ),
        sa.CheckConstraint(
            "amount >= 0",
            name="ck_share_transactions_amount_nonneg",
        ),
        sa.CheckConstraint(
            "(overridden_by_user_id IS NULL "
            " AND override_reason IS NULL) "
            "OR (overridden_by_user_id IS NOT NULL "
            " AND override_reason IS NOT NULL)",
            name="ck_share_transactions_override_consistent",
        ),
    )
    op.create_index(
        "ix_share_transactions_tenant",
        "share_transactions", ["tenant_id"],
    )
    op.create_index(
        "ix_share_transactions_account_posted",
        "share_transactions",
        ["tenant_id", "account_id", "posted_at"],
    )
    op.create_index(
        "ix_share_transactions_source",
        "share_transactions",
        ["tenant_id", "source_kind", "source_id"],
    )

    # ------------------------------------------------------------------
    # RLS on all three tables
    # ------------------------------------------------------------------
    for table in _RLS_TABLES:
        _enable_rls(table)


# --------------------------------------------------------------------------
# Downgrade
# --------------------------------------------------------------------------

def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        _disable_rls(table)

    # Drop in reverse dependency order.
    op.drop_table("share_transactions")
    op.drop_table("share_accounts")
    op.drop_table("share_products")