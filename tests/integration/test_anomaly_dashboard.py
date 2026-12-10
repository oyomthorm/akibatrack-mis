"""Integration tests for the anomaly dashboard (ADR-0052 D6, D7)."""

from datetime import UTC, datetime

import pytest

pytestmark = [pytest.mark.usefixtures("http_client")]


@pytest.fixture(autouse=True)
def _clean_alerts(app):
    """Wipe anomaly tables before/after each test.

    Does NOT push a nested app.app_context() -- the outer test's
    context (established by the `app` fixture) is used. Nesting app
    contexts in an autouse fixture before `http_client` sets up leaves
    the request-scoped session and the fixture-scoped session pointing
    at different state, which manifested as `login_required` 302s on
    later GETs. See turn 11 diagnostics.
    """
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


def _make_alert(
    db_session,
    tenant,
    *,
    severity="P2",
    state="new",
    rule_id="test.rule",
    summary="test alert",
    detail=None,
    tenant_id=None,
):
    from flask import current_app

    from app.extensions import db as _db
    from app.tenants.anomalies.models import AnomalyAlert

    tid = tenant_id if tenant_id is not None else tenant["id"]

    # Create + commit inside a fresh app context so db_session (outer)
    # is left untouched. Empirically verified (Turn 11 diag): a
    # db_session.commit() in the outer test app context leaves
    # Flask-Login state inconsistent, so the NEXT http_client request
    # 302s to /auth/login. Committing in a nested context isolates
    # the write from the outer session and does not break auth.
    with current_app.app_context():
        alert = AnomalyAlert(
            tenant_id=tid,
            rule_id=rule_id,
            category="transaction",
            severity=severity,
            state=state,
            dedupe_key=f"test:{rule_id}:{datetime.now(UTC).timestamp()}",
            summary=summary,
            detail=detail or {"test": True},
            triggered_at=datetime.now(UTC),
        )
        _db.session.add(alert)
        _db.session.commit()
        alert_id = alert.id

    return db_session.get(AnomalyAlert, alert_id)


def test_dashboard_requires_read_permission(db_session, tenant, app):
    """A user with no anomaly.read (teller) gets 403.

    Uses the SESSION-SCOPED `app` fixture and a real login POST --
    never call create_app() in a test body, it rebinds the extensions
    that the session-scoped app already holds and poisons every later
    test in the file.
    """
    from app.tenants.identity.models import Role, User

    role = db_session.query(Role).filter_by(tenant_id=tenant["id"], name="teller").first()
    if role is None:
        role = Role(tenant_id=tenant["id"], name="teller")
        db_session.add(role)
        db_session.commit()

    user = db_session.query(User).filter_by(tenant_id=tenant["id"], username="teller_x").first()
    if user is None:
        user = User(
            tenant_id=tenant["id"],
            username="teller_x",
            email="teller_x@test.local",
            role_id=role.id,
            active=True,
        )
    else:
        user.role_id = role.id
        user.active = True
        user.deleted_at = None
        user.failed_logins = 0
        user.locked_until = None
    user.set_password("teller-pass-1")
    db_session.add(user)
    db_session.commit()

    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    app.config["WTF_CSRF_ENABLED"] = False
    raw = app.test_client()
    login = raw.post(
        "/auth/login",
        data={"username": "teller_x", "password": "teller-pass-1"},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"teller login failed: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    r = raw.get("/admin/anomalies/", headers={"Host": host})
    assert r.status_code == 403


def test_dashboard_shows_alerts_sorted(db_session, tenant, http_client):
    _make_alert(
        db_session,
        tenant,
        severity="P3",
        summary="older alert",
        rule_id="test.older",
    )
    _make_alert(
        db_session,
        tenant,
        severity="P1",
        summary="newest alert",
        rule_id="test.newer",
    )

    r = http_client.get("/admin/anomalies/")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "newest alert" in body
    assert "older alert" in body
    assert body.index("newest alert") < body.index("older alert")


def test_detail_404_for_other_tenant(db_session, tenant, http_client):
    """Cross-tenant alert: creating needs platform_admin; reading from
    tenant context must 404 (RLS hides other tenants' rows).

    Empirically verified after Turn 11's TENANT_TABLES fix: with RLS
    actually applied to anomaly_alerts, GET on another tenant's alert
    id returns 404 via RLS hiding the row.
    """
    from flask import current_app

    from app.core.tenancy.context import set_platform_admin
    from app.extensions import db as _db
    from app.platform.tenants.models import Tenant

    set_platform_admin(True)
    try:
        with current_app.app_context():
            other = _db.session.query(Tenant).filter_by(slug="otherco-diag").first()
            if other is None:
                other = Tenant(slug="otherco-diag", name="Other Co")
                _db.session.add(other)
                _db.session.commit()
            other_id = other.id

        alert = _make_alert(
            db_session,
            tenant,
            tenant_id=other_id,
            summary="cross-tenant alert",
        )
    finally:
        set_platform_admin(False)

    r = http_client.get(f"/admin/anomalies/{alert.id}")
    assert r.status_code == 404


def test_detail_404_for_missing_alert(db_session, tenant, http_client):
    """GET on a non-existent alert id returns 404 (belt-and-braces)."""
    r = http_client.get("/admin/anomalies/999999999")
    assert r.status_code == 404


def test_acknowledge_transitions_state(db_session, tenant, http_client):
    alert = _make_alert(db_session, tenant, state="new")

    r = http_client.post(
        f"/admin/anomalies/{alert.id}/acknowledge",
        data={"note": "reviewed"},
        follow_redirects=False,
    )
    assert r.status_code == 302

    db_session.expire_all()
    from app.tenants.anomalies.models import AnomalyAlert, AnomalyAlertEvent

    a = db_session.get(AnomalyAlert, alert.id)
    assert a.state == "acknowledged"
    assert a.acknowledged_by_user_id is not None
    assert a.acknowledged_at is not None
    events = (
        db_session.query(AnomalyAlertEvent)
        .filter_by(alert_id=alert.id, event_kind="acknowledged")
        .all()
    )
    assert len(events) == 1
    assert events[0].note == "reviewed"


def test_resolve_requires_acknowledged_state(db_session, tenant, http_client):
    alert = _make_alert(db_session, tenant, state="new")
    r = http_client.post(
        f"/admin/anomalies/{alert.id}/resolve",
        data={"resolution_category": "confirmed", "note": "handled"},
    )
    assert r.status_code == 400


def test_false_positive_terminal(db_session, tenant, http_client):
    alert = _make_alert(db_session, tenant, state="new")
    r = http_client.post(
        f"/admin/anomalies/{alert.id}/false-positive",
        data={"note": "benign"},
        follow_redirects=False,
    )
    assert r.status_code == 302

    db_session.expire_all()
    from app.tenants.anomalies.models import AnomalyAlert

    a = db_session.get(AnomalyAlert, alert.id)
    assert a.state == "false_positive"

    # Further action on terminal state is a no-op
    r2 = http_client.post(
        f"/admin/anomalies/{alert.id}/acknowledge",
        data={"note": "should fail"},
    )
    assert r2.status_code == 400
