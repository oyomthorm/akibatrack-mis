"""Unit tests for the sacco.capital_adequacy generator (Form 3).

Pure tests: build_capital_adequacy_body and reconcile are exercised
with minimal Form 5 body dicts. No DB. Integration tests live in
tests/integration/test_sacco_capital_adequacy_pipeline.py.
"""

from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_capital_adequacy import (
    _CURRENT_SURPLUS_HAIRCUT,
    _MIN_CORE_CAPITAL_TO_ASSETS_PCT,
    build_capital_adequacy_body,
    reconcile,
)
from app.tenants.regulatory.service import RegulatoryError


def _bs_body(overrides=None):
    """Minimal Form 5 body with sensible defaults; positional dict overrides."""
    base = {
        "total_assets": "0.00",
        "1.1_cash_in_hand": "0.00",
        "1.2_cash_at_bank": "0.00",
        "4_net_loan_portfolio": "0.00",
        "6.2_property_equipment": "0.00",
        "7_saving_deposits": "0.00",
        "8_short_term_deposits": "0.00",
        "11_share_capital": "0.00",
        "13.1_prior_year_retained": "0.00",
        "13.2_current_year_surplus": "0.00",
    }
    if overrides:
        base.update(overrides)
    return base


# --------------------------------------------------------------- empty


class TestEmpty:
    def test_empty_produces_zero_body(self):
        body = build_capital_adequacy_body(_bs_body())
        for key in (
            "1.1.1_share_capital",
            "1.1.3_retained_earnings",
            "1.1.4_current_surplus_50pct",
            "1.1.8_subtotal",
            "1.1.12_core_capital",
            "1.1.13_institutional_capital",
            "2.8_total",
            "4.3_total_assets",
            "4.4_minimum_core_capital",
            "4.5_total_deposit_liabilities",
        ):
            assert body[key] == "0.00", key
        assert body["4.6_core_capital_to_assets_pct"] == "None"
        assert body["4.7_min_core_capital_to_assets_pct"] == "10.00"


# --------------------------------------------------------------- capital


class TestCapitalComponents:
    def test_share_only(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "total_assets": "1000",
                }
            )
        )
        assert body["1.1.1_share_capital"] == "1000.00"
        assert body["1.1.8_subtotal"] == "1000.00"
        assert body["1.1.12_core_capital"] == "1000.00"

    def test_retained_earnings_added(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.1_prior_year_retained": "200",
                }
            )
        )
        assert body["1.1.3_retained_earnings"] == "200.00"
        assert body["1.1.12_core_capital"] == "1200.00"

    def test_current_surplus_haircut_50(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.2_current_year_surplus": "400",
                }
            )
        )
        # Only 50% of 400 = 200 credited to capital
        assert body["1.1.4_current_surplus_50pct"] == "200.00"
        assert body["1.1.12_core_capital"] == "1200.00"

    def test_full_composition(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.1_prior_year_retained": "300",
                    "13.2_current_year_surplus": "200",
                }
            )
        )
        # 1000 + 300 + 50%*200 = 1000+300+100 = 1400
        assert body["1.1.8_subtotal"] == "1400.00"
        assert body["1.1.12_core_capital"] == "1400.00"


# --------------------------------------------------------------- subtotal / deductions


class TestSubtotalAndDeductions:
    def test_subtotal_no_deductions(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.1_prior_year_retained": "200",
                }
            )
        )
        assert body["1.1.11_total_deductions"] == "0.00"
        assert body["1.1.8_subtotal"] == body["1.1.12_core_capital"]

    def test_deductions_are_zero_in_current_chart(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                }
            )
        )
        assert body["1.1.9_investments_subsidiaries"] == "0.00"
        assert body["1.1.10_other_deductions"] == "0.00"


# --------------------------------------------------------------- institutional


class TestInstitutionalCapital:
    def test_institutional_equals_core_minus_share(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                    "13.1_prior_year_retained": "300",
                }
            )
        )
        # Institutional = core - share = 1300 - 1000 = 300
        assert body["1.1.13_institutional_capital"] == "300.00"


# --------------------------------------------------------------- balance sheet assets


class TestBalanceSheetAssets:
    def test_cash_sums(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "1.1_cash_in_hand": "1000",
                    "1.2_cash_at_bank": "500",
                }
            )
        )
        assert body["2.1_cash"] == "1500.00"

    def test_loans_net_from_form5(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "4_net_loan_portfolio": "8000",
                }
            )
        )
        assert body["2.4_loans_advances"] == "8000.00"

    def test_total_assets_sums(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "1.1_cash_in_hand": "1500",
                    "4_net_loan_portfolio": "8000",
                    "6.2_property_equipment": "500",
                }
            )
        )
        # 1500 + 0 + 0 + 8000 + 0 + 500 + 0 = 10000
        assert body["2.8_total"] == "10000.00"
        assert body["4.3_total_assets"] == "10000.00"


