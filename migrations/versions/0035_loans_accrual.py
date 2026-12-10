"""loans accrual: last_accrued_date, interest_accrued_unposted,
ck_loan_transactions_kind += 'interest_accrual'.

Phase 4 Part 6 (ADR-0031 §D7). Adds the two columns the accrual
engine needs on `loans`, and widens the transaction kind CHECK to
allow the `interest_accrual` rows the month-end posting writes.

Both new columns are safe for existing rows:
  - last_accrued_date NULL -> service falls back to disbursed_at
  - interest_accrued_unposted defaults to 0.000000

The `interest_accrued_unposted` precision is NUMERIC(18, 6) per
ADR-0031 §D7 (unrounded micro-cents until posting). The loan
balance it eventually posts to, `balance_interest`, remains
NUMERIC(18, 2).

Downgrade drops interest_accrual rows before restoring the
constraint, so a downgrade on a production DB with accrued rows
does not fail the CHECK.
"""

from alembic import op
import sqlalchemy as sa

revision = "0035_loans_accrual"
down_revision = "0034_loans_hardening"
branch_labels = None
depends_on = None


_KIND_OLD = (
    "kind IN ('disbursement','repayment','penalty','fee',"
    "'writeoff','adjustment','reversal')"
)
_KIND_NEW = (
    "kind IN ('disbursement','repayment','interest_accrual','penalty','fee',"
    "'writeoff','adjustment','reversal')"
)


def upgrade():
    op.add_column(
        "loans",
        sa.Column("last_accrued_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "loans",
        sa.Column(
            "interest_accrued_unposted",
            sa.Numeric(18, 6),
            nullable=False,
            server_default="0.000000",
        ),
    )

    op.drop_constraint(
        "ck_loan_transactions_kind", "loan_transactions", type_="check"
    )
    op.create_check_constraint(
        "ck_loan_transactions_kind", "loan_transactions", _KIND_NEW
    )


def downgrade():
    # Remove interest_accrual rows so the narrower CHECK can reapply.
    op.execute("DELETE FROM loan_transactions WHERE kind = 'interest_accrual'")

    op.drop_constraint(
        "ck_loan_transactions_kind", "loan_transactions", type_="check"
    )
    op.create_check_constraint(
        "ck_loan_transactions_kind", "loan_transactions", _KIND_OLD
    )

    op.drop_column("loans", "interest_accrued_unposted")
    op.drop_column("loans", "last_accrued_date")