"""Dividend declaration and allocation (ADR-0029).

One entry point — ``declare_and_allocate`` — writes the declaration,
its per-member allocations, and the aggregate GL entry, all in the
caller's transaction. The plan's §3.1 named this file as a Part 6a
deliverable.

The allocation algorithm is the largest-remainder method
(ADR-0029 §D4): floor each exact entitlement to cents, then
distribute residual cents by fractional remainder. The allocations
therefore sum to ``total_amount`` exactly, and the single GL entry
that posts that total balances without a suspense account.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from sqlalchemy import case, func, select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.shares.models import (
    DividendAllocation,
    DividendDeclaration,
    ShareAccount,
    ShareTransaction,
)

_CENT = Decimal("0.01")


class DividendError(Exception):
    """Raised on refusal. ``code`` is stable and UI-switchable."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def allocate_amounts(
    *,
    total_amount: Decimal,
    holdings: list[tuple[int, int]],
) -> list[tuple[int, Decimal]]:
    """Split ``total_amount`` pro-rata by ``holdings``, largest-remainder.

    ``holdings`` is a list of ``(account_id, shares_held)``. Returned
    list preserves the input order. Amounts sum to ``total_amount``
    exactly.

    Pure — no database. Unit-tested in
    ``tests/unit/test_dividend_allocation.py``.
    """
    if total_amount is None or Decimal(total_amount) <= 0:
        raise DividendError("invalid_amount")

    positive = [(a, s) for a, s in holdings if s > 0]
    if not positive:
        raise DividendError("no_eligible_holders")

    total_shares = sum(s for _, s in positive)
    total_amount = Decimal(total_amount)

    exact = [(a, Decimal(s) * total_amount / Decimal(total_shares)) for a, s in positive]
    floored = [(a, amt.quantize(_CENT, rounding=ROUND_DOWN)) for a, amt in exact]

    floor_sum = sum((amt for _, amt in floored), Decimal("0"))
    residual = total_amount - floor_sum
    residual_cents = int(
        (residual / _CENT).to_integral_value(
            rounding=ROUND_HALF_UP,
        )
    )

    # By construction 0 <= residual_cents < len(positive). Guard the
    # invariant; if it ever trips, the arithmetic is wrong and we
    # want a loud failure, not a silent misposting.
    if not (0 <= residual_cents <= len(positive)):
        raise DividendError("allocation_residual_out_of_range")

    remainders = [
        (a, ex - fl, s) for (a, ex), (_, fl), (_, s) in zip(exact, floored, positive, strict=False)
    ]
    # Largest fractional remainder first; tie-break on shares desc,
    # then account_id asc for determinism.
    remainders.sort(key=lambda t: (-t[1], -t[2], t[0]))

    additions: dict[int, Decimal] = {}
    for a, _, _ in remainders[:residual_cents]:
        additions[a] = additions.get(a, Decimal("0")) + _CENT

    by_account = {a: fl + additions.get(a, Decimal("0")) for a, fl in floored}
    # Return in input order.
    return [(a, by_account[a]) for a, _ in positive]


# ---------------------------------------------------------------------------
# Ledger snapshot
# ---------------------------------------------------------------------------

_POSITIVE_KINDS = ("purchase", "transfer_in")
_NEGATIVE_KINDS = ("redeem", "transfer_out")


def _holdings_by_account(*, as_of: date) -> dict[int, int]:
    """Reconstruct share counts per account as of end of ``as_of``.

    Dividends do not move shares and are excluded. Adjustments are
    excluded — their sign is ambiguous; corrections belong in paired
    redeem/purchase rows. See ADR-0029 §D3.
    """
    tenant_id = get_tenant_id()
    end = datetime.combine(
        as_of,
        time.max,
        tzinfo=UTC,
    )
    pos = case(
        (ShareTransaction.kind.in_(_POSITIVE_KINDS), ShareTransaction.shares),
        else_=0,
    )
    neg = case(
        (ShareTransaction.kind.in_(_NEGATIVE_KINDS), ShareTransaction.shares),
        else_=0,
    )
    stmt = (
        select(
            ShareTransaction.account_id,
            func.coalesce(func.sum(pos), 0).label("p"),
            func.coalesce(func.sum(neg), 0).label("n"),
        )
        .where(
            ShareTransaction.tenant_id == tenant_id,
            ShareTransaction.posted_at <= end,
        )
        .group_by(ShareTransaction.account_id)
    )
    rows = db.session.execute(stmt).all()
    return {r.account_id: int(r.p) - int(r.n) for r in rows}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def declare_and_allocate(
    *,
    total_amount: Decimal,
    declared_on: date,
    ex_date: date,
    declared_by_user_id: int,
    notes: str | None = None,
) -> DividendDeclaration:
    """Declare a dividend and write its allocations and GL entry.

    Caller owns the transaction boundary. On success ``declaration``
    is flushed and its ``allocations`` list is populated; the GL
    entry for ``total_amount`` is posted under
    ``source_kind = 'shares.dividend'``.
    """
    tenant_id = get_tenant_id()
    today = date.today()

    if total_amount is None or Decimal(total_amount) <= 0:
        raise DividendError("invalid_amount")
    if ex_date > today:
        raise DividendError(
            "ex_date_in_future",
            "The ex-date cannot be in the future.",
        )
    if ex_date < declared_on:
        raise DividendError(
            "ex_date_before_declared_on",
            "The ex-date must be on or after the declared-on date.",
        )

    total_amount = Decimal(total_amount).quantize(_CENT)

    raw = _holdings_by_account(as_of=ex_date)
    account_ids = [a for a, s in raw.items() if s > 0]
    if not account_ids:
        raise DividendError(
            "no_eligible_holders",
            "No share accounts hold shares at the ex-date.",
        )

    accounts = {
        a.id: a
        for a in db.session.execute(
            select(ShareAccount).where(
                ShareAccount.tenant_id == tenant_id,
                ShareAccount.id.in_(account_ids),
            )
        )
        .scalars()
        .all()
    }

    eligible = [(acct_id, raw[acct_id]) for acct_id in account_ids if acct_id in accounts]
    if not eligible:
        raise DividendError(
            "no_eligible_holders",
            "No live share accounts hold shares at the ex-date.",
        )

    amounts = allocate_amounts(
        total_amount=total_amount,
        holdings=eligible,
    )
    total_shares = sum(s for _, s in eligible)

    declaration = DividendDeclaration(
        tenant_id=tenant_id,
        declared_on=declared_on,
        ex_date=ex_date,
        total_amount=total_amount,
        total_shares=total_shares,
        rate_per_share=(total_amount / Decimal(total_shares)).quantize(Decimal("0.000001")),
        status="allocated",
        declared_by_user_id=declared_by_user_id,
        notes=notes,
    )
    db.session.add(declaration)
    db.session.flush()

    for (acct_id, amount), (_, shares) in zip(amounts, eligible, strict=False):
        db.session.add(
            DividendAllocation(
                tenant_id=tenant_id,
                declaration_id=declaration.id,
                share_account_id=acct_id,
                member_id=accounts[acct_id].member_id,
                shares_at_ex_date=shares,
                amount=amount,
            )
        )
    db.session.flush()

    GLService.post(
        source_kind="shares.dividend",
        source_id=declaration.id,
        posting_date=ex_date,
        lines=[
            {"code": "3000", "debit": total_amount},
            {"code": "2010", "credit": total_amount},
        ],
        tenant_id=tenant_id,
    )

    return declaration
