"""UMRA Form 5 -- Statement of financial position (balance sheet).

Specified by:
  - Reg. 53(1)(a): quarterly return list.
  - Form 5, Schedule 4, gazette pp. 63-64.
  - Reg. 53(2)-(3): filing window (15 days after quarter end).

The generator consumes `BalanceSheetService.compute()` (Phase 5 Part 1)
and remaps its ADR-0041 section structure to UMRA Form 5 line numbers.
This is an adapter: the account arithmetic is unchanged.

CLASSIFICATION DIFFERENCE (important):
  ADR-0041 classifies 2010 (Member Shares) as a LIABILITY, because
  a SACCO member can redeem their shares, so the SACCO owes them.
  UMRA Form 5 line 11 presents Share Capital as EQUITY, which is the
  standard microfinance presentation (member shares are the SACCO's
  permanent capital for regulatory purposes).
  This adapter RECLASSIFIES 2010 from the ADR liabilities section to
  UMRA equity line 11. The accounting equation is preserved: 2010
  leaves the L side and lands on the E side, so total L+E is
  unchanged. See reconcile() for the runtime proof.

  Everything else stays on its ADR side: 2000, 2020, 2030, 2050
  remain liabilities. Only 2010 moves.

ADR-0041 -> Form 5 mapping:
  ADR section / code     Form 5 line
  --------------------   ---------------------------------
  current_assets /1000   1.1 Cash in hand
  current_assets /1010   1.2 Cash at bank
  current_assets /1020   1.2 Cash at bank (MoMo, cash-equiv)
  current_assets /1050   1.2 Cash at bank
  loan_portfolio /1100   4.1 Gross loan portfolio
  loan_portfolio /1110   4.1 Gross loan portfolio
  loan_portfolio /1090   4.2 Allowance for loan losses (Less)
  fixed_assets   /1200   6.2 Property and equipment
  liabilities    /2000   7   Saving deposits
  liabilities    /2010   11  Share capital (RECLASSIFIED to equity)
  liabilities    /2020   8   Short term deposit
  liabilities    /2030   10.2 Dividends payable
  liabilities    /2050   8   Short term deposit (member credits)
  equity         /3000   13.1 Prior year retained earnings
  computed       ""      13.2 Current year surplus (IS through as_of)

Form 5 lines the current chart cannot populate (all reported "0.00"):
  2, 3.1, 3.2, 3.3 (no prepayment / securities / investment codes)
  5, 5.1, 5.2, 5.3 (no receivables)
  6.1, 6.4, 6.5 (no investment property / intangibles / other)
  9 (no non-withdrawable deposits)
  10 (no tax payable)
  10.3, 10.4, 10.6 (no deferred tax / retirement / external borrowing)
  12 (no grants)
  14.1-14.5 (no statutory reserves, other reserves, revaluation,
            proposed dividends, or adjustment to equity)

A tenant needing any of these requires a chart-extension migration.
"""

from decimal import ROUND_HALF_UP, Decimal

from app.tenants.regulatory.service import RegulatoryError
from app.tenants.reports.services.balance_sheet_service import (
    BalanceSheetService,
)

from . import ReturnGenerator, register

_TWO_PLACES = Decimal("0.01")
_ZERO = Decimal("0.00")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def _flatten_column(column) -> dict[str, Decimal]:
    """Extract every non-computed line's amount, keyed by GL code.

    The computed 'Current Period Net Income' equity line has code=""
    and is skipped -- it is fetched separately via
    _extract_computed_equity().
    """
    flat: dict[str, Decimal] = {}
    for section in column.asset_sections:
        for line in section.lines:
            if line.code:
                flat[line.code] = line.amount
    for line in column.liabilities.lines:
        if line.code:
            flat[line.code] = line.amount
    for line in column.equity.lines:
        if line.code:
            flat[line.code] = line.amount
    return flat


def _extract_computed_equity(column) -> Decimal:
    """Return the 'Current Period Net Income' computed line's amount."""
    for line in column.equity.lines:
        if line.code == "":
            return line.amount
    return _ZERO


