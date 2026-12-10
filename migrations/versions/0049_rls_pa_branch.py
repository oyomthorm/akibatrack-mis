"""Phase 7 RLS: add platform_admin branch to Phase 6/7 policies.

Revision ID: 0049_rls_pa_branch
Revises: 0048_sms_outbox_feature_disabled
Create Date: 2026-10-22

Revision ID shortened from 0049_phase7_rls_platform_admin_branch because
alembic_version.version_num is VARCHAR(32) and the long form (37 chars)
fails with StringDataRightTruncation on the version-update step.

The 16 tables created in migrations 0044-0047 currently have policies
of the form:

    USING (tenant_id = current_setting('app.current_tenant')::bigint)
    WITH CHECK (tenant_id = current_setting('app.current_tenant')::bigint)

That blocks cross-tenant queries under platform_admin context, forcing
callers to iterate per tenant. This migration rewrites each policy to
the shape conftest._apply_rls uses:

    USING (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
    )
    WITH CHECK (same)

Notes:
- ALTER POLICY (not DROP + CREATE) - no window where RLS is off.
- current_setting(..., true) returns NULL (not error) when unset.
- NULLIF(..., '') short-circuits the cast when no tenant is set.
- The 'true' string comparison matches existing convention (ADR-0018).

Scope: Phase 6/7 tables only. Earlier migrations (0002-0042) used a
different policy naming convention ({table}_tenant_isolation) and their
platform_admin coverage is a separate audit - noted in ADR-0049 R2.

Down-migration restores the tenant-only policies on all 16 tables.
"""
from alembic import op


revision = "0049_rls_pa_branch"
down_revision = "0048_sms_outbox_feature_disabled"
branch_labels = None
depends_on = None


_TABLES = (
    # 0044_group_cycles_meetings
    "group_cycles",
    "group_meetings",
    "group_attendance",
    "group_meeting_entries",
    "group_fines_catalog",
    "group_fines_applied",
    "group_positions",
    # 0045_group_loans
    "group_loans",
    "group_loan_repayments",
    # 0046_group_shareout_funds
    "group_shareout_runs",
    "group_shareout_payouts",
    "group_fund_transactions",
    # 0047_sms_delivery
    "sms_outbox",
    "sms_delivery_log",
    "notification_preferences",
    "sms_usage",
)


_USING_NEW = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)
_USING_OLD = (
    "tenant_id = current_setting('app.current_tenant')::bigint"
)


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f'ALTER POLICY tenant_isolation ON "{table}" '
            f"USING ({_USING_NEW}) "
            f"WITH CHECK ({_USING_NEW});"
        )


def downgrade() -> None:
    for table in _TABLES:
        op.execute(
            f'ALTER POLICY tenant_isolation ON "{table}" '
            f"USING ({_USING_OLD}) "
            f"WITH CHECK ({_USING_OLD});"
        )