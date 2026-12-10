"""savings_requests: pending deposit/withdraw approval queue (mobile-initiated).

Teller-initiated transactions continue to use transaction_service.deposit/withdraw
directly and are posted immediately. Only member-portal requests go through this
queue for staff approval.

Revision ID: 0073_savings_requests
Revises: 0072_audit_40d_idx_align
Create Date: 2026-11-16
"""
from alembic import op
import sqlalchemy as sa

revision = "0073_savings_requests"
down_revision = "0072_audit_40d_idx_align"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "savings_requests",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.BigInteger, nullable=False),
        sa.Column("account_id", sa.BigInteger, nullable=False),
        sa.Column("member_id", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_savings_requests_tenant"),
        sa.ForeignKeyConstraint(["account_id"], ["savings_accounts.id"], name="fk_savings_requests_account"),
        sa.ForeignKeyConstraint(["member_id"], ["members.id"], name="fk_savings_requests_member"),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"], name="fk_savings_requests_decided_by"),
        sa.ForeignKeyConstraint(["resulting_transaction_id"], ["savings_transactions.id"], name="fk_savings_requests_resulting_txn"),
        sa.CheckConstraint("kind IN ('deposit','withdrawal')", name="ck_savings_requests_kind"),
        sa.CheckConstraint("status IN ('pending','approved','rejected','cancelled')", name="ck_savings_requests_status"),
        sa.CheckConstraint("amount > 0", name="ck_savings_requests_amount_positive"),
    )
    op.create_index("ix_savings_requests_tenant_status", "savings_requests", ["tenant_id", "status", "requested_at"])
    op.create_index("ix_savings_requests_member", "savings_requests", ["tenant_id", "member_id", "requested_at"])
    op.create_index("ix_savings_requests_account", "savings_requests", ["account_id"])


def downgrade():
    op.drop_index("ix_savings_requests_account", table_name="savings_requests")
    op.drop_index("ix_savings_requests_member", table_name="savings_requests")
    op.drop_index("ix_savings_requests_tenant_status", table_name="savings_requests")
    op.drop_table("savings_requests")