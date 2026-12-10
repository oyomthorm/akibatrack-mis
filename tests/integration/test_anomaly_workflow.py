"""End-to-end workflow test for anomaly detection (ADR-0052).

Drives the full path through the actual request pipeline:
  1. 5 failed login POSTs -> auth_service increments failed_logins
  2. request commits -> after_commit fires -> queue_anomaly_event dispatches
  3. access.login_failure_burst fires -> alert persists in anomaly_alerts
  4. Admin logs in with correct credentials
  5. GET /admin/anomalies/ shows the alert
  6. POST acknowledge -> state = acknowledged, event created
  7. POST resolve -> state = resolved, resolution_category stored

Uses ONE client for the whole test. Two clients (http_client + a raw
test_client) leak auth state across the shared app context, causing
every "wrong-password" POST to 302 (login route short-circuits on
current_user.is_authenticated). Discovered while debugging this test.
"""

from datetime import UTC, datetime

import pytest


@pytest.fixture(autouse=True)
def _clean_alerts(app):
    """Wipe anomaly tables before/after each test."""
    from sqlalchemy import text

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db

    def _clean():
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


def test_full_workflow_failed_login_to_resolved(app, db_session, tenant, seed_user):
    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.anomalies.models import AnomalyAlert, AnomalyAlertEvent
    from app.tenants.identity.models import User

    # Set tenant context so test-body DB queries work
    _t = db_session.get(Tenant, tenant["id"])
    set_tenant(_t)

    # Reset tester to a known clean state (in case prior test left a lockout)
    db_session.expire_all()
    tester = db_session.query(User).filter_by(username="tester").first()
    assert tester is not None, "seed_user did not create tester"
    tester.failed_logins = 0
    tester.locked_until = None
    db_session.commit()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    client = app.test_client()

    # --- 1. Baseline: empty dashboard (login first to see it) ---
    login = client.post(
        "/auth/login",
        data={"username": "tester", "password": "strong-password-1"},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), f"baseline login failed: {login.status_code}"
    r = client.get("/admin/anomalies/", headers={"Host": host})
    assert r.status_code == 200
    assert "No alerts match" in r.get_data(as_text=True)
    # Log out so the failed-login loop starts anonymous
    client.get("/auth/logout", headers={"Host": host})

    # --- 2. 5 failed login POSTs ---
    for attempt in range(1, 6):
        r = client.post(
            "/auth/login",
            data={"username": "tester", "password": "definitely-wrong"},
            headers={"Host": host},
        )
        assert r.status_code != 500, f"attempt {attempt}: {r.status_code}"
        db_session.expire_all()
        tester = db_session.query(User).filter_by(username="tester").first()
        assert tester.failed_logins == attempt, (
            f"attempt {attempt}: status={r.status_code} "
            f"failed_logins={tester.failed_logins} "
            f"loc={r.headers.get('Location')!r}"
        )

    # --- 3. Alert created via real request pipeline ---
    db_session.expire_all()
    alerts = db_session.query(AnomalyAlert).all()
    assert len(alerts) == 1, f"expected 1 alert, got {len(alerts)}"
    alert_id = alerts[0].id
    assert alerts[0].rule_id == "access.login_failure_burst"
    assert alerts[0].state == "new"
    assert alerts[0].severity == "P2"

    # --- 4. Unlock tester and log in correctly ---
    tester = db_session.query(User).filter_by(username="tester").first()
    tester.locked_until = None  # clear the 15-min lockout from 5 failures
    db_session.commit()

    login = client.post(
        "/auth/login",
        data={"username": "tester", "password": "strong-password-1"},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"correct-password login failed: {login.status_code} "
        f"loc={login.headers.get('Location')!r}"
    )

    # --- 5. Dashboard shows the alert ---
    r = client.get("/admin/anomalies/", headers={"Host": host})
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "Login failure burst" in body
    assert "access.login_failure_burst" in body

    # --- 6. Detail page renders ---
    r = client.get(f"/admin/anomalies/{alert_id}", headers={"Host": host})
    assert r.status_code == 200
    detail = r.get_data(as_text=True)
    assert "access.login_failure_burst" in detail

    # --- 7. Acknowledge ---
    r = client.post(
        f"/admin/anomalies/{alert_id}/acknowledge",
        data={"note": "reviewed"},
        headers={"Host": host},
        follow_redirects=False,
    )
    assert r.status_code == 302

    db_session.expire_all()
    alert = db_session.query(AnomalyAlert).filter_by(id=alert_id).first()
    assert alert.state == "acknowledged"
    assert alert.acknowledged_at is not None

    # --- 8. Resolve ---
    r = client.post(
        f"/admin/anomalies/{alert_id}/resolve",
        data={"resolution_category": "confirmed", "note": "handled"},
        headers={"Host": host},
        follow_redirects=False,
    )
    assert r.status_code == 302

    db_session.expire_all()
    alert = db_session.query(AnomalyAlert).filter_by(id=alert_id).first()
    assert alert.state == "resolved"
    assert alert.resolution_reason == "handled"

    # --- 9. Event history shows both transitions ---
    events = (
        db_session.query(AnomalyAlertEvent)
        .filter_by(alert_id=alert_id)
        .order_by(AnomalyAlertEvent.event_at.asc())
        .all()
    )
    kinds = [e.event_kind for e in events]
    assert kinds == ["created", "acknowledged", "resolved"], f"unexpected event sequence: {kinds}"
