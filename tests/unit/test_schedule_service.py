"""Unit tests for the amortisation engine (ADR-0031, exit criterion 1)."""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.loans.services.schedule_service import (
    _allocate,
    build_schedule,
)

ZERO = Decimal("0.00")


def _sum_principal(installments):
    return sum((i.principal for i in installments), start=ZERO)


# ---------------------------------------------------------------------------
# Exit criterion
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["flat", "declining_balance"])
@pytest.mark.parametrize("frequency", ["monthly", "weekly", "daily", "bullet"])
@pytest.mark.parametrize(
    "principal,rate,term",
    [
        (Decimal("100000.00"), Decimal("2.0"), 12),
        (Decimal("50000.00"), Decimal("2.4"), 6),
        (Decimal("99999.99"), Decimal("1.5"), 24),
        (Decimal("1234567.89"), Decimal("1.2"), 36),
        (Decimal("100.00"), Decimal("0.0"), 12),  # zero rate
        (Decimal("100.00"), Decimal("0.0"), 4),
    ],
)
def test_schedule_closes_to_zero(method, frequency, principal, rate, term):
    schedule = build_schedule(
        principal=principal,
        monthly_rate_pct=rate,
        term_months=term,
        frequency=frequency,
        method=method,
        first_due_date=date(2026, 1, 1),
    )
    assert _sum_principal(schedule) == principal
    assert schedule[-1].principal == principal - _sum_principal(schedule[:-1])


# ---------------------------------------------------------------------------
# Method properties
# ---------------------------------------------------------------------------


def test_declining_interest_less_than_flat():
    common = dict(
        principal=Decimal("100000.00"),
        monthly_rate_pct=Decimal("2.0"),
        term_months=12,
        frequency="monthly",
        first_due_date=date(2026, 1, 1),
    )
    flat = build_schedule(method="flat", **common)
    decl = build_schedule(method="declining_balance", **common)
    assert sum(i.interest for i in decl) < sum(i.interest for i in flat)


def test_zero_rate_flat_equals_declining():
    common = dict(
        principal=Decimal("12000.00"),
        monthly_rate_pct=Decimal("0.0"),
        term_months=12,
        frequency="monthly",
        first_due_date=date(2026, 1, 1),
    )
    flat = build_schedule(method="flat", **common)
    decl = build_schedule(method="declining_balance", **common)
    assert [i.principal for i in flat] == [i.principal for i in decl]
    assert all(i.interest == ZERO for i in flat)


def test_bullet_single_installment():
    schedule = build_schedule(
        principal=Decimal("100000.00"),
        monthly_rate_pct=Decimal("2.0"),
        term_months=6,
        frequency="bullet",
        method="declining_balance",
        first_due_date=date(2026, 1, 1),
    )
    assert len(schedule) == 1
    assert schedule[0].principal == Decimal("100000.00")
    assert schedule[0].interest == Decimal("12000.00")


def test_fee_split_exact():
    schedule = build_schedule(
        principal=Decimal("100000.00"),
        monthly_rate_pct=Decimal("2.0"),
        term_months=12,
        frequency="monthly",
        method="flat",
        first_due_date=date(2026, 1, 1),
        fee_total=Decimal("1000.00"),
    )
    assert sum(i.fee for i in schedule) == Decimal("1000.00")


# ---------------------------------------------------------------------------
# Largest-remainder
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "total,parts",
    [
        (Decimal("100.00"), 3),
        (Decimal("100.00"), 7),
        (Decimal("1.00"), 12),
        (Decimal("0.99"), 10),
        (Decimal("1000000.00"), 360),
    ],
)
def test_allocate_sums_exactly(total, parts):
    assert sum(_allocate(total, parts)) == total
