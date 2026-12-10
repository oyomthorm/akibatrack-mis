"""Unit tests for the sacco.liquidity generator (Form 4).

Pure tests: build_liquidity_body and _balances_from_trial_balance are
exercised directly with controlled balance maps -- no DB, no app context.
Integration tests (registration + end-to-end generation) live in
tests/integration/test_sacco_liquidity_pipeline.py.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.tenants.regulatory.returns.sacco_liquidity import (
    _balances_from_trial_balance,
    build_liquidity_body,
)

_AS_OF = date(2026, 9, 30)


def _build(balances):
    return build_liquidity_body(_AS_OF, balances)


# ------------------------------------------------------------ structure


class TestBodyStructure:
    def test_empty_chart_produces_zero_body(self):
        body = _build({})
        # Every Form 4 line is present with a "0.00" string.
        zero = "0.00"
        for key in (
            "1.1_local_notes_coins",
            "1.2_foreign_notes_coins",
            "2.1_balance_with_banks",
            "2.2_less_time_deposits_gt90",
            "2.3_less_overdrafts",
            "3.1_balance_other_saccos",
            "3.2_balance_other_fin",
            "3.3_less_due_other_saccos",
            "3.4_less_due_other_fin",
            "3.5_less_matured_loans_from_fin",
            "4.1_treasury_bills",
            "4.2_treasury_bonds",
            "5_net_liquid_assets",
            "6.1_member_deposits",
            "6.2_other_deposits",
            "6.3_total_deposits",
            "6.4_less_due_other_saccos",
            "6.5_less_due_other_fin",
            "6.6_less_other_balances",
            "6.7_total_deductions",
            "6.8_net_deposit_liabilities",
            "7.1_matured",
            "7.2_maturing_within_91",
            "7.3_total_other_liabilities",
            "8.1_net_liquid_assets",
            "8.2_total_short_term_liabilities",
        ):
            assert body[key] == zero, key

    def test_minimum_pct_always_present(self):
        body = _build({})
        assert body["8.4_minimum_pct"] == "15.00"

    def test_zero_deposits_yields_none_ratio(self):
        body = _build({})
        assert body["8.3_ratio_pct"] is None
        assert body["8.5_excess_deficit"] is None


# ------------------------------------------------------------ mapping


class TestAccountMapping:
    def test_cash_into_line_1_1(self):
        body = _build({"1000": Decimal("5000")})
        assert body["1.1_local_notes_coins"] == "5000.00"
        assert body["5_net_liquid_assets"] == "5000.00"

    def test_bank_and_in_transit_into_line_2_1(self):
        body = _build(
            {
                "1010": Decimal("10000"),
                "1050": Decimal("2500"),
            }
        )
        assert body["2.1_balance_with_banks"] == "12500.00"
        assert body["5_net_liquid_assets"] == "12500.00"

    def test_momo_into_line_3_2(self):
        body = _build({"1020": Decimal("3000")})
        assert body["3.2_balance_other_fin"] == "3000.00"

    def test_member_savings_and_interest_into_line_6_1(self):
        body = _build(
            {
                "2000": Decimal("10000"),
                "2020": Decimal("500"),
            }
        )
        assert body["6.1_member_deposits"] == "10500.00"
        assert body["6.3_total_deposits"] == "10500.00"

    def test_member_loan_credits_into_line_6_2(self):
        body = _build(
            {
                "2000": Decimal("10000"),
                "2050": Decimal("200"),
            }
        )
        assert body["6.1_member_deposits"] == "10000.00"
        assert body["6.2_other_deposits"] == "200.00"
        assert body["6.3_total_deposits"] == "10200.00"

    def test_dividends_payable_into_line_7_1(self):
        body = _build(
            {
                "2000": Decimal("10000"),
                "2030": Decimal("500"),
            }
        )
        assert body["7.1_matured"] == "500.00"
        assert body["7.3_total_other_liabilities"] == "500.00"


# ------------------------------------------------------------ ratio


class TestLiquidityRatio:
    def test_ratio_at_floor_yields_zero_excess(self):
        # Liquid 1500, deposits 10000 -> 15.00%
        body = _build(
            {
                "1000": Decimal("1500"),
                "2000": Decimal("10000"),
            }
        )
        assert body["8.1_net_liquid_assets"] == "1500.00"
        assert body["8.2_total_short_term_liabilities"] == "10000.00"
        assert body["8.3_ratio_pct"] == "15.00"
        assert body["8.5_excess_deficit"] == "0.00"

    def test_ratio_below_floor_yields_negative_excess(self):
        # Liquid 1000, deposits 10000 -> 10.00%, deficit -5.00
        body = _build(
            {
                "1000": Decimal("1000"),
                "2000": Decimal("10000"),
            }
        )
        assert body["8.3_ratio_pct"] == "10.00"
        assert body["8.5_excess_deficit"] == "-5.00"

    def test_ratio_above_floor_yields_positive_excess(self):
        # Liquid 2000, deposits 10000 -> 20.00%, excess +5.00
        body = _build(
            {
                "1000": Decimal("2000"),
                "2000": Decimal("10000"),
            }
        )
        assert body["8.3_ratio_pct"] == "20.00"
        assert body["8.5_excess_deficit"] == "5.00"

    def test_denominator_includes_dividends_payable(self):
        # Liquid 5000, deposits 10000, dividends 1000
        # -> 8.2 = 11000, ratio = 45.45% (5000/11000)
        body = _build(
            {
                "1000": Decimal("5000"),
                "2000": Decimal("10000"),
                "2030": Decimal("1000"),
            }
        )
        assert body["8.2_total_short_term_liabilities"] == "11000.00"
        assert body["8.3_ratio_pct"] == "45.45"


# ------------------------------------------------------------ balance sign


class TestBalanceSign:
    def test_asset_debit_balance_stays_positive(self):
        tb = {
            "lines": [
                {"code": "1000", "type": "asset", "net": Decimal("5000.00")},
            ],
        }
        balances = _balances_from_trial_balance(tb)
        assert balances["1000"] == Decimal("5000.00")

    def test_liability_credit_balance_flips_sign(self):
        # Trial balance net is debit - credit; for a liability with
        # credit 10000, net is -10000. After flip it is +10000.
        tb = {
            "lines": [
                {"code": "2000", "type": "liability", "net": Decimal("-10000.00")},
            ],
        }
        balances = _balances_from_trial_balance(tb)
        assert balances["2000"] == Decimal("10000.00")

    def test_asset_credit_balance_flips_to_negative(self):
        # Abnormal position: asset with credit balance (e.g. overdraft).
        # The negative propagates so form arithmetic is honest.
        tb = {
            "lines": [
                {"code": "1010", "type": "asset", "net": Decimal("-250.00")},
            ],
        }
        balances = _balances_from_trial_balance(tb)
        assert balances["1010"] == Decimal("-250.00")
