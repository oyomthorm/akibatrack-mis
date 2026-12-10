"""Share account lifecycle — get-or-create, list, below-minimum check.

A share account is created lazily on a member's first purchase of a
product. There is no separate "open account" flow: the first purchase
is the opening.

Shares accounts are never closed. A member with zero shares still has
an account; the account holds their history and is where future
purchases accumulate. The only way to leave is to exit the SACCO,
which redeems all shares but does not delete the account.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.shares.models import ShareAccount, ShareProduct


class AccountError(Exception):
    """A share-account operation cannot be completed as requested."""


class AccountNotFound(AccountError):
    """The requested share account does not exist in the current tenant."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _member_exists(member_id: int, tenant_id: int) -> bool:
    """Raw SQL, mirroring ``savings/account_service._member_exists``.

    The RLS policy on ``members`` applies at the database level, so
    this is safe without importing the members module.
    """
    row = db.session.execute(
        text("SELECT 1 FROM members WHERE id = :mid AND tenant_id = :tid"),
        {"mid": member_id, "tid": tenant_id},
    ).first()
    return row is not None


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def get_account(account_id: int) -> ShareAccount:
    tenant_id = get_tenant_id()
    acct = db.session.execute(
        select(ShareAccount).where(
            ShareAccount.tenant_id == tenant_id,
            ShareAccount.id == account_id,
        )
    ).scalar_one_or_none()
    if acct is None:
        raise AccountNotFound(f"share account {account_id} not found")
    return acct


def get_account_by_member_product(
    *,
    member_id: int,
    product_id: int,
) -> ShareAccount | None:
    """Return the member's account for a product, or ``None``."""
    tenant_id = get_tenant_id()
    return db.session.execute(
        select(ShareAccount).where(
            ShareAccount.tenant_id == tenant_id,
            ShareAccount.member_id == member_id,
            ShareAccount.product_id == product_id,
        )
    ).scalar_one_or_none()


def list_accounts(
    *,
    member_id: int | None = None,
    product_id: int | None = None,
) -> list[ShareAccount]:
    tenant_id = get_tenant_id()
    stmt = select(ShareAccount).where(ShareAccount.tenant_id == tenant_id)
    if member_id is not None:
        stmt = stmt.where(ShareAccount.member_id == member_id)
    if product_id is not None:
        stmt = stmt.where(ShareAccount.product_id == product_id)
    stmt = stmt.order_by(
        ShareAccount.member_id.asc(),
        ShareAccount.product_id.asc(),
    )
    return list(db.session.execute(stmt).scalars().all())


def below_minimum(account: ShareAccount) -> bool:
    """True when the account's holding is under its product's minimum.

    Reads ``account.product.minimum_shares``; the relationship is
    ``lazy="joined"`` so no extra query fires.
    """
    return account.shares_held < account.product.minimum_shares


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def get_or_create_account(
    *,
    member_id: int,
    product_id: int,
) -> ShareAccount:
    """Return the member's account for a product, creating it if absent.

    Idempotent. Validates member and product exist in this tenant;
    refuses if the product is inactive. A race between two purchases
    surfaces as ``AccountError`` from the unique constraint.
    """
    tenant_id = get_tenant_id()

    existing = get_account_by_member_product(
        member_id=member_id,
        product_id=product_id,
    )
    if existing is not None:
        return existing

    product = db.session.execute(
        select(ShareProduct).where(
            ShareProduct.tenant_id == tenant_id,
            ShareProduct.id == product_id,
        )
    ).scalar_one_or_none()
    if product is None:
        raise AccountError(f"share product {product_id} not found")
    if not product.active:
        raise AccountError(f"share product {product.code!r} is not active")
    if not _member_exists(member_id, tenant_id):
        raise AccountError(f"member {member_id} not found")

    acct = ShareAccount(
        tenant_id=tenant_id,
        member_id=member_id,
        product_id=product_id,
        shares_held=0,
        opened_at=datetime.now(UTC),
    )
    try:
        with db.session.begin_nested():
            db.session.add(acct)
            db.session.flush()
    except IntegrityError as exc:
        # Race: another caller created it between our SELECT and INSERT.
        # Re-read and return it.
        raced = get_account_by_member_product(
            member_id=member_id,
            product_id=product_id,
        )
        if raced is not None:
            return raced
        raise AccountError("could not create share account") from exc

    return acct
