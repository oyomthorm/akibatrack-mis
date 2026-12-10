"""Unit tests for CycleService (Phase 6 Part 2).

Scoped to what can be tested without a Member fixture: create,
cancel-from-draft, and the initiate/complete precondition errors.
The `start` positive path needs a Member (via MemberService.create)
and MeetingService — deferred to the integration suite.

Fixture pattern (from test_bank_account_service.py):
    with app.app_context():
        with use_tenant(tenant):
            ...
`tenant` is a dict with "id"; `use_tenant` accepts dict or object.
"""

from datetime import date

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import CycleStatus, GroupError
from app.tenants.group.services.cycle_service import CycleService


class TestCreate:
    def test_create_returns_draft_cycle(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="Cycle 1",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                    share_price=5000,
                    opening_cash=0,
                    default_interest_rate=0.10,
                )
                db.session.commit()
                assert cycle.id is not None
                assert cycle.status == CycleStatus.DRAFT.value
                assert cycle.label == "Cycle 1"
                assert cycle.tenant_id == tenant["id"]

    def test_cycle_numbers_are_sequential(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                c1 = CycleService.create(
                    label="Cycle A",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                c2 = CycleService.create(
                    label="Cycle B",
                    start_date=date(2026, 10, 1),
                    end_date=date(2027, 6, 30),
                )
                db.session.commit()
                assert c2.cycle_number == c1.cycle_number + 1

    def test_create_invalid_dates_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                with pytest.raises(GroupError) as exc:
                    CycleService.create(
                        label="Bad",
                        start_date=date(2026, 9, 30),
                        end_date=date(2026, 1, 1),
                    )
                assert exc.value.code == "invalid_dates"

    def test_create_same_start_and_end_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                with pytest.raises(GroupError) as exc:
                    CycleService.create(
                        label="Same",
                        start_date=date(2026, 1, 1),
                        end_date=date(2026, 1, 1),
                    )
                assert exc.value.code == "invalid_dates"

    def test_create_empty_label_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                with pytest.raises(GroupError) as exc:
                    CycleService.create(
                        label="   ",
                        start_date=date(2026, 1, 1),
                        end_date=date(2026, 9, 30),
                    )
                assert exc.value.code == "label_required"


class TestStartGuards:
    def test_start_on_empty_tenant_raises_no_members(self, app, tenant):
        """No Member rows yet -> the members guard fires before positions."""
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="Empty",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                with pytest.raises(GroupError) as exc:
                    CycleService.start(cycle)
                assert exc.value.code == "no_members"

    def test_start_from_non_draft_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                cycle.status = CycleStatus.ACTIVE.value
                db.session.flush()
                with pytest.raises(GroupError) as exc:
                    CycleService.start(cycle)
                assert exc.value.code == "invalid_status"


class TestCancel:
    def test_cancel_from_draft_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                with pytest.raises(GroupError) as exc:
                    CycleService.cancel(cycle)
                assert exc.value.code == "invalid_status"

    def test_cancel_from_active_succeeds(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                cycle.status = CycleStatus.ACTIVE.value
                db.session.flush()
                CycleService.cancel(cycle)
                db.session.commit()
                assert cycle.status == CycleStatus.CANCELLED.value


class TestShareoutTransitions:
    def test_initiate_shareout_from_draft_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                with pytest.raises(GroupError) as exc:
                    CycleService.initiate_shareout(cycle)
                assert exc.value.code == "invalid_status"

    def test_initiate_shareout_blocked_by_open_meetings(self, app, tenant):
        from app.tenants.group.models import GroupMeeting

        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                cycle.status = CycleStatus.ACTIVE.value
                db.session.flush()

                db.session.add(
                    GroupMeeting(
                        tenant_id=tenant["id"],
                        cycle_id=cycle.id,
                        meeting_number=1,
                        scheduled_at=__import__("datetime").datetime(2026, 1, 7, 10),
                        status="scheduled",
                    )
                )
                db.session.flush()

                with pytest.raises(GroupError) as exc:
                    CycleService.initiate_shareout(cycle)
                assert exc.value.code == "meetings_open"

    def test_complete_shareout_from_draft_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                with pytest.raises(GroupError) as exc:
                    CycleService.complete_shareout(cycle)
                assert exc.value.code == "invalid_status"

    def test_abort_shareout_from_draft_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = CycleService.create(
                    label="C",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 9, 30),
                )
                with pytest.raises(GroupError) as exc:
                    CycleService.abort_shareout(cycle)
                assert exc.value.code == "invalid_status"
