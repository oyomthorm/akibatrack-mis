"""UMRA Form 4 -- Liquidity statement return (S.I. 51/2020 Reg. 30, 52).

Specified by:
  - Reg. 30(1): monthly, due 15th of following month.
  - Reg. 52(1)-(2): monthly returns on capital adequacy AND liquidity.
  - Form 4, Schedule 4, gazette p. 61.
  - Reg. 29(3): 15% minimum liquid assets.
  - Reg. 29(4): ratio = (liquid assets - liabilities due <=30 days)
                          / total savings deposits.
  - Reg. 29(6): liquid assets composition.

The generator reads the trial balance as of `period_end` and produces
Form 4's body. It is pure: no writes, no app context setup. Reads
under whatever RLS context the caller has established.

File naming: dots in a Python module name are illegal (ambiguous with
package paths). The module is `sacco_liquidity.py`; the `.code` class
attribute carries the dotted form `sacco.liquidity`.

Chart coverage notes (see docs/regulatory/umra-returns-source.md
ambiguity A11 for the Form 4 ratio discrepancy vs Reg. 29(4)):

  - Lines 1.2, 2.2, 2.3, 3.1, 3.3-3.5, 4.1-4.2, 6.4-6.6, 7.2 are
    currently zero: the chart has no GL accounts for foreign currency,
    time deposits > 90 days, overdrafts, inter-SACCO deposits, T-Bills,
    T-Bonds, or scheduled short-term liabilities. If the chart gains
    such accounts, extend the mapping below; do not silently exclude.
  - Line 6.2 (other deposits) maps 2050 Member Loan Credits. This is an
    assumption: 2050 is a member-held liability but not a savings
    deposit. If UMRA clarifies the line's scope, revise.
  - Line 7.1 (matured other liabilities) maps 2030 Dividends Payable.
    Assumption: dividends declared are due on demand.

Amounts are emitted as fixed-point decimal strings ("1234.56") for
JSONB round-trip safety; Decimel is not JSON-native. Form 4 line 8.3
and 8.5 are None when 8.2 is zero (no ratio can be computed).
"""

from datetime import date
from decimal import Decimal

from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
)

from . import ReturnGenerator, register

_MINIMUM_LIQUID_ASSETS_PCT = Decimal("15.00")
_PCT_QUANTUM = Decimal("0.01")


def _fmt(v: Decimal) -> str:
    """Format a Decimal as a fixed two-place string for JSONB storage."""
    return f"{v.quantize(_PCT_QUANTUM)}"


def _balances_from_trial_balance(tb: dict) -> dict[str, Decimal]:
    """Convert TrialBalanceService output to {code: positive_balance}.

    Assets and expenses: natural balance is debit-positive, so use `net`
    as-is. Liabilities, equity, and income: natural balance is credit-
    positive, so negate.

    A negative return value means the account is in an abnormal position
    (e.g. an asset account with a credit balance because of an
    overdraft). Form 4 line arithmetic handles this honestly: a negative
    bank balance reduces line 2.1's subtotal, which is the intent of the
    "less overdrafts" line 2.3.
    """
    out: dict[str, Decimal] = {}
    for line in tb.get("lines", []):
        code = line["code"]
        net = line["net"]
        if line["type"] in ("asset", "expense"):
            out[code] = net
        else:
            out[code] = -net
    return out


