"""Enable Row-Level Security on tenant-scoped tables.

Every tenant-scoped table gets:
  - ENABLE ROW LEVEL SECURITY
  - FORCE ROW LEVEL SECURITY
  - A policy that filters by current_setting('app.current_tenant')

The policy uses NULLIF(..., '') so that an unset or empty session
setting does not raise "invalid input syntax for type bigint: ''".

`roles` is intentionally excluded (see ADR-0011): it is a shared
system catalogue with tenant_id = NULL, not tenant data.

Revision ID: 0002_rls_policies
Revises: 0001_initial
Create Date: 2026-10-12
"""
from alembic import op


revision = "0002_rls_policies"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


TENANT_TABLES = [
    "tenant_configs",
    "tenant_domains",
    "tenant_feature_flags",
    # "roles" is intentionally omitted — see ADR-0011
    "branches",
    "users",
    "user_sessions",
    "password_resets",
    "audit_log",
]


def upgrade():
    for table in TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')

        # audit_log may contain platform-level events with NULL tenant_id.
        nullable = " OR tenant_id IS NULL" if table == "audit_log" else ""

        op.execute(f"""
            CREATE POLICY {table}_tenant_isolation ON "{table}"
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
                {nullable}
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
                {nullable}
            );
        """)


def downgrade():
    for table in TENANT_TABLES:
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}";')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY;')