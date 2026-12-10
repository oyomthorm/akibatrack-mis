"""Maker-checker for withdrawals and share redemptions (ADR-0025).

The rule: any cash-out above a per-tenant threshold requires a second
person's credentials. That person must be a different user, active,
in the same tenant, and hold ``transactions.approve``.

This module is deliberately narrow. It owns the threshold, the
credential check, and the four refusal codes. It does not own the
transaction — the caller decides what to do with the returned
approver id.

Refusal codes (ADR-0025 §D5–§D7):
  * ``approval_required``           — approval needed, none supplied
  * ``approval_invalid_credentials``— username or password wrong
  * ``self_approval_refused``       — maker and approver are the same
  * ``approver_lacks_permission``   — approver's role lacks the permission
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.extensions import db

DEFAULT_THRESHOLD = 500_000  # UGX, per ADR-0025 §D1

APPROVAL_PERMISSION = "transactions.approve"


class MakerCheckerError(Exception):
    """Approval was required and could not be satisfied."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Threshold
# ---------------------------------------------------------------------------


def get_threshold(tenant_id: int) -> int:
    """Return the tenant's maker-checker threshold.

    Reads ``TenantConfig.settings["maker_checker_threshold"]`` if
    present, else the ADR-0025 §D1 default. Any missing model, missing
    config row, or non-integer value falls back to the default — a
    missing config should never block a transaction.
    """
    try:
        from app.platform.tenants.models import TenantConfig
    except ImportError:  # pragma: no cover
        return DEFAULT_THRESHOLD

    config = db.session.execute(
        select(TenantConfig).where(TenantConfig.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if config is None:
        return DEFAULT_THRESHOLD

    settings = getattr(config, "settings", None) or {}
    raw = settings.get("maker_checker_threshold")
    if raw is None:
        return DEFAULT_THRESHOLD
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_THRESHOLD
    if value < 0:
        return DEFAULT_THRESHOLD
    return value


def is_required(tenant_id: int, amount: Decimal) -> bool:
    """``True`` when ``amount`` strictly exceeds the tenant threshold.

    Strict-greater, not greater-or-equal: exactly the threshold does
    not require approval (ADR-0025 §D3).

    Edition gating ([95]): when the SOD feature flag is off for the
    current tenant's edition (group/vsla), returns False regardless of
    amount. The flag is checked once at the decision boundary, not
    threaded through every downstream helper. See ``is_sod_enforced``
    in ``app/core/security/sod.py`` for edition semantics.
    """
    from app.core.security.sod import is_sod_enforced

    if not is_sod_enforced():
        return False
    return Decimal(amount) > Decimal(get_threshold(tenant_id))


# ---------------------------------------------------------------------------
# Approval
# ---------------------------------------------------------------------------


def require_approval(
    *,
    tenant_id: int,
    amount: Decimal,
    maker_user_id: int,
    approver_username: str | None,
    approver_password: str | None,
) -> int | None:
    """Return the approver's user id, or ``None`` if not required.

    Raises ``MakerCheckerError`` for each of the four refusal codes.
    """
    if not is_required(tenant_id, amount):
        return None

    if not approver_username or not approver_password:
        raise MakerCheckerError("approval_required")

    approver = _verify_credentials(
        tenant_id,
        approver_username,
        approver_password,
    )
    if approver is None:
        raise MakerCheckerError("approval_invalid_credentials")

    if approver.id == maker_user_id:
        raise MakerCheckerError("self_approval_refused")

    if not _holds_approval_permission(approver):
        raise MakerCheckerError("approver_lacks_permission")

    return approver.id


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _verify_credentials(tenant_id: int, username: str, password: str):
    """Return the User row if credentials verify, else ``None``.

    Deliberately returns ``None`` for every failure — wrong username,
    wrong password, inactive user — so a caller cannot distinguish
    "no such user" from "wrong password" by the exception raised.
    """
    from app.tenants.identity.models import User

    user = db.session.execute(
        select(User).where(
            User.tenant_id == tenant_id,
            User.username == username,
            User.active.is_(True),
        )
    ).scalar_one_or_none()
    if user is None:
        return None
    # Soft-deleted users are filtered by the model's SoftDeleteMixin;
    # if the mixin uses a query filter rather than a column check, the
    # ``User.deleted_at.is_(None)`` clause may be needed here instead.
    if getattr(user, "deleted_at", None) is not None:
        return None

    # ``verify_password`` lives with the auth primitives. Adjust the
    # import path if the module differs.
    from app.core.security.passwords import verify_password

    if not verify_password(password, user.password_hash):
        return None
    return user


def _holds_approval_permission(user) -> bool:
    """True when the user has ``transactions.approve``.

    Delegates to the RBAC module. ``has_permission`` handles the
    resource-wildcard (``transactions.*``) and action-wildcard
    (``*.approve``) forms, so this is the full check — not a
    simplified one.
    """
    from app.core.security.rbac import has_permission

    return has_permission(user, APPROVAL_PERMISSION)
