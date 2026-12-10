"""Add invoices, invoice_lines, payments.

Revision ID: 0007_billing
Revises: 0006_plans
Create Date: 2026-10-13
"""
from alembic import op
import sqlalchemy as sa


revision = "0007_billing"
down_revision = "0006_plans"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "invoices",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger,
                  sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("subscription_id", sa.BigInteger,
                  sa.ForeignKey("subscriptions.id"), nullable=True),
        sa.Column("invoice_number", sa.String(40), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("issue_date", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("due_date", sa.DateTime(timezone=True)),
        sa.Column("subtotal", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("tax", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("total", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="UGX"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "invoice_number",
                            name="ux_invoice_number_per_tenant"),
        sa.CheckConstraint(
            "status IN ('draft','issued','paid','overdue','void')",
            name="ck_invoices_status",
        ),
    )
    op.create_index("ix_invoices_tenant", "invoices", ["tenant_id"])
    op.create_index("ix_invoices_subscription", "invoices", ["subscription_id"])
    op.create_index("ix_invoices_tenant_status", "invoices",
                    ["tenant_id", "status"])

    op.create_table(
        "invoice_lines",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger,
                  sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("invoice_id", sa.BigInteger,
                  sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 2), nullable=False, server_default="1"),
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_invoice_lines_tenant", "invoice_lines", ["tenant_id"])
    op.create_index("ix_invoice_lines_invoice", "invoice_lines", ["invoice_id"])

    op.create_table(
        "payments",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("tenant_id", sa.BigInteger,
                  sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("invoice_id", sa.BigInteger,
                  sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("provider_ref", sa.String(80)),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "method IN ('momo','bank','cash')",
            name="ck_payments_method",
        ),
        sa.UniqueConstraint("provider_ref", name="ux_payments_provider_ref"),
    )
    op.create_index("ix_payments_tenant", "payments", ["tenant_id"])
    op.create_index("ix_payments_invoice", "payments", ["invoice_id"])

    for tbl in ("invoices", "invoice_lines", "payments"):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(f"""
            CREATE POLICY {tbl}_tenant_isolation ON {tbl}
            USING (tenant_id = current_setting('app.current_tenant', true)::bigint)
            WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint);
        """)


def downgrade():
    for tbl in ("payments", "invoice_lines", "invoices"):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_payments_invoice", table_name="payments")
    op.drop_index("ix_payments_tenant", table_name="payments")
    op.drop_table("payments")

    op.drop_index("ix_invoice_lines_invoice", table_name="invoice_lines")
    op.drop_index("ix_invoice_lines_tenant", table_name="invoice_lines")
    op.drop_table("invoice_lines")

    op.drop_index("ix_invoices_tenant_status", table_name="invoices")
    op.drop_index("ix_invoices_subscription", table_name="invoices")
    op.drop_index("ix_invoices_tenant", table_name="invoices")
    op.drop_table("invoices")