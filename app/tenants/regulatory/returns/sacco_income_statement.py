"""UMRA Form 6 -- Statement of comprehensive income.

Specified by:
  - Reg. 53(1)(b): quarterly return list.
  - Form 6, Schedule 4, gazette pp. 66-67.
  - Reg. 53(2)-(3): filing window (15 days after quarter end).

The generator consumes `IncomeStatementService.compute()` (already
proven in Phase 5 Part 1) and remaps its ADR-0041 section structure
to UMRA Form 6 line numbers. This is an adapter, not a builder: the
account arithmetic is unchanged.

ADR-0041 -> Form 6 mapping:
  ADR section          ADR code   Form 6 line
  ------------------   --------   -------------------------
  member_finance_inc   4000       2.1 interest on portfolio
  other_income         4010       2.2 fees & commission
  other_income         4020       3.4 other operative income
  other_income         4030       3.4 other operative income
  other_income         5060       6.2 value of loans recovered
  member_finance_inc   5000       4.2 interest on deposits
  operating_expenses   5030       6.1 provision for loan losses
  operating_expenses   5010       7.1 personal expenses
  operating_expenses   5020       7.5 administration expenses
  operating_expenses   5040       7.5 administration expenses
  operating_expenses   5051       7.5 administration expenses
  operating_expenses   5050       7.5 administration expenses

Notice that 5030 and 5060 leave their ADR sections and land in Form
6 section 6 (Allowance for Loans Losses) as the "net provision" pair:
6.1 minus 6.2. This is what makes Form 6 line 14 equal ADR net
income. See the algebraic proof in the reconcile() helper.

The printed form labels some lines awkwardly:
  - Section 3 has two 3.1 lines (likely a print typo, second is 3.2).
    This module uses 3.2 for "deposit / bank interest" and reserves
    3.1 for "government securities".
  - Section 7.2 prints "Government Expenses" (typo for "Governance
    Expenses"). This module uses "7.2_governance".
  - Section 6 label on printed form is "Allowance for Loans Losses"
    but the printed line labels say "Provision" / "Recovered".

Prior-year column (Form 6 header) is deferred to Part 1c PDF
rendering. Body contains current-period figures only. The prior-year
figure is Q3-prior-year, NOT Q2 (which prior_period() returns); the
UMRA prior column requires a -1 year date shift, which is a
render-time concern and not part of the filing body.

Accounts the current chart cannot populate (all reported as "0.00"):
  3.1, 3.2, 3.3 (no investment income GL codes)
  4.1, 4.3, 4.4, 4.5, 4.6, 4.7 (no funding / dividend / borrowing cost)
  7.2, 7.3, 7.4 (no governance, marketing, or depreciation GL codes)
  9.1, 9.2 (no non-operating accounts)
  11.1, 11.2 (no tax GL codes)
  13.1, 13.2 (no donation GL codes)

A tenant needing any of these requires a chart-extension migration.
"""

from decimal import ROUND_HALF_UP, Decimal

from app.tenants.regulatory.service import RegulatoryError
from app.tenants.reports.services.income_statement_service import (
    IncomeStatement,
    IncomeStatementService,
)
from app.tenants.reports.services.period import ReportPeriod

from . import ReturnGenerator, register

_TWO_PLACES = Decimal("0.01")
_ZERO = Decimal("0.00")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def _extract_flat(stmt_current) -> dict[str, Decimal]:
    """Flatten the ADR income statement's sections to {code: amount}.

    Amounts are display-signed per ADR-0041: income positive when a
    credit balance, expense positive when a debit balance. Contra
    flags on individual lines are kept in the flat map (the section
    subtotal logic already applied them; we only need the amounts).
    """
    flat: dict[str, Decimal] = {}
    for section in stmt_current.sections:
        for line in section.lines:
            flat[line.code] = line.amount
    return flat


