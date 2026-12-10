"""loan_products, loan_product_rates, loan_product_fees

Phase 4 Part 1. Three new tables, all tenant-scoped with strict RLS.
No row is seeded here — new tenants get a default product set from
ProvisioningService in a follow-up commit (see _seed_default_loan_products
in app/core/tenancy/provisioning.py).

Neither fees nor schedule_frequency is optional: docs/27_lender_edition_note.md
§"The gaps" and docs/23_handoff.md §7.4 record them as the two decisions
that keep the lender-edition option open. The schema carries them from
day one; leaving them out would require a migration against live rows
the moment a non-SACCO tenant signs up.

Revision ID: 0029_loan_products
Revises: 0028_tenant_domains_no_rls
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0029_loan_products"
down_revision = "0028_tenant_domains_no_rls"
branch_labels = None
depends_on = None


_TABLES = ("loan_products", "loan_product_rates", "loan_product_fees")

_RLS_POLICY = """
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


def upgrade():
    # -- loan_products ------------------------------------------------------
    op.create_table(
        "loan_products",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("interest_method", sa.String(30), nullable=False),
        sa.Column("interest_rate", sa.Numeric(18, 6), nullable=False),
        sa.Column("min_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("max_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("min_term_months", sa.Integer, nullable=False),
        sa.Column("max_term_months", sa.Integer, nullable=False),
        sa.Column("max_savings_multiple", sa.Numeric(6, 2), nullable=False),
        sa.Column("requires_guarantors", sa.Integer, nullable=False, server_default="0"),
        sa.Column("penalty_rate_per_day", sa.Numeric(18, 6), nullable=True),
        sa.Column("schedule_frequency", sa.String(20), nullable=False,
                  server_default="monthly"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "interest_method IN ('flat', 'declining_balance')",
            name="ck_loan_products_interest_method",
        ),
        sa.CheckConstraint(
            "schedule_frequency IN ('daily', 'weekly', 'monthly', 'bullet')",
            name="ck_loan_products_schedule_frequency",
        ),
        sa.CheckConstraint(
            "requires_guarantors >= 0",
            name="ck_loan_products_requires_guarantors",
        ),
        sa.CheckConstraint(
            "min_amount <= max_amount",
            name="ck_loan_products_amount_range",
        ),
        sa.CheckConstraint(
            "min_term_months <= max_term_months",
            name="ck_loan_products_term_range",
        ),
        sa.UniqueConstraint("tenant_id", "code", name="uq_loan_products_tenant_code"),
    )
    op.create_index(
        "ix_loan_products_tenant_active",
        "loan_products", ["tenant_id", "active"],
    )

    # -- loan_product_rates -------------------------------------------------
    # Append-only history. The "current" rate is denormalised on
    # loan_products.interest_rate for fast lookup; the history table
    # answers "what was the rate on <date>".
    op.create_table(
        "loan_product_rates",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "product_id", sa.BigInteger,
            sa.ForeignKey("loan_products.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("rate", sa.Numeric(18, 6), nullable=False),
        sa.Column("effective_from", sa.Date, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id", "product_id", "effective_from",
            name="uq_loan_product_rates_tenant_product_date",
        ),
    )
    op.create_index(
        "ix_loan_product_rates_tenant_product",
        "loan_product_rates", ["tenant_id", "product_id"],
    )

    # -- loan_product_fees --------------------------------------------------
    # Scope amendments §2: fees are first-class rows, not a single
    # penalty rate. See ADR-0031 §"Fees" and the lender-edition note.
    op.create_table(
        "loan_product_fees",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "product_id", sa.BigInteger,
            sa.ForeignKey("loan_products.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("basis", sa.String(30), nullable=False),
        sa.Column("rate", sa.Numeric(18, 6), nullable=False),
        sa.Column("timing", sa.String(30), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "basis IN ('percentage_of_principal', 'fixed', 'per_instalment')",
            name="ck_loan_product_fees_basis",
        ),
        sa.CheckConstraint(
            "timing IN ('upfront', 'at_disbursement', 'accrued')",
            name="ck_loan_product_fees_timing",
        ),
        sa.UniqueConstraint(
            "tenant_id", "product_id", "code",
            name="uq_loan_product_fees_tenant_product_code",
        ),
    )
    op.create_index(
        "ix_loan_product_fees_tenant_product",
        "loan_product_fees", ["tenant_id", "product_id"],
    )

    # -- RLS ----------------------------------------------------------------
    for t in _TABLES:
        op.execute(_RLS_POLICY.format(table=t))


def downgrade():
    # Drop policies implicitly via DROP TABLE (Postgres removes them).
    op.drop_index("ix_loan_product_fees_tenant_product", table_name="loan_product_fees")
    op.drop_table("loan_product_fees")
    op.drop_index("ix_loan_product_rates_tenant_product", table_name="loan_product_rates")
    op.drop_table("loan_product_rates")
    op.drop_index("ix_loan_products_tenant_active", table_name="loan_products")
    op.drop_table("loan_products")