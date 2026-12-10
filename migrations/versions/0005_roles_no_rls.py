"""Remove RLS from `roles`.

The `roles` table holds system-wide role definitions with
tenant_id = NULL, shared across every tenant. RLS is not appropriate
for it (ADR-0011).

Revision ID: 0005_roles_no_rls
Revises: 0004_gl_accounts
Create Date: 2026-10-12
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_roles_no_rls"
down_revision = "0004_gl_accounts"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    exists = bind.execute(sa.text("""
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='roles'
        LIMIT 1
    """)).fetchone()

    if exists:
        op.execute("DROP POLICY roles_tenant_isolation ON roles;")

    # Disable RLS regardless (safe even if already disabled)
    op.execute("ALTER TABLE roles DISABLE ROW LEVEL SECURITY;")


def downgrade():
    op.execute("ALTER TABLE roles ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE roles FORCE ROW LEVEL SECURITY;")
    op.execute("""
        CREATE POLICY roles_tenant_isolation ON roles
        USING (
            tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            tenant_id IS NULL
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """)