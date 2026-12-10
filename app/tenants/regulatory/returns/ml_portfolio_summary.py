"""Moneylender return -- Portfolio summary (monthly).

Specified by ADR-0053 D8:
  - Monthly cadence, period end = last day of month, filing window 15d.
  - Body reports gross loan book, NPL, provision balance, collateral
    coverage -- the four aggregate metrics the FIA licence renewal
    form requires.

Purity (mirrors sacco_savings_statement.py):
  - Pure `build_*_body()` function; `@register` class delegates.
  - Decimal arithmetic; body emits fixed-point strings only.
  - No datetime.utcnow() (timezone-safe; debt [78]-[81] class).
"""

from decimal import Decimal

from sqlalchemy import func

from app.extensions import db
from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
)
from app.tenants.loans.models import Loan, LoanCollateral

from . import ReturnGenerator, register

_QUANTUM = Decimal("0.01")
_ACTIVE_STATUSES = ("active", "in_arrears")


def _fmt(v) -> str:
    return f"{Decimal(v).quantize(_QUANTUM)}"


def _gl_net_abs(tb: dict, code: str) -> Decimal:
    """Return the absolute balance of a GL code (contra-asset safe)."""
    for line in tb.get("lines", []):
        if line["code"] == code:
            net = line["net"]
            if line["type"] in ("asset", "expense"):
                return abs(net)
            return abs(net)
    return Decimal("0.00")


def _collateral_total() -> Decimal:
    """Sum estimated_value of held collateral attached to disbursed loans."""
    raw = (
        db.session.query(func.coalesce(func.sum(LoanCollateral.estimated_value), 0))
        .filter(
            LoanCollateral.loan_id.isnot(None),
            LoanCollateral.released_at.is_(None),
            LoanCollateral.foreclosed_at.is_(None),
        )
        .scalar()
    )
    return Decimal(str(raw or 0))


def build_portfolio_summary_body(
    period_start,
    period_end,
    loans,
    collateral_total,
    provision_balance,
):
    gross_book = sum((l.balance_principal for l in loans), Decimal("0"))
    npl = sum(
        (l.balance_principal for l in loans if l.status == "in_arrears"),
        Decimal("0"),
    )
    npl_pct = (npl / gross_book * 100) if gross_book > 0 else Decimal("0")
    cov_pct = (collateral_total / gross_book * 100) if gross_book > 0 else Decimal("0")
    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "gross_loan_book": _fmt(gross_book),
        "active_loans_count": len(loans),
        "npl_balance": _fmt(npl),
        "npl_pct": _fmt(npl_pct),
        "provision_balance": _fmt(provision_balance),
        "collateral_value": _fmt(collateral_total),
        "collateral_coverage_pct": _fmt(cov_pct),
    }


@register
class MlPortfolioSummaryGenerator(ReturnGenerator):
    code = "ml.portfolio_summary"

    def generate(self, tenant, period_start, period_end):
        loans = Loan.query.filter(Loan.status.in_(_ACTIVE_STATUSES)).all()
        tb = TrialBalanceService.compute(
            as_of=period_end,
            include_zero=False,
        )
        provision = _gl_net_abs(tb, "1090")
        collateral_total = _collateral_total()

        body = build_portfolio_summary_body(
            period_start,
            period_end,
            loans,
            collateral_total,
            provision,
        )
        import json

        json.dumps(body)
        return body
