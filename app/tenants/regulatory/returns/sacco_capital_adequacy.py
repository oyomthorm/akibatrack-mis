"""UMRA Form 3 -- Capital adequacy return.

Specified by:
  - Reg. 52(1): monthly, due 15th of following month.
  - Form 3, Schedule 4, gazette pp. 59-60.
  - Reg. 27(2): minimum core capital 10% of total assets.
  - Reg. 2: core capital definition.

The generator consumes Form 5's body (build_balance_sheet_body) and
composes Form 3's capital-strength ratios. No new data reads; all
inputs come from the same BalanceSheetService output Form 5 uses.

A4 AMBIGUITY -- RESOLVED 2026-11-02
====================================
Two readings of "core capital" exist in the gazette:

  Reg. 2: "shareholders' equity in the form of issued and fully paid
  up shares including retained earnings approved by the Authority."

  Form 3 line 1.1.12: share capital + statutory reserves + retained
  earnings + 50% of current-year net surplus + capital grants +
  general reserves + other reserves - deductions.

This generator follows the Form 3 composition. Reasoning:

  1. Form 3 is the operative filing instrument. UMRA reads line
     1.1.12 of what the SACCO submits. If our number differs from
     what the form computes, either we are wrong or the form is
     wrong -- trusting the form is the safer default.

  2. Reg. 2's "approved by the Authority" phrase qualifies WHICH
     retained earnings count (approved ones), not WHETHER
     current-year surplus counts. The two questions are distinct,
     and Form 3 answers the second one.

  3. The 50% haircut on current-year surplus is regulatory prudence.
     Standard practice in prudential regulation to partially credit
     current-period earnings because unaudited surplus may reverse
     before external audit.

  4. CONSISTENCY: sacco.investment (Form 2) uses the same 50%
     haircut for its line 1.1 core capital. Form 2 and Form 3 both
     appear on the same quarterly filing; their core-capital figures
     must agree or UMRA sees contradictory numbers from one SACCO.

If UMRA publishes a clarifying circular reading Reg. 2 differently,
the change is a single constant (_CURRENT_SURPLUS_HAIRCUT) in this
module and in sacco_investment.py from 0.5 to 1.0 or 0.0. One-line
change, not a design rebuild. The A4 entry in
docs/regulatory/umra-returns-source.md is amended to reflect this
resolution in the same follow-up commit.

Chart coverage: the current chart has no accounts for government
securities, deposits at other institutions, investments, statutory
reserves, general reserves, other reserves, or capital grants. Those
lines report zero. A tenant needing any of them requires a
chart-extension migration.
"""

from decimal import ROUND_HALF_UP, Decimal

from app.tenants.reports.services.balance_sheet_service import (
    BalanceSheetService,
)

from . import ReturnGenerator, register
from .sacco_balance_sheet import build_balance_sheet_body

_TWO_PLACES = Decimal("0.01")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")

#: Reg. 27(2) -- minimum core capital to total assets (10%).
_MIN_CORE_CAPITAL_TO_ASSETS_PCT = Decimal("10.00")

