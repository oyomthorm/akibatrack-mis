"""Moneylender edition (ADR-0053 D2).

Extends tenants.edition CHECK constraint to accept 'moneylender'.
'hybrid' was already present from 0001_initial.py -- not added here.

Revision ID: 0066_moneylender_edition
Revises: 0065_sod_dual_control
"""

from alembic import op

revision = "0066_moneylender_edition"
down_revision = "0065_sod_dual_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_tenants_edition", "tenants", type_="check")
    op.create_check_constraint(
        "ck_tenants_edition",
        "tenants",
        "edition IN ('sacco','group','hybrid','moneylender')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tenants_edition", "tenants", type_="check")
    op.create_check_constraint(
        "ck_tenants_edition",
        "tenants",
        "edition IN ('sacco','group','hybrid')",
    )