"""Phase 4 Part 3 — approval threshold on loan_products (ADR-0032 §D1).

Adds a per-product approval threshold. Default 500,000.00 matches
the ADR's "500,000 or 1,000,000 are common" observation and keeps
existing tenants on a sensible value. PostgreSQL 11+ stores the
server_default in the catalog, so no table rewrite occurs.

No RLS work: `loan_products` already carries its policy and this
migration writes only DDL.
"""
from alembic import op
import sqlalchemy as sa

revision = "0032_loan_approval_threshold"
down_revision = "0031_loan_applications"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "loan_products",
        sa.Column(
            "approval_threshold",
            sa.Numeric(18, 2),
            nullable=False,
            server_default="500000.00",
        ),
    )
    op.create_check_constraint(
        "ck_loan_products_approval_threshold_nonneg",
        "loan_products",
        "approval_threshold >= 0",
    )


def downgrade():
    op.drop_constraint(
        "ck_loan_products_approval_threshold_nonneg",
        "loan_products",
        type_="check",
    )
    op.drop_column("loan_products", "approval_threshold")