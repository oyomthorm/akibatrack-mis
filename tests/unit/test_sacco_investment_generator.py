"""Unit tests for the sacco.investment generator (Form 2).

Pure tests: build_investment_body and reconcile are exercised with
minimal Form 5 body dicts. No DB. Integration tests live in
tests/integration/test_sacco_investment_pipeline.py.
"""

from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_investment import (
    _LAND_TO_ASSETS_MAX_PCT,
    _NON_GOVT_MAX_PCT,
    _ratio,
    build_investment_body,
    reconcile,
)
from app.tenants.regulatory.service import RegulatoryError


def _bs_body(overrides=None):
    """Minimal Form 5 body with sensible defaults; overrides applied.

    Callers pass a dict positional (not **kwargs) so the base set
    stays complete even when only one or two fields are overridden.
    """
    base = {
        "total_assets": "0.00",
        "7_saving_deposits": "0.00",
        "8_short_term_deposits": "0.00",
        "11_share_capital": "0.00",
        "13.1_prior_year_retained": "0.00",
        "13.2_current_year_surplus": "0.00",
        "6.2_property_equipment": "0.00",
    }
    if overrides:
        base.update(overrides)
    return base


# --------------------------------------------------------------- empty


class TestEmpty:
    def test_empty_produces_zero_amounts(self):
        body = build_investment_body(_bs_body())
        for key in (
            "1.1_core_capital",
            "1.2_total_assets",
            "1.3_total_deposits",
            "1.4_non_earning_assets",
            "1.5_financial_assets",
            "1.6_land_and_building",
        ):
            assert body[key] == "0.00", key

    def test_empty_produces_none_ratios(self):
        body = build_investment_body(_bs_body())
        # Both denominators are zero -> ratios are None
        assert body["2.1_land_to_assets_pct"] == "None"
        assert body["3.0_financial_to_core_pct"] == "None"
        assert body["3.2_excess_deficit_pct"] == "None"

    def test_thresholds_always_present(self):
        body = build_investment_body(_bs_body())
        assert body["2.1_max_pct"] == "15.00"
        assert body["3.1_max_non_govt_pct"] == "40.00"


# --------------------------------------------------------------- core capital


class TestCoreCapital:
    def test_share_capital_only(self):
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "500",
                    "total_assets": "500",
                }
            )
        )
        assert body["1.1_core_capital"] == "500.00"

    def test_retained_earnings_added(self):
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "500",
                    "13.1_prior_year_retained": "200",
                }
            )
        )
        assert body["1.1_core_capital"] == "700.00"

    def test_current_surplus_50pct_haircut(self):
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "500",
                    "13.2_current_year_surplus": "100",
                }
            )
        )
        # 500 + 0 + 50% of 100 = 550
        assert body["1.1_core_capital"] == "550.00"

    def test_full_composition(self):
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.1_prior_year_retained": "300",
                    "13.2_current_year_surplus": "200",
                }
            )
        )
        # 1000 + 300 + 100 = 1400
        assert body["1.1_core_capital"] == "1400.00"


# --------------------------------------------------------------- deposits


class TestDeposits:
    def test_savings_only(self):
        body = build_investment_body(
            _bs_body(
                {
                    "7_saving_deposits": "1000",
                }
            )
        )
        assert body["1.3_total_deposits"] == "1000.00"

    def test_savings_plus_short_term(self):
        body = build_investment_body(
            _bs_body(
                {
                    "7_saving_deposits": "1000",
                    "8_short_term_deposits": "300",
                }
            )
        )
        assert body["1.3_total_deposits"] == "1300.00"


# --------------------------------------------------------------- non-earning


class TestNonEarningAssets:
    def test_fixed_assets_into_1_4_and_1_6(self):
        body = build_investment_body(
            _bs_body(
                {
                    "6.2_property_equipment": "500",
                }
            )
        )
        assert body["1.4_non_earning_assets"] == "500.00"
        assert body["1.6_land_and_building"] == "500.00"


# --------------------------------------------------------------- ratios


class TestLandRatio:
    def test_land_ratio_computed(self):
        body = build_investment_body(
            _bs_body(
                {
                    "6.2_property_equipment": "150",
                    "total_assets": "1000",
                }
            )
        )
        assert body["2.1_land_to_assets_pct"] == "15.00"

    def test_land_ratio_low(self):
        body = build_investment_body(
            _bs_body(
                {
                    "6.2_property_equipment": "50",
                    "total_assets": "1000",
                }
            )
        )
        assert body["2.1_land_to_assets_pct"] == "5.00"


class TestFinancialRatio:
    def test_financial_ratio_zero_numerator(self):
        # financial_assets is always 0 in our chart
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "500",
                    "total_assets": "1000",
                }
            )
        )
        assert body["3.0_financial_to_core_pct"] == "0.00"
        # excess = 0 - 40 = -40
        assert body["3.2_excess_deficit_pct"] == "-40.00"


# --------------------------------------------------------------- _ratio helper


class TestRatioHelper:
    def test_ratio_with_zero_denominator(self):
        assert _ratio(Decimal("100"), Decimal("0")) is None

    def test_ratio_rounds_half_up(self):
        # 100 / 3 * 100 = 3333.333...
        r = _ratio(Decimal("100"), Decimal("3"))
        assert r == Decimal("3333.33")

    def test_ratio_zero_numerator(self):
        r = _ratio(Decimal("0"), Decimal("500"))
        assert r == Decimal("0.00")


# --------------------------------------------------------------- reconcile


class TestReconcile:
    def test_reconcile_happy_path(self):
        bs = _bs_body(
            {
                "total_assets": "1000",
                "7_saving_deposits": "500",
                "8_short_term_deposits": "200",
                "11_share_capital": "300",
            }
        )
        inv = build_investment_body(bs)
        reconcile(bs, inv)  # no exception

    def test_reconcile_assets_mismatch_raises(self):
        bs = _bs_body({"total_assets": "1000"})
        inv = build_investment_body(bs)
        inv["1.2_total_assets"] = "9999.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile(bs, inv)
        assert exc.value.code == "form2_assets_mismatch"

    def test_reconcile_deposits_mismatch_raises(self):
        bs = _bs_body(
            {
                "total_assets": "1000",
                "7_saving_deposits": "500",
                "8_short_term_deposits": "200",
            }
        )
        inv = build_investment_body(bs)
        inv["1.3_total_deposits"] = "9999.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile(bs, inv)
        assert exc.value.code == "form2_deposits_mismatch"


# --------------------------------------------------------------- thresholds


class TestThresholds:
    def test_land_threshold_constant(self):
        assert Decimal("15.00") == _LAND_TO_ASSETS_MAX_PCT

    def test_non_govt_threshold_is_40_not_10(self):
        # A10: Reg. 50(4) says 40%; printed form says 10%. We use 40.
        assert Decimal("40.00") == _NON_GOVT_MAX_PCT
        body = build_investment_body(_bs_body())
        assert body["3.1_max_non_govt_pct"] == "40.00"


# --------------------------------------------------------------- rounding


class TestRounding:
    def test_surplus_haircut_rounds_half_up(self):
        body = build_investment_body(
            _bs_body(
                {
                    "11_share_capital": "0",
                    "13.2_current_year_surplus": "10.01",
                }
            )
        )
        # 10.01 * 0.5 = 5.005 -> rounds to 5.01
        assert body["1.1_core_capital"] == "5.01"
