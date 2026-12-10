"""governance_termination_signal - Phase 10.3a Session 1 fix (ADR-0057 D12).

Revision ID: 0064_governance_term_signal
Revises: 0063_governance_entity_columns
Create Date: 2026-11-06

Reword ck_governance_members_term_end_when_not_active.

The 0062 constraint `status = 'ACTIVE' OR term_end IS NOT NULL` blocked
mid-term removal: remove() sets status->REMOVED and removed_at=now() but
does NOT set term_end, because a mid-term resignation has no scheduled
end. The constraint conflated two distinct concepts:
  - term_end    -- when the term was SCHEDULED to end
  - removed_at  -- when the term ACTUALLY ended via explicit removal

New constraint name `ck_governance_members_termination_signal` and
predicate `status = 'ACTIVE' OR term_end IS NOT NULL OR removed_at IS NOT NULL`
captures the intent: a non-active row has at least one termination signal
(scheduled end for natural expiry, removed_at for explicit removal).

Down-migration restores the 0062 narrower constraint.

ID shortened from '0064_governance_termination_signal' (33 chars)
to '0064_governance_term_signal' (27 chars) so it fits
alembic_version.version_num VARCHAR(32). Debt [57] recorded at
Phase 10.3a close. pytest does not catch this class of bug because
it builds the schema via create_all() rather than running the
migration chain.
"""
from alembic import op


revision = "0064_governance_term_signal"
down_revision = "0063_governance_entity_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_governance_members_term_end_when_not_active",
        "governance_members", type_="check",
    )
    op.create_check_constraint(
        "ck_governance_members_termination_signal",
        "governance_members",
        "status = 'ACTIVE' OR term_end IS NOT NULL OR removed_at IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_governance_members_termination_signal",
        "governance_members", type_="check",
    )
    op.create_check_constraint(
        "ck_governance_members_term_end_when_not_active",
        "governance_members",
        "status = 'ACTIVE' OR term_end IS NOT NULL",
    )