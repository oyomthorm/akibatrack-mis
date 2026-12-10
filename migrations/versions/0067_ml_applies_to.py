"""Return applies_to supports moneylender (ADR-0053 D8).

Extends ck_return_definitions_applies_to to accept 'moneylender'.
Prior value: ('sacco','vsla','both'). New value adds 'moneylender'
only -- no existing values change.

Revision ID: 0067_ml_applies_to
Revises: 0066_moneylender_edition

ADR-0053 D8 names 0064_return_applies_to_moneylender; renumbered to
0067 due to Phase 10.3/10.4 arc consuming 0063-0066. Recorded in
ADR-0053 R6.
"""

from alembic import op

revision = "0067_ml_applies_to"
down_revision = "0066_moneylender_edition"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_return_definitions_applies_to",
        "return_definitions",
        type_="check",
    )
    op.create_check_constraint(
        "ck_return_definitions_applies_to",
        "return_definitions",
        "applies_to IN ('sacco','vsla','moneylender','both')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_return_definitions_applies_to",
        "return_definitions",
        type_="check",
    )
    op.create_check_constraint(
        "ck_return_definitions_applies_to",
        "return_definitions",
        "applies_to IN ('sacco','vsla','both')",
    )