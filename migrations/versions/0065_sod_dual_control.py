"""sod_dual_control - Phase 10.3b Session 2 (ADR-0058 D4).

Revision ID: 0065_sod_dual_control
Revises: 0064_governance_term_signal
Create Date: 2026-11-06

Adds approved_by_user_id to the two tables that carry critical-path
dual-control transactions (ADR-0058 D4):

  - accounting_periods.approved_by_user_id
    The distinct second approver who signs off a period close (month or
    year). closed_by_user_id is the initiator; both are required for new
    closes at the service layer. Historical rows (pre-10.3b) have NULL
    and remain valid.

  - member_dsr_requests.approved_by_user_id
    The distinct second approver of a DSR critical-path operation
    (erase or export). requested_by_user_id is the initiator. Same
    nullable-for-historical-rows rationale.

No FK on either column. Follows requested_by_user_id precedent
(ADR-0051 D11): the approver user id must survive user deletion as an
audit artifact. The closed_by_user_id FK on accounting_periods is a
legacy pattern (ondelete=SET NULL); the new column deliberately does
not follow it.

RLS: no change. Both tables retain their tenant_isolation policies
from earlier migrations. Adding nullable columns does not affect RLS.

Down-migration drops both columns. Safe because the columns are
nullable and no code path reads them at 10.3b-1 (this phase is the
first to write them).
"""
from alembic import op
import sqlalchemy as sa


revision = "0065_sod_dual_control"
down_revision = "0064_governance_term_signal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounting_periods",
        sa.Column("approved_by_user_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "member_dsr_requests",
        sa.Column("approved_by_user_id", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("member_dsr_requests", "approved_by_user_id")
    op.drop_column("accounting_periods", "approved_by_user_id")