def build_liquidity_body(
    as_of: date,
    balances: dict[str, Decimal],
) -> dict:
    """Form 4 body from a {gl_code: positive_balance} map.

    Pure function. All balances are positive in their natural direction.
    Missing codes default to Decimal('0.00').
    """

    def _b(code: str) -> Decimal:
        return balances.get(code, Decimal("0.00"))

    # Section 1 -- Notes and coins
    line_1_1 = _b("1000")
    line_1_2 = Decimal("0.00")
    section_1_total = line_1_1 + line_1_2

    # Section 2 -- Bank balances
    line_2_1 = _b("1010") + _b("1050")
    line_2_2 = Decimal("0.00")
    line_2_3 = Decimal("0.00")
    section_2_total = line_2_1 - line_2_2 - line_2_3

    # Section 3 -- Balances with other financial institutions
    line_3_1 = Decimal("0.00")
    line_3_2 = _b("1020")
    line_3_3 = Decimal("0.00")
    line_3_4 = Decimal("0.00")
    line_3_5 = Decimal("0.00")
    section_3_total = line_3_1 + line_3_2 - line_3_3 - line_3_4 - line_3_5

    # Section 4 -- Government securities
    line_4_1 = Decimal("0.00")
    line_4_2 = Decimal("0.00")
    section_4_total = line_4_1 + line_4_2

    # Line 5 -- Net liquid assets
    line_5 = section_1_total + section_2_total + section_3_total + section_4_total

    # Section 6 -- Deposit balances
    line_6_1 = _b("2000") + _b("2020")
    line_6_2 = _b("2050")
    line_6_3 = line_6_1 + line_6_2
    line_6_4 = Decimal("0.00")
    line_6_5 = Decimal("0.00")
    line_6_6 = Decimal("0.00")
    line_6_7 = line_6_4 + line_6_5 + line_6_6
    line_6_8 = line_6_3 - line_6_7

    # Section 7 -- Other liabilities
    line_7_1 = _b("2030")
    line_7_2 = Decimal("0.00")
    line_7_3 = line_7_1 + line_7_2

    # Section 8 -- Liquidity ratio
    line_8_1 = line_5
    line_8_2 = line_6_3 + line_7_3
    if line_8_2 > Decimal("0"):
        ratio = (line_8_1 / line_8_2) * Decimal("100")
        ratio_str = _fmt(ratio)
        excess = ratio - _MINIMUM_LIQUID_ASSETS_PCT
        excess_str = _fmt(excess)
    else:
        # No deposits: ratio is undefined (0/0 or negative/0).
        ratio_str = None
        excess_str = None

    return {
        "1.1_local_notes_coins": _fmt(line_1_1),
        "1.2_foreign_notes_coins": _fmt(line_1_2),
        "2.1_balance_with_banks": _fmt(line_2_1),
        "2.2_less_time_deposits_gt90": _fmt(line_2_2),
        "2.3_less_overdrafts": _fmt(line_2_3),
        "3.1_balance_other_saccos": _fmt(line_3_1),
        "3.2_balance_other_fin": _fmt(line_3_2),
        "3.3_less_due_other_saccos": _fmt(line_3_3),
        "3.4_less_due_other_fin": _fmt(line_3_4),
        "3.5_less_matured_loans_from_fin": _fmt(line_3_5),
        "4.1_treasury_bills": _fmt(line_4_1),
        "4.2_treasury_bonds": _fmt(line_4_2),
        "5_net_liquid_assets": _fmt(line_5),
        "6.1_member_deposits": _fmt(line_6_1),
        "6.2_other_deposits": _fmt(line_6_2),
        "6.3_total_deposits": _fmt(line_6_3),
        "6.4_less_due_other_saccos": _fmt(line_6_4),
        "6.5_less_due_other_fin": _fmt(line_6_5),
        "6.6_less_other_balances": _fmt(line_6_6),
        "6.7_total_deductions": _fmt(line_6_7),
        "6.8_net_deposit_liabilities": _fmt(line_6_8),
        "7.1_matured": _fmt(line_7_1),
        "7.2_maturing_within_91": _fmt(line_7_2),
        "7.3_total_other_liabilities": _fmt(line_7_3),
        "8.1_net_liquid_assets": _fmt(line_8_1),
        "8.2_total_short_term_liabilities": _fmt(line_8_2),
        "8.3_ratio_pct": ratio_str,
        "8.4_minimum_pct": _fmt(_MINIMUM_LIQUID_ASSETS_PCT),
        "8.5_excess_deficit": excess_str,
    }


@register
class SaccoLiquidityGenerator(ReturnGenerator):
    """UMRA Form 4 generator (S.I. 51/2020 Reg. 30, 52, Form 4).

    Reads the trial balance as of `period_end`, maps accounts to Form 4
    lines per the module docstring, and returns the body dict. No state
    writes; the service layer persists via create_draft/regenerate.
    """

    code = "sacco.liquidity"

    def generate(self, tenant, period_start, period_end):
        tb = TrialBalanceService.compute(
            as_of=period_end,
            include_zero=True,
        )
        balances = _balances_from_trial_balance(tb)
        body = build_liquidity_body(period_end, balances)

        # Sanity: JSONB requires a serializable body. Decimal would fail
        # here; the body uses fixed-point strings for that reason. If
        # this ever fires, a future edit introduced a non-serializable
        # value into the body.
        import json

        json.dumps(body)

        return body
