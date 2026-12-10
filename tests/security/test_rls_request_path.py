"""Regression test for ADR-0052 R16: RLS must filter cross-tenant reads.

Originally R16 was "RLS not filtering in request path despite being
applied." That was misdiagnosed: the actual cause was R14's
TENANT_TABLES gap (RLS policies weren't in the test DB at all).
Once R14 was fixed (four tables added to TENANT_TABLES), RLS filters
correctly.

This test locks in the behavior. Uses Session.get() (bypasses the ORM
tenant filter per R14) to test RLS alone. If RLS stops filtering,
this test fails -- before a cross-tenant leak can reach a real route.

See ADR-0052 R16 (closed by R14) + R17 (closure document).
"""

from datetime import UTC, datetime

import pytest

pytestmark = [pytest.mark.usefixtures("http_client")]


def test_rls_filters_cross_tenant_session_get(db_session, tenant, app):
    """Session.get() on a TenantMixin model must be RLS-filtered.

    Two tenants: current (from `tenant` fixture) and other.
    Alert created for other; Session.get() from current context
    must return None.

    This is the R16 regression. If it fails, RLS is not filtering.
    """
    from app.core.tenancy.context import (
        clear_all,
        set_platform_admin,
        set_tenant,
    )
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.anomalies.models import AnomalyAlert

    # --- setup: two tenants, alert in the OTHER one ---
    clear_all()
    set_platform_admin(True)
    try:
        other = db.session.query(Tenant).filter_by(slug="r16-other").first()
        if other is None:
            other = Tenant(slug="r16-other", name="R16 Other Tenant")
            db.session.add(other)
            db.session.commit()
        other_id = other.id

        # clean prior alerts for this test
        db.session.query(AnomalyAlert).filter(AnomalyAlert.tenant_id == other_id).delete(
            synchronize_session=False
        )
        db.session.commit()

        alert = AnomalyAlert(
            tenant_id=other_id,
            rule_id="r16.regression",
            category="system",
            severity="P3",
            state="new",
            dedupe_key=f"r16reg:{datetime.now(UTC).timestamp()}",
            summary="r16 regression probe",
            detail={"r16": True},
            triggered_at=datetime.now(UTC),
        )
        db.session.add(alert)
        db.session.commit()
        alert_id = alert.id
    finally:
        clear_all()

    # --- act: switch to the current tenant's context ---
    db.session.remove()
    t = db.session.get(Tenant, tenant["id"])
    set_tenant(t)
    try:
        # Sanity: current_setting must match tenant["id"]
        from sqlalchemy import text

        rls_tid = db.session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert str(rls_tid) == str(tenant["id"]), (
            f"app.current_tenant mismatch: got {rls_tid!r}, " f"expected {tenant['id']!r}"
        )

        # Session.get() bypasses ORM filter (R14). RLS must still hide it.
        via_get = db.session.get(AnomalyAlert, alert_id)
        assert via_get is None, (
            "R16 REGRESSION: Session.get() sees cross-tenant alert. "
            "RLS is not filtering. See ADR-0052 R16/R17."
        )

        # Belt-and-braces: query().filter_by() must also hide it.
        via_query = db.session.query(AnomalyAlert).filter_by(id=alert_id).first()
        assert via_query is None, "Cross-tenant alert visible via query() -- ORM filter broken too."
    finally:
        clear_all()