def build_income_statement_body(
    flat: dict[str, Decimal],
) -> dict:
    """Build the UMRA Form 6 body from a flat {GL code: amount} map.

    Pure function; no DB. Amounts missing from `flat` default to zero
    (matching how IncomeStatementService renders zero-balance lines
    for accounts absent from a tenant's chart).
    """

    def _b(code: str) -> Decimal:
        return flat.get(code, _ZERO)

    # Section 2 -- Financial income from loan portfolio
    line_2_1 = _b("4000")
    line_2_2 = _b("4010")
    line_2_sub = line_2_1 + line_2_2

    # Section 3 -- Financial income from investment
    # 3.1, 3.2, 3.3 are zero (no GL accounts in the chart)
    line_3_4 = _b("4020") + _b("4030")
    line_3_sub = line_3_4

    # Section 4 -- Financial expense
    line_4_2 = _b("5000")
    line_4_sub = line_4_2

    # Line 5 -- Net financial income
    line_5 = line_2_sub + line_3_sub - line_4_sub

    # Section 6 -- Allowance for loan losses
    line_6_1 = _b("5030")
    line_6_2 = _b("5060")
    line_6_net = line_6_1 - line_6_2

    # Section 7 -- Operating expenses
    line_7_1 = _b("5010")
    line_7_5 = _b("5020") + _b("5040") + _b("5051") + _b("5050")
    line_7_sub = line_7_1 + line_7_5

    # Line 8 -- Net operating income
    line_8 = line_5 - line_6_net - line_7_sub

    # Section 9 -- Non-operating (all zero)
    line_9_net = _ZERO

    # Line 10 -- Profit before tax
    line_10 = line_8 + line_9_net

    # Section 11 -- Taxes (all zero)
    line_11_sub = _ZERO

    # Line 12 -- Net income after tax
    line_12 = line_10 - line_11_sub

    # Section 13 -- Donations (all zero)
    line_13_sub = _ZERO

    # Line 14 -- Net income
    line_14 = line_12 - line_13_sub

    return {
        "2.1_interest_on_portfolio": _fmt(line_2_1),
        "2.2_fees_commission": _fmt(line_2_2),
        "2_subtotal": _fmt(line_2_sub),
        "3.1_government_security": _fmt(_ZERO),
        "3.2_deposit_banks_fin": _fmt(_ZERO),
        "3.3_other_investments": _fmt(_ZERO),
        "3.4_other_operative_income": _fmt(line_3_4),
        "3_subtotal": _fmt(line_3_sub),
        "4.1_funding_liabilities": _fmt(_ZERO),
        "4.2_interest_on_deposits": _fmt(line_4_2),
        "4.3_cost_external_borrowing": _fmt(_ZERO),
        "4.4_dividend_expenses": _fmt(_ZERO),
        "4.5_other_financial": _fmt(_ZERO),
        "4.6_fees_commission": _fmt(_ZERO),
        "4.7_other_expenses": _fmt(_ZERO),
        "4_subtotal": _fmt(line_4_sub),
        "5_net_financial_income": _fmt(line_5),
        "6.1_provision": _fmt(line_6_1),
        "6.2_recovered": _fmt(line_6_2),
        "6_subtotal_net": _fmt(line_6_net),
        "7.1_personal": _fmt(line_7_1),
        "7.2_governance": _fmt(_ZERO),
        "7.3_marketing": _fmt(_ZERO),
        "7.4_depreciation": _fmt(_ZERO),
        "7.5_administration": _fmt(line_7_5),
        "7_subtotal": _fmt(line_7_sub),
        "8_net_operating_income": _fmt(line_8),
        "9.1_non_operating_income": _fmt(_ZERO),
        "9.2_non_operating_expenses": _fmt(_ZERO),
        "9_subtotal_net": _fmt(line_9_net),
        "10_profit_before_tax": _fmt(line_10),
        "11.1_current_tax": _fmt(_ZERO),
        "11.2_deferred_tax": _fmt(_ZERO),
        "11_subtotal": _fmt(line_11_sub),
        "12_net_income_after_tax": _fmt(line_12),
        "13.1_donations_loan_capital": _fmt(_ZERO),
        "13.2_donations_operating": _fmt(_ZERO),
        "13_subtotal": _fmt(line_13_sub),
        "14_net_income": _fmt(line_14),
    }


def reconcile(stmt: IncomeStatement, body: dict) -> None:
    """Verify Form 6 line 14 equals ADR-0041 net income.

    Algebraic identity (see module docstring for mapping):
      ADR  = (4000 - 5000) + (4010 + 4020 + 5060 + 4030)
             - (5010 + 5020 + 5030 + 5040 + 5051 + 5050)
      Form6 line 14 = (4000 + 4010 + 4020 + 4030 - 5000)
                      - (5030 - 5060)
                      - (5010 + 5020 + 5040 + 5051 + 5050)
      These simplify to the same expression.

    Raises RegulatoryError if they disagree. This fires when an ADR
    section gains a new account but Form 6's mapping was not updated
    in the same commit -- a real class of drift bug that would ship
    wrong figures to UMRA.
    """
    adr_net = stmt.current.net_income
    form6_net = Decimal(body["14_net_income"])
    if adr_net != form6_net:
        raise RegulatoryError(
            "form6_reconciliation_failure",
            f"Form 6 line 14 ({form6_net}) does not equal ADR-0041 "
            f"net income ({adr_net}). An income/expense account has "
            f"activity but is not mapped to a Form 6 line. Update "
            f"build_income_statement_body() and the module docstring "
            f"mapping table in the same commit.",
        )


@register
class SaccoIncomeStatementGenerator(ReturnGenerator):
    """UMRA Form 6 generator (S.I. 51/2020 Reg. 53(1)(b), Form 6).

    Delegates arithmetic to IncomeStatementService, then remaps the
    ADR-0041 section output to UMRA Form 6 line numbers. No state
    writes. Fails loud (RegulatoryError) if the mapping has drifted
    from ADR-0041.
    """

    code = "sacco.income_statement"

    def generate(self, tenant, period_start, period_end):
        period = ReportPeriod(start=period_start, end=period_end)
        stmt = IncomeStatementService.compute(period)
        flat = _extract_flat(stmt.current)
        body = build_income_statement_body(flat)

        # Reconciliation guard: line 14 must equal ADR net income.
        reconcile(stmt, body)

        # JSONB round-trip sanity.
        import json

        json.dumps(body)

        return body
