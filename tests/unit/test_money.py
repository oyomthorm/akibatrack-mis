"""Unit tests for app.core.utils.money."""

from decimal import Decimal

from app.core.utils.money import sum_money, to_money


def test_to_money_from_int():
    assert to_money(1000) == Decimal("1000.00")


def test_to_money_from_float():
    # floats have imprecise decimals; to_money should quantize
    assert to_money(1000.5) == Decimal("1000.50")


def test_to_money_rounds_half_up():
    # 0.125 must round to 0.13 (not banker's round 0.12)
    assert to_money(Decimal("0.125")) == Decimal("0.13")
    assert to_money(Decimal("0.135")) == Decimal("0.14")


def test_to_money_none_is_zero():
    assert to_money(None) == Decimal("0.00")


def test_to_money_string():
    assert to_money("123.456") == Decimal("123.46")


def test_sum_money_handles_mixed_types():
    total = sum_money([1, 2.5, "3.75", Decimal("4.00")])
    assert total == Decimal("11.25")


def test_sum_money_empty():
    assert sum_money([]) == Decimal("0.00")


def test_sum_money_ignores_none():
    assert sum_money([1, None, 2]) == Decimal("3.00")
