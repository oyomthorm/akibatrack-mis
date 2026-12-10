"""Integration tests for notification Celery tasks (Phase 7.3).

Tests call task functions directly (no Celery). Adapter is mocked at
the boundary; poller takes an injected dispatcher so no .delay is
called.
"""

import datetime as dt
import uuid
from unittest.mock import patch

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tasks.notification_tasks import (
    deliver_sms,
    dispatch_due_sms,
)
from app.tenants.notifications.models import SmsOutbox
from app.tenants.notifications.services.africastalking_adapter import (
    AfricaTalkingAdapter,
    GatewayResponse,
)
from app.tenants.notifications.services.sms_service import (
    SmsError,
    SmsService,
)

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def sms_enabled(app, tenant):
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            db.session.add(
                TenantFeatureFlag(
                    flag="sms_notifications",
                    enabled=True,
                )
            )
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).delete()
            db.session.commit()
    with app.app_context():
        g.pop("_feature_flags_cache", None)


def _member_id(app, tenant, phone=None):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
            m = MemberService.create(
                tenant_id=tenant["id"],
                actor_id=None,
                data={
                    "first_name": "Sms",
                    "last_name": tag,
                    "phone": phone or f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            return m.id


def _enqueue_one(app, tenant, member_id, dedupe_key=None, scheduled_for=None):
    """Enqueue a single loan_approved row. Returns row id."""
    from app.tenants.members.models import Member

    with app.app_context():
        with use_tenant(tenant):
            member = db.session.get(Member, member_id)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
                dedupe_key=dedupe_key,
                scheduled_for=scheduled_for,
            )
            db.session.commit()
            return row.id


# ---------------------------------------------------------------------------
# deliver_sms
# ---------------------------------------------------------------------------


def test_deliver_sms_runs_pipeline(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    row_id = _enqueue_one(app, tenant, member_id)

    fake = GatewayResponse(
        ok=True,
        message_id="msg1",
        http_status=200,
    )
    with app.app_context():
        # Real Celery workers get tenant context via ContextTask's
        # __tenant_id__ kwarg. Direct call in test must supply it.
        with use_tenant(tenant):
            with patch.object(AfricaTalkingAdapter, "send", return_value=fake):
                result = deliver_sms(row_id)

    assert result["status"] == "sent"
    assert result["outbox_id"] == row_id

    with app.app_context():
        with use_tenant(tenant):
            row = db.session.get(SmsOutbox, row_id)
            assert row.status == "sent"


def test_deliver_sms_raises_on_missing(app):
    with app.app_context():
        with pytest.raises(SmsError) as exc:
            deliver_sms(999_999_999)
        assert exc.value.code == "not_found"


def test_deliver_sms_is_idempotent_on_terminal_row(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    row_id = _enqueue_one(app, tenant, member_id)

    fake = GatewayResponse(ok=True, message_id="msg1", http_status=200)
    with app.app_context():
        with use_tenant(tenant):
            with patch.object(AfricaTalkingAdapter, "send", return_value=fake):
                r1 = deliver_sms(row_id)
                r2 = deliver_sms(row_id)

    assert r1["status"] == "sent"
    assert r2["status"] == "sent"


# ---------------------------------------------------------------------------
# dispatch_due_sms
# ---------------------------------------------------------------------------


def test_dispatch_due_sms_finds_due_rows(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    for i in range(3):
        _enqueue_one(app, tenant, member_id, dedupe_key=f"test:{i}")

    dispatched = []

    def fake_dispatcher(row_id, __tenant_id__=None):
        dispatched.append((row_id, __tenant_id__))

    with app.app_context():
        result = dispatch_due_sms(dispatcher=fake_dispatcher)

    assert result["dispatched"] == 3
    assert len(dispatched) == 3
    assert all(tid == tenant["id"] for _, tid in dispatched)


def test_dispatch_due_sms_skips_future(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    now = dt.datetime.utcnow()

    _enqueue_one(app, tenant, member_id, dedupe_key="due", scheduled_for=now)
    _enqueue_one(
        app, tenant, member_id, dedupe_key="future", scheduled_for=now + dt.timedelta(hours=1)
    )

    dispatched = []
    with app.app_context():
        result = dispatch_due_sms(
            dispatcher=lambda id, **k: dispatched.append(id),
        )

    assert result["dispatched"] == 1
    assert len(dispatched) == 1


def test_dispatch_due_sms_skips_terminal(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    pending_id = _enqueue_one(app, tenant, member_id, dedupe_key="pending")
    sent_id = _enqueue_one(app, tenant, member_id, dedupe_key="sent")
    dead_id = _enqueue_one(app, tenant, member_id, dedupe_key="dead")

    with app.app_context():
        with use_tenant(tenant):
            db.session.get(SmsOutbox, sent_id).status = "sent"
            db.session.get(SmsOutbox, dead_id).status = "dead_letter"
            db.session.commit()

    dispatched = []
    with app.app_context():
        result = dispatch_due_sms(
            dispatcher=lambda id, **k: dispatched.append(id),
        )

    assert result["dispatched"] == 1
    assert dispatched == [pending_id]
