"""Pure unit tests for the beneficiary share validators.

No app context, no database. The validators are pure functions.
"""

from decimal import Decimal

import pytest

from app.tenants.members.services.beneficiary_service import (
    BeneficiaryError,
    total_shares,
    validate_does_not_exceed_100,
    validate_sums_to_100,
)

# ---------------------------------------------------------------------------
# total_shares
# ---------------------------------------------------------------------------


def test_total_of_empty_is_zero():
    assert total_shares([]) == Decimal("0.00")


def test_total_of_one():
    assert total_shares([Decimal("100.00")]) == Decimal("100.00")


def test_total_of_many():
    assert total_shares([Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]) == Decimal("100.00")


def test_total_accepts_int_and_str():
    assert total_shares([50, "25.50", Decimal("24.50")]) == Decimal("100.00")


def test_total_returns_decimal():
    assert isinstance(total_shares([1, 2, 3]), Decimal)


# ---------------------------------------------------------------------------
# validate_does_not_exceed_100
# ---------------------------------------------------------------------------


def test_exactly_100_is_ok():
    validate_does_not_exceed_100([Decimal("100.00")])


def test_less_than_100_is_ok():
    validate_does_not_exceed_100([Decimal("30.00")])
    validate_does_not_exceed_100([])


def test_more_than_100_raises():
    with pytest.raises(BeneficiaryError) as exc:
        validate_does_not_exceed_100([Decimal("60.00"), Decimal("50.00")])
    assert exc.value.code == "beneficiary_shares_exceed_100"


def test_just_over_100_raises():
    with pytest.raises(BeneficiaryError):
        validate_does_not_exceed_100([Decimal("99.99"), Decimal("0.02")])


# ---------------------------------------------------------------------------
# validate_sums_to_100
# ---------------------------------------------------------------------------


def test_sums_to_100_ok():
    validate_sums_to_100([Decimal("70.00"), Decimal("30.00")])


def test_sums_to_99_raises():
    with pytest.raises(BeneficiaryError) as exc:
        validate_sums_to_100([Decimal("99.00")])
    assert exc.value.code == "beneficiary_shares_not_100"


def test_sums_to_101_raises():
    with pytest.raises(BeneficiaryError):
        validate_sums_to_100([Decimal("101.00")])


def test_sums_to_zero_raises():
    with pytest.raises(BeneficiaryError):
        validate_sums_to_100([])
