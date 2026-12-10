"""Loan interest accrual (ADR-0031 §D7).

Daily accrual into `loans.interest_accrued_unposted` (NUMERIC(18, 6),
unrounded). At month-end the accumulator is rounded half-up to the
cent, a `loan_transactions.interest_accrual` row is written,
`balance_interest` is increased, the accumulator resets, and the GL
is posted inline (DR 1110 / CR 4000), per ADR-0037 §D3.

Day-count: calendar-month accrual. Each day contributes
`base × (monthly_rate/100) / days_in_month(day)`, so any full
calendar month sums to exactly `monthly_rate × base` — the same
figure `schedule_service.py` charges per monthly period (ADR-0031
§D8 reconciliation). Leap years and month boundaries fall out of
`calendar.monthrange`.

Basis per method (ADR-0031 §D7 final para):
    flat               — original principal until maturity
    declining_balance  — outstanding principal

Idempotent: re-running with `as_of <= last_accrued_date` is a no-op.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.loans.models import Loan, LoanTransaction

TWO = Decimal("0.01")
ZERO = Decimal("0.00")
ZERO_MICRO = Decimal("0.000000")

#: Statuses whose outstanding principal still accrues interest.
#: `suspended` is deliberately excluded — a suspended loan's
#: accrual policy is a Part 8 concern.
ACCRUING_STATUSES: tuple[str, ...] = ("active", "in_arrears")


def accrue_one(
    *,
    method: str,
    monthly_rate_pct: Decimal,
    original_principal: Decimal,
    outstanding_principal: Decimal,
    start: date,
    end: date,
) -> Decimal:
    """Raw (unrounded) interest accrued from `start` (exclusive) to `end` (inclusive).

    See module docstring for the day-count and basis rules.
    Return value is not quantised; round to cents at posting time.
    """
    if end <= start:
        return ZERO

    rate = Decimal(str(monthly_rate_pct)) / Decimal("100")
    if rate == 0:
        return ZERO

    if method == "flat":
        base = Decimal(str(original_principal))
    elif method == "declining_balance":
        base = Decimal(str(outstanding_principal))
    else:
        raise ValueError(f"unknown interest method: {method!r}")

    if base <= 0:
        return ZERO

    total = ZERO
    d = start + timedelta(days=1)
    while d <= end:
        days_in_month = Decimal(monthrange(d.year, d.month)[1])
        total += rate * base / days_in_month
        d += timedelta(days=1)
    return total


def is_month_end(d: date) -> bool:
    return d.day == monthrange(d.year, d.month)[1]


@dataclass
class AccrualResult:
    processed: int = 0
    posted: int = 0
    skipped: int = 0
    total_accrued: Decimal = ZERO
    total_posted: Decimal = ZERO
    dry_run: bool = False


def run_accrual(*, as_of: date, dry_run: bool = False) -> AccrualResult:
    """Accrue all active/in-arrears loans for the current tenant up to `as_of`.

    In one transaction per loan:
      1. add the raw daily accrual to `interest_accrued_unposted`
      2. advance `last_accrued_date` to `as_of`
      3. if `as_of` is a month-end and the accumulator > 0:
           - round half-up to the cent
           - write `loan_transactions(kind='interest_accrual')`
           - increase `balance_interest`
           - reset the accumulator
           - GL-post DR 1110 / CR 4000 inline (ADR-0037 §D3)

    The caller is responsible for `db.session.commit()` unless
    `dry_run=True`, in which case nothing is written and nothing is
    flushed.
    """
    tenant_id = get_tenant_id()
    result = AccrualResult(dry_run=dry_run)

    loans: Iterable[Loan] = db.session.scalars(
        select(Loan).where(
            Loan.tenant_id == tenant_id,
            Loan.status.in_(ACCRUING_STATUSES),
            Loan.balance_principal > 0,
        )
    ).all()

    month_end_today = is_month_end(as_of)

    for loan in loans:
        start = loan.last_accrued_date
        if start is None and loan.disbursed_at is not None:
            # Exclusive-start convention: set start to the day *before*
            # disbursement so the disbursement day itself accrues. A
            # Jan 1 disbursement then matches the schedule's full-month
            # figure on Jan 31 (ADR-0031 §D8).
            start = loan.disbursed_at.date() - timedelta(days=1)
        if start is None or start >= as_of:
            result.skipped += 1
            continue

        amount = accrue_one(
            method=loan.interest_method,
            monthly_rate_pct=Decimal(str(loan.interest_rate)),
            original_principal=Decimal(str(loan.principal)),
            outstanding_principal=Decimal(str(loan.balance_principal)),
            start=start,
            end=as_of,
        )
        result.processed += 1
        result.total_accrued += amount

        if dry_run:
            if month_end_today and amount > 0:
                accumulator = Decimal(str(loan.interest_accrued_unposted or 0)) + amount
                if accumulator.quantize(TWO, rounding=ROUND_HALF_UP) > 0:
                    result.posted += 1
                    result.total_posted += accumulator.quantize(TWO, rounding=ROUND_HALF_UP)
            continue

        accumulator = Decimal(str(loan.interest_accrued_unposted or 0)) + amount
        loan.interest_accrued_unposted = accumulator
        loan.last_accrued_date = as_of

        if month_end_today and accumulator > 0:
            posted = accumulator.quantize(TWO, rounding=ROUND_HALF_UP)
            if posted > 0:
                txn = LoanTransaction(
                    tenant_id=tenant_id,
                    loan_id=loan.id,
                    kind="interest_accrual",
                    amount=posted,
                    posted_at=datetime.combine(as_of, datetime.min.time(), tzinfo=UTC),
                )
                db.session.add(txn)
                db.session.flush()

                loan.balance_interest = Decimal(str(loan.balance_interest or 0)) + posted
                loan.interest_accrued_unposted = ZERO_MICRO

                GLService.post(
                    source_kind="loans.interest",  # ADR-0037 §D11
                    source_id=txn.id,
                    posting_date=as_of,
                    lines=[
                        {"code": "1110", "debit": posted},
                        {"code": "4000", "credit": posted},
                    ],
                    tenant_id=tenant_id,
                )
                result.posted += 1
                result.total_posted += posted

    return result
