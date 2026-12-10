"""Unit tests for GroupLoanService (Phase 6 Part 5).

Pure-logic tests only: interest computation, validation, term range,
overpayment guard, write-off reason guard. Member-dependent flows
(create, approve_and_disburse, repay through to closed) defer to
integration — the FK on members.id requires a real Member fixture.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import GroupError, LoanStatus
from app.tenants.group.services.cycle_service import CycleService
from app.tenants.group.services.loan_service import GroupLoanService


class TestInterestComputation:
    def test_one_week_at_10pct_annual(self, app, tenant):
        # 1000 * 0.10 * 1/52 = 1.92
        i = GroupLoanService.compute_interest(1000, 0.10, 1)
        assert i == Decimal("1.92")

    def test_three_week_at_10pct_annual(self, app, tenant):
        # 1000 * 0.10 * 3/52 = 5.77
        i = GroupLoanService.compute_interest(1000, 0.10, 3)
        assert i == Decimal("5.77")

    def test_520pct_annual_one_week(self, app, tenant):
        # 1000 * 5.20 * 1/52 = 100.00
        i = GroupLoanService.compute_interest(1000, Decimal("5.20"), 1)
        assert i == Decimal("100.00")

    def test_zero_rate(self, app, tenant):
        i = GroupLoanService.compute_interest(1000, 0, 1)
        assert i == Decimal("0.00")


class TestValidation:
    def test_term_not_in_range_rejected(self, app, tenant):
        from app.tenants.group.models import GroupLoan

        with app.app_context():
            with use_tenant(tenant):
                # Dummy member/cycle placeholders — validation raises before any DB access
                fake_cycle = type("C", (), {"id": 1, "default_interest_rate": 0})()
                fake_member = type("M", (), {"id": 1})()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.create(
                        cycle=fake_cycle,
                        member=fake_member,
                        principal=Decimal("1000"),
                        term_meetings=4,
                    )
                assert exc.value.code == "invalid_term"

    def test_principal_zero_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_cycle = type("C", (), {"id": 1, "default_interest_rate": 0})()
                fake_member = type("M", (), {"id": 1})()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.create(
                        cycle=fake_cycle,
                        member=fake_member,
                        principal=Decimal("0"),
                        term_meetings=1,
                    )
                assert exc.value.code == "principal_not_positive"

    def test_principal_negative_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_cycle = type("C", (), {"id": 1, "default_interest_rate": 0})()
                fake_member = type("M", (), {"id": 1})()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.create(
                        cycle=fake_cycle,
                        member=fake_member,
                        principal=Decimal("-100"),
                        term_meetings=1,
                    )
                assert exc.value.code == "principal_not_positive"

    def test_negative_rate_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_cycle = type("C", (), {"id": 1, "default_interest_rate": 0})()
                fake_member = type("M", (), {"id": 1})()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.create(
                        cycle=fake_cycle,
                        member=fake_member,
                        principal=Decimal("1000"),
                        term_meetings=1,
                        interest_rate=Decimal("-0.10"),
                    )
                assert exc.value.code == "negative_rate"


class TestStateGuards:
    def test_repay_on_pending_rejected(self, app, tenant):
        """Loan not active -> repay refused before touching DB."""
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {
                        "id": 1,
                        "status": LoanStatus.PENDING.value,
                        "balance_principal": Decimal("1000"),
                        "balance_interest": Decimal("10"),
                    },
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.repay(fake_loan, amount=Decimal("100"))
                assert exc.value.code == "invalid_status"

    def test_repay_overpayment_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {
                        "id": 1,
                        "status": LoanStatus.ACTIVE.value,
                        "balance_principal": Decimal("1000"),
                        "balance_interest": Decimal("10"),
                    },
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.repay(fake_loan, amount=Decimal("2000"))
                assert exc.value.code == "overpayment"

    def test_repay_zero_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {
                        "id": 1,
                        "status": LoanStatus.ACTIVE.value,
                        "balance_principal": Decimal("1000"),
                        "balance_interest": Decimal("10"),
                    },
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.repay(fake_loan, amount=Decimal("0"))
                assert exc.value.code == "amount_not_positive"

    def test_write_off_reason_required(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {"id": 1, "status": LoanStatus.ACTIVE.value},
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.write_off(fake_loan, reason="  ")
                assert exc.value.code == "reason_required"

    def test_write_off_on_pending_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {"id": 1, "status": LoanStatus.PENDING.value},
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.write_off(fake_loan, reason="test")
                assert exc.value.code == "invalid_status"

    def test_approve_on_active_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                fake_loan = type(
                    "L",
                    (),
                    {"id": 1, "status": LoanStatus.ACTIVE.value},
                )()
                with pytest.raises(GroupError) as exc:
                    GroupLoanService.approve_and_disburse(
                        fake_loan,
                        meeting=None,
                        user=None,
                    )
                assert exc.value.code == "invalid_status"
