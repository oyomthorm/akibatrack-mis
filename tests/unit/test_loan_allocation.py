"""Pure allocation function (ADR-0033 §D8). No DB, no fixtures."""

from decimal import Decimal

import pytest

from app.tenants.loans.services.allocation import allocate

D = Decimal


def test_exact_clears_all_tiers():
    p, i, pr, c = allocate(
        amount=D("1000"),
        balance_penalty=D("200"),
        balance_interest=D("300"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("200"), D("300"), D("500"), D("0"))


def test_partial_clears_penalty_only():
    p, i, pr, c = allocate(
        amount=D("100"),
        balance_penalty=D("150"),
        balance_interest=D("300"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("100"), D("0"), D("0"), D("0"))


def test_partial_clears_penalty_and_interest():
    p, i, pr, c = allocate(
        amount=D("400"),
        balance_penalty=D("150"),
        balance_interest=D("300"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("150"), D("250"), D("0"), D("0"))


def test_overpayment_creates_credit():
    p, i, pr, c = allocate(
        amount=D("1500"),
        balance_penalty=D("200"),
        balance_interest=D("300"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("200"), D("300"), D("500"), D("500"))


def test_zero_penalty_loan():
    p, i, pr, c = allocate(
        amount=D("300"),
        balance_penalty=D("0"),
        balance_interest=D("200"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("0"), D("200"), D("100"), D("0"))


def test_zero_interest_loan():
    p, i, pr, c = allocate(
        amount=D("300"),
        balance_penalty=D("100"),
        balance_interest=D("0"),
        balance_principal=D("500"),
    )
    assert (p, i, pr, c) == (D("100"), D("0"), D("200"), D("0"))


def test_zero_principal_loan():
    p, i, pr, c = allocate(
        amount=D("100"),
        balance_penalty=D("100"),
        balance_interest=D("100"),
        balance_principal=D("0"),
    )
    assert (p, i, pr, c) == (D("100"), D("0"), D("0"), D("0"))


def test_amount_must_be_positive():
    with pytest.raises(ValueError):
        allocate(
            amount=D("0"),
            balance_penalty=D("1"),
            balance_interest=D("1"),
            balance_principal=D("1"),
        )
    with pytest.raises(ValueError):
        allocate(
            amount=D("-10"),
            balance_penalty=D("1"),
            balance_interest=D("1"),
            balance_principal=D("1"),
        )


def test_invariant_holds_across_grid():
    """Every allocation sums to the input amount."""
    for amount in (D("1"), D("99.99"), D("1000"), D("1000000.55")):
        for bp in (D("0"), D("50"), D("10000")):
            for bi in (D("0"), D("50"), D("10000")):
                for bpr in (D("0"), D("50"), D("10000")):
                    p, i, pr, c = allocate(
                        amount=amount,
                        balance_penalty=bp,
                        balance_interest=bi,
                        balance_principal=bpr,
                    )
                    assert p + i + pr + c == amount


def test_returns_decimal_not_float():
    result = allocate(
        amount=D("100.00"),
        balance_penalty=D("0"),
        balance_interest=D("0"),
        balance_principal=D("100.00"),
    )
    for v in result:
        assert isinstance(v, Decimal)
