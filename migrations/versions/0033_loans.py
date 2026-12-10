"""loans, loan_schedule, loan_transactions

Revision ID: 0033_loans
Revises: 0032_loan_approval_threshold
Create Date: 2026-10-18

Phase 4 Part 4. Three tenant-scoped tables, all under strict RLS.
"""
from alembic import op
import sqlalchemy as sa


revision = "0033_loans"
down_revision = "0032_loan_approval_threshold"
branch_labels = None
depends_on = None


def upgrade():
    _create_loans()
    _create_loan_schedule()
    _create_loan_transactions()


def downgrade():
    op.drop_table("loan_transactions")
    op.drop_table("loan_schedule")
    op.drop_table("loans")


def _create_loans():
    op.create_table(
        "loans",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("member_id", sa.BigInteger, sa.ForeignKey("members.id"), nullable=False),
        sa.Column("product_id", sa.BigInteger, sa.ForeignKey("loan_products.id"), nullable=False),
        sa.Column("application_id", sa.BigInteger, sa.ForeignKey("loan_applications.id"), nullable=True),
        sa.Column("principal", sa.Numeric(18, 2), nullable=False),
        sa.Column("interest_rate", sa.Numeric(18, 6), nullable=False),
        sa.Column("interest_method", sa.String(30), nullable=False),
        sa.Column("schedule_frequency", sa.String(20), nullable=False, server_default="monthly"),
        sa.Column("term_months", sa.Integer, nullable=False),
        sa.Column("disbursed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("maturity_date", sa.Date, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending_disbursement"),
        sa.Column("balance_principal", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("balance_interest", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("balance_penalty", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("balance_credit", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("written_off_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_loans_tenant_member", "loans", ["tenant_id", "member_id"])
    op.create_index("ix_loans_tenant_status", "loans", ["tenant_id", "status"])
    _enable_rls("loans")


def _create_loan_schedule():
    op.create_table(
        "loan_schedule",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("loan_id", sa.BigInteger, sa.ForeignKey("loans.id"), nullable=False),
        sa.Column("installment_no", sa.Integer, nullable=False),
        sa.Column("due_date", sa.Date, nullable=False),
        sa.Column("principal_due", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("interest_due", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("penalty_due", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("principal_paid", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("interest_paid", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("penalty_paid", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("loan_id", "installment_no", name="uq_loan_schedule_installment"),
    )
    op.create_index("ix_loan_schedule_loan_due", "loan_schedule", ["loan_id", "due_date"])
    _enable_rls("loan_schedule")


def _create_loan_transactions():
    op.create_table(
        "loan_transactions",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("loan_id", sa.BigInteger, sa.ForeignKey("loans.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("allocated_to_principal", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("allocated_to_interest", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("allocated_to_penalty", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("fee_code", sa.String(20), nullable=True),
        sa.Column("fee_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("posted_by_user_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_loan_transactions_loan_posted", "loan_transactions", ["loan_id", "posted_at"])
    _enable_rls("loan_transactions")


def _enable_rls(table):
    # Matches the pattern from 0017–0019. Adjust to the project's helper if one exists.
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY {table}_tenant_isolation ON {table}
        USING (tenant_id = current_setting('app.current_tenant', true)::bigint)
        WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint)
    """)