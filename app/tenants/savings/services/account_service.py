"""Savings account lifecycle — open, close, list, get.

Owns the ``savings_accounts`` table. The account's balance is not
touched here; that is the transaction service (Part 3). This module
only creates, reads, and closes accounts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Integer, cast, func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.savings.models import (
    ACCOUNT_STATUSES,
    SavingsAccount,
    SavingsProduct,
)
from app.tenants.savings.services import interest_service, transaction_service

_ACCOUNT_NO_PREFIX = "SAV-"
_ACCOUNT_NO_WIDTH = 8
_ACCOUNT_NO_REGEX = r"^SAV-[0-9]+$"


class AccountError(Exception):
    """A savings-account operation cannot be completed as requested."""


class AccountNotFound(AccountError):
    """The requested account does not exist in the current tenant."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def next_account_no() -> str:
    """Generate the next tenant-scoped account number.

    Format ``SAV-NNNNNNNN``. Derived from the highest existing account
    number for the tenant. Not concurrency-safe on its own — the
    ``ux_savings_accounts_tenant_account_no`` unique constraint is the
    truth; a lost race surfaces as ``AccountError``.
    """
    tenant_id = get_tenant_id()
    highest = db.session.execute(
        select(func.max(cast(func.substring(SavingsAccount.account_no, 5), Integer))).where(
            SavingsAccount.tenant_id == tenant_id,
            SavingsAccount.account_no.op("~")(_ACCOUNT_NO_REGEX),
        )
    ).scalar()
    seq = (highest or 0) + 1
    return f"{_ACCOUNT_NO_PREFIX}{seq:0{_ACCOUNT_NO_WIDTH}d}"


def _validate_account_no(raw: object) -> str:
    if not isinstance(raw, str):
        raise AccountError("account_no must be a string")
    no = raw.strip().upper()
    if not no:
        raise AccountError("account_no is required")
    if len(no) > 20:
        raise AccountError("account_no must be at most 20 characters")
    if not all(ch.isalnum() or ch in "-_" for ch in no):
        raise AccountError(
            "account_no may contain only letters, digits, hyphens, " "and underscores"
        )
    return no


def _member_exists(member_id: int, tenant_id: int) -> bool:
    """Confirm the member exists in this tenant.

    Raw SQL rather than an ORM import: the RLS policy on ``members``
    applies at the database level, so this is safe without pulling the
    members module into the savings service.
    """
    row = db.session.execute(
        text("SELECT 1 FROM members WHERE id = :mid AND tenant_id = :tid"),
        {"mid": member_id, "tid": tenant_id},
    ).first()
    return row is not None


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def get_account(account_id: int) -> SavingsAccount:
    tenant_id = get_tenant_id()
    acct = db.session.execute(
        select(SavingsAccount).where(
            SavingsAccount.tenant_id == tenant_id,
            SavingsAccount.id == account_id,
        )
    ).scalar_one_or_none()
    if acct is None:
        raise AccountNotFound(f"savings account {account_id} not found")
    return acct


def get_account_by_no(account_no: str) -> SavingsAccount:
    tenant_id = get_tenant_id()
    no = _validate_account_no(account_no)
    acct = db.session.execute(
        select(SavingsAccount).where(
            SavingsAccount.tenant_id == tenant_id,
            SavingsAccount.account_no == no,
        )
    ).scalar_one_or_none()
    if acct is None:
        raise AccountNotFound(f"savings account {no!r} not found")
    return acct