#: Form 3 line 1.1.4 -- only 50% of current-year surplus counts.
#: Must match _CURRENT_SURPLUS_HAIRCUT in sacco_investment.py.
_CURRENT_SURPLUS_HAIRCUT = Decimal("0.5")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def build_capital_adequacy_body(balance_sheet_body: dict) -> dict:
    """Build UMRA Form 3 body from Form 5's body dict.

    Pure function; no DB. All amounts come from `balance_sheet_body`
    (the same dict Form 5 ships). Ratio lines that are undefined
    (zero denominator) are emitted as None; the JSONB-serializable
    convention from Form 2 and Form 4.
    """

    def _bs(key: str) -> Decimal:
        val = balance_sheet_body.get(key)
        return _ZERO if val is None else Decimal(val)

    # ---- 1. Capital components ----
    # 1.1.1 Share capital
    line_1_1_1 = _bs("11_share_capital")
    # 1.1.2 Statutory reserves -- no chart account
    line_1_1_2 = _ZERO
    # 1.1.3 Retained earnings (prior years)
    line_1_1_3 = _bs("13.1_prior_year_retained")
    # 1.1.4 50% of current-year net surplus
    current_surplus = _bs("13.2_current_year_surplus")
    line_1_1_4 = (current_surplus * _CURRENT_SURPLUS_HAIRCUT).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    # 1.1.5-1.1.7 -- no chart accounts
    line_1_1_5 = _ZERO
    line_1_1_6 = _ZERO
    line_1_1_7 = _ZERO
    # 1.1.8 Sub-total
    line_1_1_8 = (
        line_1_1_1 + line_1_1_2 + line_1_1_3 + line_1_1_4 + line_1_1_5 + line_1_1_6 + line_1_1_7
    )
    # 1.1.9-1.1.10 -- no deductions in current chart
    line_1_1_9 = _ZERO
    line_1_1_10 = _ZERO
    line_1_1_11 = line_1_1_9 + line_1_1_10
    # 1.1.12 CORE CAPITAL
    line_1_1_12 = line_1_1_8 - line_1_1_11
    # 1.1.13 INSTITUTIONAL CAPITAL (core less share capital)
    line_1_1_13 = line_1_1_12 - line_1_1_1

    # ---- 2. On-balance-sheet assets ----
    # 2.1 Cash (local + foreign currency)
    line_2_1 = _bs("1.1_cash_in_hand") + _bs("1.2_cash_at_bank")
    # 2.2 Government securities -- no chart account
    line_2_2 = _ZERO
    # 2.3 Deposits and balance at other institutions -- no chart account
    line_2_3 = _ZERO
    # 2.4 Loans and advances (net of allowance) -- matches Form 5 net
    line_2_4 = _bs("4_net_loan_portfolio")
    # 2.5 Investments -- no chart account
    line_2_5 = _ZERO
    # 2.6 Property and equipment
    line_2_6 = _bs("6.2_property_equipment")
    # 2.7 Other assets -- no chart account
    line_2_7 = _ZERO
    # 2.8 Total on-balance-sheet
    line_2_8 = line_2_1 + line_2_2 + line_2_3 + line_2_4 + line_2_5 + line_2_6 + line_2_7

    # ---- 3. Off-balance-sheet assets -- no exposure tracked ----
    line_3 = _ZERO

    # ---- 4. Capital ratio calculations ----
    line_4_1 = line_2_8
    line_4_2 = line_3
    line_4_3 = line_4_1 + line_4_2
    # 4.4 Minimum core capital required in absolute terms
    line_4_4 = (line_4_3 * _MIN_CORE_CAPITAL_TO_ASSETS_PCT / _HUNDRED).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    # 4.5 Total deposit liabilities (savings + short-term, per Reg. 29(4))
    line_4_5 = _bs("7_saving_deposits") + _bs("8_short_term_deposits")
    # 4.6 Core capital to total assets (percent) -- undefined if zero
    if line_4_3 == _ZERO:
        line_4_6 = None
    else:
        line_4_6 = (line_1_1_12 / line_4_3 * _HUNDRED).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    def _opt(v):
        return "None" if v is None else _fmt(v)

    return {
        # 1 Capital components
        "1.1.1_share_capital": _fmt(line_1_1_1),
        "1.1.2_statutory_reserves": _fmt(line_1_1_2),
        "1.1.3_retained_earnings": _fmt(line_1_1_3),
        "1.1.4_current_surplus_50pct": _fmt(line_1_1_4),
        "1.1.5_capital_grants": _fmt(line_1_1_5),
        "1.1.6_general_reserves": _fmt(line_1_1_6),
        "1.1.7_other_reserves": _fmt(line_1_1_7),
        "1.1.8_subtotal": _fmt(line_1_1_8),
        "1.1.9_investments_subsidiaries": _fmt(line_1_1_9),
        "1.1.10_other_deductions": _fmt(line_1_1_10),
        "1.1.11_total_deductions": _fmt(line_1_1_11),
        "1.1.12_core_capital": _fmt(line_1_1_12),
        "1.1.13_institutional_capital": _fmt(line_1_1_13),
        # 2 On-balance-sheet assets
        "2.1_cash": _fmt(line_2_1),
        "2.2_government_securities": _fmt(line_2_2),
        "2.3_deposits_other_institutions": _fmt(line_2_3),
        "2.4_loans_advances": _fmt(line_2_4),
        "2.5_investments": _fmt(line_2_5),
        "2.6_property_equipment": _fmt(line_2_6),
        "2.7_other_assets": _fmt(line_2_7),
        "2.8_total": _fmt(line_2_8),
        # 3 Off-balance-sheet
        "3_total": _fmt(line_3),
        # 4 Capital ratio calculations
        "4.1_total_assets_on_bs": _fmt(line_4_1),
        "4.2_total_assets_off_bs": _fmt(line_4_2),
        "4.3_total_assets": _fmt(line_4_3),
        "4.4_minimum_core_capital": _fmt(line_4_4),
        "4.5_total_deposit_liabilities": _fmt(line_4_5),
        "4.6_core_capital_to_assets_pct": _opt(line_4_6),
        "4.7_min_core_capital_to_assets_pct": _fmt(_MIN_CORE_CAPITAL_TO_ASSETS_PCT),
    }


