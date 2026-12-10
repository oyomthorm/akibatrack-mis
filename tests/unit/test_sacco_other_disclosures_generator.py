"""Unit tests for the sacco.other_disclosures generator (Form 7).

Pure tests: build_other_disclosures_body and reconcile_assembly are
exercised with controlled sub-form body dicts. No DB. Integration
tests live in tests/integration/test_sacco_other_disclosures_pipeline.py.
"""

from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_other_disclosures import (
    _CORE_TO_ASSETS_MIN_PCT,
    _CORE_TO_DEPOSITS_MIN_PCT,
    _INSTITUTIONAL_TO_ASSETS_MIN_PCT,
    _LIQUIDITY_MIN_PCT,
    build_other_disclosures_body,
    reconcile_assembly,
)
from app.tenants.regulatory.service import RegulatoryError


def _f1_body(**overrides):
    """Minimal Form 1 body with all buckets at zero."""
    base = {
        "unrescheduled": {
            "performing": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "1.00",
                "provision_amount": "0.00",
            },
            "watch": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "5.00",
                "provision_amount": "0.00",
            },
            "substandard": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "25.00",
                "provision_amount": "0.00",
            },
            "doubtful": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "50.00",
                "provision_amount": "0.00",
            },
            "loss": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "100.00",
                "provision_amount": "0.00",
            },
            "subtotal": {"count": 0, "outstanding": "0.00", "provision_amount": "0.00"},
        },
        "rescheduled": {
            "performing": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "1.00",
                "provision_amount": "0.00",
            },
            "watch": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "5.00",
                "provision_amount": "0.00",
            },
            "substandard": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "25.00",
                "provision_amount": "0.00",
            },
            "doubtful": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "50.00",
                "provision_amount": "0.00",
            },
            "loss": {
                "count": 0,
                "outstanding": "0.00",
                "provision_pct": "100.00",
                "provision_amount": "0.00",
            },
            "subtotal": {"count": 0, "outstanding": "0.00", "provision_amount": "0.00"},
        },
        "grand_total": {"count": 0, "outstanding": "0.00", "provision_amount": "0.00"},
    }
    # Support deep overrides via a flat key -> dotted path map
    for k, v in overrides.items():
        parts = k.split(".")
        cur = base
        for p in parts[:-1]:
            cur = cur[p]
        cur[parts[-1]] = v
    return base


def _f2_body(**overrides):
    base = {
        "1.1_core_capital": "0.00",
        "1.2_total_assets": "0.00",
        "1.3_total_deposits": "0.00",
        "1.4_non_earning_assets": "0.00",
        "1.5_financial_assets": "0.00",
        "1.6_land_and_building": "0.00",
        "2.1_land_to_assets_pct": "None",
        "2.1_max_pct": "15.00",
        "3.0_financial_to_core_pct": "None",
        "3.1_max_non_govt_pct": "40.00",
        "3.2_excess_deficit_pct": "None",
    }
    base.update(overrides)
    return base


def _f3_body(**overrides):
    base = {
        "1.1.1_share_capital": "0.00",
        "1.1.12_core_capital": "0.00",
        "1.1.13_institutional_capital": "0.00",
        "4.3_total_assets": "0.00",
        "4.5_total_deposit_liabilities": "0.00",
        "4.6_core_capital_to_assets_pct": "None",
        "4.7_min_core_capital_to_assets_pct": "10.00",
    }
    base.update(overrides)
    return base


def _f4_body(**overrides):
    base = {
        "8.3_ratio_pct": "None",
        "8.4_minimum_pct": "15.00",
        "8.5_excess_deficit": "None",
    }
    base.update(overrides)
    return base


def _f5_body(**overrides):
    base = {
        "total_assets": "0.00",
        "7_saving_deposits": "0.00",
        "8_short_term_deposits": "0.00",
    }
    base.update(overrides)
    return base


_ZERO = Decimal("0.00")


def _build(
    f1=None,
    f2=None,
    f3=None,
    f4=None,
    f5=None,
    npl_int=_ZERO,
):
    return build_other_disclosures_body(
        form1_body=f1 if f1 is not None else _f1_body(),
        form2_body=f2 if f2 is not None else _f2_body(),
        form3_body=f3 if f3 is not None else _f3_body(),
        form4_body=f4 if f4 is not None else _f4_body(),
        form5_body=f5 if f5 is not None else _f5_body(),
        npl_interest_in_suspense=npl_int,
    )


# --------------------------------------------------------------- empty