def list_accounts(
    *,
    member_id: int | None = None,
    product_id: int | None = None,
    status: str | None = None,
) -> list[SavingsAccount]:
    tenant_id = get_tenant_id()
    stmt = select(SavingsAccount).where(SavingsAccount.tenant_id == tenant_id)
    if member_id is not None:
        stmt = stmt.where(SavingsAccount.member_id == member_id)
    if product_id is not None:
        stmt = stmt.where(SavingsAccount.product_id == product_id)
    if status is not None:
        if status not in ACCOUNT_STATUSES:
            raise AccountError(f"status must be one of: {', '.join(ACCOUNT_STATUSES)}")
        stmt = stmt.where(SavingsAccount.status == status)
    stmt = stmt.order_by(SavingsAccount.account_no.asc())
    return list(db.session.execute(stmt).scalars().all())


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def open_account(
    *,
    member_id: int,
    product_id: int,
    account_no: str | None = None,
) -> SavingsAccount:
    """Open a savings account.

    Business rules:
      * The product must exist in this tenant and be active.
      * The member must exist in this tenant.
      * A member may hold at most one active account per product.
      * ``account_no`` is generated if not supplied.
    """
    tenant_id = get_tenant_id()

    product = db.session.execute(
        select(SavingsProduct).where(
            SavingsProduct.tenant_id == tenant_id,
            SavingsProduct.id == product_id,
        )
    ).scalar_one_or_none()
    if product is None:
        raise AccountError(f"savings product {product_id} not found")
    if not product.active:
        raise AccountError(f"savings product {product.code!r} is not active")

    if not _member_exists(member_id, tenant_id):
        raise AccountError(f"member {member_id} not found")

    existing = db.session.execute(
        select(SavingsAccount.id).where(
            SavingsAccount.tenant_id == tenant_id,
            SavingsAccount.member_id == member_id,
            SavingsAccount.product_id == product_id,
            SavingsAccount.status == "active",
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise AccountError("member already has an active account for this product")

    clean_no = _validate_account_no(account_no) if account_no is not None else next_account_no()

    acct = SavingsAccount(
        tenant_id=tenant_id,
        member_id=member_id,
        product_id=product_id,
        account_no=clean_no,
        status="active",
        opened_at=datetime.now(UTC),
        balance=0,
    )
    try:
        with db.session.begin_nested():
            db.session.add(acct)
            db.session.flush()
    except IntegrityError as exc:
        raise AccountError(f"account number {clean_no!r} already in use") from exc

    return acct


def close_account(
    account_id: int,
    *,
    closed_by_user_id: int | None = None,
    force: bool = False,
) -> SavingsAccount:
    """Close a savings account.

    Refuses when the balance is non-zero unless ``force=True``. A force
    close is a manager decision made outside this function.
    """
    acct = get_account(account_id)
    if acct.status == "closed":
        raise AccountError("account is already closed")
    if acct.balance != 0 and not force:
        raise AccountError("cannot close an account with a non-zero balance")
    acct.status = "closed"
    acct.closed_at = datetime.now(UTC)
    acct.closed_by_user_id = closed_by_user_id
    db.session.flush()
    return acct


def settle_and_close(
    *,
    account_id: int,
    actor_id: int | None,
    approver_id: int | None = None,
    approval_reason: str | None = None,
    force: bool = False,
) -> SavingsAccount:
    """Close an account, paying out principal and accrued interest.

    Per ADR-0024 §D11: any accrued-but-unposted interest is posted
    first, then the full balance is withdrawn, then the account is
    closed at zero. Two ledger transactions result — one ``interest``,
    one ``withdrawal`` — which keeps the journal honest. The member
    sees a single payout, but the books show the components.

    ``approver_id`` is passed through to the withdrawal. A large
    closing balance is a large cash-out, so it is subject to the
    maker-checker threshold (ADR-0025 §D2). The route handler is
    responsible for obtaining the approval; this function only
    records it.

    ``force`` bypasses the product minimum-balance floor on the final
    withdrawal. A closing withdrawal is, by definition, going to zero,
    so the floor does not apply — but the caller has to say so
    explicitly rather than relying on a default.
    """
    account = get_account(account_id)
    if account.status == "closed":
        raise AccountError("account is already closed")

    from datetime import date as _date

    today = _date.today()

    # 1. Accrue through today. Idempotent: if the daily runner already
    #    ran, this adds zero.
    interest_service.accrue_account(account=account, as_of=today)

    # 2. Post the accumulated interest, if any. Creates an ``interest``
    #    transaction and a balanced journal entry. The balance is now
    #    principal + rounded interest.
    interest_service.post_account(account=account, posting_date=today)

    # 3. Withdraw the full balance. This is the cash-out. If the
    #    amount exceeds the tenant's maker-checker threshold, the
    #    caller must have already supplied ``approver_id``.
    if Decimal(account.balance) > 0:
        transaction_service.withdraw(
            account_id=account.id,
            amount=account.balance,
            actor_id=actor_id,
            approver_id=approver_id,
            approval_reason=approval_reason,
            notes="Account closing settlement",
            override_minimum=True,
        )

    # 4. Close at zero.
    return close_account(
        account_id,
        closed_by_user_id=actor_id,
        force=force,
    )
