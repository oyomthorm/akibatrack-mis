"""Audit [40] closeout: Cat C-safe + D + E.

Phase 11.7. See docs/audits/audit_40_2026-11-07.md.

Cat A (spurious id alters): permanently suppressed via migrations/env.py
  include_object filter (shipped same session as 0069).
Cat B (TIMESTAMP -> DateTime(timezone=True)): deferred to [40b].
Cat C-safe: pure-add model-declared indexes (31 across 19 tables).
Cat C-risky (drops/renames): deferred to [40c].
Cat D (dangerous NOT NULL add): egress_events.updated_at 3-step here.
Cat E (missing signup indexes): 3 on tenant_signups.

Backfill note: egress_events.created_at is TIMESTAMP WITHOUT TIME ZONE
but represents UTC; backfill uses (created_at AT TIME ZONE UTC) to
preserve UTC semantics across session timezone.

Production hardening (Phase 12 / [40c]): CONCURRENT index builds,
batched backfill, and out-of-transaction strategy for large tables.
This migration is dev-safe.
"""

from alembic import op
import sqlalchemy as sa

revision = "0069_audit_40_closeout"
down_revision = "0068_escrow_retention_utc"
branch_labels = None
depends_on = None


def upgrade():
    # Cat D: egress_events.updated_at -- 3-step on populated tables
    op.add_column(
        "egress_events",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
            server_default=sa.text("now()"),
        ),
    )
    op.execute(
        "UPDATE egress_events SET updated_at = (created_at AT TIME ZONE 'UTC') "
        "WHERE updated_at IS NULL"
    )
    op.alter_column(
        "egress_events",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        existing_server_default=sa.text("now()"),
        nullable=False,
        server_default=None,
    )

    # Cat C-safe: pure-add model-declared indexes (31)
    op.create_index(op.f("ix_accounting_periods_tenant_id"), "accounting_periods", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_cash_movements_tenant_id"), "cash_movements", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_cash_sessions_deleted_at"), "cash_sessions", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_cash_sessions_tenant_id"), "cash_sessions", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_dividend_allocations_tenant_id"), "dividend_allocations", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_dividend_declarations_tenant_id"), "dividend_declarations", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_egress_events_tenant_id"), "egress_events", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_egress_events_user_id"), "egress_events", ["user_id"], unique=False)
    op.create_index(op.f("ix_journal_adjustments_tenant_id"), "journal_adjustments", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_journal_entries_tenant_id"), "journal_entries", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_journal_lines_tenant_id"), "journal_lines", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loan_applications_member_id"), "loan_applications", ["member_id"], unique=False)
    op.create_index(op.f("ix_loan_applications_product_id"), "loan_applications", ["product_id"], unique=False)
    op.create_index(op.f("ix_loan_applications_tenant_id"), "loan_applications", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loan_collaterals_tenant_id"), "loan_collaterals", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loan_guarantors_member_id"), "loan_guarantors", ["member_id"], unique=False)
    op.create_index(op.f("ix_loan_guarantors_tenant_id"), "loan_guarantors", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loan_schedule_tenant_id"), "loan_schedule", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loan_transactions_tenant_id"), "loan_transactions", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_loans_tenant_id"), "loans", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_savings_accounts_deleted_at"), "savings_accounts", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_savings_accounts_tenant_id"), "savings_accounts", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_savings_product_rates_tenant_id"), "savings_product_rates", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_savings_products_deleted_at"), "savings_products", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_savings_products_tenant_id"), "savings_products", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_savings_transactions_tenant_id"), "savings_transactions", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_share_accounts_deleted_at"), "share_accounts", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_share_accounts_tenant_id"), "share_accounts", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_share_products_deleted_at"), "share_products", ["deleted_at"], unique=False)
    op.create_index(op.f("ix_share_products_tenant_id"), "share_products", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_share_transactions_tenant_id"), "share_transactions", ["tenant_id"], unique=False)

    # Cat E: tenant_signups indexes
    op.create_index(op.f("ix_tenant_signups_admin_email"), "tenant_signups", ["admin_email"], unique=False)
    op.create_index(op.f("ix_tenant_signups_slug"), "tenant_signups", ["slug"], unique=False)
    op.create_index(op.f("ix_tenant_signups_token_hash"), "tenant_signups", ["token_hash"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_tenant_signups_token_hash"), table_name="tenant_signups")
    op.drop_index(op.f("ix_tenant_signups_slug"), table_name="tenant_signups")
    op.drop_index(op.f("ix_tenant_signups_admin_email"), table_name="tenant_signups")

    op.drop_index(op.f("ix_share_transactions_tenant_id"), table_name="share_transactions")
    op.drop_index(op.f("ix_share_products_tenant_id"), table_name="share_products")
    op.drop_index(op.f("ix_share_products_deleted_at"), table_name="share_products")
    op.drop_index(op.f("ix_share_accounts_tenant_id"), table_name="share_accounts")
    op.drop_index(op.f("ix_share_accounts_deleted_at"), table_name="share_accounts")
    op.drop_index(op.f("ix_savings_transactions_tenant_id"), table_name="savings_transactions")
    op.drop_index(op.f("ix_savings_products_tenant_id"), table_name="savings_products")
    op.drop_index(op.f("ix_savings_products_deleted_at"), table_name="savings_products")
    op.drop_index(op.f("ix_savings_product_rates_tenant_id"), table_name="savings_product_rates")
    op.drop_index(op.f("ix_savings_accounts_tenant_id"), table_name="savings_accounts")
    op.drop_index(op.f("ix_savings_accounts_deleted_at"), table_name="savings_accounts")
    op.drop_index(op.f("ix_loans_tenant_id"), table_name="loans")
    op.drop_index(op.f("ix_loan_transactions_tenant_id"), table_name="loan_transactions")
    op.drop_index(op.f("ix_loan_schedule_tenant_id"), table_name="loan_schedule")
    op.drop_index(op.f("ix_loan_guarantors_tenant_id"), table_name="loan_guarantors")
    op.drop_index(op.f("ix_loan_guarantors_member_id"), table_name="loan_guarantors")
    op.drop_index(op.f("ix_loan_collaterals_tenant_id"), table_name="loan_collaterals")
    op.drop_index(op.f("ix_loan_applications_tenant_id"), table_name="loan_applications")
    op.drop_index(op.f("ix_loan_applications_product_id"), table_name="loan_applications")
    op.drop_index(op.f("ix_loan_applications_member_id"), table_name="loan_applications")
    op.drop_index(op.f("ix_journal_lines_tenant_id"), table_name="journal_lines")
    op.drop_index(op.f("ix_journal_entries_tenant_id"), table_name="journal_entries")
    op.drop_index(op.f("ix_journal_adjustments_tenant_id"), table_name="journal_adjustments")
    op.drop_index(op.f("ix_egress_events_user_id"), table_name="egress_events")
    op.drop_index(op.f("ix_egress_events_tenant_id"), table_name="egress_events")
    op.drop_index(op.f("ix_dividend_declarations_tenant_id"), table_name="dividend_declarations")
    op.drop_index(op.f("ix_dividend_allocations_tenant_id"), table_name="dividend_allocations")
    op.drop_index(op.f("ix_cash_sessions_tenant_id"), table_name="cash_sessions")
    op.drop_index(op.f("ix_cash_sessions_deleted_at"), table_name="cash_sessions")
    op.drop_index(op.f("ix_cash_movements_tenant_id"), table_name="cash_movements")
    op.drop_index(op.f("ix_accounting_periods_tenant_id"), table_name="accounting_periods")

    op.alter_column(
        "egress_events",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.drop_column("egress_events", "updated_at")
