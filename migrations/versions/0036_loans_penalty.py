"""loans penalty accrual (ADR-0034).

Adds:
  loans.days_past_due            INTEGER NOT NULL DEFAULT 0     (ADR-0034 §D1)
  loans.penalty_rate_per_day     NUMERIC(18,6) NULL              (snapshot, §D6)
  loans.penalty_accrued_unposted NUMERIC(18,6) NOT NULL DEFAULT 0 (§D6)
  loans.penalty_accrued_total    NUMERIC(18,2) NOT NULL DEFAULT 0 (cap tracking, §D7)
  loans.last_penalty_date        DATE NULL                       (§D10)
  loans.grace_days               INTEGER NOT NULL DEFAULT 0      (snapshot, §D3)
  loans.penalty_cap_percent      NUMERIC(6,3) NULL               (snapshot, §D7)

  loan_products.grace_days              INTEGER NOT NULL DEFAULT 0    (§D3)
  loan_products.penalty_cap_percent     NUMERIC(6,3) NULL             (§D7)

Widens ck_loan_transactions_kind:
  'penalty' -> 'penalty_accrual'   (ADR-0034 §D6 names the kind)

Naming note: `penalty_rate_per_day` is the column name from migration 0029.
The ADR calls the concept `penalty_rate_monthly` and specifies the value is
a monthly percentage (e.g. 2.000000 = 2%/month). The name predates the ADR;
no rename here per Phase 4 handoff (do not rework the four loan tables).
The service interprets the value as a monthly percentage.
"""

from alembic import op
import sqlalchemy as sa

revision = "0036_loans_penalty"
down_revision = "0035_loans_accrual"
branch_labels = None
depends_on = None


_KIND_OLD = (
    "kind IN ('disbursement','repayment','interest_accrual',"
    "'penalty','fee','writeoff','adjustment','reversal')"
)
_KIND_NEW = (
    "kind IN ('disbursement','repayment','interest_accrual',"
    "'penalty_accrual','fee','writeoff','adjustment','reversal')"
)


def upgrade():
    op.add_column("loans", sa.Column("days_past_due", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("loans", sa.Column("penalty_rate_per_day", sa.Numeric(18, 6), nullable=True))
    op.add_column(
        "loans",
        sa.Column("penalty_accrued_unposted", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
    )
    op.add_column(
        "loans",
        sa.Column("penalty_accrued_total", sa.Numeric(18, 2), nullable=False, server_default="0.00"),
    )
    op.add_column("loans", sa.Column("last_penalty_date", sa.Date(), nullable=True))
    op.add_column("loans", sa.Column("grace_days", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("loans", sa.Column("penalty_cap_percent", sa.Numeric(6, 3), nullable=True))

    op.add_column(
        "loan_products",
        sa.Column("grace_days", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "loan_products",
        sa.Column("penalty_cap_percent", sa.Numeric(6, 3), nullable=True),
    )

    op.drop_constraint("ck_loan_transactions_kind", "loan_transactions", type_="check")
    op.create_check_constraint("ck_loan_transactions_kind", "loan_transactions", _KIND_NEW)


def downgrade():
    op.execute("DELETE FROM loan_transactions WHERE kind = 'penalty_accrual'")
    op.drop_constraint("ck_loan_transactions_kind", "loan_transactions", type_="check")
    op.create_check_constraint("ck_loan_transactions_kind", "loan_transactions", _KIND_OLD)

    op.drop_column("loan_products", "penalty_cap_percent")
    op.drop_column("loan_products", "grace_days")

    op.drop_column("loans", "penalty_cap_percent")
    op.drop_column("loans", "grace_days")
    op.drop_column("loans", "last_penalty_date")
    op.drop_column("loans", "penalty_accrued_total")
    op.drop_column("loans", "penalty_accrued_unposted")
    op.drop_column("loans", "penalty_rate_per_day")
    op.drop_column("loans", "days_past_due")