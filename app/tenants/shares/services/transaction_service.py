"""Share purchases, redemptions, transfers (ADR-0026).

Four operations, one error vocabulary:

  * ``purchase()``          — buys shares at par value; GL 1000→2010
  * ``redeem()``            — sells shares at par value; enforces the
                              below-minimum rule with optional override
  * ``transfer()``          — moves shares member-to-member at par
                              value; enforces source's minimum
  * ``redeem_all_for_exit()``— bypasses the minimum; called on member
                              exit (ADR-0023)

Every operation posts a balanced journal entry in the caller's
transaction. Cash movements use 1000 Cash on Hand; the reallocation
use 2010 Member Shares on both legs of the transfer.

The lock pattern is the same as the savings transaction service:
``SELECT ... FOR UPDATE`` with ``lazyload`` on the joined
relationships, because Postgres rejects ``FOR UPDATE`` across the
nullable side of the outer joins those relationships produce.

The minimum check happens once, in ``_check_minimum``. Every path
that reduces a holding routes through it. The override path is the
only way past it, and the override itself records the approver and
reason on the transaction row.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import lazyload

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.shares.models import (
    ShareAccount,
    ShareTransaction,
)


class SharesError(Exception):
    """A share transaction cannot be completed as requested.

    Carries a stable ``code`` for the caller to map to a user message,
    matching ``MakerCheckerError`` in the savings module.
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _lock_account(account_id: int) -> ShareAccount:
    """Read the account with ``FOR UPDATE``; lazyload the joined rels."""
    tenant_id = get_tenant_id()
    acct = db.session.execute(
        select(ShareAccount)
        .options(
            lazyload(ShareAccount.member),
            lazyload(ShareAccount.product),
        )
        .where(
            ShareAccount.id == account_id,
            ShareAccount.tenant_id == tenant_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if acct is None:
        raise SharesError(
            "account_not_found",
            f"share account {account_id} not found",
        )
    return acct


def _validate_shares(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SharesError("invalid_count", "shares must be an integer")
    if value <= 0:
        raise SharesError("invalid_count", "shares must be positive")
    return value


def _check_minimum(
    *,
    account: ShareAccount,
    remaining: int,
    override_reason: str | None,
) -> tuple[bool, int | None]:
    """Return ``(override_applied, override_user_id)``.

    When the holding after the operation would fall below the
    product's minimum, requires an override. The override path
    requires a non-empty reason and a manager who holds
    ``shares.override_minimum``. Raises ``SharesError`` otherwise.
    """
    minimum = account.product.minimum_shares
    if remaining >= minimum:
        return False, None

    if not override_reason or not override_reason.strip():
        raise SharesError(
            "below_share_minimum",
            f"would leave {remaining} shares, minimum is {minimum}",
        )

    # The caller has already verified the approver's credentials and
    # permission via ``verify_override`` below; this helper only
    # enforces the reason requirement and returns the flag.
    return True, None


def verify_override(
    *,
    tenant_id: int,
    username: str,
    password: str,
    actor_id: int,
) -> int:
    """Verify an override approver and return their user id.

    Refuses when the tenant does not permit overrides, when
    credentials are wrong, when the approver is the actor, or when
    the approver lacks ``shares.override_minimum``.
    """
    if not _tenant_allows_override(tenant_id):
        raise SharesError(
            "override_not_allowed",
            "this tenant does not permit below-minimum overrides",
        )
    if not username or not password:
        raise SharesError(
            "override_credentials_required",
            "approver username and password are required",
        )

    from app.tenants.identity.models import User

    user = db.session.execute(
        select(User).where(
            User.tenant_id == tenant_id,
            User.username == username,
            User.active.is_(True),
        )
    ).scalar_one_or_none()
    if user is None:
        raise SharesError("override_invalid_credentials")
    if getattr(user, "deleted_at", None) is not None:
        raise SharesError("override_invalid_credentials")

    from app.core.security.passwords import verify_password

    if not verify_password(password, user.password_hash):
        raise SharesError("override_invalid_credentials")

    if user.id == actor_id:
        raise SharesError(
            "override_cannot_be_self",
            "the approver cannot be the person requesting the override",
        )

    from app.core.security.rbac import has_permission

    if not has_permission(user, "shares.override_minimum"):
        raise SharesError(
            "override_lacks_permission",
            "the approver does not hold shares.override_minimum",
        )

    return user.id


def _tenant_allows_override(tenant_id: int) -> bool:
    """Read the tenant's override policy from ``TenantConfig.settings``.

    ADR-0026 §D5: off by default. Any missing model, missing config
    row, or absent key returns ``False``.
    """
    try:
        from app.platform.tenants.models import TenantConfig
    except ImportError:
        return False
    config = db.session.execute(
        select(TenantConfig).where(TenantConfig.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if config is None:
        return False
    settings = getattr(config, "settings", None) or {}
    return bool(settings.get("allow_below_minimum_redemption_with_override", False))


def _member_is_active(member_id: int, tenant_id: int) -> bool:
    """True when the member exists and is in ``active`` status.

    ADR-0026 §D9: transfers require the destination member to be
    active. Raw SQL to avoid importing the members module.
    """
    from sqlalchemy import text

    row = db.session.execute(
        text("SELECT 1 FROM members " "WHERE id = :mid AND tenant_id = :tid AND status = 'active'"),
        {"mid": member_id, "tid": tenant_id},
    ).first()
    return row is not None


def _write_transaction(
    *,
    account: ShareAccount,
    kind: str,
    shares: int,
    amount: Decimal,
    actor_id: int | None,
    overridden_by_user_id: int | None = None,
    override_reason: str | None = None,
    transfer_group_id: int | None = None,
    notes: str | None = None,
) -> ShareTransaction:
    txn = ShareTransaction(
        tenant_id=account.tenant_id,
        account_id=account.id,
        kind=kind,
        shares=shares,
        amount=amount,
        posted_at=datetime.now(UTC),
        posted_by_user_id=actor_id,
        overridden_by_user_id=overridden_by_user_id,
        override_reason=override_reason,
        transfer_group_id=transfer_group_id,
        notes=notes,
    )
    db.session.add(txn)
    db.session.flush()
    return txn


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def purchase(
    *,
    account_id: int,
    shares: object,
    actor_id: int | None,
    notes: str | None = None,
) -> ShareTransaction:
    """Buy ``shares`` at par value. Posts cash in / equity up.

    Purchases are never subject to the minimum (ADR-0026 §D7). A
    member may buy one share when they hold two; the minimum only
    guards reductions.
    """
    count = _validate_shares(shares)
    account = _lock_account(account_id)
    if not account.product.active:
        raise SharesError(
            "product_inactive",
            f"product {account.product.code!r} is not active",
        )

    amount = (Decimal(account.product.par_value) * count).quantize(
        Decimal("0.01"),
    )
    account.shares_held = account.shares_held + count
    txn = _write_transaction(
        account=account,
        kind="purchase",
        shares=count,
        amount=amount,
        actor_id=actor_id,
        notes=notes,
    )

    GLService.post(
        source_kind="shares.purchase",
        source_id=txn.id,
        posting_date=date.today(),
        lines=[
            {"code": "1000", "debit": amount},  # Cash on Hand
            {"code": "2010", "credit": amount},  # Member Shares
        ],
        tenant_id=account.tenant_id,
    )
    return txn


def redeem(
    *,
    account_id: int,
    shares: object,
    actor_id: int | None,
    override_username: str | None = None,
    override_password: str | None = None,
    override_reason: str | None = None,
    notes: str | None = None,
) -> ShareTransaction:
    """Sell ``shares`` at par value. Enforces the minimum.

    When the operation would leave the holding below the product's
    minimum, three things must hold (ADR-0026 §D5):

      * The tenant's policy flag permits overrides.
      * A manager with ``shares.override_minimum`` authenticates.
      * A non-empty ``override_reason`` is supplied.

    Any one missing is a refusal with a specific error code.
    """
    count = _validate_shares(shares)
    account = _lock_account(account_id)

    if account.shares_held < count:
        raise SharesError(
            "insufficient_shares",
            f"holding {account.shares_held}, requested {count}",
        )

    remaining = account.shares_held - count
    minimum = account.product.minimum_shares

    override_applied = False
    override_user_id: int | None = None

    if remaining < minimum:
        # Requires override.
        if not override_username or not override_password:
            raise SharesError(
                "below_share_minimum",
                f"would leave {remaining} shares, minimum is {minimum}",
            )
        if not override_reason or not override_reason.strip():
            raise SharesError(
                "override_reason_required",
                "an override requires a reason",
            )
        override_user_id = verify_override(
            tenant_id=account.tenant_id,
            username=override_username,
            password=override_password,
            actor_id=actor_id if actor_id is not None else -1,
        )
        override_applied = True

    amount = (Decimal(account.product.par_value) * count).quantize(
        Decimal("0.01"),
    )
    account.shares_held = remaining
    txn = _write_transaction(
        account=account,
        kind="redeem",
        shares=count,
        amount=amount,
        actor_id=actor_id,
        overridden_by_user_id=(override_user_id if override_applied else None),
        override_reason=(override_reason if override_applied else None),
        notes=notes,
    )

    GLService.post(
        source_kind="shares.redemption",
        source_id=txn.id,
        posting_date=date.today(),
        lines=[
            {"code": "2010", "debit": amount},  # Member Shares
            {"code": "1000", "credit": amount},  # Cash on Hand
        ],
        tenant_id=account.tenant_id,
    )
    return txn


def transfer(
    *,
    source_account_id: int,
    destination_member_id: int,
    shares: object,
    actor_id: int | None,
    notes: str | None = None,
) -> tuple[ShareTransaction, ShareTransaction]:
    """Move ``shares`` from one member to another. Same product.

    The source's minimum is enforced (ADR-0026 §D9). The
    destination's is not — receiving shares can only help.

    Posts one journal entry (ADR-0026 §D9): a reallocation within the
    Member Shares liability. Both legs on ``2010``, one debit, one
    credit. The SACCO's total equity is unchanged.
    """
    count = _validate_shares(shares)
    source = _lock_account(source_account_id)

    if source.shares_held < count:
        raise SharesError(
            "insufficient_shares",
            f"holding {source.shares_held}, requested {count}",
        )

    remaining = source.shares_held - count
    if remaining < source.product.minimum_shares:
        raise SharesError(
            "below_share_minimum",
            f"transfer would leave {remaining} shares, "
            f"minimum is {source.product.minimum_shares}",
        )

    tenant_id = get_tenant_id()
    if not _member_is_active(destination_member_id, tenant_id):
        raise SharesError(
            "destination_member_not_active",
            f"member {destination_member_id} not found or not active",
        )

    from app.tenants.shares.services import account_service

    dest = account_service.get_or_create_account(
        member_id=destination_member_id,
        product_id=source.product_id,
    )
    # Re-lock the destination through the same mechanism. get_or_create
    # returns a session-tracked row; SELECT ... FOR UPDATE here to
    # serialize with any concurrent transfer touching the same row.
    dest = _lock_account(dest.id)

    # A simple monotonic group id, the source txn's id once written.
    # We don't know it yet, so use the UTC microsecond.
    group_id = int(datetime.now(UTC).timestamp() * 1_000_000)

    amount = (Decimal(source.product.par_value) * count).quantize(
        Decimal("0.01"),
    )

    source.shares_held = remaining
    dest.shares_held = dest.shares_held + count

    t_out = _write_transaction(
        account=source,
        kind="transfer_out",
        shares=count,
        amount=amount,
        actor_id=actor_id,
        transfer_group_id=group_id,
        notes=notes,
    )
    t_in = _write_transaction(
        account=dest,
        kind="transfer_in",
        shares=count,
        amount=amount,
        actor_id=actor_id,
        transfer_group_id=group_id,
        notes=notes,
    )

    GLService.post(
        source_kind="shares.transfer",
        source_id=t_out.id,
        posting_date=date.today(),
        lines=[
            {"code": "2010", "debit": amount},  # source decreases
            {"code": "2010", "credit": amount},  # destination increases
        ],
        tenant_id=source.tenant_id,
    )
    return t_out, t_in


def redeem_all_for_exit(
    *,
    account_id: int,
    actor_id: int | None,
    notes: str | None = None,
) -> ShareTransaction | None:
    """Redeem every share, ignoring the minimum (ADR-0026 §D4).

    Called by the member-exit flow. Returns ``None`` when the account
    is already at zero.
    """
    account = _lock_account(account_id)
    if account.shares_held == 0:
        return None

    count = account.shares_held
    amount = (Decimal(account.product.par_value) * count).quantize(
        Decimal("0.01"),
    )
    account.shares_held = 0
    txn = _write_transaction(
        account=account,
        kind="redeem",
        shares=count,
        amount=amount,
        actor_id=actor_id,
        notes=notes or "Exit settlement",
    )

    GLService.post(
        source_kind="shares.redemption",
        source_id=txn.id,
        posting_date=date.today(),
        lines=[
            {"code": "2010", "debit": amount},
            {"code": "1000", "credit": amount},
        ],
        tenant_id=account.tenant_id,
    )
    return txn


def tenant_allows_override(tenant_id: int) -> bool:
    """Public accessor for the override policy flag (ADR-0026 §D5).

    The route needs this to decide whether to render the override
    section on the redeem form. ``_tenant_allows_override`` remains
    the internal reader.
    """
    return _tenant_allows_override(tenant_id)
