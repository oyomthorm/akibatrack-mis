"""Savings — products, rates, accounts, transactions

Revision ID: 0018_savings
Revises: 0017_gl_core
Create Date: 2026-10-14

Creates four tables:

  - savings_products        — product catalogue
  - savings_product_rates   — rate history per product (ADR-0024 §D4)
  - savings_accounts        — one per member per product
  - savings_transactions    — every deposit, withdrawal, interest,
                              fee, and adjustment

All four are tenant-scoped, strict RLS (ADR-0002, ADR-0018).

Seeds four default products for every existing tenant:

  ORDINARY, FIXED, TARGET, CHILDREN.

New tenants get them from the provisioning code, updated in a
follow-up to `provision_tenant()`. The two paths are idempotent: the
seed uses `WHERE NOT EXISTS`, and the code will do the same.

Columns reflect the Phase 3 ADRs:

  - `savings_product_rates` — ADR-0024 §D4
  - `savings_accounts.interest_accrued_unposted` — ADR-0024 §D8
  - `savings_transactions.approved_by_user_id` — ADR-0025 §D8
  - `savings_transactions.reversed_by_transaction_id` /
    `reversal_reason` — the reversal pattern from ADR-0028 §D4
    applied to money movements.

Account numbers are of the form `SAV-YYYY-NNNNNN`, unique per
tenant, following the member-numbering pattern of ADR-0020.

Ordering note
-------------
The seed runs **before** RLS is enabled on the four tables. The
seed is a set-based `INSERT ... SELECT` across all tenants; under
RLS, the `WITH CHECK` clause would reject every row because the
migration's connection has no tenant context. Enabling RLS after
the seed is the cleanest pattern and does not depend on the
RLS-listener machinery.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0018_savings"
down_revision = "0017_gl_core"
branch_labels = None
depends_on = None


# --------------------------------------------------------------------------
# RLS policy template (ADR-0018)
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
    "savings_products",
    "savings_product_rates",
    "savings_accounts",
    "savings_transactions",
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
    # savings_products
    # ------------------------------------------------------------------
    op.create_table(
        "savings_products",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),

        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),

        # ADR-0024 §D1: average_daily_balance is the default.
        # 'flat' and 'tiered' are accepted so a tenant can deviate;
        # the accrual engine interprets the value.
        sa.Column("interest_method", sa.String(30), nullable=False,
                  server_default="average_daily_balance"),
        # Denormalised cache of the most recent rate. The
        # authoritative history lives in savings_product_rates.
        sa.Column("interest_rate", sa.Numeric(5, 2), nullable=False,
                  server_default="0"),
        sa.Column("minimum_balance", sa.Numeric(18, 2),
                  nullable=False, server_default="0"),
        sa.Column("monthly_fee", sa.Numeric(18, 2),
                  nullable=False, server_default="0"),
        # NULL for open-ended products; a positive integer for
        # fixed-term or target products.
        sa.Column("term_months", sa.Integer(), nullable=True),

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
            name="fk_savings_products_tenant",
        ),
        sa.UniqueConstraint(
            "tenant_id", "code",
            name="ux_savings_products_tenant_code",
        ),
        sa.CheckConstraint(
            "interest_method IN "
            "('flat', 'average_daily_balance', 'tiered')",
            name="ck_savings_products_interest_method",
        ),
        sa.CheckConstraint(
            "interest_rate >= 0",
            name="ck_savings_products_rate_nonneg",
        ),
        sa.CheckConstraint(
            "minimum_balance >= 0",
            name="ck_savings_products_min_balance_nonneg",
        ),
        sa.CheckConstraint(
            "monthly_fee >= 0",
            name="ck_savings_products_fee_nonneg",
        ),
        sa.CheckConstraint(
            "term_months IS NULL OR term_months > 0",
            name="ck_savings_products_term_positive",
        ),
    )
    op.create_index(
        "ix_savings_products_tenant",
        "savings_products", ["tenant_id"],
    )
    op.create_index(
        "ix_savings_products_tenant_active",
        "savings_products", ["tenant_id", "active"],
    )

    # ------------------------------------------------------------------
    # savings_product_rates (ADR-0024 §D4)
    # ------------------------------------------------------------------
    op.create_table(
        "savings_product_rates",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),

        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("annual_rate", sa.Numeric(5, 2), nullable=False),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_savings_product_rates_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["savings_products.id"],
            name="fk_savings_product_rates_product",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "product_id", "effective_from",
            name="ux_savings_product_rates_per_day",
        ),
        sa.CheckConstraint(
            "annual_rate >= 0",
            name="ck_savings_product_rates_nonneg",
        ),
    )
    op.create_index(
        "ix_savings_product_rates_tenant",
        "savings_product_rates", ["tenant_id"],
    )
    op.create_index(
        "ix_savings_product_rates_product",
        "savings_product_rates",
        ["tenant_id", "product_id", "effective_from"],
    )

    # ------------------------------------------------------------------
    # savings_accounts
    # ------------------------------------------------------------------
    op.create_table(
        "savings_accounts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),

        # Human-readable account number: SAV-YYYY-NNNNNN, unique
        # per tenant. Follows the member-numbering pattern of
        # ADR-0020.
        sa.Column("account_no", sa.String(20), nullable=False),

        # Running balance. The authoritative value is computed from
        # savings_transactions; this column is the cache the service
        # maintains under a row lock.
        sa.Column("balance", sa.Numeric(18, 2),
                  nullable=False, server_default="0"),

        # ADR-0024 §D8: interest accrues daily into this column and
        # is posted (and reset to zero) at month end.
        sa.Column("interest_accrued_unposted", sa.Numeric(18, 6),
                  nullable=False, server_default="0"),
        sa.Column("last_accrual_date", sa.Date(), nullable=True),

        sa.Column("status", sa.String(20), nullable=False,
                  server_default="active"),
        sa.Column("opened_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("closed_by_user_id", sa.BigInteger(),
                  nullable=True),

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
            name="fk_savings_accounts_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["members.id"],
            name="fk_savings_accounts_member",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["savings_products.id"],
            name="fk_savings_accounts_product",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by_user_id"], ["users.id"],
            name="fk_savings_accounts_closed_by",
        ),
        sa.UniqueConstraint(
            "tenant_id", "account_no",
            name="ux_savings_accounts_tenant_account_no",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'closed', 'dormant')",
            name="ck_savings_accounts_status",
        ),
        sa.CheckConstraint(
            "balance >= 0",
            name="ck_savings_accounts_balance_nonneg",
        ),
    )
    op.create_index(
        "ix_savings_accounts_tenant",
        "savings_accounts", ["tenant_id"],
    )
    op.create_index(
        "ix_savings_accounts_member",
        "savings_accounts", ["tenant_id", "member_id"],
    )
    op.create_index(
        "ix_savings_accounts_product",
        "savings_accounts", ["tenant_id", "product_id"],
    )
    op.create_index(
        "ix_savings_accounts_status",
        "savings_accounts", ["tenant_id", "status"],
    )

    # ------------------------------------------------------------------
    # savings_transactions
    # ------------------------------------------------------------------
    op.create_table(
        "savings_transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),

        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(18, 2), nullable=False),

        sa.Column("posted_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("posted_by_user_id", sa.BigInteger(),
                  nullable=True),

        # ADR-0025 §D8: the approver's id and reason for withdrawals
        # above the tenant's maker-checker threshold.
        sa.Column("approved_by_user_id", sa.BigInteger(),
                  nullable=True),
        sa.Column("approval_reason", sa.String(200), nullable=True),

        # Provenance: where the money came from or went to. A cash
        # session id, a MoMo payment id, an import batch.
        sa.Column("source_kind", sa.String(40), nullable=True),
        sa.Column("source_id", sa.BigInteger(), nullable=True),

        sa.Column("notes", sa.Text(), nullable=True),

        # Reversal pointers. Set once when the transaction is
        # reversed. Following the journal_entries pattern from
        # ADR-0028 §D4.
        sa.Column("reversed_by_transaction_id", sa.BigInteger(),
                  nullable=True),
        sa.Column("reversal_reason", sa.Text(), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_savings_transactions_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["savings_accounts.id"],
            name="fk_savings_transactions_account",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["posted_by_user_id"], ["users.id"],
            name="fk_savings_transactions_posted_by",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"], ["users.id"],
            name="fk_savings_transactions_approved_by",
        ),
        sa.ForeignKeyConstraint(
            ["reversed_by_transaction_id"], ["savings_transactions.id"],
            name="fk_savings_transactions_reversed_by",
        ),
        sa.CheckConstraint(
            "kind IN ('deposit', 'withdrawal', 'interest', "
            "'fee', 'adjustment')",
            name="ck_savings_transactions_kind",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_savings_transactions_amount_positive",
        ),
        sa.CheckConstraint(
            "balance_after >= 0",
            name="ck_savings_transactions_balance_after_nonneg",
        ),
        sa.CheckConstraint(
            "(reversed_by_transaction_id IS NULL "
            " AND reversal_reason IS NULL) "
            "OR (reversed_by_transaction_id IS NOT NULL "
            " AND reversal_reason IS NOT NULL)",
            name="ck_savings_transactions_reversal_consistent",
        ),
    )
    op.create_index(
        "ix_savings_transactions_tenant",
        "savings_transactions", ["tenant_id"],
    )
    op.create_index(
        "ix_savings_transactions_account_posted",
        "savings_transactions",
        ["tenant_id", "account_id", "posted_at"],
    )
    op.create_index(
        "ix_savings_transactions_source",
        "savings_transactions",
        ["tenant_id", "source_kind", "source_id"],
    )

    # ------------------------------------------------------------------
    # Seed four default savings products for every existing tenant.
    #
    # Runs BEFORE RLS is enabled. The seed is a set-based
    # `INSERT ... SELECT` across all tenants; under RLS, the
    # `WITH CHECK` clause would reject every row because the
    # migration's connection has no `app.current_tenant` set.
    #
    # Idempotent: the `WHERE NOT EXISTS` guard makes the seed safe
    # to rerun if the migration is later amended.
    # ------------------------------------------------------------------
    op.execute("""
        INSERT INTO savings_products
            (tenant_id, code, name, description, interest_method,
             interest_rate, minimum_balance, monthly_fee,
             term_months, active)
        SELECT t.id, p.code, p.name, p.description, p.method,
               p.rate, p.min_bal, 0, p.term, TRUE
        FROM tenants t
        CROSS JOIN (VALUES
            ('ORDINARY', 'Ordinary Savings',
             'Standard withdrawable savings account.',
             'average_daily_balance', 3.00, 0.00, NULL::integer),
            ('FIXED', 'Fixed Deposit',
             'Fixed-term deposit; funds locked until maturity.',
             'average_daily_balance', 6.00, 100000.00, 12),
            ('TARGET', 'Target Savings',
             'Savings toward a member-defined goal.',
             'average_daily_balance', 4.00, 0.00, 12),
            ('CHILDREN', 'Children Savings',
             'A savings account for a child or ward.',
             'average_daily_balance', 3.50, 0.00, NULL::integer)
        ) AS p(code, name, description, method, rate, min_bal, term)
        WHERE NOT EXISTS (
            SELECT 1 FROM savings_products sp
            WHERE sp.tenant_id = t.id AND sp.code = p.code
        );
    """)

    # Seed the initial rate for each product into the history table.
    op.execute("""
        INSERT INTO savings_product_rates
            (tenant_id, product_id, effective_from, annual_rate)
        SELECT sp.tenant_id, sp.id, CURRENT_DATE, sp.interest_rate
        FROM savings_products sp
        WHERE NOT EXISTS (
            SELECT 1 FROM savings_product_rates spr
            WHERE spr.tenant_id = sp.tenant_id
              AND spr.product_id = sp.id
        );
    """)

    # ------------------------------------------------------------------
    # RLS on all four tables
    #
    # Enabled after the seed, so the seed's cross-tenant INSERTs
    # are not RLS-filtered.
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
    op.drop_table("savings_transactions")
    op.drop_table("savings_accounts")
    op.drop_table("savings_product_rates")
    op.drop_table("savings_products")