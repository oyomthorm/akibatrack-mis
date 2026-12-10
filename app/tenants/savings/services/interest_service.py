"""Savings interest accrual and posting (ADR-0024).

The algorithm is average daily balance, actual days (ADR-0024 §D1):

    monthly_interest = sum(balance_on_day) / days_in_month × rate / 12

The engine implements this as a per-day sum:

    daily = balance × (rate / 12) / days_in_month

so that the accumulator column ``SavingsAccount.interest_accrued_unposted``
holds a number that, at month end, is exactly the monthly figure. The
rounding step (§D7) is one round, half-up, at posting time.

Rate history is read from ``savings_product_rates`` (§D4). A mid-month
rate change splits the month naturally: each day uses the rate in force
that day. Zero-rate products do not accrue (§D10). Closed accounts
accrue up to and including the close date (§D6).

Deferred to a follow-up drop:

  * Celery Beat scheduling. The service is callable from anywhere; a
    CLI command today, a Celery task in Phase 7.
  * ``settle_and_close`` — the close-with-interest flow from §D11.
    Called out separately so the change to the account service can be
    reviewed on its own.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.savings.models import (
    SavingsAccount,
    SavingsProduct,
    SavingsProductRate,
    SavingsTransaction,
)

_CENT = Decimal("0.01")
_MICRO = Decimal("0.000001")
_MONTHS_PER_YEAR = Decimal("12")
_PERCENT = Decimal("100")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def days_in_month(day: date) -> int:
    """Return the number of calendar days in ``day``'s month."""
    nxt = date(day.year + 1, 1, 1) if day.month == 12 else date(day.year, day.month + 1, 1)
    return (nxt - date(day.year, day.month, 1)).days


