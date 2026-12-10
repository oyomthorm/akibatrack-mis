"""tenant_domains: disable RLS  (ADR-0040)

The domain resolver reads this table before any tenant context exists.
The policy can only ever be satisfied by an escape clause, and domain
names are not confidential — they arrive in the Host header. The
table's real invariant is global uniqueness of `domain`, a cross-tenant
constraint RLS cannot express. See ADR-0040.

Policy facts (verified against pg_policy on sacco_dev at 0027):
    name:    tenant_domains_tenant_isolation
    using:   tenant_id = (NULLIF(current_setting('app.current_tenant'::text, true), ''::text))::bigint
    check:   (same)

Disable-not-drop is deliberate. The prior revision of this file used
`DROP POLICY IF EXISTS tenant_isolation` — the wrong name, so it was a
silent no-op and left an orphan policy on dev. DISABLE makes the
policy inert regardless of its name, is idempotent, and cannot half-
fail the way `flask db upgrade` has before (docs/14_runbook.md §7.14).

The guard against a future re-enable is
tests/integration/test_tenant_domains.py, which asserts
relrowsecurity = false.

Revision ID: 0028_tenant_domains_no_rls
Revises: 0027_backfill_bank_gl
"""
from alembic import op

revision = "0028_tenant_domains_no_rls"
down_revision = "0027_backfill_bank_gl"
branch_labels = None
depends_on = None

TABLE = "tenant_domains"

_ORIGINAL_POLICY_NAME = "tenant_domains_tenant_isolation"
_ORIGINAL_POLICY_EXPR = (
    "tenant_id = "
    "(NULLIF(current_setting('app.current_tenant'::text, true), "
    "''::text))::bigint"
)


def upgrade():
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY")


def downgrade():
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    # Recreate the original policy verbatim so a rollback lands on the
    # exact state 0002 produced. DROP-then-CREATE is idempotent whether
    # or not upgrade left the orphan in place.
    op.execute(
        f"DROP POLICY IF EXISTS {_ORIGINAL_POLICY_NAME} ON {TABLE}"
    )
    op.execute(
        f"CREATE POLICY {_ORIGINAL_POLICY_NAME} ON {TABLE} "
        f"USING ({_ORIGINAL_POLICY_EXPR}) "
        f"WITH CHECK ({_ORIGINAL_POLICY_EXPR})"
    )