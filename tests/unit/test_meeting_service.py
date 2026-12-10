"""Unit tests for MeetingService + CashboxService (Phase 6 Part 3)."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import GroupError, MeetingStatus
from app.tenants.group.models import GroupMeeting, GroupMeetingEntry
from app.tenants.group.services.cashbox_service import CashboxService
from app.tenants.group.services.cycle_service import CycleService
from app.tenants.group.services.meeting_service import MeetingService


def _make_draft_cycle(app, tenant):
    """Helper: create a draft cycle (no members needed for draft)."""
    return CycleService.create(
        label="Test Cycle",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 29),  # 5 weeks -> 5 meetings (Jan 1, 8, 15, 22, 29)
        opening_cash=Decimal("1000.00"),
    )


class TestScheduleCycle:
    def test_creates_weekly_meetings(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                meetings = MeetingService.schedule_cycle(cycle)
                db.session.commit()
                assert len(meetings) == 5
                assert [m.meeting_number for m in meetings] == [1, 2, 3, 4, 5]
                for m in meetings:
                    assert m.status == MeetingStatus.SCHEDULED.value
                    assert m.cash_opening == 0

    def test_double_schedule_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                MeetingService.schedule_cycle(cycle)
                with pytest.raises(GroupError) as exc:
                    MeetingService.schedule_cycle(cycle)
                assert exc.value.code == "already_scheduled"


class TestStart:
    def test_start_sets_held_at_and_active(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                db.session.commit()
                assert m.status == MeetingStatus.ACTIVE.value
                assert m.held_at is not None

    def test_start_first_meeting_uses_cycle_opening_cash(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                db.session.commit()
                assert m.cash_opening == Decimal("1000.00")

    def test_start_second_meeting_inherits_prior_physical(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                meetings = MeetingService.schedule_cycle(cycle)
                m1, m2 = meetings[0], meetings[1]
                MeetingService.start(m1)
                MeetingService.close(m1, physical=Decimal("1000.00"))
                MeetingService.start(m2)
                db.session.commit()
                assert m2.cash_opening == Decimal("1000.00")

    def test_start_from_active_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                m.status = MeetingStatus.ACTIVE.value
                db.session.flush()
                with pytest.raises(GroupError) as exc:
                    MeetingService.start(m)
                assert exc.value.code == "invalid_status"


class TestClose:
    def test_close_blocks_on_variance(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                with pytest.raises(GroupError) as exc:
                    MeetingService.close(m, physical=Decimal("999.00"))
                assert exc.value.code == "cashbox_variance"
                assert m.status == MeetingStatus.ACTIVE.value
                assert m.cash_variance == Decimal("-1.00")

    def test_close_succeeds_when_balanced(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                MeetingService.close(m, physical=Decimal("1000.00"))
                db.session.commit()
                assert m.status == MeetingStatus.CLOSED.value
                assert m.cash_variance == 0
                assert m.closed_at is not None

    def test_close_from_scheduled_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                with pytest.raises(GroupError) as exc:
                    MeetingService.close(m, physical=Decimal("0"))
                assert exc.value.code == "invalid_status"


class TestCancel:
    def test_cancel_from_scheduled_succeeds(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.cancel(m)
                db.session.commit()
                assert m.status == MeetingStatus.CANCELLED.value

    def test_cancel_from_active_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                with pytest.raises(GroupError) as exc:
                    MeetingService.cancel(m)
                assert exc.value.code == "invalid_status"


class TestCashboxMath:
    def test_expected_with_no_entries_equals_opening(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                assert CashboxService.compute_expected(m) == Decimal("1000.00")

    def test_record_physical_rejects_negative(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                with pytest.raises(GroupError) as exc:
                    CashboxService.record_physical(m, Decimal("-1"))
                assert exc.value.code == "negative_physical"

    def test_compute_variance_preview_does_not_mutate(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _make_draft_cycle(app, tenant)
                m = MeetingService.schedule_cycle(cycle)[0]
                MeetingService.start(m)
                v = CashboxService.compute_variance(m, Decimal("1010.00"))
                assert v == Decimal("10.00")
                assert m.cash_variance is None
