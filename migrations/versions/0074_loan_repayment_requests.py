"""loan_repayment_requests: pending repayment approval queue (mobile-initiated).

Mirrors 0073_savings_requests but retargets:
  - account_id  ->  loan_id                (FK: loans.id)
  - resulting_transaction_id -> loan_transactions.id
  - drops `kind` (repayment is single-kind)

Teller-initiated repayments continue to post immediately via
repayment_service.post(). Only member-portal requests go through this
queue for staff approval.

Revision ID: 0074_loan_repayment_requests
Revises: 0073_savings_requests
Create Date: 2026-11-16
"""
from alembic import op
import sqlalchemy as sa

revision = "0074_loan_repayment_requests"
down_revision = "0073_savings_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "loan_repayment_requests",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.BigInteger, nullable=False),
        sa.Column("loan_id", sa.BigInteger, nullable=False),
        sa.Column("member_id", sa.BigInteger, nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("decided_by_user_id", sa.BigInteger, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_notes", sa.Text, nullable=True),
        sa.Column("resulting_transaction_id", sa.BigInteger, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_loan_repayment_requests_tenant"),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"], name="fk_loan_repayment_requests_loan"),
        sa.ForeignKeyConstraint(["member_id"], ["members.id"], name="fk_loan_repayment_requests_member"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"], name="fk_loan_repayment_requests_decided_by"),
        sa.ForeignKeyConstraint(["resulting_transaction_id"], ["loan_transactions.id"], name="fk_loan_repayment_requests_resulting_txn"),
        sa.CheckConstraint("status IN ('pending','approved','rejected','cancelled')", name="ck_loan_repayment_requests_status"),
        sa.CheckConstraint("amount > 0", name="ck_loan_repayment_requests_amount_positive"),
    )
    op.create_index("ix_loan_repayment_requests_tenant_status", "loan_repayment_requests", ["tenant_id", "status", "requested_at"])
    op.create_index("ix_loan_repayment_requests_member", "loan_repayment_requests", ["tenant_id", "member_id", "requested_at"])
    op.create_index("ix_loan_repayment_requests_loan", "loan_repayment_requests", ["loan_id"])


def downgrade():
    op.drop_index("ix_loan_repayment_requests_loan", table_name="loan_repayment_requests")
    op.drop_index("ix_loan_repayment_requests_member", table_name="loan_repayment_requests")
    op.drop_index("ix_loan_repayment_requests_tenant_status", table_name="loan_repayment_requests")
    op.drop_table("loan_repayment_requests")