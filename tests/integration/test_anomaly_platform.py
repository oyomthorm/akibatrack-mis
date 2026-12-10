"""Integration tests for the platform anomaly dashboard (ADR-0052 D6).

Read-only cross-tenant view. Requires platform_admin role; tenant users
must get 403.
"""

from datetime import UTC, datetime

import pytest


@pytest.fixture(autouse=True)
def _clean_alerts(app):
    """Wipe anomaly tables before/after each test (no tenant context needed)."""
    from sqlalchemy import text

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db

    def _clean():
        with app.app_context():
            set_platform_admin(True)
            try:
                with db.engine.begin() as conn:
                    conn.execute(text('DELETE FROM "anomaly_alert_events"'))
                    conn.execute(text('DELETE FROM "anomaly_alerts"'))
            finally:
                set_platform_admin(False)

    _clean()
    yield
    _clean()


def _make_alert(
    tenant_id,
    severity="P2",
    state="new",
    summary="test",
    rule_id="test.rule",
    category="transaction",
):
    """Direct INSERT under platform_admin; needs its own app context."""
    from flask import current_app

    from app.extensions import db as _db
    from app.tenants.anomalies.models import AnomalyAlert

    with current_app.app_context():
        a = AnomalyAlert(
            tenant_id=tenant_id,
            rule_id=rule_id,
            category=category,
            severity=severity,
            state=state,
            dedupe_key=f"plat:{rule_id}:{datetime.now(UTC).timestamp()}",
            summary=summary,
            detail={"t": True},
            triggered_at=datetime.now(UTC),
        )
        _db.session.add(a)
        _db.session.commit()
        return a.id


def _get_tenant_a(app):
    """First tenant in the DB (seeded by fixture)."""
    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db
    from app.platform.tenants.models import Tenant

    set_platform_admin(True)
    try:
        with app.app_context():
            return db.session.query(Tenant).first()
    finally:
        set_platform_admin(False)


def test_platform_dashboard_403_for_tenant_user(tenant, http_client):
    """Tenant user has no platform.anomaly.read -> 403."""
    r = http_client.get("/platform/anomalies/")
    assert r.status_code == 403


def test_platform_dashboard_200_for_platform_admin(app, platform_admin_client, platform_admin_user):
    r = platform_admin_client.get("/platform/anomalies/", headers={"Host": "localhost"})
    assert r.status_code == 200
    assert b"Anomaly Alerts" in r.data


def test_platform_dashboard_shows_cross_tenant_alerts(
    app, platform_admin_client, platform_admin_user
):
    from app.core.tenancy.context import set_platform_admin

    t = _get_tenant_a(app)
    set_platform_admin(True)
    try:
        _make_alert(t.id, summary="tenant alert", rule_id="test.tenant")
    finally:
        set_platform_admin(False)

    r = platform_admin_client.get("/platform/anomalies/", headers={"Host": "localhost"})
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "tenant alert" in body


def test_platform_dashboard_shows_system_alerts(app, platform_admin_client, platform_admin_user):
    """System-category alerts have tenant_id=None; must appear in platform view."""
    from app.core.tenancy.context import set_platform_admin

    set_platform_admin(True)
    try:
        _make_alert(None, summary="system alert", rule_id="system.test", category="system")
    finally:
        set_platform_admin(False)

    r = platform_admin_client.get("/platform/anomalies/", headers={"Host": "localhost"})
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "system alert" in body
    assert "platform" in body  # tenant column shows "platform" for NULL tenant


def test_platform_detail_read_only(app, platform_admin_client, platform_admin_user):
    """Detail page shows alert; no acknowledge/resolve forms."""
    from app.core.tenancy.context import set_platform_admin

    t = _get_tenant_a(app)
    set_platform_admin(True)
    try:
        alert_id = _make_alert(t.id, summary="detail target", rule_id="test.detail")
    finally:
        set_platform_admin(False)

    r = platform_admin_client.get(f"/platform/anomalies/{alert_id}", headers={"Host": "localhost"})
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "detail target" in body
    # Read-only: no action forms
    assert "Acknowledge" not in body
    assert "Resolve" not in body
