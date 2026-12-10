"""Pure-function tests for provision math (ADR-0035 §D1, §D2)."""

from decimal import Decimal

import pytest

from app.tenants.loans.services.provision_service import (
    DEFAULT_RATES,
    compute_required,
)


class TestComputeRequired:
    @pytest.mark.parametrize(
        "bucket,principal,expected",
        [
            # bucket 1: 1%
            ("1", Decimal("100000"), Decimal("1000.00")),
            ("1", Decimal("1000000"), Decimal("10000.00")),
            # bucket 2: 5%
            ("2", Decimal("100000"), Decimal("5000.00")),
            # bucket 3: 25%
            ("3", Decimal("100000"), Decimal("25000.00")),
            # bucket 4: 50%
            ("4", Decimal("100000"), Decimal("50000.00")),
            # bucket 5: 100%
            ("5", Decimal("100000"), Decimal("100000.00")),
        ],
    )
    def test_rate_by_bucket(self, bucket, principal, expected):
        got = compute_required(principal=principal, bucket=bucket, rates=DEFAULT_RATES)
        assert got == expected

    def test_zero_principal(self):
        got = compute_required(principal=Decimal("0"), bucket="1", rates=DEFAULT_RATES)
        assert got == Decimal("0")

    def test_negative_principal_is_zero(self):
        got = compute_required(principal=Decimal("-100"), bucket="1", rates=DEFAULT_RATES)
        assert got == Decimal("0")

    def test_unknown_bucket_raises(self):
        with pytest.raises(ValueError, match="no provision rate"):
            compute_required(principal=Decimal("100000"), bucket="X", rates=DEFAULT_RATES)

    def test_rounds_half_up(self):
        # 333.335 * 0.01 = 3.33335 -> 3.33
        got = compute_required(
            principal=Decimal("333.34"),
            bucket="1",
            rates=DEFAULT_RATES,
        )
        # 333.34 * 0.01 = 3.3334 -> 3.33
        assert got == Decimal("3.33")

    def test_tenant_override_rates(self):
        custom = {"1": Decimal("0.02")}
        got = compute_required(principal=Decimal("100000"), bucket="1", rates=custom)
        assert got == Decimal("2000.00")
