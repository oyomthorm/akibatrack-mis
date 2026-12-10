"""Penalty accrual (ADR-0034).

Daily accrual into `loans.penalty_accrued_unposted` at
`overdue_amount × (monthly_pct/100) / 30`. At month-end the
accumulator is rounded half-up, posted as a `penalty_accrual`
transaction, added to `balance_penalty`, and posted inline to GL
(DR 1110 / CR 4020, ADR-0037 §D4).

Non-compounding per ADR-0034 §D5: the base is `compute_overdue_amount`,
which excludes previously accrued penalties.

Naming note: `loan.penalty_rate_per_day` stores a MONTHLY percentage
per ADR-0034 §D4 (2.000000 = 2%/month). The name is inherited from
migration 0029; the service interprets it as monthly.

Cap enforcement (ADR-0034 §D7) is done at accrual time: if posting
this run's accrual would push lifetime accrual past
`principal × penalty_cap_percent / 100`, the accrual is truncated.
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import Loan, LoanTransaction
from app.tenants.loans.services import aging

TWO = Decimal("0.01")
ZERO = Decimal("0.00")
ZERO_MICRO = Decimal("0.000000")


def accrue_penalty_one(
    *,
    overdue_amount: Decimal,
    monthly_rate_pct: Decimal,
    days: int,
) -> Decimal:
    """Pure: accrual for `days` at a MONTHLY percentage rate.

    Formula (ADR-0034 §D4, with /100 for the percentage convention):
        daily_penalty = overdue × (monthly_rate_pct / 100) / 30
        accrual       = daily_penalty × days

    Unrounded; round half-up to cents at posting time.
    """
    if days <= 0 or overdue_amount <= 0 or monthly_rate_pct <= 0:
        return ZERO
    daily_rate = Decimal(str(monthly_rate_pct)) / Decimal("100") / Decimal("30")
    return overdue_amount * daily_rate * Decimal(days)


@dataclass
class PenaltyAccrualResult:
    processed: int = 0
    posted: int = 0
    skipped: int = 0
    dpd_updated: int = 0
    total_accrued: Decimal = ZERO
    total_posted: Decimal = ZERO
    dry_run: bool = False
    errors: list[str] = field(default_factory=list)


def _accrue_for_window(
    loan: Loan,
    overdue_amount: Decimal,
    start: date,
    end: date,
) -> Decimal:
    """Accrue across (start, end] using the loan's grace period."""
    if overdue_amount <= 0 or start >= end:
        return ZERO

    rate = loan.penalty_rate_per_day
    if rate is None or Decimal(str(rate)) <= 0:
        return ZERO

    oldest = aging._oldest_unpaid_due(loan)
    if oldest is None:
        return ZERO

    grace = loan.grace_days or 0
    monthly = Decimal(str(rate))
    daily = overdue_amount * (monthly / Decimal("100")) / Decimal("30")

    total = Decimal("0")
    d = start + timedelta(days=1)
    while d <= end:
        if (d - oldest).days > grace:
            total += daily
        d += timedelta(days=1)
    return total


def _apply_cap(loan: Loan, candidate: Decimal) -> Decimal:
    """Truncate `candidate` if adding it would exceed the lifetime cap."""
    cap_pct = loan.penalty_cap_percent
    if cap_pct is None or candidate <= 0:
        return candidate

    cap = (Decimal(str(loan.principal)) * Decimal(str(cap_pct)) / Decimal("100")).quantize(
        TWO, rounding=ROUND_HALF_UP
    )
    already = Decimal(str(loan.penalty_accrued_total or 0)) + Decimal(
        str(loan.penalty_accrued_unposted or 0)
    )
    room = cap - already
    if room <= 0:
        return ZERO
    return min(candidate, room)


def is_month_end(d: date) -> bool:
    return d.day == monthrange(d.year, d.month)[1]


def run_penalty_accrual(*, as_of: date, dry_run: bool = False) -> PenaltyAccrualResult:
    """Accrue penalties for active/in-arrears loans up to as_of.

    Per loan:
      1. recompute_and_apply (DPD + status)
      2. accrue (last_penalty_date, as_of], respecting grace
      3. apply lifetime cap
      4. at month-end, post to balance_penalty + GL
    """
    tenant_id = get_tenant_id()
    result = PenaltyAccrualResult(dry_run=dry_run)
    month_end_today = is_month_end(as_of)

    loans = db.session.scalars(
        select(Loan).where(
            Loan.tenant_id == tenant_id,
            Loan.status.in_(("active", "in_arrears")),
            Loan.balance_principal > 0,
        )
    ).all()

    for loan in loans:
        aging.recompute_and_apply(loan, as_of=as_of)
        result.dpd_updated += 1

        start = loan.last_penalty_date
        if start is None and loan.disbursed_at is not None:
            start = loan.disbursed_at.date() - timedelta(days=1)
        if start is None or start >= as_of:
            result.skipped += 1
            continue

        overdue_amount = aging.compute_overdue_amount(loan, as_of=as_of)
        candidate = _accrue_for_window(loan, overdue_amount, start, as_of)
        candidate = _apply_cap(loan, candidate)

        result.processed += 1
        result.total_accrued += candidate

        if dry_run:
            if month_end_today:
                acc = Decimal(str(loan.penalty_accrued_unposted or 0)) + candidate
                posted_est = acc.quantize(TWO, rounding=ROUND_HALF_UP)
                if posted_est > 0:
                    result.posted += 1
                    result.total_posted += posted_est
            continue

        loan.penalty_accrued_unposted = Decimal(str(loan.penalty_accrued_unposted or 0)) + candidate
        loan.last_penalty_date = as_of

        if month_end_today and loan.penalty_accrued_unposted > 0:
            posted = loan.penalty_accrued_unposted.quantize(TWO, rounding=ROUND_HALF_UP)
            if posted > 0:
                txn = LoanTransaction(
                    tenant_id=tenant_id,
                    loan_id=loan.id,
                    kind="penalty_accrual",
                    amount=posted,
                    posted_at=datetime.combine(as_of, datetime.min.time(), tzinfo=UTC),
                )
                db.session.add(txn)
                db.session.flush()

                loan.balance_penalty = Decimal(str(loan.balance_penalty or 0)) + posted
                loan.penalty_accrued_total = Decimal(str(loan.penalty_accrued_total or 0)) + posted
                loan.penalty_accrued_unposted = ZERO_MICRO

                GLService.post(
                    source_kind="loans.penalty",  # ADR-0037 §D11
                    source_id=txn.id,
                    posting_date=as_of,
                    lines=[
                        {"code": "1110", "debit": posted},
                        {"code": "4020", "credit": posted},
                    ],
                    tenant_id=tenant_id,
                )
                result.posted += 1
                result.total_posted += posted

    return result
