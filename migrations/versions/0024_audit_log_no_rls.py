"""Drop RLS from `audit_log`.

The audit log's hash chain is global by design — every row chains to
the previous row regardless of tenant. RLS on this table is a
category error: it hides cross-tenant rows on a table whose purpose
is to have a single, globally verifiable sequence.

Every consumer of the chain — the writer, the verifier test, a
future compliance export — has had to bypass RLS to read it. Three
attempts to do that through the ORM/contextvar path have each
broken in a different state of the suite. The fix is to remove the
mismatch at the source.

The `tenant_id` column stays. Tenant-scoped views of the audit log
(e.g. a tenant's own audit page) add an explicit
``WHERE tenant_id = ?`` in the query. That is a filter, not an
authorisation boundary; the boundary for who can see the audit log
is the ``audit.read`` permission, enforced at the route.

Revision ID: 0024_audit_log_no_rls
Revises: 0023_dividends
"""

from __future__ import annotations

from alembic import op


revision = "0024_audit_log_no_rls"
down_revision = "0023_dividends"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS audit_log_tenant_isolation ON audit_log")
    op.execute("ALTER TABLE audit_log DISABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_log FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY audit_log_tenant_isolation ON audit_log
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(
                current_setting('app.current_tenant', true), ''
            )::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(
                current_setting('app.current_tenant', true), ''
            )::bigint
        )
        """
    )