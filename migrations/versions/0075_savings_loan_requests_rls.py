"""Row-level security for [100]: savings_requests + loan_repayment_requests.

Migrations 0073/0074 created tenant-scoped tables with no RLS. Service
filters by tenant_id in raw SQL, but a forgotten predicate would leak
across tenants.

Strict-policy pattern per 0042 (accounting_periods): ENABLE + FORCE RLS,
CREATE POLICY with matching USING and WITH CHECK. No NULL-tenant branch.

Revision: 0075_savings_loan_requests_rls
Revises: 0074_loan_repayment_requests
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0075_savings_loan_requests_rls"
down_revision: Union[str, None] = "0074_loan_repayment_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_TENANT_TABLES = ("savings_requests", "loan_repayment_requests")


def _rls_policy_sql(table: str) -> str:
    """Strict tenant policy; matches 0042 shape, no NULL branch."""
    return f"""
        CREATE POLICY {table}_tenant_isolation ON "{table}"
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """


def upgrade() -> None:
    for table in _NEW_TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(_rls_policy_sql(table))


def downgrade() -> None:
    for table in reversed(_NEW_TENANT_TABLES):
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}";')
