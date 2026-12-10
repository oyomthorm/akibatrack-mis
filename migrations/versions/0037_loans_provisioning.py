"""Loan provisioning (ADR-0035) + loan status reason columns (ADR-0036).

Creates `loan_provisions` — per-loan rows capturing the required
allowance and delta on each monthly run, with one aggregate GL entry
posted per run (ADR-0037 §Alt F).

Adds ADR-0036 §D7/D11 bookkeeping to `loans`:
  status_reason         TEXT NULL
  status_reason_code    VARCHAR(40) NULL
  status_changed_at     TIMESTAMPTZ NULL

The `loan_provisions` table is tenant-scoped and matches the RLS
policy shape in app/conftest._apply_rls() — the same shape as the
other four loan tables. Registered in TENANT_TABLES.
"""

from alembic import op
import sqlalchemy as sa

revision = "0037_loans_provisioning"
down_revision = "0036_loans_penalty"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("loans", sa.Column("status_reason", sa.Text(), nullable=True))
    op.add_column(
        "loans", sa.Column("status_reason_code", sa.String(40), nullable=True)
    )
    op.add_column(
        "loans",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "loan_provisions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "loan_id",
            sa.BigInteger(),
            sa.ForeignKey("loans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_date", sa.Date(), nullable=False),
        sa.Column("bucket", sa.String(2), nullable=False),
        sa.Column("days_past_due", sa.Integer(), nullable=False),
        sa.Column(
            "outstanding_principal", sa.Numeric(18, 2), nullable=False
        ),
        sa.Column("required_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("previous_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("delta", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "bucket IN ('1','2','3','4','5')",
            name="ck_loan_provisions_bucket",
        ),
        sa.CheckConstraint(
            "required_amount >= 0", name="ck_loan_provisions_required_nonneg"
        ),
        sa.CheckConstraint(
            "previous_amount >= 0", name="ck_loan_provisions_previous_nonneg"
        ),
        sa.CheckConstraint(
            "days_past_due >= 0", name="ck_loan_provisions_dpd_nonneg"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "run_date",
            "loan_id",
            name="uq_loan_provisions_tenant_run_loan",
        ),
    )
    op.create_index(
        "ix_loan_provisions_tenant_run",
        "loan_provisions",
        ["tenant_id", "run_date"],
    )


def downgrade():
    op.drop_index("ix_loan_provisions_tenant_run", table_name="loan_provisions")
    op.drop_table("loan_provisions")
    op.drop_column("loans", "status_changed_at")
    op.drop_column("loans", "status_reason_code")
    op.drop_column("loans", "status_reason")