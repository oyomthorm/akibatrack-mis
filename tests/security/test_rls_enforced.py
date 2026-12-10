"""Verify Postgres Row-Level Security blocks cross-tenant reads."""

import pytest
from sqlalchemy import text

from app.conftest import use_tenant
from app.extensions import db


def test_rls_blocks_cross_tenant_read(app):
    """Verify RLS blocks cross-tenant reads.

    Uses a dedicated connection and explicitly sets both RLS session
    variables on that connection. Does not rely on the pool having
    clean state, and does not rely on the before_cursor_execute
    listener being in the right context.

    What this test verifies:
      - The session is scoped to tenant A.
      - Tenant B's rows are NOT visible.
      - Tenant A's rows ARE visible.

    What this test does NOT verify:
      - That the row set is exactly {a_id}. Platform-staff rows
        (tenant_id IS NULL) are correctly visible in every tenant
        context, per the `users` RLS policy and ADR-0017 §D3.
    """
    with app.app_context():
        if "postgres" not in db.engine.url.drivername:
            pytest.skip("RLS enforcement is Postgres-only")

        from app.core.tenancy.context import clear_all
        from tests.factories.tenant import make_tenant

        clear_all()
        a = make_tenant(slug="rls-a")
        b = make_tenant(slug="rls-b")
        a_id, b_id = int(a.id), int(b.id)

        # Use a raw DBAPI connection so the SET LOCAL we issue
        # applies to the same connection the query runs on. The
        # before_cursor_execute listener on Engine reads the
        # contextvar; we bypass it and set the session variables
        # directly.
        with db.engine.connect() as conn:
            raw = conn.connection.dbapi_connection

            with raw.cursor() as cur:
                # Force a clean transaction.
                cur.execute("SET LOCAL app.is_platform_admin = 'false'")
                cur.execute(f"SET LOCAL app.current_tenant = {a_id}")

                # Verify the settings took effect on THIS connection.
                cur.execute("SELECT current_setting('app.current_tenant', true)")
                t_val = cur.fetchone()[0]
                assert t_val == str(a_id), (
                    f"current_tenant not applied: got {t_val!r}, " f"expected {a_id!r}"
                )

                cur.execute("SELECT current_setting('app.is_platform_admin', true)")
                flag_val = cur.fetchone()[0]
                assert flag_val == "false", f"is_platform_admin not cleared: got {flag_val!r}"

                # Now the RLS query.
                cur.execute("SELECT DISTINCT tenant_id FROM users")
                returned = {row[0] for row in cur.fetchall()}

            # Drop the transaction state cleanly before releasing.
            raw.rollback()

        # Invariant 1: tenant A's own rows are visible.
        assert a_id in returned, f"RLS blocked tenant {a_id}'s own rows; got {returned}"

        # Invariant 2: tenant B's rows are invisible.
        assert b_id not in returned, (
            f"RLS leak: tenant {a_id} can see tenant {b_id} rows; " f"got {returned}"
        )

        # Invariant 3: no other tenant's rows leak through. Only
        # tenant A's rows and platform-staff rows (tenant_id IS NULL)
        # may be present. Platform-staff rows are shared resources
        # per ADR-0017 §D3 and are correctly visible in every tenant
        # context.
        non_null_tenants = {tid for tid in returned if tid is not None}
        assert non_null_tenants == {a_id}, (
            f"expected only tenant {a_id}'s tenant-scoped rows; " f"got {non_null_tenants}"
        )