def build_balance_sheet_body(column) -> dict:
    """Build UMRA Form 5 body from a BalanceSheetColumn.

    Pure function; no DB. Given the shape of a BalanceSheetColumn
    (asset_sections tuple, liabilities section, equity section),
    produce the Form 5 field map.
    """
    flat = _flatten_column(column)
    computed = _extract_computed_equity(column)

    def _b(code: str) -> Decimal:
        return flat.get(code, _ZERO)

    # Section 1 -- Cash and cash equivalents
    line_1_1 = _b("1000")
    line_1_2 = _b("1010") + _b("1020") + _b("1050")
    line_1_sub = line_1_1 + line_1_2

    # Section 2 -- Prepayments and securities (no chart code)
    line_2 = _ZERO

    # Section 3 -- Financial investments (no chart code)
    line_3_1 = _ZERO
    line_3_2 = _ZERO
    line_3_3 = _ZERO
    line_3_sub = _ZERO

    # Section 4 -- Net loan portfolio
    line_4_1 = _b("1100") + _b("1110")
    # 1090 is a contra-asset: raw is typically negative (credit
    # balance). Display as "amount to subtract" = -raw.
    line_4_2 = -_b("1090")
    line_4_net = line_4_1 - line_4_2

    # Section 5 -- Receivables (no chart code)
    line_5 = _ZERO

    # Section 6 -- Property and equipment
    line_6_1 = _ZERO
    line_6_2 = _b("1200")
    line_6_4 = _ZERO
    line_6_5 = _ZERO
    line_6_sub = line_6_1 + line_6_2 + line_6_4 + line_6_5

    total_assets = line_1_sub + line_2 + line_3_sub + line_4_net + line_5 + line_6_sub

    # Section 7-10 -- Liabilities
    line_7 = _b("2000")
    line_8 = _b("2020") + _b("2050")
    line_9 = _ZERO
    line_10 = _ZERO  # Tax payable
    line_10_2 = _b("2030")  # Dividends payable
    line_10_3 = _ZERO
    line_10_4 = _ZERO
    line_10_6 = _ZERO
    total_liabilities = (
        line_7 + line_8 + line_9 + line_10 + line_10_2 + line_10_3 + line_10_4 + line_10_6
    )

    # Section 11-14 -- Equity (2010 reclassified from ADR liabilities)
    line_11 = _b("2010")
    line_12 = _ZERO
    line_13_1 = _b("3000")
    line_13_2 = computed
    line_13 = line_13_1 + line_13_2
    line_14_1 = _ZERO
    line_14_2 = _ZERO
    line_14_3 = _ZERO
    line_14_4 = _ZERO
    line_14_5 = _ZERO
    line_14_sub = line_14_1 + line_14_2 + line_14_3 + line_14_4 + line_14_5
    total_equity = line_11 + line_12 + line_13 + line_14_sub

    total_le = total_liabilities + total_equity
    difference = total_assets - total_le

    return {
        # Assets
        "1.1_cash_in_hand": _fmt(line_1_1),
        "1.2_cash_at_bank": _fmt(line_1_2),
        "1_subtotal": _fmt(line_1_sub),
        "2_prepayments_securities": _fmt(line_2),
        "3.1_government_securities": _fmt(line_3_1),
        "3.2_other_securities": _fmt(line_3_2),
        "3.3_other_investment": _fmt(line_3_3),
        "3_subtotal": _fmt(line_3_sub),
        "4.1_gross_loan_portfolio": _fmt(line_4_1),
        "4.2_allowance_loan_loss": _fmt(line_4_2),
        "4_net_loan_portfolio": _fmt(line_4_net),
        "5_receivables": _fmt(line_5),
        "6.1_investment_properties": _fmt(line_6_1),
        "6.2_property_equipment": _fmt(line_6_2),
        "6.4_intangible_assets": _fmt(line_6_4),
        "6.5_other_assets": _fmt(line_6_5),
        "6_subtotal": _fmt(line_6_sub),
        "total_assets": _fmt(total_assets),
        # Liabilities
        "7_saving_deposits": _fmt(line_7),
        "8_short_term_deposits": _fmt(line_8),
        "9_non_withdrawable_deposits": _fmt(line_9),
        "10_tax_payable": _fmt(line_10),
        "10.2_dividends_payable": _fmt(line_10_2),
        "10.3_deferred_tax_liability": _fmt(line_10_3),
        "10.4_retirement_benefits_liability": _fmt(line_10_4),
        "10.6_external_borrowings": _fmt(line_10_6),
        "total_liabilities": _fmt(total_liabilities),
        # Equity
        "11_share_capital": _fmt(line_11),
        "12_grants_donations": _fmt(line_12),
        "13.1_prior_year_retained": _fmt(line_13_1),
        "13.2_current_year_surplus": _fmt(line_13_2),
        "13_retained_earnings": _fmt(line_13),
        "14.1_statutory_reserves": _fmt(line_14_1),
        "14.2_other_reserves": _fmt(line_14_2),
        "14.3_revaluation_reserve": _fmt(line_14_3),
        "14.4_proposed_dividends": _fmt(line_14_4),
        "14.5_adjustment_to_equity": _fmt(line_14_5),
        "14_subtotal": _fmt(line_14_sub),
        "total_equity": _fmt(total_equity),
        # Balance check
        "total_liabilities_equity": _fmt(total_le),
        "difference": _fmt(difference),
    }


