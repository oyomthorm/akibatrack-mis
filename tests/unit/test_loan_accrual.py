"""Pure-function tests for accrue_one (ADR-0031 §D7).

`accrue_one` accrues on the half-open interval (start, end] — start is
exclusive. Every full-month test therefore sets `start` to the day
before the month begins so the calendar month's days are counted.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.loans.services.accrual_service import accrue_one, is_month_end

CENT = Decimal("0.01")


def _q(d: Decimal) -> Decimal:
    return d.quantize(CENT)


# ---------------------------------------------------------------------------
# Flat method
# ---------------------------------------------------------------------------


class TestFlat:
    def test_one_full_month_equals_monthly_rate(self):
        # Jan = 31 days. start = Dec 31 (exclusive), end = Jan 31 -> 31 days.
        # 2% of 1000 = 20.00 regardless of outstanding principal.
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("800"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        assert _q(amount) == Decimal("20.00")

    def test_flat_ignores_outstanding_principal(self):
        # Prepayment on a flat loan does not reduce accrued interest.
        with_prepay = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("500"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        without_prepay = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        assert with_prepay == without_prepay

    def test_partial_month(self):
        # Jan 15 (exclusive) -> Jan 31 = 16 days of 31.
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 15),
            end=date(2026, 1, 31),
        )
        expected = Decimal("1000") * Decimal("0.02") * Decimal(16) / Decimal(31)
        assert _q(amount) == _q(expected)


# ---------------------------------------------------------------------------
# Declining method
# ---------------------------------------------------------------------------


class TestDeclining:
    def test_one_full_month_uses_outstanding(self):
        amount = accrue_one(
            method="declining_balance",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("800"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        assert _q(amount) == Decimal("16.00")

    def test_declining_ignores_original_principal(self):
        with_orig_1000 = accrue_one(
            method="declining_balance",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("500"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        with_orig_2000 = accrue_one(
            method="declining_balance",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("2000"),
            outstanding_principal=Decimal("500"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        assert with_orig_1000 == with_orig_2000


# ---------------------------------------------------------------------------
# Day-count matrix
# ---------------------------------------------------------------------------


class TestDayCount:
    def test_leap_year_february_is_29_days(self):
        # Feb 2028 = 29 days. start = Jan 31 (exclusive).
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2028, 1, 31),
            end=date(2028, 2, 29),
        )
        assert _q(amount) == Decimal("20.00")

    def test_non_leap_february_is_28_days(self):
        # Feb 2026 = 28 days. start = Jan 31 (exclusive).
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 31),
            end=date(2026, 2, 28),
        )
        assert _q(amount) == Decimal("20.00")

    def test_month_boundary_splits_by_days_in_each_month(self):
        # Jan 15 (exclusive) -> Feb 15: 16 days of Jan (31) + 15 days
        # of Feb (28).
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 15),
            end=date(2026, 2, 15),
        )
        expected = Decimal("1000") * Decimal("0.02") * Decimal(16) / Decimal(31) + Decimal(
            "1000"
        ) * Decimal("0.02") * Decimal(15) / Decimal(28)
        assert _q(amount) == _q(expected)

    def test_full_month_31_days_equals_full_month_28_days(self):
        # A full calendar month of either length accrues exactly 2%.
        jan = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2025, 12, 31),
            end=date(2026, 1, 31),
        )
        feb = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 31),
            end=date(2026, 2, 28),
        )
        assert _q(jan) == _q(feb) == Decimal("20.00")


class TestPeriodAggregation:
    """Full-period accrual covers every month exactly (ADR-0031 §D8)."""

    def test_30_day_month_april(self):
        # April 2026 = 30 days. start = Mar 31 (exclusive).
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 3, 31),
            end=date(2026, 4, 30),
        )
        assert _q(amount) == Decimal("20.00")

    def test_quarter_span_equals_three_months(self):
        # Q1 2026 = 31 + 28 + 31 = 90 days. Sum = 3 × 2% = 6%.
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2025, 12, 31),
            end=date(2026, 3, 31),
        )
        assert _q(amount) == Decimal("60.00")

    def test_full_non_leap_year_equals_twelve_months(self):
        # 2026 = 365 days. Sum = 12 × 2% = 24%.
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2025, 12, 31),
            end=date(2026, 12, 31),
        )
        assert _q(amount) == Decimal("240.00")

    def test_full_leap_year_equals_twelve_months(self):
        # 2028 = 366 days. Feb's extra day is absorbed by Feb's 29-day
        # denominator, so the year still sums to 12 × 2%.
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2027, 12, 31),
            end=date(2028, 12, 31),
        )
        assert _q(amount) == Decimal("240.00")


# ---------------------------------------------------------------------------
# Degenerate inputs
# ---------------------------------------------------------------------------


class TestDegenerate:
    def test_zero_rate(self):
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("0"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        assert amount == Decimal("0")

    def test_zero_outstanding_declining(self):
        amount = accrue_one(
            method="declining_balance",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("0"),
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        assert amount == Decimal("0")

    def test_zero_span(self):
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 1, 31),
            end=date(2026, 1, 31),
        )
        assert amount == Decimal("0")

    def test_inverted_span(self):
        amount = accrue_one(
            method="flat",
            monthly_rate_pct=Decimal("2"),
            original_principal=Decimal("1000"),
            outstanding_principal=Decimal("1000"),
            start=date(2026, 2, 1),
            end=date(2026, 1, 31),
        )
        assert amount == Decimal("0")

    def test_unknown_method_raises(self):
        with pytest.raises(ValueError, match="unknown interest method"):
            accrue_one(
                method="bogus",
                monthly_rate_pct=Decimal("2"),
                original_principal=Decimal("1000"),
                outstanding_principal=Decimal("1000"),
                start=date(2026, 1, 1),
                end=date(2026, 1, 31),
            )


# ---------------------------------------------------------------------------
# is_month_end helper (used by run_accrual to decide posting)
# ---------------------------------------------------------------------------


class TestIsMonthEnd:
    def test_january_31(self):
        assert is_month_end(date(2026, 1, 31))

    def test_february_28_non_leap(self):
        assert is_month_end(date(2026, 2, 28))

    def test_february_28_leap_is_not_month_end(self):
        assert not is_month_end(date(2028, 2, 28))

    def test_february_29_leap(self):
        assert is_month_end(date(2028, 2, 29))

    def test_mid_month(self):
        assert not is_month_end(date(2026, 1, 15))
