"""Share statement (Phase 3 Part 9).

Builds the context for a print-CSS share statement. Merges share
movements (purchase, redeem, transfer in/out) and dividend
allocations into a single chronological list.

A statement is a view. Nothing is written except the audit row the
route records.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import select

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.shares.models import (
    DividendAllocation,
    ShareAccount,
    ShareProduct,
    ShareTransaction,
)


def statement_context(
    *,
    account: ShareAccount,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Build the share-statement context.

    The ``entries`` list interleaves share transactions and dividend
    allocations in chronological order. Each entry has a ``kind``
    (``purchase``, ``redeem``, ``transfer_in``, ``transfer_out``,
    ``dividend``), a date, and the fields relevant to its type.
    """
    lo = datetime.combine(start, time.min, tzinfo=UTC) if start else None
    hi = datetime.combine(end, time.max, tzinfo=UTC) if end else None

    share_stmt = (
        select(ShareTransaction)
        .where(ShareTransaction.account_id == account.id)
        .order_by(
            ShareTransaction.posted_at.asc(),
            ShareTransaction.id.asc(),
        )
    )
    if lo is not None:
        share_stmt = share_stmt.where(
            ShareTransaction.posted_at >= lo,
        )
    if hi is not None:
        share_stmt = share_stmt.where(
            ShareTransaction.posted_at <= hi,
        )
    share_txns = list(db.session.execute(share_stmt).scalars().all())

    div_stmt = (
        select(DividendAllocation)
        .where(DividendAllocation.share_account_id == account.id)
        .order_by(
            DividendAllocation.created_at.asc(),
            DividendAllocation.id.asc(),
        )
    )
    if lo is not None:
        div_stmt = div_stmt.where(
            DividendAllocation.created_at >= lo,
        )
    if hi is not None:
        div_stmt = div_stmt.where(
            DividendAllocation.created_at <= hi,
        )
    dividends = list(db.session.execute(div_stmt).scalars().all())

    entries = []
    for t in share_txns:
        entries.append(
            {
                "kind": t.kind,
                "date": t.posted_at,
                "shares": int(t.shares),
                "amount": Decimal(t.amount),
                "notes": t.notes,
            }
        )
    for d in dividends:
        entries.append(
            {
                "kind": "dividend",
                "date": d.created_at,
                "shares": None,
                "amount": Decimal(d.amount),
                "shares_at_ex_date": int(d.shares_at_ex_date),
                "notes": None,
            }
        )
    entries.sort(key=lambda e: e["date"])

    product = db.session.get(ShareProduct, account.product_id)
    tenant = db.session.get(Tenant, account.tenant_id)

    par_value = Decimal(product.par_value) if product else Decimal("0")
    shares_held = int(account.shares_held or 0)

    return {
        "tenant_name": getattr(tenant, "name", None) or "SACCO",
        "account": account,
        "member": account.member,
        "product": product,
        "entries": entries,
        "start": start,
        "end": end,
        "printed_on": date.today(),
        "shares_held": shares_held,
        "par_value": par_value,
        "total_value": (par_value * shares_held).quantize(
            Decimal("0.01"),
        ),
        "total_dividends": sum(
            (Decimal(d.amount) for d in dividends),
            Decimal("0"),
        ),
    }
