"""Savings deposits and withdrawals.

A money movement is three writes in one transaction:
  1. Update ``savings_accounts.balance`` (row-locked).
  2. Insert a ``savings_transactions`` row.
  3. Post a balanced journal entry (ADR-0028).

If any step fails, the caller's transaction rolls back. There is no
window in which the member's balance and the SACCO's ledger disagree.
That is Phase 3's exit criterion 3, expressed here.

Concurrency (exit criterion 2): every balance mutation reads the
account row with ``SELECT ... FOR UPDATE``. Two concurrent deposits on
the same account serialize on that lock; neither loses the other's
write.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import lazyload

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.savings.models import (
    SavingsAccount,
    SavingsProduct,
    SavingsTransaction,
)

_MONEY = Decimal("0.01")


class TransactionError(Exception):
    """A savings transaction cannot be completed as requested."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def deposit(
    *,
    account_id: int,
    amount,
    actor_id: int | None,
    notes: str | None = None,
    posted_at: datetime | None = None,
) -> SavingsTransaction:
    """Credit ``amount`` to the account.

    Deposits are not subject to maker-checker (ADR-0025 §D2, §D14).
    """
    clean_amount = _validate_amount(amount)
    account = _lock_account(account_id)
    when = posted_at or datetime.now(UTC)

    if account.status != "active":
        raise TransactionError(f"cannot deposit into an account with status " f"{account.status!r}")

    account.balance = Decimal(account.balance) + clean_amount
    txn = _write_transaction(
        account=account,
        kind="deposit",
        amount=clean_amount,
        actor_id=actor_id,
        approver_id=None,
        approval_reason=None,
        notes=notes,
        posted_at=when,
    )

    _post_journal(
        source_kind="savings.deposit",
        source_id=txn.id,
        amount=clean_amount,
        debit_code="1000",  # Cash on Hand
        credit_code="2000",  # Member Savings
        posted_at=when,
    )
    return txn


def withdraw(
    *,
    account_id: int,
    amount,
    actor_id: int | None,
    approver_id: int | None = None,
    approval_reason: str | None = None,
    notes: str | None = None,
    override_minimum: bool = False,
    posted_at: datetime | None = None,
) -> SavingsTransaction:
    """Debit ``amount`` from the account.

    ``approver_id`` is required when the amount exceeds the tenant's
    maker-checker threshold. The route handler is responsible for
    obtaining it (via ``MakerCheckerService.require_approval``) before
    calling this function; the service only records it.

    ``override_minimum`` bypasses the product's minimum-balance floor.
    Only a manager should set it; the route gates the checkbox on
    ``savings.approve``.
    """
    clean_amount = _validate_amount(amount)
    account = _lock_account(account_id)
    when = posted_at or datetime.now(UTC)

    if account.status != "active":
        raise TransactionError(
            f"cannot withdraw from an account with status " f"{account.status!r}"
        )

    new_balance = Decimal(account.balance) - clean_amount
    if new_balance < 0:
        raise TransactionError("insufficient_funds")

    if not override_minimum:
        floor = _minimum_balance(account.product_id)
        if new_balance < floor:
            raise TransactionError(
                f"withdrawal would leave balance below the product " f"minimum of {floor}"
            )

    account.balance = new_balance
    txn = _write_transaction(
        account=account,
        kind="withdrawal",
        amount=clean_amount,
        actor_id=actor_id,
        approver_id=approver_id,
        approval_reason=approval_reason,
        notes=notes,
        posted_at=when,
    )

    _post_journal(
        source_kind="savings.withdrawal",
        source_id=txn.id,
        amount=clean_amount,
        debit_code="2000",  # Member Savings
        credit_code="1000",  # Cash on Hand
        posted_at=when,
    )
    return txn


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _validate_amount(value) -> Decimal:
    if value is None or isinstance(value, bool):
        raise TransactionError("amount must be a number")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise TransactionError("amount must be a number") from exc
    if not amount.is_finite():
        raise TransactionError("amount must be a finite number")
    if amount <= 0:
        raise TransactionError("amount must be positive")
    return amount.quantize(_MONEY, rounding=ROUND_HALF_UP)


def _lock_account(account_id: int) -> SavingsAccount:
    """Read the account row with ``FOR UPDATE``.

    ``lazyload`` overrides the model's ``lazy="joined"`` on member and
    product for this query only, so Postgres will accept ``FOR UPDATE``
    on a plain single-table row lock.
    """
    tenant_id = get_tenant_id()
    account = db.session.execute(
        select(SavingsAccount)
        .options(
            lazyload(SavingsAccount.member),
            lazyload(SavingsAccount.product),
        )
        .where(
            SavingsAccount.id == account_id,
            SavingsAccount.tenant_id == tenant_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if account is None:
        raise TransactionError(f"savings account {account_id} not found")
    return account


def _minimum_balance(product_id: int) -> Decimal:
    tenant_id = get_tenant_id()
    product = db.session.execute(
        select(SavingsProduct).where(
            SavingsProduct.id == product_id,
            SavingsProduct.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if product is None:
        return Decimal("0.00")
    return Decimal(product.minimum_balance)


def _write_transaction(
    *,
    account: SavingsAccount,
    kind: str,
    amount: Decimal,
    actor_id: int | None,
    approver_id: int | None,
    approval_reason: str | None,
    notes: str | None,
    posted_at: datetime,
) -> SavingsTransaction:
    txn = SavingsTransaction(
        tenant_id=account.tenant_id,
        account_id=account.id,
        kind=kind,
        amount=amount,
        balance_after=Decimal(account.balance),
        posted_at=posted_at,
        posted_by_user_id=actor_id,
        approved_by_user_id=approver_id,
        approval_reason=approval_reason,
        notes=notes,
    )
    db.session.add(txn)
    db.session.flush()
    return txn


def _post_journal(
    *,
    source_kind: str,
    source_id: int,
    amount: Decimal,
    debit_code: str,
    credit_code: str,
    posted_at: datetime,
) -> None:
    """Post the balanced entry for a savings movement (ADR-0028 §D7).

    Called inside the caller's transaction; the entry lands in the same
    commit as the balance update and the transaction row.
    """
    GLService.post(
        source_kind=source_kind,
        source_id=source_id,
        posting_date=posted_at.date(),
        lines=[
            {"code": debit_code, "debit": amount},
            {"code": credit_code, "credit": amount},
        ],
        tenant_id=get_tenant_id(),
    )
