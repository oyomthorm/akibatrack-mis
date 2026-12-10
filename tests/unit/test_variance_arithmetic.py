"""Unit tests for variance arithmetic (ADR-0027 §D1).

Every expected value is hand-computed. `compute_expected` and
`compute_variance` are the two functions the exit criterion
depends on.
"""

from decimal import Decimal

import pytest

from app.tenants.cash.services import session_service as svc
from app.tenants.cash.services.movement_service import CashError


class TestComputeExpected:
    def test_no_movements(self):
        assert svc.compute_expected(
            opening_amount=Decimal("500000"),
            total_in=Decimal("0"),
            total_out=Decimal("0"),
        ) == Decimal("500000.00")

    def test_deposits_and_withdrawals(self):
        # 500,000 open + 300,000 in - 150,000 out = 650,000
        assert svc.compute_expected(
            opening_amount=Decimal("500000"),
            total_in=Decimal("300000"),
            total_out=Decimal("150000"),
        ) == Decimal("650000.00")

    def test_only_ins(self):
        assert svc.compute_expected(
            opening_amount=Decimal("100"),
            total_in=Decimal("50"),
            total_out=Decimal("0"),
        ) == Decimal("150.00")

    def test_only_outs(self):
        assert svc.compute_expected(
            opening_amount=Decimal("100"),
            total_in=Decimal("0"),
            total_out=Decimal("30"),
        ) == Decimal("70.00")


class TestComputeVariance:
    def test_zero(self):
        assert svc.compute_variance(
            closing_amount=Decimal("500000"),
            expected=Decimal("500000"),
        ) == Decimal("0.00")

    def test_short(self):
        # 500,000 counted against 500,500 expected = -500
        assert svc.compute_variance(
            closing_amount=Decimal("500000"),
            expected=Decimal("500500"),
        ) == Decimal("-500.00")

    def test_over(self):
        assert svc.compute_variance(
            closing_amount=Decimal("501000"),
            expected=Decimal("500000"),
        ) == Decimal("1000.00")

    def test_quantized_to_cent(self):
        # Values with sub-cent precision get rounded.
        assert svc.compute_variance(
            closing_amount=Decimal("500000.005"),
            expected=Decimal("500000"),
        ) == Decimal("0.01")


class TestIsWithinTolerance:
    @pytest.mark.parametrize(
        "variance,tol,expected",
        [
            (Decimal("0"), 1000, True),
            (Decimal("500"), 1000, True),
            (Decimal("-500"), 1000, True),
            (Decimal("1000"), 1000, True),  # inclusive
            (Decimal("-1000"), 1000, True),
            (Decimal("1000.01"), 1000, False),
            (Decimal("2000"), 1000, False),
            (Decimal("-2000"), 1000, False),
            (Decimal("0"), 0, True),
            (Decimal("0.01"), 0, False),
        ],
    )
    def test_cases(self, variance, tol, expected):
        assert svc.is_within_tolerance(variance, tol) is expected


class TestDenominationsTotal:
    def test_empty(self):
        assert svc.denominations_total({}) == Decimal("0.00")

    def test_integer_keys(self):
        assert svc.denominations_total(
            {
                50000: 10,
                20000: 5,
                1000: 3,
            }
        ) == Decimal("603000.00")

    def test_string_keys(self):
        # JSONB round-trips integers as strings.
        assert svc.denominations_total(
            {
                "50000": 10,
                "20000": 5,
            }
        ) == Decimal("600000.00")

    def test_zero_count(self):
        assert svc.denominations_total({"50000": 0}) == Decimal("0.00")

    def test_rejects_negative_count(self):
        with pytest.raises(CashError, match="out of range"):
            svc.denominations_total({"50000": -1})

    def test_rejects_non_numeric(self):
        with pytest.raises(CashError):
            svc.denominations_total({"foo": 1})


class TestValidateDenominations:
    def test_accepts_known(self):
        svc.validate_denominations({50000: 1, 20000: 2, 100: 3})

    def test_rejects_unknown(self):
        with pytest.raises(CashError, match="not a UGX denomination"):
            svc.validate_denominations({12345: 1})

    def test_rejects_non_integer(self):
        with pytest.raises(CashError, match="non-integer"):
            svc.validate_denominations({"foo": 1})

    def test_empty_is_fine(self):
        svc.validate_denominations({})


class TestCashError:
    def test_code_attribute(self):
        err = CashError("some_code", "long form")
        assert err.code == "some_code"
        assert "long form" in str(err)

    def test_code_as_message(self):
        err = CashError("only_code")
        assert err.code == "only_code"
        assert "only_code" in str(err)
