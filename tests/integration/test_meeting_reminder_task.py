"""Integration tests for dispatch_meeting_reminders (Phase 7.4b.2).

Mirrors the cycle-isolation pattern from prior SMS test files: autouse
teardown closes active cycles; _setup_cycle closes prior active cycles
before starting a fresh one.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from flask import g
from sqlalchemy import text as _text

from app.conftest import use_tenant
from app.extensions import db
from app.tasks.notification_tasks import dispatch_meeting_reminders
from app.tenants.group.services.cycle_service import CycleService
from app.tenants.notifications.models import SmsOutbox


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


@pytest.fixture(autouse=True)
def _reset_tenant_state_after_test(app, tenant):
    """Prevent cross-test leakage: cancel scheduled meetings and close
    active cycles so subsequent tests in this file (and any later file
    reusing the acme tenant) start with a clean scan."""
    yield
    try:
        with app.app_context():
            with use_tenant(tenant):
                db.session.execute(
                    _text(
                        "UPDATE group_meetings SET status = 'cancelled' "
                        "WHERE tenant_id = :tid AND status = 'scheduled'"
                    ),
                    {"tid": tenant["id"]},
                )
                db.session.execute(
                    _text(
                        "UPDATE group_cycles SET status = 'closed' "
                        "WHERE tenant_id = :tid AND status = 'active'"
                    ),
                    {"tid": tenant["id"]},
                )
                db.session.commit()
    except Exception:
        pass


def _setup_cycle(app, tenant, start_date):
    """Create cycle + members + positions + start cycle.

    Returns dict with cycle_id, member_ids, meetings [(id, num, sched_at)].
    """
    from app.tenants.group.models import GroupMeeting, GroupPosition
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch

    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            db.session.execute(
                _text(
                    "UPDATE group_cycles SET status = 'closed' "
                    "WHERE tenant_id = :tid AND status = 'active'"
                ),
                {"tid": tid},
            )
            db.session.flush()

            branch = Branch.query.filter_by(tenant_id=tid).first()
            members = []
            for i in range(3):
                m = MemberService.create(
                    tenant_id=tid,
                    actor_id=None,
                    data={
                        "first_name": f"R{i}_{tag}",
                        "last_name": "Test",
                        "phone": f"07{tag[:6]}{i:02d}",
                        "date_of_birth": dt.date(1990, 1, 1),
                        "gender": "male",
                        "branch_id": branch.id,
                    },
                )
                members.append(m)

            cycle = CycleService.create(
                label=f"RemTest {tag}",
                start_date=start_date,
                end_date=start_date + dt.timedelta(days=20),
                share_price=Decimal("5000.00"),
                opening_cash=Decimal("0.00"),
                default_interest_rate=Decimal("0.10"),
            )
            for kind, m in (
                ("chair", members[0]),
                ("secretary", members[1]),
                ("treasurer", members[2]),
            ):
                db.session.add(
                    GroupPosition(
                        tenant_id=tid,
                        cycle_id=cycle.id,
                        position=kind,
                        member_id=m.id,
                        since_date=cycle.start_date,
                    )
                )
            db.session.flush()

            CycleService.start(cycle, user=None)
            db.session.flush()

            meetings = (
                GroupMeeting.query.filter_by(cycle_id=cycle.id)
                .order_by(GroupMeeting.meeting_number)
                .all()
            )
            db.session.commit()
            return {
                "cycle_id": cycle.id,
                "member_ids": [m.id for m in members],
                "meetings": [(m.id, m.meeting_number, m.scheduled_at) for m in meetings],
            }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_dispatch_reminds_all_members_for_first_meeting(app, tenant, sms_enabled):
    """Cycle's first meeting is tomorrow; no prior meetings ->
    every tenant member gets a reminder (fallback path).
    """
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    setup = _setup_cycle(app, tenant, start_date=tomorrow)

    with app.app_context():
        result = dispatch_meeting_reminders()

    assert result["meetings_scanned"] == 1
    assert result["enqueued"] == 3

    with app.app_context():
        with use_tenant(tenant):
            rows = SmsOutbox.query.filter_by(
                template_code="meeting_reminder",
            ).all()
            assert len(rows) == 3
            for r in rows:
                assert r.recipient_member_id in setup["member_ids"]
                assert r.status == "pending"
                assert "group_name" in r.context_json
                assert "meeting_date" in r.context_json
                assert "meeting_time" in r.context_json


def test_dispatch_reminds_only_prior_attendees_for_later_meeting(app, tenant, sms_enabled):
    """Cycle started 7 days ago; meeting 1 was 7 days ago, meeting 2 is
    tomorrow. Only members who attended meeting 1 get reminded.
    """
    from app.tenants.group.models import GroupAttendance, GroupMeeting

    start_date = dt.date.today() + dt.timedelta(days=1) - dt.timedelta(days=7)
    setup = _setup_cycle(app, tenant, start_date=start_date)

    # Mark attendance for only members[0] and members[1] on meeting 1
    with app.app_context():
        with use_tenant(tenant):
            m1_id = setup["meetings"][0][0]
            meeting_1 = db.session.get(GroupMeeting, m1_id)
            for mid in setup["member_ids"][:2]:
                db.session.add(
                    GroupAttendance(
                        tenant_id=tenant["id"],
                        meeting_id=meeting_1.id,
                        member_id=mid,
                        status="present",
                    )
                )
            db.session.commit()

    with app.app_context():
        result = dispatch_meeting_reminders()

    assert result["meetings_scanned"] == 1
    assert result["enqueued"] == 2


def test_dispatch_skips_far_future_meetings(app, tenant, sms_enabled):
    """Cycle starts 5 days from now; no meetings tomorrow -> 0 enqueued."""
    far_date = dt.date.today() + dt.timedelta(days=6)
    _setup_cycle(app, tenant, start_date=far_date)

    with app.app_context():
        result = dispatch_meeting_reminders()

    assert result["meetings_scanned"] == 0
    assert result["enqueued"] == 0


def test_dispatch_is_idempotent_on_rerun(app, tenant, sms_enabled):
    """Running dispatch twice for the same meeting enqueues once per
    member (dedupe_key skip). Second run reports enqueued=0.
    """
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    _setup_cycle(app, tenant, start_date=tomorrow)

    with app.app_context():
        r1 = dispatch_meeting_reminders()
        r2 = dispatch_meeting_reminders()

    assert r1["enqueued"] == 3
    assert r2["enqueued"] == 0  # already enqueued

    with app.app_context():
        with use_tenant(tenant):
            assert (
                SmsOutbox.query.filter_by(
                    template_code="meeting_reminder",
                ).count()
                == 3
            )


def test_dispatch_writes_feature_disabled_when_flag_off(app, tenant):
    """Without sms_enabled fixture, flag defaults False -> rows written
    with status='feature_disabled' (audit trail, not sent)."""
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    _setup_cycle(app, tenant, start_date=tomorrow)

    with app.app_context():
        g.pop("_feature_flags_cache", None)
        result = dispatch_meeting_reminders()

    assert result["enqueued"] == 3

    with app.app_context():
        with use_tenant(tenant):
            rows = SmsOutbox.query.filter_by(
                template_code="meeting_reminder",
            ).all()
            assert len(rows) == 3
            for r in rows:
                assert r.status == "feature_disabled"


def test_dispatch_context_has_correct_date_and_time(app, tenant, sms_enabled):
    """Template context reflects the meeting's scheduled_at."""
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    setup = _setup_cycle(app, tenant, start_date=tomorrow)

    with app.app_context():
        dispatch_meeting_reminders()

    with app.app_context():
        with use_tenant(tenant):
            row = SmsOutbox.query.filter_by(
                template_code="meeting_reminder",
            ).first()
            assert row is not None
            expected_time = setup["meetings"][0][2].strftime("%H:%M")
            assert row.context_json["meeting_time"] == expected_time
            # Meeting date is "tomorrow" formatted as "Sun 23 Oct" style
            assert len(row.context_json["meeting_date"]) == 10