def date_range(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def daily_amount(
    *,
    balance: Decimal,
    annual_rate_percent: Decimal,
    day: date,
) -> Decimal:
    """One day's share of the monthly interest.

    ``annual_rate_percent`` is the stored form: 6.00 for 6%. The
    monthly rate is ``annual_rate_percent / 12 / 100``; the daily
    share is that divided by ``days_in_month``.
    """
    if balance == 0 or annual_rate_percent == 0:
        return Decimal("0")
    return (
        Decimal(balance)
        * Decimal(annual_rate_percent)
        / _MONTHS_PER_YEAR
        / Decimal(days_in_month(day))
        / _PERCENT
    )


def compute_range(
    *,
    start: date,
    end: date,
    opened_on: date,
    closed_on: date | None,
    balance_on: Callable[[date], Decimal],
    rate_on: Callable[[date], Decimal | None],
) -> Decimal:
    """Sum of daily accruals over ``[start, end]``, unrounded.

    Skips days before ``opened_on``, days after ``closed_on``, and
    days whose rate is ``None`` or zero. Pure: the two callables
    supply the history.
    """
    total = Decimal("0")
    for day in date_range(start, end):
        if day < opened_on:
            continue
        if closed_on is not None and day > closed_on:
            continue
        rate = rate_on(day)
        if rate is None or rate == 0:
            continue
        total += daily_amount(
            balance=balance_on(day),
            annual_rate_percent=rate,
            day=day,
        )
    return total


# ---------------------------------------------------------------------------
# DB-backed history lookups
# ---------------------------------------------------------------------------


def _balances_by_day(
    *,
    account_id: int,
    start: date,
    end: date,
) -> dict[date, Decimal]:
    """Balance at end of each day in ``[start, end]``.

    One query. Walks the transaction list once, carrying the running
    ``balance_after`` forward. A day with no transactions inherits the
    previous day's balance. Days before any transaction show 0.
    """
    stmt = (
        select(
            SavingsTransaction.posted_at,
            SavingsTransaction.balance_after,
        )
        .where(SavingsTransaction.account_id == account_id)
        .order_by(
            SavingsTransaction.posted_at.asc(),
            SavingsTransaction.id.asc(),
        )
    )
    rows = db.session.execute(stmt).all()

    result: dict[date, Decimal] = {}
    cursor = 0
    current = Decimal("0")
    for day in date_range(start, end):
        while cursor < len(rows) and rows[cursor][0].date() <= day:
            current = Decimal(rows[cursor][1])
            cursor += 1
        result[day] = current
    return result


def _rates_by_day(
    *,
    product_id: int,
    start: date,
    end: date,
) -> dict[date, Decimal | None]:
    """Rate in force at end of each day in ``[start, end]``.

    Rate in force is the row with the most recent ``effective_from``
    on or before the day (ADR-0024 §D4). If no row takes effect on or
    before ``start``, the returned rate for those days is ``None``.
    """
    stmt = (
        select(
            SavingsProductRate.effective_from,
            SavingsProductRate.annual_rate,
        )
        .where(SavingsProductRate.product_id == product_id)
        .order_by(SavingsProductRate.effective_from.asc())
    )
    rows = db.session.execute(stmt).all()

    result: dict[date, Decimal | None] = {}
    cursor = 0
    current: Decimal | None = None
    for day in date_range(start, end):
        while cursor < len(rows) and rows[cursor][0] <= day:
            current = Decimal(rows[cursor][1])
            cursor += 1
        result[day] = current
    return result


# ---------------------------------------------------------------------------
# Accrual
# ---------------------------------------------------------------------------


def accrue_range(
    *,
    account: SavingsAccount,
    start: date,
    end: date,
) -> Decimal:
    """Accrue ``[start, end]`` for one account. Returns amount added.

    Does not modify the account; the caller decides whether to persist.
    Use ``accrue_account`` or ``accrue_all_active`` for the everyday
    flow.
    """
    if start > end:
        return Decimal("0")
    balances = _balances_by_day(
        account_id=account.id,
        start=start,
        end=end,
    )
    rates = _rates_by_day(
        product_id=account.product_id,
        start=start,
        end=end,
    )
    return compute_range(
        start=start,
        end=end,
        opened_on=account.opened_at.date(),
        closed_on=(account.closed_at.date() if account.closed_at else None),
        balance_on=lambda d: balances.get(d, Decimal("0")),
        rate_on=lambda d: rates.get(d),
    )


def _earliest_accrual_day(account: SavingsAccount) -> date:
    """The first day that still needs accruing."""
    if account.last_accrual_date is None:
        return account.opened_at.date()
    return account.last_accrual_date + timedelta(days=1)


def accrue_account(
    *,
    account: SavingsAccount,
    as_of: date | None = None,
) -> Decimal:
    """Catch the account up through ``as_of`` (default: today).

    Idempotent: reads ``last_accrual_date`` and starts the next day.
    Bounded by ``as_of`` so a stale row cannot cause an unbounded
    loop. Adds the unrounded result to ``interest_accrued_unposted``
    and advances ``last_accrual_date``.
    """
    today = as_of or date.today()
    start = _earliest_accrual_day(account)
    if start > today:
        return Decimal("0")

    amount = accrue_range(account=account, start=start, end=today)
    account.interest_accrued_unposted = (
        Decimal(account.interest_accrued_unposted) + amount
    ).quantize(_MICRO)
    account.last_accrual_date = today
    return amount


def accrue_all_active(*, as_of: date | None = None) -> int:
    """Accrue for every active account in the current tenant.

    Skips accounts whose product is inactive (ADR-0024 §D12). Returns
    the count of accounts that were advanced.
    """
    tenant_id = get_tenant_id()
    today = as_of or date.today()
    stmt = select(SavingsAccount).where(
        SavingsAccount.tenant_id == tenant_id,
        SavingsAccount.status == "active",
    )
    advanced = 0
    for account in db.session.execute(stmt).scalars().all():
        product = db.session.get(SavingsProduct, account.product_id)
        if product is None or not product.active:
            continue
        before = account.last_accrual_date
        accrue_account(account=account, as_of=today)
        if account.last_accrual_date != before:
            advanced += 1
    return advanced


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------


def post_account(
    *,
    account: SavingsAccount,
    posting_date: date,
) -> SavingsTransaction | None:
    """Round the accumulator, credit it, post the GL entry.

    Returns the ``SavingsTransaction`` (kind ``interest``) or
    ``None`` when the rounded amount is zero and nothing is written.

    Rounding is a single step, half-up, at posting time (ADR-0024 §D7).
    The accumulator is reset to zero either way — a sub-cent accrual
    is discarded, not carried to the next month.
    """
    accrued = Decimal(account.interest_accrued_unposted)
    account.interest_accrued_unposted = Decimal("0")
    if accrued == 0:
        return None

    posted = accrued.quantize(_CENT, rounding=ROUND_HALF_UP)
    if posted == 0:
        return None

    account.balance = Decimal(account.balance) + posted

    txn = SavingsTransaction(
        tenant_id=account.tenant_id,
        account_id=account.id,
        kind="interest",
        amount=posted,
        balance_after=account.balance,
        posted_at=datetime.now(UTC),
        posted_by_user_id=None,
        notes=f"Interest for {posting_date.strftime('%Y-%m')}",
    )
    db.session.add(txn)
    db.session.flush()

    GLService.post(
        source_kind="savings.interest",
        source_id=txn.id,
        posting_date=posting_date,
        lines=[
            {"code": "5000", "debit": posted},  # Interest Expense
            {"code": "2000", "credit": posted},  # Member Savings
        ],
        tenant_id=account.tenant_id,
    )
    return txn


def post_all(*, posting_date: date | None = None) -> int:
    """Post for every active account with a non-zero accumulator.

    Returns the count of accounts whose accumulator was non-zero.
    Accounts whose accumulator rounds to zero are not counted.
    """
    tenant_id = get_tenant_id()
    when = posting_date or date.today()
    stmt = select(SavingsAccount).where(
        SavingsAccount.tenant_id == tenant_id,
        SavingsAccount.status == "active",
    )
    posted = 0
    for account in db.session.execute(stmt).scalars().all():
        if post_account(account=account, posting_date=when) is not None:
            posted += 1
    return posted
