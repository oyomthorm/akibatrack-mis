"""UMRA Return 8 -- Statement of savings return (S.I. 51/2020 Reg. 34(5)).

Specified by:
  - Reg. 34(5): monthly, due 15th of following month.
  - No prescribed form. See docs/regulatory/umra-returns-source.md A3,
    amended 2026-11-03 per ADR-0046 (non-prescribed returns ruling).

Body shape is SACCO-defined per ADR-0046 amendment 2026-11-03:

  - period_start, period_end (ISO date strings)
  - withdrawable_total (fixed-point decimal string)
  - non_withdrawable_total (fixed-point decimal string, currently
    always "0.00" -- see below)
  - total_savings (withdrawable + non-withdrawable)

Withdrawable vs non-withdrawable classification
================================================

The savings_accounts / savings_products schema has no withdrawability
field. Following the precedent set by sacco_balance_sheet.py:49 (Form 5
line 9 reports non-withdrawable deposits as zero), this generator
classifies ALL savings as withdrawable. When the schema gains a
withdrawability field, the classification becomes a mapping change,
not a body-shape change.

GL mapping
==========

  withdrawable_total = balance of GL 2000 (Member Savings)

GL 2020 (Interest Payable) is excluded: it is accrued interest not yet
credited to member accounts, so it is not part of the "statement of
savings" scope. This matches the conceptual boundary -- the statement
of savings reports member balances, not liabilities-to-members in
general. (sacco_liquidity.py L6.1 does include 2020 in "member
deposits", because liquidity is about demand-liability scope, not
member-account balances; the two generators legitimately disagree
about GL 2020 because they answer different questions.)

Amounts are fixed-point decimal strings for JSONB round-trip safety.
"""

from datetime import date
from decimal import Decimal

from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
)

from . import ReturnGenerator, register

_QUANTUM = Decimal("0.01")


def _fmt(v: Decimal) -> str:
    """Format a Decimal as a fixed two-place string for JSONB storage."""
    return f"{v.quantize(_QUANTUM)}"


def _balance(tb: dict, code: str) -> Decimal:
    """Return the positive-signed balance of one GL code from a trial balance.

    Missing codes default to 0. The trial balance reports `net` in the
    account's natural debit/credit direction; liabilities are credit-
    positive so we negate.
    """
    for line in tb.get("lines", []):
        if line["code"] == code:
            net = line["net"]
            if line["type"] in ("asset", "expense"):
                return net
            return -net
    return Decimal("0.00")


def build_savings_statement_body(
    period_start: date,
    period_end: date,
    tb: dict,
) -> dict:
    """Return 8 body from a trial balance as of period_end.

    Pure function. All balance arithmetic is Decimal; the emitted body
    contains fixed-point strings only.
    """
    withdrawable = _balance(tb, "2000")
    non_withdrawable = Decimal("0.00")
    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "withdrawable_total": _fmt(withdrawable),
        "non_withdrawable_total": _fmt(non_withdrawable),
        "total_savings": _fmt(withdrawable + non_withdrawable),
    }


@register
class SaccoSavingsStatementGenerator(ReturnGenerator):
    """UMRA Return 8 generator (S.I. 51/2020 Reg. 34(5)).

    Reads the trial balance as of `period_end` and emits the SACCO-
    defined body per the module docstring. No state writes; the service
    layer persists via create_draft/regenerate.
    """

    code = "sacco.savings_statement"

    def generate(self, tenant, period_start, period_end):
        tb = TrialBalanceService.compute(
            as_of=period_end,
            include_zero=True,
        )
        body = build_savings_statement_body(period_start, period_end, tb)

        # Sanity: JSONB requires a serializable body. Decimal would fail
        # here; the body uses fixed-point strings for that reason. If
        # this ever fires, a future edit introduced a non-serializable
        # value into the body.
        import json

        json.dumps(body)

        return body
