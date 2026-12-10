"""Unit tests for the transaction service's pure validation."""

from decimal import Decimal

import pytest

from app.tenants.savings.services.transaction_service import (
    TransactionError,
    _validate_amount,
)


class TestValidateAmount:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("100", Decimal("100.00")),
            ("0.01", Decimal("0.01")),
            (100, Decimal("100.00")),
            (Decimal("1.5"), Decimal("1.50")),
            ("100.005", Decimal("100.01")),  # rounds half-up at 2 dp
        ],
    )
    def test_accepts(self, raw, expected):
        assert _validate_amount(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            None,
            "",
            "abc",
            "  ",
            True,
            False,
            "NaN",
            "Infinity",
            "-Infinity",
            0,
            "0",
            "-1",
            "-0.01",
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(TransactionError):
            _validate_amount(raw)
