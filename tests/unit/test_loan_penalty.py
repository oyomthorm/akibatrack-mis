"""Pure formula tests for accrue_penalty_one (ADR-0034 §D4, §D5)."""

from decimal import Decimal

import pytest

from app.tenants.loans.services.penalty_service import accrue_penalty_one

CENT = Decimal("0.01")


def _q(d):
    return d.quantize(CENT)


class TestFormula:
    def test_two_percent_month_one_day(self):
        # 100,000 × (2/100)/30 × 1 = 66.6666...
        got = accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("2"),
            days=1,
        )
        assert _q(got) == Decimal("66.67")

    def test_two_percent_month_full_30_days(self):
        got = accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("2"),
            days=30,
        )
        assert _q(got) == Decimal("2000.00")

    def test_quarter_percent_month_one_day(self):
        got = accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("0.5"),
            days=1,
        )
        assert _q(got) == Decimal("16.67")


class TestDegenerate:
    def test_zero_days(self):
        assert accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("2"),
            days=0,
        ) == Decimal("0")

    def test_zero_overdue(self):
        assert accrue_penalty_one(
            overdue_amount=Decimal("0"),
            monthly_rate_pct=Decimal("2"),
            days=30,
        ) == Decimal("0")

    def test_zero_rate(self):
        assert accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("0"),
            days=30,
        ) == Decimal("0")

    def test_negative_days(self):
        assert accrue_penalty_one(
            overdue_amount=Decimal("100000"),
            monthly_rate_pct=Decimal("2"),
            days=-5,
        ) == Decimal("0")
