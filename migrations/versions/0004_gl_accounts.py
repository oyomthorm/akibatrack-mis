"""Add gl_accounts table with RLS.

Per-tenant chart of accounts. Populated by provisioning with 19
default accounts.

Revision ID: 0004_gl_accounts
Revises: 0003_audit_log
Create Date: 2026-10-12
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_gl_accounts"
down_revision = "0003_audit_log"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gl_accounts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id"), nullable=False, index=True,
        ),
        sa.Column("code", sa.String(10), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="ux_gl_account_tenant_code"),
    )

    op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY;")
    op.execute("""
        CREATE POLICY gl_accounts_tenant_isolation ON gl_accounts
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)


def downgrade():
    op.execute("DROP POLICY IF EXISTS gl_accounts_tenant_isolation ON gl_accounts;")
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY;")
    op.drop_table("gl_accounts")