def reconcile(balance_sheet_body: dict, cap_body: dict) -> None:
    """Verify Form 3 line 4.3 total assets agrees with Form 5.

    Form 3's asset total is a re-sum of the same underlying balances
    Form 5 uses. If Form 5's mapping changes and Form 3 is not updated
    in the same commit, the two returns disagree, which UMRA would
    read as the SACCO contradicting itself. Fail loud.

    Also verifies core capital is non-negative. A negative core
    capital is technically possible (accumulated losses exceeding
    share capital), but a negative reading on a filed return almost
    always indicates a chart / mapping error rather than a real
    insolvency. Raise so it is visible before filing.
    """
    from app.tenants.regulatory.service import RegulatoryError

    bs_assets = Decimal(balance_sheet_body["total_assets"])
    cap_assets = Decimal(cap_body["4.3_total_assets"])
    if bs_assets != cap_assets:
        raise RegulatoryError(
            "form3_assets_mismatch",
            f"Form 3 line 4.3 ({cap_assets}) != Form 5 total_assets "
            f"({bs_assets}). Both forms sum the same underlying "
            f"balances; a mismatch means one mapping drifted.",
        )

    core = Decimal(cap_body["1.1.12_core_capital"])
    if core < _ZERO:
        raise RegulatoryError(
            "form3_negative_core_capital",
            f"Form 3 core capital is negative ({core}). A negative "
            f"reading on a filed return usually indicates a chart / "
            f"mapping error rather than a real insolvency. Review "
            f"the tenant's chart of accounts before filing.",
        )


@register
class SaccoCapitalAdequacyGenerator(ReturnGenerator):
    """UMRA Form 3 generator (S.I. 51/2020 Reg. 52(1), Form 3).

    Consumes Form 5's body, composes Form 3's capital components and
    ratios. Core-capital composition follows Form 3 (with 50%
    current-surplus haircut) rather than Reg. 2's literal definition;
    see module docstring A4 decision. No state writes; fails loud on
    drift from Form 5.
    """

    code = "sacco.capital_adequacy"

    def generate(self, tenant, period_start, period_end):
        bs = BalanceSheetService.compute(as_of=period_end)
        bs_body = build_balance_sheet_body(bs.current)

        cap_body = build_capital_adequacy_body(bs_body)
        reconcile(bs_body, cap_body)

        import json

        json.dumps(cap_body)

        return cap_body