def reconcile(column, body: dict) -> None:
    """Verify the 2010 reclassification preserved the accounting equation.

    The service guarantees assets == liabilities + equity. This
    adapter moves 2010 from L to E, leaving the sum intact. Three
    independent checks catch any drift:

    1. Form 5 total_assets == service total_assets
    2. Form 5 total L+E == service total_assets
    3. Form 5 difference == 0.00

    Raises RegulatoryError on mismatch. This fires if a future chart
    code is added to a BALANCE_SHEET_SECTIONS entry but the adapter is
    not updated in the same commit -- exactly the class of bug that
    would ship wrong figures to UMRA.
    """
    body_assets = Decimal(body["total_assets"])
    body_le = Decimal(body["total_liabilities_equity"])
    body_diff = Decimal(body["difference"])

    if body_assets != column.total_assets:
        raise RegulatoryError(
            "form5_assets_mismatch",
            f"Form 5 total_assets ({body_assets}) != service "
            f"total_assets ({column.total_assets}). Check "
            f"build_balance_sheet_body line mapping.",
        )
    if body_le != column.total_assets:
        raise RegulatoryError(
            "form5_reconciliation_failure",
            f"Form 5 total_liabilities_equity ({body_le}) != service "
            f"total_assets ({column.total_assets}). The 2010 "
            f"reclassification from liabilities to equity should "
            f"preserve this equality.",
        )
    if body_diff != _ZERO:
        raise RegulatoryError(
            "form5_balance_check_failure",
            f"Form 5 difference ({body_diff}) != 0.00.",
        )


@register
class SaccoBalanceSheetGenerator(ReturnGenerator):
    """UMRA Form 5 generator (S.I. 51/2020 Reg. 53(1)(a), Form 5).

    Delegates arithmetic to BalanceSheetService, then remaps the
    ADR-0041 section output to UMRA Form 5 line numbers. Reclassifies
    2010 (Member Shares) from liabilities to equity. No state writes.
    Fails loud (RegulatoryError) if the mapping has drifted.
    """

    code = "sacco.balance_sheet"

    def generate(self, tenant, period_start, period_end):
        # BalanceSheetService takes as_of directly (a date), not a
        # ReportPeriod. The prior column is computed internally but
        # unused here; Form 5's prior-year column is Part 1c
        # (PDF) concern, not the filing body.
        bs = BalanceSheetService.compute(as_of=period_end)
        body = build_balance_sheet_body(bs.current)

        reconcile(bs.current, body)

        # JSONB round-trip sanity.
        import json

        json.dumps(body)

        return body
