"""Aging computation (ADR-0034 §D1, §D2, §D12)."""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.loans.services import aging


class _Inst:
    """Minimal schedule-row stub for pure-function tests."""

    def __init__(self, due, ppd=0, ipd=0, penp=0, pp=0, ip=0, pen=0):
        self.due_date = due
        self.principal_due = Decimal(str(ppd))
        self.interest_due = Decimal(str(ipd))
        self.penalty_due = Decimal(str(penp))
        self.principal_paid = Decimal(str(pp))
        self.interest_paid = Decimal(str(ip))
        self.penalty_paid = Decimal(str(pen))


class _Loan:
    def __init__(self, schedule, status="active"):
        self.schedule = schedule
        self.status = status
        self.days_past_due = 0


class TestComputeDpd:
    def test_no_schedule(self):
        assert aging.compute_dpd(_Loan([]), as_of=date(2026, 1, 31)) == 0

    def test_all_paid(self):
        loan = _Loan([_Inst(date(2026, 1, 1), ppd=100, pp=100)])
        assert aging.compute_dpd(loan, as_of=date(2026, 1, 31)) == 0

    def test_due_today_is_zero(self):
        loan = _Loan([_Inst(date(2026, 1, 31), ppd=100)])
        assert aging.compute_dpd(loan, as_of=date(2026, 1, 31)) == 0

    def test_one_day_overdue(self):
        loan = _Loan([_Inst(date(2026, 1, 30), ppd=100)])
        assert aging.compute_dpd(loan, as_of=date(2026, 1, 31)) == 1

    def test_oldest_unpaid_governs(self):
        loan = _Loan(
            [
                _Inst(date(2026, 1, 1), ppd=100, pp=100),  # paid
                _Inst(date(2026, 1, 15), ppd=100),  # unpaid, oldest
                _Inst(date(2026, 1, 20), ppd=100),  # unpaid
            ]
        )
        assert aging.compute_dpd(loan, as_of=date(2026, 1, 31)) == 16

    def test_penalty_shortfall_counts_as_unpaid(self):
        loan = _Loan(
            [
                _Inst(date(2026, 1, 1), ppd=100, pp=100, penp=10),
            ]
        )
        assert aging.compute_dpd(loan, as_of=date(2026, 1, 31)) == 30


class TestComputeOverdueAmount:
    def test_no_overdue(self):
        loan = _Loan([_Inst(date(2026, 2, 1), ppd=100, ipd=5)])
        assert aging.compute_overdue_amount(loan, as_of=date(2026, 1, 31)) == Decimal("0")

    def test_sum_principal_plus_interest(self):
        loan = _Loan(
            [
                _Inst(date(2026, 1, 1), ppd=100, ipd=5),
                _Inst(date(2026, 1, 15), ppd=100, ipd=5, pp=50, ip=2),
            ]
        )
        # 105 + 50 + 3 = 158
        assert aging.compute_overdue_amount(loan, as_of=date(2026, 1, 31)) == Decimal("158")

    def test_excludes_penalty_due(self):
        loan = _Loan([_Inst(date(2026, 1, 1), ppd=100, ipd=5, penp=10, pen=10)])
        # Penalty not in base — ADR-0034 §D5.
        assert aging.compute_overdue_amount(loan, as_of=date(2026, 1, 31)) == Decimal("105")

    def test_due_today_not_included(self):
        loan = _Loan([_Inst(date(2026, 1, 31), ppd=100)])
        assert aging.compute_overdue_amount(loan, as_of=date(2026, 1, 31)) == Decimal("0")


class TestAgingBucket:
    @pytest.mark.parametrize(
        "dpd,expected",
        [
            (0, "1"),
            (1, "1"),
            (30, "1"),
            (31, "2"),
            (90, "2"),
            (91, "3"),
            (180, "3"),
            (181, "4"),
            (365, "4"),
            (366, "5"),
            (10000, "5"),
        ],
    )
    def test_buckets(self, dpd, expected):
        assert aging.aging_bucket(dpd) == expected


class TestRecomputeAndApply:
    def test_flips_active_to_in_arrears(self):
        loan = _Loan([_Inst(date(2026, 1, 1), ppd=100)], status="active")
        aging.recompute_and_apply(loan, as_of=date(2026, 1, 31))
        assert loan.days_past_due == 30
        assert loan.status == "in_arrears"

    def test_flips_in_arrears_to_active(self):
        loan = _Loan([_Inst(date(2026, 1, 1), ppd=100, pp=100)], status="in_arrears")
        aging.recompute_and_apply(loan, as_of=date(2026, 1, 31))
        assert loan.days_past_due == 0
        assert loan.status == "active"

    def test_does_not_flip_suspended(self):
        loan = _Loan([_Inst(date(2026, 1, 1), ppd=100)], status="suspended")
        aging.recompute_and_apply(loan, as_of=date(2026, 1, 31))
        assert loan.status == "suspended"
