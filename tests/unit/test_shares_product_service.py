"""Unit tests for the share product service's pure validation."""

from decimal import Decimal

import pytest

from app.tenants.shares.services import product_service
from app.tenants.shares.services.product_service import ProductError


class TestNormaliseCode:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("ORDINARY", "ordinary"),
            ("  Founder-Shares  ", "founder_shares"),
            ("a_b_c", "a_b_c"),
        ],
    )
    def test_accepts(self, raw, expected):
        assert product_service.normalise_code(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "   ",
            "9x",
            "a" * 21,
            "has!bang",
            None,
            7,
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(ProductError):
            product_service.normalise_code(raw)


def test_create_product_rejects_zero_par_value(app):
    with pytest.raises(ProductError, match="par_value"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="0",
        )


def test_create_product_rejects_negative_par_value(app):
    with pytest.raises(ProductError, match="par_value"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="-1",
        )


def test_create_product_rejects_non_numeric_par_value(app):
    with pytest.raises(ProductError, match="par_value"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="abc",
        )


def test_create_product_rejects_bool_par_value(app):
    with pytest.raises(ProductError, match="par_value"):
        product_service.create_product(
            code="x",
            name="X",
            par_value=True,
        )


def test_create_product_rejects_negative_minimum_shares(app):
    with pytest.raises(ProductError, match="minimum_shares"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="10",
            minimum_shares=-1,
        )


def test_create_product_rejects_float_minimum_shares(app):
    with pytest.raises(ProductError, match="minimum_shares"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="10",
            minimum_shares=1.5,
        )


def test_create_product_rejects_bool_minimum_shares(app):
    with pytest.raises(ProductError, match="minimum_shares"):
        product_service.create_product(
            code="x",
            name="X",
            par_value="10",
            minimum_shares=True,
        )


def test_create_product_rejects_empty_name(app):
    with pytest.raises(ProductError, match="name"):
        product_service.create_product(
            code="x",
            name="  ",
            par_value="10",
        )


def test_update_product_rejects_par_value_change(app):
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, par_value="999")


def test_update_product_rejects_code_change(app):
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, code="new_code")


def test_update_product_rejects_unknown_field(app):
    with pytest.raises(ProductError, match="unknown or immutable"):
        product_service.update_product(1, favourite_colour="green")
