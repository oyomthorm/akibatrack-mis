"""Integration tests for the anomaly digest task (ADR-0052 D6)."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

pytestmark = [pytest.mark.usefixtures("http_client")]


@pytest.fixture(autouse=True)
def _clean_anomaly_and_user(app):
    """Wipe anomaly_alerts + digest_ users before/after each test.

    IMPORTANT: do NOT call clear_all() here. That wipes the tenant
    contextvar that http_client / tenant fixtures set up. Without a
    tenant contextvar, the test body's user INSERT hits RLS and fails
    with "new row violates row-level security policy". Restore only
    platform_admin to its prior value.
    """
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
                    conn.execute(
                        text(
                            'UPDATE "users" SET anomaly_digest_opted_in = false '
                            "WHERE username LIKE 'digest_%'"
                        )
                    )
                    conn.execute(text("DELETE FROM \"users\" WHERE username LIKE 'digest_%'"))
            finally:
                set_platform_admin(False)

    _clean()
    yield
    _clean()


def _make_opted_in_user(db_session, tenant, suffix="d001"):
    from app.tenants.identity.models import Role, User

    role = db_session.query(Role).filter_by(tenant_id=tenant["id"], name="tenant_admin").first()
    if role is None:
        role = Role(tenant_id=tenant["id"], name="tenant_admin")
        db_session.add(role)
        db_session.commit()

    user = User(
        tenant_id=tenant["id"],
        username=f"digest_{suffix}",
        email=f"digest_{suffix}@test.local",
        password_hash="x",
        role_id=role.id,
        active=True,
        anomaly_digest_opted_in=True,
    )
    db_session.add(user)
    db_session.commit()
    return user


def _make_alert(db_session, tenant, severity="P2", state="new"):
    from app.tenants.anomalies.models import AnomalyAlert

    alert = AnomalyAlert(
        tenant_id=tenant["id"],
        rule_id=f"test.{severity}",
        category="transaction",
        severity=severity,
        state=state,
        dedupe_key=f"test:{severity}:{datetime.now(UTC).timestamp()}",
        summary=f"{severity} test alert",
        detail={"test": True},
        triggered_at=datetime.now(UTC),
    )
    db_session.add(alert)
    db_session.commit()
    return alert


def test_digest_sends_when_alerts_and_recipients(db_session, tenant, monkeypatch):
    from app.extensions import mail
    from app.tasks.anomaly_tasks import daily_digest

    _make_opted_in_user(db_session, tenant)
    _make_alert(db_session, tenant, severity="P1", state="new")
    _make_alert(db_session, tenant, severity="P2", state="acknowledged")

    mock_send = MagicMock()
    monkeypatch.setattr(mail, "send", mock_send)

    result = daily_digest()
    assert result["sent"] == 1
    assert mock_send.call_count == 1
    msg = mock_send.call_args[0][0]
    assert "Anomaly digest" in msg.subject


def test_digest_skips_when_no_alerts(db_session, tenant, monkeypatch):
    from app.extensions import mail
    from app.tasks.anomaly_tasks import daily_digest

    _make_opted_in_user(db_session, tenant)
    # no alerts created

    mock_send = MagicMock()
    monkeypatch.setattr(mail, "send", mock_send)

    result = daily_digest()
    assert result["sent"] == 0
    assert mock_send.call_count == 0
    assert result["skipped_no_alerts"] >= 1


def test_digest_skips_when_no_opted_in_users(db_session, tenant, monkeypatch):
    from app.extensions import mail
    from app.tasks.anomaly_tasks import daily_digest

    # Alert exists, but no user has opted in
    _make_alert(db_session, tenant, severity="P2", state="new")

    mock_send = MagicMock()
    monkeypatch.setattr(mail, "send", mock_send)

    result = daily_digest()
    assert result["sent"] == 0
    assert mock_send.call_count == 0
