"""Unit tests for ShareoutService + fund services (Phase 6 Part 8).

Shareout tests that need real per-member savings/loan/fine data
defer to integration (need a Member fixture). Fund tests exercise
contribute/disburse/refund/balance which are Member-independent
in structure but FK to members.id when member is supplied —
so those pass member=None except where a real Member is needed.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import (
    GroupError,
    ShareoutStatus,
)
from app.tenants.group.models import (
    GroupCycle,
    GroupMeeting,
    GroupShareoutRun,
)
from app.tenants.group.services.cycle_service import CycleService
from app.tenants.group.services.fund_service import (
    SocialFundService,
    WelfareFundService,
)
from app.tenants.group.services.shareout_service import ShareoutService


def _cycle(app, tenant):
    return CycleService.create(
        label="C",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 29),
        opening_cash=Decimal("1000.00"),
    )


class TestFundServices:
    def test_social_contribute_and_balance(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                SocialFundService.contribute(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("500.00"),
                )
                SocialFundService.contribute(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("300.00"),
                )
                db.session.commit()
                assert SocialFundService.balance(cycle) == Decimal("800.00")

    def test_social_disburse_reduces_balance(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                SocialFundService.contribute(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("1000.00"),
                )
                SocialFundService.disburse(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("200.00"),
                    reason="Funeral support",
                    user=None,
                )
                db.session.commit()
                assert SocialFundService.balance(cycle) == Decimal("800.00")

    def test_disburse_requires_reason(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                with pytest.raises(GroupError) as exc:
                    SocialFundService.disburse(
                        cycle=cycle,
                        member=None,
                        amount=Decimal("100"),
                        reason="  ",
                        user=None,
                    )
                assert exc.value.code == "reason_required"

    def test_zero_amount_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                with pytest.raises(GroupError) as exc:
                    SocialFundService.contribute(
                        cycle=cycle,
                        member=None,
                        amount=Decimal("0"),
                    )
                assert exc.value.code == "amount_not_positive"

    def test_welfare_is_separate_from_social(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                SocialFundService.contribute(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("500.00"),
                )
                WelfareFundService.contribute(
                    cycle=cycle,
                    member=None,
                    amount=Decimal("300.00"),
                )
                db.session.commit()
                assert SocialFundService.balance(cycle) == Decimal("500.00")
                assert WelfareFundService.balance(cycle) == Decimal("300.00")


class TestShareoutGuards:
    def test_create_run_from_wrong_cycle_status_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                # cycle is draft
                with pytest.raises(GroupError) as exc:
                    ShareoutService.create_run(cycle)
                assert exc.value.code == "invalid_status"

    def test_review_from_wrong_status_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                cycle = _cycle(app, tenant)
                cycle.status = "closing"
                db.session.flush()
                # No meetings closed -> create_run raises no_closed_meetings
                with pytest.raises(GroupError) as exc:
                    ShareoutService.create_run(cycle)
                assert exc.value.code == "no_closed_meetings"

    def test_approve_requires_user(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                # Fake run in reviewed status
                run = GroupShareoutRun(
                    tenant_id=tenant["id"],
                    cycle_id=1,
                    status=ShareoutStatus.REVIEWED.value,
                    total_pool=Decimal("0"),
                )
                with pytest.raises(GroupError) as exc:
                    ShareoutService.approve(run, user=None)
                assert exc.value.code == "user_required"

    def test_distribute_from_wrong_status_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                run = GroupShareoutRun(
                    tenant_id=tenant["id"],
                    cycle_id=1,
                    status=ShareoutStatus.DRAFT.value,
                    total_pool=Decimal("0"),
                )
                with pytest.raises(GroupError) as exc:
                    ShareoutService.distribute(run, user=type("U", (), {"id": 1})())
                assert exc.value.code == "invalid_status"

    def test_close_from_wrong_status_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                run = GroupShareoutRun(
                    tenant_id=tenant["id"],
                    cycle_id=1,
                    status=ShareoutStatus.APPROVED.value,
                    total_pool=Decimal("0"),
                )
                with pytest.raises(GroupError) as exc:
                    ShareoutService.close(run, user=None)
                assert exc.value.code == "invalid_status"

    def test_revert_from_wrong_status_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                run = GroupShareoutRun(
                    tenant_id=tenant["id"],
                    cycle_id=1,
                    status=ShareoutStatus.DRAFT.value,
                    total_pool=Decimal("0"),
                )
                with pytest.raises(GroupError) as exc:
                    ShareoutService.revert_to_draft(run, user=None)
                assert exc.value.code == "invalid_status"
