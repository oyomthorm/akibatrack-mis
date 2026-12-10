"""UMRA Form 2 -- Investment return.

Specified by:
  - Reg. 51: quarterly, due 15th of month after quarter end.
  - Reg. 53(1)(d): quarterly return list.
  - Form 2, Schedule 4, gazette p. 57.

Form 2 is a RATIO form. It reports six balance-sheet amounts
(lines 1.1-1.6) and three computed ratios (lines 2.1, 3.0, 3.2)
against regulatory thresholds.

Balance-sheet amounts are extracted from `build_balance_sheet_body`
(Form 5). Form 2 and Form 5 read the same underlying balances via
BalanceSheetService.compute(); Form 2 re-expresses them as ratios.
This is intentional: it guarantees the two returns cannot drift
independently on the shared amounts.

CORE CAPITAL composition (line 1.1):
  Form 2's Core capital line aligns with Form 3's CORE CAPITAL
  (line 1.1.12). Per Form 3 lines 1.1.1-1.1.11:
    share capital
    + statutory reserves
    + retained earnings (prior years)
    + 50% of current-year net surplus after tax
    + capital grants
    + general reserves
    + other reserves
    - deductions
  Our chart has none of the reserves / grants / deductions, so:
    core_capital = 2010 + 3000 + 0.5 * computed_net_income
  This satisfies both Reg. 2's simpler definition (shareholders'
  equity including retained earnings) and Form 3's detailed
  composition. See ambiguity A4 in docs/regulatory/umra-returns-source.md.

DEPOSITS (line 1.3):
  Member savings (2000) + interest payable (2020) + member loan
  credits (2050) -- the same composition as Form 4 line 6.3.

NON-EARNING ASSETS and LAND AND BUILDING (lines 1.4, 1.6):
  The chart has one "Fixed Assets" account (1200) that does not
  distinguish land, buildings, equipment, or intangibles. Both 1.4
  and 1.6 report 1200 as a proxy. Per Reg. 50(1), non-earning
  assets include P&E; per Form 2 line 2.1 the land-and-building
  subset is capped at 15% of total assets. See ambiguity A13.

FINANCIAL ASSETS (line 1.5):
  No chart accounts for government securities, shares, stocks, or
  inter-institution deposits. Per Reg. 50(5), "financial investment"
  covers these. Reported 0.00. See ambiguity A14.

THRESHOLDS:
  Line 2.1: land-and-building max 15% of total assets (per print;
    "unless approved by Authority"). Reported as `2.1_max_pct`.
  Line 3.1: financial investment in non-government securities max
    40% of core capital per Reg. 50(4). The printed form shows
    10.0% -- that is an error (see A10). We use 40.00.
  Line 3.2: excess or deficit = line 3.0 minus line 3.1. Positive
    means over the limit; negative means within it.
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

#: Line 2.1 threshold (Form 2 print, gazette p. 57).
_LAND_TO_ASSETS_MAX_PCT = Decimal("15.00")

#: Line 3.1 threshold per Reg. 50(4). The print says 10.0% but that
#: is a typographical error -- see ambiguity A10.
_NON_GOVT_MAX_PCT = Decimal("40.00")

#: Form 3 line 1.1.4 -- only 50% of current-year surplus counts
#: toward core capital.
_CURRENT_SURPLUS_HAIRCUT = Decimal("0.5")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def _ratio(numerator: Decimal, denominator: Decimal):
    """Return numerator/denominator * 100 rounded to 2 places, or None
    if denominator is zero (undefined ratio).
    """
    if denominator == 0:
        return None
    return (numerator / denominator * _HUNDRED).quantize(
        _TWO_PLACES,
        rounding=ROUND_HALF_UP,
    )


def build_investment_body(balance_sheet_body: dict) -> dict:
    """Build UMRA Form 2 body from Form 5's body dict.

    Pure function; no DB. Amounts and thresholds are emitted as
    fixed-point strings; ratios that are undefined (zero denominator)
    are emitted as None. This matches the Form 4 precedent for line
    8.3/8.5: the body is JSONB-serializable, and a None signals
    "cannot be computed from this tenant's data" rather than a
    misleading 0.00.
    """

    def _bs(key: str) -> Decimal:
        val = balance_sheet_body.get(key)
        return _ZERO if val is None else Decimal(val)

    # Amounts pulled from Form 5 body
    total_assets = _bs("total_assets")
    share_capital = _bs("11_share_capital")
    retained_prior = _bs("13.1_prior_year_retained")
    current_surplus = _bs("13.2_current_year_surplus")
    fixed_assets = _bs("6.2_property_equipment")
    member_savings = _bs("7_saving_deposits")
    short_term_deposits = _bs("8_short_term_deposits")

    # Core capital (Form 3 line 1.1.12 composition)
    surplus_contribution = (current_surplus * _CURRENT_SURPLUS_HAIRCUT).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    core_capital = share_capital + retained_prior + surplus_contribution

    # Deposits (same composition as Form 4 line 6.3)
    total_deposits = member_savings + short_term_deposits

    # Non-earning assets and land+building: proxy via 1200
    non_earning_assets = fixed_assets
    land_and_building = fixed_assets

    # Financial assets: no chart accounts -> 0.00
    financial_assets = _ZERO

    # Ratios (None if denominator is zero)
    land_to_assets_pct = _ratio(land_and_building, total_assets)
    financial_to_core_pct = _ratio(financial_assets, core_capital)

    # Excess/deficit = actual financial ratio minus threshold
    if financial_to_core_pct is None:
        excess_deficit_pct = None
    else:
        excess_deficit_pct = (financial_to_core_pct - _NON_GOVT_MAX_PCT).quantize(
            _TWO_PLACES, rounding=ROUND_HALF_UP
        )

    def _opt(v):
        return "None" if v is None else _fmt(v)

    return {
        # Section 1 -- Amounts
        "1.1_core_capital": _fmt(core_capital),
        "1.2_total_assets": _fmt(total_assets),
        "1.3_total_deposits": _fmt(total_deposits),
        "1.4_non_earning_assets": _fmt(non_earning_assets),
        "1.5_financial_assets": _fmt(financial_assets),
        "1.6_land_and_building": _fmt(land_and_building),
        # Section 2 -- Land-to-assets ratio (against 15% threshold)
        "2.1_land_to_assets_pct": _opt(land_to_assets_pct),
        "2.1_max_pct": _fmt(_LAND_TO_ASSETS_MAX_PCT),
        # Section 3 -- Financial-to-core ratio (against 40% threshold)
        "3.0_financial_to_core_pct": _opt(financial_to_core_pct),
        "3.1_max_non_govt_pct": _fmt(_NON_GOVT_MAX_PCT),
        "3.2_excess_deficit_pct": _opt(excess_deficit_pct),
    }


def reconcile(balance_sheet_body: dict, investment_body: dict) -> None:
    """Verify Form 2 amounts agree with Form 5's source amounts.

    Form 2's 1.2 (total assets) and 1.3 (total deposits) are direct
    reads from Form 5. If Form 5's mapping changes and Form 2 is not
    updated in the same commit, this raises.

    Core capital and the ratio lines are recomputed here and in
    build_investment_body; the reconcile only re-checks the amounts
    that are supposed to match one-for-one. Ratio values are derived,
    not compared.

    The guard is deliberately narrow: it catches drift between Form
    2 and Form 5 on the shared amounts, not internal Form 2 arithmetic
    (which unit tests cover).
    """
    from app.tenants.regulatory.service import RegulatoryError

    bs_assets = Decimal(balance_sheet_body["total_assets"])
    inv_assets = Decimal(investment_body["1.2_total_assets"])
    if bs_assets != inv_assets:
        raise RegulatoryError(
            "form2_assets_mismatch",
            f"Form 2 total_assets ({inv_assets}) != Form 5 " f"total_assets ({bs_assets}).",
        )

    bs_deposits = Decimal(balance_sheet_body["7_saving_deposits"]) + Decimal(
        balance_sheet_body["8_short_term_deposits"]
    )
    inv_deposits = Decimal(investment_body["1.3_total_deposits"])
    if bs_deposits != inv_deposits:
        raise RegulatoryError(
            "form2_deposits_mismatch",
            f"Form 2 total_deposits ({inv_deposits}) != Form 5 "
            f"saving_deposits + short_term_deposits ({bs_deposits}).",
        )


@register
class SaccoInvestmentGenerator(ReturnGenerator):
    """UMRA Form 2 generator (S.I. 51/2020 Reg. 51, Form 2).

    Delegates underlying amounts to BalanceSheetService (via
    build_balance_sheet_body from the Form 5 generator), then
    re-expresses them as Form 2's ratio lines. No state writes. Fails
    loud if Form 2's amounts drift from Form 5's.
    """

    code = "sacco.investment"

    def generate(self, tenant, period_start, period_end):
        bs = BalanceSheetService.compute(as_of=period_end)
        bs_body = build_balance_sheet_body(bs.current)

        inv_body = build_investment_body(bs_body)
        reconcile(bs_body, inv_body)

        # JSONB round-trip sanity. Note: None values are JSONB-native
        # (null); strings and Nones both serialize cleanly.
        import json

        json.dumps(inv_body)

        return inv_body
