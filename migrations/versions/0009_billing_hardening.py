"""billing hardening: cast invoice_lines.quantity to INTEGER

Phase 1 Part 3 follow-up.

`0007_billing` already created:
  - `ux_payments_provider_ref` (unique on payments.provider_ref)
  - `ck_invoices_status`
  - `ck_payments_method`

The only schema change still outstanding from the model review is the
`invoice_lines.quantity` cast: the model declares `Integer`, the DB has
`Numeric(18, 2)`. This migration reconciles them.

Idempotent: safe to re-run.

Revision ID: 0009_billing_hardening
Revises: 0008_tenant_signups
Create Date: 2026-10-13
"""

from alembic import op
import sqlalchemy as sa


revision = "0009_billing_hardening"
down_revision = "0008_tenant_signups"
branch_labels = None
depends_on = None


def _column_type(bind, table_name, column_name):
    return bind.execute(
        sa.text(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_name = :t AND column_name = :c"
        ),
        {"t": table_name, "c": column_name},
    ).scalar()


def upgrade():
    bind = op.get_bind()

    # Pre-flight: refuse if any row has a fractional quantity.
    frac = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM invoice_lines "
            "WHERE quantity <> FLOOR(quantity)"
        )
    ).scalar()
    if frac:
        raise RuntimeError(
            f"Cannot cast quantity to INTEGER: {frac} rows have fractional "
            f"quantity. Resolve manually before rerunning."
        )

    current = _column_type(bind, "invoice_lines", "quantity")
    if current != "integer":
        op.alter_column(
            "invoice_lines",
            "quantity",
            existing_type=sa.Numeric(18, 2),
            type_=sa.Integer(),
            existing_nullable=False,
            postgresql_using="quantity::integer",
        )


def downgrade():
    bind = op.get_bind()
    current = _column_type(bind, "invoice_lines", "quantity")
    if current != "numeric":
        op.alter_column(
            "invoice_lines",
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(18, 2),
            existing_nullable=False,
            postgresql_using="quantity::numeric(18, 2)",
        )