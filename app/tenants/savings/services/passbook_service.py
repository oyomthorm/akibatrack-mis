"""Staff-facing savings passbook (Phase 3 Part 9).

Builds the context for a print-CSS passbook: the account header, a
transaction history over a date range, and the current balance. The
route renders it; the user prints it.

A passbook is a view. Nothing is written except the audit row the
route records (see ``_audit_print``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import select

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.savings.models import (
    SavingsAccount,
    SavingsProduct,
    SavingsTransaction,
)


def passbook_context(
    *,
    account: SavingsAccount,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    """Build the passbook context. Bounds are inclusive, None is open.

    The transaction list is ordered oldest-first. The page shows each
    row's ``balance_after`` so a reader can trace the running balance
    without arithmetic.
    """
    stmt = (
        select(SavingsTransaction)
        .where(SavingsTransaction.account_id == account.id)
        .order_by(
            SavingsTransaction.posted_at.asc(),
            SavingsTransaction.id.asc(),
        )
    )
    if start is not None:
        stmt = stmt.where(
            SavingsTransaction.posted_at
            >= datetime.combine(
                start,
                time.min,
                tzinfo=UTC,
            ),
        )
    if end is not None:
        stmt = stmt.where(
            SavingsTransaction.posted_at
            <= datetime.combine(
                end,
                time.max,
                tzinfo=UTC,
            ),
        )
    txns = list(db.session.execute(stmt).scalars().all())

    product = db.session.get(SavingsProduct, account.product_id)
    tenant = db.session.get(Tenant, account.tenant_id)

    return {
        "tenant_name": getattr(tenant, "name", None) or "SACCO",
        "account": account,
        "member": account.member,
        "product": product,
        "transactions": txns,
        "start": start,
        "end": end,
        "printed_on": date.today(),
        "current_balance": Decimal(account.balance),
        "total_credits": sum(
            (Decimal(t.amount) for t in txns if _is_credit(t.kind)),
            Decimal("0"),
        ),
        "total_debits": sum(
            (Decimal(t.amount) for t in txns if not _is_credit(t.kind)),
            Decimal("0"),
        ),
    }


def _is_credit(kind: str) -> bool:
    return kind in ("deposit", "interest", "adjustment_credit")
