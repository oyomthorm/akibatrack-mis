"""Service-level tests for SmsService (ADR-0049, Phase 7.2).

Adapter is injected or mocked; HTTP never happens.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from flask import g

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.notifications.models import (
    NotificationPreference,
    SmsDeliveryLog,
    SmsOutbox,
    SmsUsage,
)
from app.tenants.notifications.services.africastalking_adapter import (
    GatewayResponse,
)
from app.tenants.notifications.services.sms_service import (
    CRITICAL_EVENTS,
    SmsError,
    SmsService,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sms_enabled(app, tenant):
    """Enable the sms_notifications flag for the current tenant.

    Direct ORM insert (not FeatureService.set_flag) because the flag is
    plan-gated: set_flag() refuses to change manageable_by_tenant=False
    flags. Same pattern as test_feature_flag_enforcement.py.
    """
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
    # Clear the per-app-context cache so a later app_context sees the
    # new value.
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
    """Create a member and return its ID.

    Returns the ID (not the ORM instance) because the creating session
    exits before the test body runs, leaving the instance detached.
    Tests reload via _load_member() inside their own use_tenant block.
    """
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


def _load_member(member_id):
    """Load a member attached to the current session."""
    from app.tenants.members.models import Member

    return db.session.get(Member, member_id)


class _FakeAdapter:
    gateway_name = "fake"

    def __init__(self, ok=True, message_id="msg1", error_message=None, http_status=200):
        self._response = GatewayResponse(
            ok=ok,
            message_id=message_id,
            http_status=http_status,
            error_message=error_message,
        )
        self.calls = []

    def send(self, to_phone, message):
        self.calls.append((to_phone, message))
        return self._response


# ---------------------------------------------------------------------------
# enqueue()
# ---------------------------------------------------------------------------


def test_enqueue_writes_pending_row(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
                dedupe_key="loan_approved:42",
            )
            db.session.commit()
            assert row.id is not None
            assert row.status == "pending"
            assert row.attempt_count == 0
            assert row.dedupe_key == "loan_approved:42"


def test_enqueue_marks_feature_disabled_when_flag_off(app, tenant):
    """No sms_enabled fixture - flag defaults False."""
    member_id = _member_id(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            g.pop("_feature_flags_cache", None)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
            )
            db.session.commit()
            assert row.status == "feature_disabled"
            assert row.last_error == "feature_disabled"


def test_enqueue_dedupe_returns_existing(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            row1 = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
                dedupe_key="loan_approved:42",
            )
            db.session.commit()
            row2 = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
                dedupe_key="loan_approved:42",
            )
            db.session.commit()
            assert row1.id == row2.id
            assert (
                SmsOutbox.query.filter_by(
                    dedupe_key="loan_approved:42",
                ).count()
                == 1
            )


def test_enqueue_marks_quota_exceeded(app, tenant, sms_enabled):
    from app.platform.tenants.models import Tenant

    member_id = _member_id(app, tenant)
    period = dt.date(dt.date.today().year, dt.date.today().month, 1)
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            # Force the tenant to free plan, then fill quota.
            t = db.session.get(Tenant, tenant["id"])
            t.plan = "free"
            db.session.add(
                SmsUsage(
                    tenant_id=tenant["id"],
                    period=period,
                    sent_count=50,
                    failed_count=0,
                    cost_ugx=Decimal("1500"),
                )
            )
            db.session.commit()

            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
            )
            db.session.commit()
            assert row.status == "quota_exceeded"


def test_enqueue_unknown_event_raises(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            with pytest.raises(SmsError) as exc:
                SmsService.enqueue(
                    member=member,
                    event_code="not_a_real_event",
                    context={},
                )
            assert exc.value.code == "unknown_event"


# ---------------------------------------------------------------------------
# send()
# ---------------------------------------------------------------------------


def test_send_happy_path(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    fake = _FakeAdapter()
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
            )
            db.session.commit()
            row_id = row.id

            result = SmsService.send(row_id, adapter=fake)
            assert result["status"] == "sent"
            assert len(fake.calls) == 1

            db.session.refresh(row)
            assert row.status == "sent"
            assert row.attempt_count == 1

            logs = SmsDeliveryLog.query.filter_by(outbox_id=row_id).all()
            assert len(logs) == 1
            assert logs[0].status == "ok"
            assert logs[0].gateway_message_id == "msg1"
            assert logs[0].request_body["to_phone"] == "<redacted>"

            period = dt.date(
                row.scheduled_for.year,
                row.scheduled_for.month,
                1,
            )
            usage = SmsUsage.query.filter_by(
                tenant_id=tenant["id"],
                period=period,
            ).first()
            assert usage.sent_count == 1


def test_send_skips_when_opted_out_noncritical(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    fake = _FakeAdapter()
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            db.session.add(
                NotificationPreference(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    channel="sms",
                    event_code="meeting_reminder",
                    opted_in=False,
                )
            )
            db.session.commit()

            row = SmsService.enqueue(
                member=member,
                event_code="meeting_reminder",
                context={"group_name": "G", "meeting_date": "2026-11-01", "meeting_time": "10:00"},
            )
            db.session.commit()
            row_id = row.id

            result = SmsService.send(row_id, adapter=fake)
            assert result["status"] == "skipped_opt_out"
            assert len(fake.calls) == 0
            db.session.refresh(row)
            assert row.status == "skipped_opt_out"


def test_send_ignores_optout_for_critical(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    fake = _FakeAdapter()
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            db.session.add(
                NotificationPreference(
                    tenant_id=tenant["id"],
                    member_id=member.id,
                    channel="sms",
                    event_code="fine_applied",
                    opted_in=False,
                )
            )
            db.session.commit()

            row = SmsService.enqueue(
                member=member,
                event_code="fine_applied",
                context={
                    "first_name": "Sms",
                    "amount": "500",
                    "date": "2026-11-01",
                    "reason": "late",
                },
            )
            db.session.commit()
            row_id = row.id

            result = SmsService.send(row_id, adapter=fake)
            assert result["status"] == "sent"
            assert len(fake.calls) == 1


def test_send_retries_then_dead_letters(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    fail = _FakeAdapter(ok=False, error_message="boom")
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
            )
            db.session.commit()
            row_id = row.id

            # Attempt 1
            r1 = SmsService.send(row_id, adapter=fail)
            assert r1["attempt_count"] == 1
            assert r1["status"] == "pending"

            # Force attempt 2 (clear scheduled_for)
            db.session.refresh(row)
            row.scheduled_for = dt.datetime.utcnow()
            db.session.commit()
            r2 = SmsService.send(row_id, adapter=fail)
            assert r2["attempt_count"] == 2
            assert r2["status"] == "pending"

            # Attempt 3 - dead letter
            db.session.refresh(row)
            row.scheduled_for = dt.datetime.utcnow()
            db.session.commit()
            r3 = SmsService.send(row_id, adapter=fail)
            assert r3["attempt_count"] == 3
            assert r3["status"] == "dead_letter"

            logs = SmsDeliveryLog.query.filter_by(outbox_id=row_id).all()
            assert len(logs) == 3


def test_send_is_idempotent_on_terminal_status(app, tenant, sms_enabled):
    member_id = _member_id(app, tenant)
    fake = _FakeAdapter()
    with app.app_context():
        with use_tenant(tenant):
            member = _load_member(member_id)
            row = SmsService.enqueue(
                member=member,
                event_code="loan_approved",
                context={
                    "first_name": "Sms",
                    "amount": "5000",
                    "due_date": "2026-11-01",
                    "loan_id": 42,
                },
            )
            db.session.commit()
            row_id = row.id

            r1 = SmsService.send(row_id, adapter=fake)
            assert r1["status"] == "sent"

            # Second call should be a no-op
            r2 = SmsService.send(row_id, adapter=fake)
            assert r2["status"] == "sent"
            assert len(fake.calls) == 1
            assert SmsDeliveryLog.query.filter_by(outbox_id=row_id).count() == 1
