"""Unit tests for the savings product service.

These exercise the pure validation surface. Anything that needs a live
product row belongs in ``tests/integration/test_savings_products.py``.
"""

from datetime import date, datetime

import pytest

from app.tenants.savings.services import product_service
from app.tenants.savings.services.product_service import ProductError

# --- normalise_code -------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("regular", "regular"),
        ("Regular", "regular"),
        ("  FIXED-DEPOSIT  ", "fixed_deposit"),
        ("junior savings", "junior_savings"),
        ("t_2024", "t_2024"),
    ],
)
def test_normalise_code_accepts(raw, expected):
    assert product_service.normalise_code(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "9regular",
        "reg ular!",
        "a" * 21,
        None,
        7,
    ],
)
def test_normalise_code_rejects(raw):
    with pytest.raises(ProductError):
        product_service.normalise_code(raw)


# --- create_product (validation only) ------------------------------------


def test_create_product_rejects_unknown_interest_method(app):
    with pytest.raises(ProductError, match="interest_method"):
        product_service.create_product(
            code="t_x",
            name="X",
            interest_method="magic",
        )


def test_create_product_rejects_negative_minimum_balance(app):
    with pytest.raises(ProductError, match="minimum_balance"):
        product_service.create_product(
            code="t_x",
            name="X",
            minimum_balance="-1",
        )


def test_create_product_rejects_negative_monthly_fee(app):
    with pytest.raises(ProductError, match="monthly_fee"):
        product_service.create_product(
            code="t_x",
            name="X",
            monthly_fee="-0.01",
        )


def test_create_product_rejects_bool_amount(app):
    with pytest.raises(ProductError, match="minimum_balance"):
        product_service.create_product(
            code="t_x",
            name="X",
            minimum_balance=True,
        )


def test_create_product_rejects_zero_term_months(app):
    with pytest.raises(ProductError, match="term_months"):
        product_service.create_product(
            code="t_x",
            name="X",
            term_months=0,
        )


def test_create_product_rejects_negative_term_months(app):
    with pytest.raises(ProductError, match="term_months"):
        product_service.create_product(
            code="t_x",
            name="X",
            term_months=-3,
        )


def test_create_product_rejects_non_int_term_months(app):
    with pytest.raises(ProductError, match="term_months"):
        product_service.create_product(
            code="t_x",
            name="X",
            term_months="12",
        )


def test_create_product_rejects_negative_rate(app):
    with pytest.raises(ProductError, match="interest_rate"):
        product_service.create_product(
            code="t_x",
            name="X",
            interest_rate="-0.5",
        )


def test_create_product_rejects_rate_above_column(app):
    # NUMERIC(5,2) tops out at 999.99.
    with pytest.raises(ProductError, match="interest_rate"):
        product_service.create_product(
            code="t_x",
            name="X",
            interest_rate="1000",
        )


def test_create_product_rejects_non_string_description(app):
    with pytest.raises(ProductError, match="description"):
        product_service.create_product(
            code="t_x",
            name="X",
            description=42,
        )


# --- update_product (validation only) ------------------------------------


def test_update_product_rejects_unknown_field(app):
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, favourite_colour="green")


def test_update_product_rejects_code_change(app):
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, code="new-code")


def test_update_product_rejects_interest_rate_change(app):
    # The rate cache moves only through set_rate().
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, interest_rate="9.99")


# --- set_rate (validation only) ------------------------------------------


def test_set_rate_rejects_negative_rate(app):
    with pytest.raises(ProductError, match="annual_rate"):
        product_service.set_rate(1, annual_rate="-0.5", effective_from=date.today())


def test_set_rate_rejects_rate_above_column(app):
    with pytest.raises(ProductError, match="annual_rate"):
        product_service.set_rate(1, annual_rate="1000", effective_from=date.today())


def test_set_rate_rejects_datetime_effective_from(app):
    with pytest.raises(ProductError, match="effective_from"):
        product_service.set_rate(1, annual_rate="0.05", effective_from=datetime.now())
