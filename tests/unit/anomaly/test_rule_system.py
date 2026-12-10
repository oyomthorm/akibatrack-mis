"""Unit tests for system-category anomaly rules (ADR-0052 D8)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.anomaly.registry import get_rule
from app.core.anomaly.rules import system_rules  # -- registers
from app.core.anomaly.types import AlertContext

pytestmark = [pytest.mark.usefixtures("http_client")]


@pytest.fixture(autouse=True)
def _clean_anomaly_tables(app):
    """Delete anomaly tables before/after each test (isolation)."""
    from sqlalchemy import text

    from app.core.tenancy.context import clear_all, set_platform_admin
    from app.extensions import db

    def _clean():
        with app.app_context():
            set_platform_admin(True)
            try:
                with db.engine.begin() as conn:
                    conn.execute(text('DELETE FROM "anomaly_alert_events"'))
                    conn.execute(text('DELETE FROM "anomaly_alerts"'))
            finally:
                clear_all()

    _clean()
    yield
    _clean()


def _make_alert(
    db_session,
    tenant,
    state="acknowledged",
    acked_at=None,
    rule_id="test.rule",
):
    from app.tenants.anomalies.models import AnomalyAlert

    alert = AnomalyAlert(
        tenant_id=tenant["id"],
        rule_id=rule_id,
        category="transaction",
        severity="P2",
        state=state,
        dedupe_key=f"test:{rule_id}:{datetime.now(UTC).timestamp()}",
        summary="test alert",
        detail={"test": True},
        acknowledged_at=acked_at,
    )
    db_session.add(alert)
    db_session.commit()
    return alert


# ---------------------------------------------------------------------------
# system.audit_chain_break
# ---------------------------------------------------------------------------


def test_audit_chain_break_positive(db_session, tenant):
    rule = get_rule("system.audit_chain_break")
    ctx = AlertContext(
        tenant_id=None,
        payload={
            "ok": False,
            "break_at": 42,
            "reason": "row hash mismatch at id=42",
            "checked": 41,
        },
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "system.audit_chain_break"
    assert draft.severity == "P1"
    assert draft.tenant_id is None
    assert "42" in draft.summary


def test_audit_chain_break_negative(db_session, tenant):
    rule = get_rule("system.audit_chain_break")
    ctx = AlertContext(
        tenant_id=None,
        payload={"ok": True, "checked": 1000},
    )
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# system.celery_tenant_mismatch
# ---------------------------------------------------------------------------


def test_celery_tenant_mismatch_positive(db_session, tenant):
    rule = get_rule("system.celery_tenant_mismatch")
    ctx = AlertContext(
        tenant_id=1,
        payload={
            "expected_tenant_id": 1,
            "actual_tenant_id": 2,
            "table": "members",
        },
    )
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "system.celery_tenant_mismatch"
    assert draft.severity == "P1"
    assert draft.tenant_id == 1
    assert draft.entity_type == "members"


def test_celery_tenant_mismatch_negative(db_session, tenant):
    rule = get_rule("system.celery_tenant_mismatch")
    ctx = AlertContext(
        tenant_id=1,
        payload={
            "expected_tenant_id": 1,
            "actual_tenant_id": 1,
            "table": "members",
        },
    )
    assert rule.fn(ctx) is None


# ---------------------------------------------------------------------------
# system.stale_acknowledgment
# ---------------------------------------------------------------------------


def test_stale_acknowledgment_positive(db_session, tenant):
    now = datetime.now(UTC)
    acked_35d = now - timedelta(days=35)
    _make_alert(db_session, tenant, state="acknowledged", acked_at=acked_35d)
    _make_alert(
        db_session,
        tenant,
        state="acknowledged",
        acked_at=now - timedelta(days=40),
        rule_id="test.rule2",
    )

    rule = get_rule("system.stale_acknowledgment")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    draft = rule.fn(ctx)
    assert draft is not None
    assert draft.rule_id == "system.stale_acknowledgment"
    assert draft.severity == "P3"
    assert draft.entity_type == "anomaly_alert"
    assert draft.detail["stale_count"] == 2


def test_stale_acknowledgment_negative(db_session, tenant):
    now = datetime.now(UTC)
    _make_alert(
        db_session,
        tenant,
        state="acknowledged",
        acked_at=now - timedelta(days=10),
    )

    rule = get_rule("system.stale_acknowledgment")
    ctx = AlertContext(tenant_id=tenant["id"], payload={})
    assert rule.fn(ctx) is None
