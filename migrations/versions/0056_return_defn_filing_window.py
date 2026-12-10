"""return_definitions.filing_window_days - dashboard deadline arithmetic

Revision ID: 0056_return_defn_filing_window
Revises: 0055_loans_fk_actions

Adds filing_window_days to return_definitions so the 1e dashboard can
compute due dates without hardcoded per-cadence arithmetic. The window
is data, not code -- a UMRA circular that changes a filing window
becomes a row update, not a code change.

Regulation-derived defaults (S.I. 51/2020):
  - Reg. 52(1): monthly returns due 15th of following month -> 15 days
  - Reg. 53(2)-(3): quarterly returns due 15 days after quarter end -> 15 days
  - Reg. 54(2): annual returns due within 5 months of FY end -> 150 days

server_default="15" keeps existing rows valid at ALTER TABLE time; the
UPDATE immediately after corrects annual returns to 150. Both the model
and this migration declare the column and the >=1 CHECK, so the
constraint-parity drift test (tests/architecture) will catch divergence.
"""
from alembic import op
import sqlalchemy as sa


revision = "0056_return_defn_filing_window"
down_revision = "0055_loans_fk_actions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "return_definitions",
        sa.Column(
            "filing_window_days",
            sa.Integer,
            nullable=False,
            server_default="15",
        ),
    )
    op.create_check_constraint(
        "ck_return_definitions_filing_window_positive",
        "return_definitions",
        "filing_window_days >= 1",
    )
    op.execute(
        "UPDATE return_definitions "
        "SET filing_window_days = 150 WHERE cadence = 'annual'"
    )


def downgrade():
    op.drop_constraint(
        "ck_return_definitions_filing_window_positive",
        "return_definitions",
        type_="check",
    )
    op.drop_column("return_definitions", "filing_window_days")