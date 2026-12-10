"""Moneylender return -- Interest income statement (monthly).

Specified by ADR-0053 D8:
  - Monthly cadence, filing window 15d.
  - Body reports period interest income (GL 4000), fees & charges
    (GL 4010), penalty income (GL 4020), and total.

Purity (mirrors sacco_savings_statement.py):
  - Pure `build_*_body()` function; `@register` class delegates.
  - Decimal arithmetic; body emits fixed-point strings only.
  - No datetime.utcnow(). `posting_date` is a DATE column in
    journal_entries; the BETWEEN filter is date-boundary-safe.
"""

from decimal import Decimal

from sqlalchemy import text

from app.extensions import db

from . import ReturnGenerator, register

_QUANTUM = Decimal("0.01")


def _fmt(v) -> str:
    return f"{Decimal(v).quantize(_QUANTUM)}"


def _period_income(tenant_id, code, period_start, period_end) -> Decimal:
    """Return period-activity balance for one GL income code.

    Income accounts are credit-positive. Raw SQL sums debit - credit,
    which yields a negative figure for income. The negated value is the
    income figure. Missing codes yield 0.
    """
    row = db.session.execute(
        text(
            "SELECT COALESCE(SUM(jl.debit) - SUM(jl.credit), 0) AS raw "
            "FROM journal_lines jl "
            "JOIN journal_entries je ON je.id = jl.entry_id "
            "JOIN gl_accounts ga ON ga.id = jl.account_id "
            "WHERE je.tenant_id = :tid "
            "  AND je.posting_date BETWEEN :start AND :end "
            "  AND ga.code = :code"
        ),
        {
            "tid": tenant_id,
            "start": period_start,
            "end": period_end,
            "code": code,
        },
    ).fetchone()
    return -Decimal(str(row.raw or 0))


def build_interest_income_body(tenant_id, period_start, period_end):
    gross = _period_income(tenant_id, "4000", period_start, period_end)
    fees = _period_income(tenant_id, "4010", period_start, period_end)
    penalty = _period_income(tenant_id, "4020", period_start, period_end)
    total = gross + fees + penalty
    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "gross_interest_income": _fmt(gross),
        "fees_and_charges": _fmt(fees),
        "penalty_income": _fmt(penalty),
        "total_income": _fmt(total),
    }


@register
class MlInterestIncomeGenerator(ReturnGenerator):
    code = "ml.interest_income"

    def generate(self, tenant, period_start, period_end):
        body = build_interest_income_body(
            tenant.id,
            period_start,
            period_end,
        )
        import json

        json.dumps(body)
        return body
