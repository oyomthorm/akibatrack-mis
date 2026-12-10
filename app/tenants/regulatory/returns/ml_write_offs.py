"""Moneylender return -- Write-offs and recoveries (quarterly).

Specified by ADR-0053 D8:
  - Quarterly cadence, period end = last day of quarter, filing window
    15d after quarter.
  - Body reports loans written off in the period (from Loan model,
    `written_off_at` date-range filter) and recoveries in the period
    (from GL 5060 Loan Recoveries).

Note on write-off source: the chart of accounts has no dedicated
"write-off" GL code (write-off is an intra-asset movement between
1090 Allowance and 1100 Loans Receivable). Reporting write-offs from
`Loan.written_off_at` is more faithful than a GL guess. The GL-based
figure would miss the principal amount of individual loans -- the
model-based figure preserves it. Recovery figures come from GL 5060.

Date semantics (documented for [78]-[81] timezone debt): the
`written_off_at` filter uses `func.date(column)` which casts to the
DB session's timezone. If the [78]-[81] audit changes column
semantics, this generator will need review alongside test_dsr and
test_meeting_reminder_task. No `datetime.utcnow()` calls here.
"""

from decimal import Decimal

from sqlalchemy import func, text

from app.extensions import db
from app.tenants.loans.models import Loan

from . import ReturnGenerator, register

_QUANTUM = Decimal("0.01")


def _fmt(v) -> str:
    return f"{Decimal(v).quantize(_QUANTUM)}"


def _period_income(tenant_id, code, period_start, period_end) -> Decimal:
    """Period-activity balance for one GL income code (negated)."""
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


def build_write_offs_body(tenant_id, period_start, period_end):
    written_off_loans = (
        Loan.query.filter(
            Loan.written_off_at.isnot(None),
            func.date(Loan.written_off_at) >= period_start,
            func.date(Loan.written_off_at) <= period_end,
        )
        .order_by(Loan.written_off_at)
        .all()
    )
    write_off_rows = [
        {
            "loan_id": l.id,
            "principal": _fmt(l.principal),
            "written_off_date": l.written_off_at.date().isoformat(),
        }
        for l in written_off_loans
    ]
    total_written_off = sum(
        (l.principal for l in written_off_loans),
        Decimal("0"),
    )
    recoveries = _period_income(tenant_id, "5060", period_start, period_end)
    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "write_offs": write_off_rows,
        "write_off_count": len(write_off_rows),
        "total_written_off": _fmt(total_written_off),
        "total_recovered": _fmt(recoveries),
    }


@register
class MlWriteOffsGenerator(ReturnGenerator):
    code = "ml.write_offs"

    def generate(self, tenant, period_start, period_end):
        body = build_write_offs_body(
            tenant.id,
            period_start,
            period_end,
        )
        import json

        json.dumps(body)
        return body
