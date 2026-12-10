"""Unit tests for ``dividend_service.allocate_amounts``.

The function is pure and has no dependencies; every test here is a
direct call. The split uses the largest-remainder (Hamilton) method,
so the invariant under test is: the returned amounts sum *exactly*
to the input total, with no suspense account needed.

Cases exercised:

  * three equal holders, exact split with a residual cent
  * uneven holdings, a single residual cent to the highest remainder
  * many equal holders, a multi-cent residual
  * the degenerate 0.01 case (two equal holders, one cent)
  * zero and negative totals refused
  * empty and all-zero holdings refused
  * input order preserved (zero-holding accounts dropped)
  * tie-break: shares desc, then account_id asc
  * sum invariant across a parametrised set of real-world shapes
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.tenants.shares.services.dividend_service import (
    DividendError,
    allocate_amounts,
)

# ---------------------------------------------------------------------------
# Happy path — residuals distributed
# ---------------------------------------------------------------------------


def test_three_equal_holders_100():
    result = allocate_amounts(
        total_amount=Decimal("100.00"),
        holdings=[(1, 1), (2, 1), (3, 1)],
    )
    assert [a for a, _ in result] == [1, 2, 3]
    assert result[0][1] == Decimal("33.34")
    assert result[1][1] == Decimal("33.33")
    assert result[2][1] == Decimal("33.33")
    assert sum(a for _, a in result) == Decimal("100.00")


def test_uneven_holdings_highest_remainder_gets_the_cent():
    # 1 : 2 : 3 shares, total 100.00.
    #   exact:  16.6666..., 33.3333..., 50.0000
    #   floor:  16.66, 33.33, 50.00  (sum 99.99, residual 0.01)
    #   remainders: 0.0066..., 0.0033..., 0.0000
    #   → account 1 gets the extra cent.
    result = allocate_amounts(
        total_amount=Decimal("100.00"),
        holdings=[(1, 1), (2, 2), (3, 3)],
    )
    by_id = dict(result)
    assert by_id[1] == Decimal("16.67")
    assert by_id[2] == Decimal("33.33")
    assert by_id[3] == Decimal("50.00")
    assert sum(by_id.values()) == Decimal("100.00")


def test_seven_equal_holders_five_cents_residual():
    # 7 equal holders, total 1000.00.
    #   floor 142.85 each (sum 999.95, residual 0.05 → five cents).
    #   All remainders equal → first five by id.
    result = allocate_amounts(
        total_amount=Decimal("1000.00"),
        holdings=[(i, 1) for i in range(1, 8)],
    )
    amounts = [a for _, a in result]
    assert sum(amounts) == Decimal("1000.00")
    assert amounts.count(Decimal("142.86")) == 5
    assert amounts.count(Decimal("142.85")) == 2
    # The first five by id carry the extra cent.
    assert amounts[:5] == [Decimal("142.86")] * 5
    assert amounts[5:] == [Decimal("142.85")] * 2


def test_one_cent_two_equal_holders():
    result = allocate_amounts(
        total_amount=Decimal("0.01"),
        holdings=[(1, 1), (2, 1)],
    )
    amounts = sorted(a for _, a in result)
    assert amounts == [Decimal("0.00"), Decimal("0.01")]
    assert sum(amounts) == Decimal("0.01")


def test_single_holder_gets_the_whole_amount():
    result = allocate_amounts(
        total_amount=Decimal("99.99"),
        holdings=[(42, 7)],
    )
    assert result == [(42, Decimal("99.99"))]


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_zero_total_refused():
    with pytest.raises(DividendError) as ei:
        allocate_amounts(
            total_amount=Decimal("0"),
            holdings=[(1, 1)],
        )
    assert ei.value.code == "invalid_amount"


def test_negative_total_refused():
    with pytest.raises(DividendError) as ei:
        allocate_amounts(
            total_amount=Decimal("-1.00"),
            holdings=[(1, 1)],
        )
    assert ei.value.code == "invalid_amount"


def test_empty_holdings_refused():
    with pytest.raises(DividendError) as ei:
        allocate_amounts(
            total_amount=Decimal("100.00"),
            holdings=[],
        )
    assert ei.value.code == "no_eligible_holders"


def test_all_zero_holdings_refused():
    with pytest.raises(DividendError) as ei:
        allocate_amounts(
            total_amount=Decimal("100.00"),
            holdings=[(1, 0), (2, 0), (3, 0)],
        )
    assert ei.value.code == "no_eligible_holders"


# ---------------------------------------------------------------------------
# Shape and order
# ---------------------------------------------------------------------------


def test_zero_holdings_dropped_but_positive_order_preserved():
    result = allocate_amounts(
        total_amount=Decimal("100.00"),
        holdings=[(1, 0), (2, 1), (3, 1)],
    )
    assert [a for a, _ in result] == [2, 3]


def test_input_order_preserved():
    result = allocate_amounts(
        total_amount=Decimal("100.00"),
        holdings=[(5, 1), (3, 1), (9, 1)],
    )
    assert [a for a, _ in result] == [5, 3, 9]


def test_tie_break_by_account_id_ascending_when_shares_and_remainder_tie():
    # Three equal holders, four cents, one cent residual.
    # Every account has the same remainder; the smallest account_id
    # gets the extra cent.
    result = allocate_amounts(
        total_amount=Decimal("0.04"),
        holdings=[(7, 1), (3, 1), (5, 1)],
    )
    by_id = dict(result)
    assert by_id[3] == Decimal("0.02")
    assert by_id[5] == Decimal("0.01")
    assert by_id[7] == Decimal("0.01")


# ---------------------------------------------------------------------------
# Sum invariant — the property that makes the GL entry balance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "total,holdings",
    [
        (Decimal("0.01"), [(1, 1), (2, 1), (3, 1)]),
        (Decimal("0.02"), [(1, 1), (2, 1), (3, 1)]),
        (Decimal("0.03"), [(1, 1), (2, 1), (3, 1)]),
        (Decimal("0.04"), [(1, 1), (2, 1), (3, 1)]),
        (Decimal("100.00"), [(1, 1), (2, 1), (3, 1)]),
        (Decimal("1000.00"), [(i, 1) for i in range(1, 8)]),
        (Decimal("123.45"), [(1, 3), (2, 7), (3, 11), (4, 2)]),
        (Decimal("9999.99"), [(i, i) for i in range(1, 20)]),
        (Decimal("1000000.00"), [(i, 1 + (i % 3)) for i in range(1, 101)]),
    ],
)
def test_sum_of_allocations_equals_total(total, holdings):
    result = allocate_amounts(total_amount=total, holdings=holdings)
    assert sum((a for _, a in result), Decimal("0")) == total


def test_total_accepts_int_and_string():
    r_int = allocate_amounts(
        total_amount=100,
        holdings=[(1, 1)],
    )
    r_str = allocate_amounts(
        total_amount="100.00",
        holdings=[(1, 1)],
    )
    r_dec = allocate_amounts(
        total_amount=Decimal("100.00"),
        holdings=[(1, 1)],
    )
    assert r_int[0][1] == r_str[0][1] == r_dec[0][1] == Decimal("100.00")
