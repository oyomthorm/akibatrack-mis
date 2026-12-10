"""Unit tests for the interest service's pure arithmetic.

Every expected value is hand-computed in the test. If the engine
disagrees, one of them is wrong — investigate, do not edit the test
to match the code.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.savings.services import interest_service as svc

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _const(balance: Decimal):
    return lambda _d: balance


def _const_rate(rate: Decimal | None):
    return lambda _d: rate


# ---------------------------------------------------------------------------
# days_in_month
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "day,expected",
    [
        (date(2026, 1, 15), 31),  # January
        (date(2026, 4, 10), 30),  # April
        (date(2026, 2, 10), 28),  # February 2026, non-leap
        (date(2024, 2, 10), 29),  # February 2024, leap
        (date(2000, 2, 10), 29),  # 2000 is leap (÷ 400)
        (date(1900, 2, 10), 28),  # 1900 is not leap (÷ 100, not 400)
    ],
)
def test_days_in_month(day, expected):
    assert svc.days_in_month(day) == expected


# ---------------------------------------------------------------------------
# daily_amount — the atom
# ---------------------------------------------------------------------------


def test_daily_amount_zero_rate_is_zero():
    assert svc.daily_amount(
        balance=Decimal("1000000"),
        annual_rate_percent=Decimal("0"),
        day=date(2026, 10, 15),
    ) == Decimal("0")


def test_daily_amount_zero_balance_is_zero():
    assert svc.daily_amount(
        balance=Decimal("0"),
        annual_rate_percent=Decimal("6"),
        day=date(2026, 10, 15),
    ) == Decimal("0")


def test_daily_amount_october_one_day():
    # 1,000,000 × 6 / 12 / 31 / 100
    #  = 1,000,000 × 0.06 / 12 / 31
    #  = 60,000 / 12 / 31
    #  = 5,000 / 31
    #  = 161.290322...
    result = svc.daily_amount(
        balance=Decimal("1000000"),
        annual_rate_percent=Decimal("6"),
        day=date(2026, 10, 15),
    )
    assert result.quantize(Decimal("0.000001")) == Decimal("161.290323")


def test_daily_amount_february_leap_one_day():
    # 1,000,000 × 6 / 12 / 29 / 100
    #  = 5,000 / 29
    #  = 172.413793...
    result = svc.daily_amount(
        balance=Decimal("1000000"),
        annual_rate_percent=Decimal("6"),
        day=date(2024, 2, 10),
    )
    assert result.quantize(Decimal("0.000001")) == Decimal("172.413793")


# ---------------------------------------------------------------------------
# compute_range — full month, constant balance
# ---------------------------------------------------------------------------


def test_compute_range_constant_balance_october():
    # 31 days × 1,000,000 × 6 / 12 / 31 / 100
    #  = 31 × 161.2903225...
    #  = 5000.00 exactly (the 31s cancel)
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("5000.00")


def test_compute_range_constant_balance_february_non_leap():
    # 28 days × 1,000,000 × 6 / 12 / 28 / 100
    #  = 5000.00 (28s cancel)
    total = svc.compute_range(
        start=date(2026, 2, 1),
        end=date(2026, 2, 28),
        opened_on=date(2026, 2, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("5000.00")


def test_compute_range_constant_balance_february_leap():
    # 29 days × 1,000,000 × 6 / 12 / 29 / 100
    #  = 5000.00 (29s cancel)
    # February has one extra day; the monthly rate is divided by the
    # actual days, so the member earns the same monthly interest.
    total = svc.compute_range(
        start=date(2024, 2, 1),
        end=date(2024, 2, 29),
        opened_on=date(2024, 2, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("5000.00")


# ---------------------------------------------------------------------------
# compute_range — partial months
# ---------------------------------------------------------------------------


def test_compute_range_opened_mid_october():
    # Opened 15 Oct. Active days 15..31 = 17 days.
    # 17 × 1,000,000 × 6 / 12 / 31 / 100
    #  = 17 × 161.2903225...
    #  = 2741.935483...
    # Rounded at posting: 2741.94
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 15),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("2741.94")


def test_compute_range_closed_mid_october():
    # Closed 20 Oct. Active days 1..20 = 20 days.
    # 20 × 1,000,000 × 6 / 12 / 31 / 100
    #  = 20 × 161.2903225...
    #  = 3225.806451...
    # Rounded: 3225.81
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=date(2026, 10, 20),
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("3225.81")


def test_compute_range_both_partial():
    # Opened 15, closed 20. Active days 15..20 = 6 days.
    # 6 × 1,000,000 × 6 / 12 / 31 / 100
    #  = 6 × 161.2903225...
    #  = 967.741935...
    # Rounded: 967.74
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 15),
        closed_on=date(2026, 10, 20),
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("967.74")


# ---------------------------------------------------------------------------
# compute_range — rate change mid-month
# ---------------------------------------------------------------------------


def test_compute_range_rate_change_mid_october():
    # Days 1..14 at 6%: 14 × 1,000,000 × 6 / 12 / 31 / 100
    #   = 14 × 161.2903225... = 2258.064516...
    # Days 15..31 at 4%: 17 × 1,000,000 × 4 / 12 / 31 / 100
    #   = 17 × 107.5268817... = 1827.956989...
    # Sum = 4086.021505...
    # Rounded: 4086.02
    change_day = date(2026, 10, 15)

    def rate_on(day):
        return Decimal("6") if day < change_day else Decimal("4")

    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=rate_on,
    )
    assert total.quantize(Decimal("0.01")) == Decimal("4086.02")


# ---------------------------------------------------------------------------
# compute_range — zero-rate product
# ---------------------------------------------------------------------------


def test_compute_range_zero_rate_gives_zero():
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("0")),
    )
    assert total == Decimal("0")


def test_compute_range_no_rate_in_force_gives_zero():
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(None),
    )
    assert total == Decimal("0")


# ---------------------------------------------------------------------------
# compute_range — mid-month deposit
# ---------------------------------------------------------------------------


def test_compute_range_mid_month_deposit():
    # 1..15 at 1,000,000; 16..31 at 1,500,000.
    # Days 1..15 (15 days) × 1,000,000 × 6 / 12 / 31 / 100
    #   = 15 × 161.2903225... = 2419.354838...
    # Days 16..31 (16 days) × 1,500,000 × 6 / 12 / 31 / 100
    #   = 16 × 241.9354838... = 3870.967741...
    # Sum = 6290.322580...
    # Rounded: 6290.32
    deposit_day = date(2026, 10, 16)

    def balance_on(day):
        return Decimal("1000000") if day < deposit_day else Decimal("1500000")

    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        opened_on=date(2026, 10, 1),
        closed_on=None,
        balance_on=balance_on,
        rate_on=_const_rate(Decimal("6")),
    )
    assert total.quantize(Decimal("0.01")) == Decimal("6290.32")


# ---------------------------------------------------------------------------
# compute_range — empty ranges
# ---------------------------------------------------------------------------


def test_compute_range_start_after_end_returns_zero():
    total = svc.compute_range(
        start=date(2026, 10, 15),
        end=date(2026, 10, 10),
        opened_on=date(2026, 1, 1),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total == Decimal("0")


def test_compute_range_all_days_before_open_returns_zero():
    total = svc.compute_range(
        start=date(2026, 10, 1),
        end=date(2026, 10, 5),
        opened_on=date(2026, 10, 10),
        closed_on=None,
        balance_on=_const(Decimal("1000000")),
        rate_on=_const_rate(Decimal("6")),
    )
    assert total == Decimal("0")
