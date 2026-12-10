"""members - relax NOT NULL on four PII columns for DSR erasure (ADR-0051).

Revision ID: 0058_member_pii_nullable
Revises: 0057_dsr_and_escrow
Create Date: 2026-11-03

ADR-0051 D8 specifies NULL for these four columns after erasure.
Discovery on implementation: all four are declared nullable=False on
the Member model. The erase UPDATE (pseudonymize to NULL) fails with
a NOT NULL violation unless the constraints are relaxed.

Documented as ADR-0051 R4. Model declarations are updated in the
same commit; the drift test enforces parity.

Downgrade re-adds NOT NULL and fails hard if any erased member has
NULL in these columns, because restoring the constraint without
restoring the data would silently misrepresent the schema. Restore
from escrow before downgrading if this is a real concern.
"""
import sqlalchemy as sa
from alembic import op


revision = "0058_member_pii_nullable"
down_revision = "0057_dsr_and_escrow"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "members", "phone_enc",
        existing_type=sa.LargeBinary(), nullable=True,
    )
    op.alter_column(
        "members", "phone_hash",
        existing_type=sa.String(64), nullable=True,
    )
    op.alter_column(
        "members", "date_of_birth",
        existing_type=sa.Date(), nullable=True,
    )
    op.alter_column(
        "members", "gender",
        existing_type=sa.String(20), nullable=True,
    )


def downgrade():
    conn = op.get_bind()
    result = conn.execute(sa.text(
        "SELECT COUNT(*) FROM members "
        "WHERE phone_enc IS NULL OR phone_hash IS NULL "
        "OR date_of_birth IS NULL OR gender IS NULL"
    ))
    if result.scalar() > 0:
        raise RuntimeError(
            "Cannot downgrade 0058: erased members have NULL in "
            "phone_enc/phone_hash/date_of_birth/gender. Restore from "
            "member_pii_escrow before downgrading."
        )
    op.alter_column(
        "members", "phone_enc",
        existing_type=sa.LargeBinary(), nullable=False,
    )
    op.alter_column(
        "members", "phone_hash",
        existing_type=sa.String(64), nullable=False,
    )
    op.alter_column(
        "members", "date_of_birth",
        existing_type=sa.Date(), nullable=False,
    )
    op.alter_column(
        "members", "gender",
        existing_type=sa.String(20), nullable=False,
    )