class TestEmptyBody:
    def test_empty_produces_zero_amounts(self):
        body = _build()
        for key in (
            "1.1_gross_npl",
            "1.2_interest_in_suspense",
            "1.3_total_npl",
            "1.4_allowance",
            "1.5_net_npl",
            "2.1_directors",
            "2.2_employees",
            "2.3_total",
            "3.1_guarantees",
            "3.2_contingent_liabilities",
            "3_total",
            "4.1_core_capital",
            "4.2_institutional_capital",
        ):
            assert body[key] == "0.00", key

    def test_empty_ratios_are_none(self):
        body = _build()
        for key in (
            "4.3_core_to_assets_pct",
            "4.5_core_to_assets_excess",
            "4.6_institutional_to_assets_pct",
            "4.8_institutional_excess",
            "4.9_core_to_deposits_pct",
            "4.11_core_to_deposits_excess",
            "5.1_liquidity_pct",
            "5.3_liquidity_excess",
            "6.1_land_to_assets_pct",
            "6.3_land_excess",
            "6.4_financial_to_assets_pct",
            "6.6_financial_excess",
        ):
            assert body[key] == "None", key

    def test_thresholds_always_present(self):
        body = _build()
        assert body["4.4_min_core_to_assets_pct"] == "10.00"
        assert body["4.7_min_institutional_to_assets_pct"] == "8.00"
        assert body["4.10_min_core_to_deposits_pct"] == "8.00"
        assert body["5.2_min_liquidity_pct"] == "15.00"
        assert body["6.2_land_max_pct"] == "15.00"
        assert body["6.5_financial_max_pct"] == "40.00"


# --------------------------------------------------------------- section 1


class TestNPL:
    def test_npl_from_form1_buckets(self):
        f1 = _f1_body(
            **{
                "unrescheduled.substandard.outstanding": "1000.00",
                "unrescheduled.doubtful.outstanding": "500.00",
                "unrescheduled.loss.outstanding": "300.00",
                "grand_total.provision_amount": "1200.00",
            }
        )
        body = _build(f1=f1)
        # 1.3 = principal sum = 1800
        assert body["1.3_total_npl"] == "1800.00"
        # 1.1 = principal + 0 interest = 1800
        assert body["1.1_gross_npl"] == "1800.00"
        # 1.4 = grand total provision
        assert body["1.4_allowance"] == "1200.00"
        # 1.5 = 1800 - 1200 = 600
        assert body["1.5_net_npl"] == "600.00"

    def test_interest_in_suspense_adds_to_gross_not_net(self):
        f1 = _f1_body(
            **{
                "unrescheduled.substandard.outstanding": "1000.00",
                "grand_total.provision_amount": "250.00",
            }
        )
        body = _build(f1=f1, npl_int=Decimal("50.00"))
        # 1.1 = 1000 + 50 = 1050
        assert body["1.1_gross_npl"] == "1050.00"
        # 1.2 = 50
        assert body["1.2_interest_in_suspense"] == "50.00"
        # 1.3 = 1050 - 50 = 1000 (principal only)
        assert body["1.3_total_npl"] == "1000.00"
        # 1.4 = 250
        assert body["1.4_allowance"] == "250.00"
        # 1.5 = 1000 - 250 = 750
        assert body["1.5_net_npl"] == "750.00"

    def test_rescheduled_included_in_npl(self):
        f1 = _f1_body(
            **{
                "unrescheduled.loss.outstanding": "100.00",
                "rescheduled.loss.outstanding": "200.00",
            }
        )
        body = _build(f1=f1)
        assert body["1.3_total_npl"] == "300.00"


# --------------------------------------------------------------- section 4