# --------------------------------------------------------------- ratio


class TestCapitalRatio:
    def test_ratio_computed(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1500",
                    "total_assets": "10000",
                    "1.1_cash_in_hand": "10000",
                }
            )
        )
        # Core 1500 / assets 10000 * 100 = 15.00%
        assert body["4.6_core_capital_to_assets_pct"] == "15.00"

    def test_ratio_undefined_if_zero_assets(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1000",
                }
            )
        )
        assert body["4.6_core_capital_to_assets_pct"] == "None"

    def test_ratio_above_and_below_threshold(self):
        # Above 10%
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "1500",
                    "1.1_cash_in_hand": "10000",
                    "total_assets": "10000",
                }
            )
        )
        assert body["4.6_core_capital_to_assets_pct"] == "15.00"
        # Below 10%
        body2 = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "500",
                    "1.1_cash_in_hand": "10000",
                    "total_assets": "10000",
                }
            )
        )
        assert body2["4.6_core_capital_to_assets_pct"] == "5.00"


# --------------------------------------------------------------- minimum core


class TestMinimumCore:
    def test_minimum_computed_from_total_assets(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "1.1_cash_in_hand": "10000",
                    "total_assets": "10000",
                }
            )
        )
        # 10% of 10000 = 1000
        assert body["4.4_minimum_core_capital"] == "1000.00"

    def test_threshold_constant_is_10_pct(self):
        assert Decimal("10.00") == _MIN_CORE_CAPITAL_TO_ASSETS_PCT
        body = build_capital_adequacy_body(_bs_body())
        assert body["4.7_min_core_capital_to_assets_pct"] == "10.00"


# --------------------------------------------------------------- reconcile


class TestReconcile:
    def test_reconcile_happy_path(self):
        bs = _bs_body(
            {
                "total_assets": "1000",
                "1.1_cash_in_hand": "1000",
                "11_share_capital": "500",
                "13.1_prior_year_retained": "200",
            }
        )
        body = build_capital_adequacy_body(bs)
        reconcile(bs, body)  # no exception

    def test_reconcile_assets_mismatch_raises(self):
        bs = _bs_body({"total_assets": "1000", "1.1_cash_in_hand": "1000"})
        body = build_capital_adequacy_body(bs)
        body["4.3_total_assets"] = "9999.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile(bs, body)
        assert exc.value.code == "form3_assets_mismatch"

    def test_reconcile_negative_core_capital_raises(self):
        # Shares 0, retained -500 -> core capital negative
        bs = _bs_body(
            {
                "total_assets": "0",
                "11_share_capital": "0",
                "13.1_prior_year_retained": "-500",
            }
        )
        body = build_capital_adequacy_body(bs)
        with pytest.raises(RegulatoryError) as exc:
            reconcile(bs, body)
        assert exc.value.code == "form3_negative_core_capital"


# --------------------------------------------------------------- form 2 consistency


class TestForm2Consistency:
    def test_core_capital_matches_form2_composition(self):
        # Form 2 uses the same 50% haircut on current surplus. Verify
        # this module's logic computes the same core capital.
        from app.tenants.regulatory.returns.sacco_investment import (
            build_investment_body,
        )

        bs = _bs_body(
            {
                "total_assets": "10000",
                "1.1_cash_in_hand": "10000",
                "11_share_capital": "1000",
                "13.1_prior_year_retained": "300",
                "13.2_current_year_surplus": "200",
            }
        )
        inv_body = build_investment_body(bs)
        cap_body = build_capital_adequacy_body(bs)
        # Both must produce the same core capital:
        # 1000 + 300 + 50%*200 = 1400
        assert cap_body["1.1.12_core_capital"] == "1400.00"
        assert inv_body["1.1_core_capital"] == "1400.00"
        assert cap_body["1.1.12_core_capital"] == inv_body["1.1_core_capital"]


# --------------------------------------------------------------- rounding


class TestRounding:
    def test_haircut_rounds_half_up(self):
        body = build_capital_adequacy_body(
            _bs_body(
                {
                    "11_share_capital": "0",
                    "13.2_current_year_surplus": "10.01",
                }
            )
        )
        # 10.01 * 0.5 = 5.005 -> half-up -> 5.01
        assert body["1.1.4_current_surplus_50pct"] == "5.01"