class TestCapitalStrength:
    def test_core_to_assets_ratio_and_excess(self):
        f3 = _f3_body(
            **{
                "1.1.12_core_capital": "1500.00",
                "1.1.13_institutional_capital": "500.00",
                "4.3_total_assets": "10000.00",
                "4.5_total_deposit_liabilities": "8000.00",
            }
        )
        body = _build(f3=f3)
        assert body["4.1_core_capital"] == "1500.00"
        assert body["4.2_institutional_capital"] == "500.00"
        # 4.3 = 1500 / 10000 * 100 = 15.00
        assert body["4.3_core_to_assets_pct"] == "15.00"
        # 4.5 = 15.00 - 10.00 = 5.00
        assert body["4.5_core_to_assets_excess"] == "5.00"
        # 4.6 = 500 / 10000 * 100 = 5.00
        assert body["4.6_institutional_to_assets_pct"] == "5.00"
        # 4.8 = 5.00 - 8.00 = -3.00
        assert body["4.8_institutional_excess"] == "-3.00"
        # 4.9 = 1500 / 8000 * 100 = 18.75
        assert body["4.9_core_to_deposits_pct"] == "18.75"
        # 4.11 = 18.75 - 8.00 = 10.75
        assert body["4.11_core_to_deposits_excess"] == "10.75"

    def test_negative_excess_when_below_threshold(self):
        f3 = _f3_body(
            **{
                "1.1.12_core_capital": "500.00",
                "4.3_total_assets": "10000.00",
                "4.5_total_deposit_liabilities": "9000.00",
            }
        )
        body = _build(f3=f3)
        # 4.3 = 5.00, 4.5 = 5.00 - 10.00 = -5.00
        assert body["4.3_core_to_assets_pct"] == "5.00"
        assert body["4.5_core_to_assets_excess"] == "-5.00"


# --------------------------------------------------------------- section 5


class TestLiquidity:
    def test_liquidity_ratio_and_excess(self):
        f4 = _f4_body(**{"8.3_ratio_pct": "20.00"})
        body = _build(f4=f4)
        assert body["5.1_liquidity_pct"] == "20.00"
        # 5.3 = 20.00 - 15.00 = 5.00
        assert body["5.3_liquidity_excess"] == "5.00"

    def test_liquidity_below_threshold(self):
        f4 = _f4_body(**{"8.3_ratio_pct": "10.00"})
        body = _build(f4=f4)
        assert body["5.1_liquidity_pct"] == "10.00"
        assert body["5.3_liquidity_excess"] == "-5.00"


# --------------------------------------------------------------- section 6


class TestInvestments:
    def test_land_ratio_from_form2(self):
        f2 = _f2_body(**{"2.1_land_to_assets_pct": "8.00"})
        body = _build(f2=f2)
        assert body["6.1_land_to_assets_pct"] == "8.00"
        # 6.3 = 8.00 - 15.00 = -7.00
        assert body["6.3_land_excess"] == "-7.00"

    def test_financial_to_assets_ratio_from_amounts(self):
        # financial_assets 500 / total_assets 1000 = 50.00
        # But total_assets comes from Form 3 in the assembly
        f2 = _f2_body(
            **{
                "1.5_financial_assets": "500.00",
                "1.2_total_assets": "1000.00",
            }
        )
        f3 = _f3_body(**{"4.3_total_assets": "1000.00"})
        body = _build(f2=f2, f3=f3)
        assert body["6.4_financial_to_assets_pct"] == "50.00"
        # 6.6 = 50.00 - 40.00 = 10.00
        assert body["6.6_financial_excess"] == "10.00"


# --------------------------------------------------------------- sections 2-3


class TestZeros:
    def test_insider_loans_always_zero(self):
        body = _build()
        assert body["2.1_directors"] == "0.00"
        assert body["2.2_employees"] == "0.00"
        assert body["2.3_total"] == "0.00"

    def test_off_balance_sheet_always_zero(self):
        body = _build()
        assert body["3.1_guarantees"] == "0.00"
        assert body["3.2_contingent_liabilities"] == "0.00"
        assert body["3_total"] == "0.00"


# --------------------------------------------------------------- thresholds


class TestThresholdConstants:
    def test_core_to_assets_is_10_pct(self):
        assert Decimal("10.00") == _CORE_TO_ASSETS_MIN_PCT

    def test_institutional_is_8_pct_per_form_print(self):
        # A15: no matching regulation for 8%; form print governs.
        assert Decimal("8.00") == _INSTITUTIONAL_TO_ASSETS_MIN_PCT

    def test_core_to_deposits_is_8_pct(self):
        # A16: no matching regulation; form print governs.
        assert Decimal("8.00") == _CORE_TO_DEPOSITS_MIN_PCT

    def test_liquidity_is_15_pct(self):
        # Reg. 29(3)
        assert Decimal("15.00") == _LIQUIDITY_MIN_PCT


# --------------------------------------------------------------- reconcile


class TestReconcileAssembly:
    def test_reconcile_happy_path(self):
        body = _build()
        reconcile_assembly(body)  # no exception

    def test_reconcile_negative_core_raises(self):
        body = _build()
        body["4.1_core_capital"] = "-100.00"
        with pytest.raises(RegulatoryError) as exc:
            reconcile_assembly(body)
        assert exc.value.code == "form7_negative_core_capital"
