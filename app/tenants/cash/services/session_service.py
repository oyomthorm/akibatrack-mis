"""Cash session lifecycle — open, close, force-close (ADR-0027).

The close is the interesting one:

  * `expected = opening + sum(ins) - sum(outs)`  (ADR-0027 §D1)
  * `variance = closing - expected`
  * If `variance != 0`, a reason is required (§D2).
  * If `abs(variance) > tolerance`, a manager's approval is required
    and the approver cannot be the teller (§D3).
  * The variance posts to the GL: short debits 5050 / credits 1000,
    over debits 1000 / credits 4030 (§D4).

The transaction ledger's entries for the day's movements were posted
as those transactions happened; the close does not re-post them
(§D5). Only the variance gets a fresh journal entry.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import func, select

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.services.gl_service import GLService
from app.tenants.cash.models import (
    CASH_DENOMINATIONS,
    CashMovement,
    CashSession,
)
from app.tenants.cash.services.movement_service import (
    CashError,
    _lock_session,
    _require_open,
)

_CENT = Decimal("0.01")
DEFAULT_TOLERANCE = 1_000  # UGX, ADR-0027 §D3


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def denominations_total(denominations: dict) -> Decimal:
    """Sum a ``{face_value: count}`` map into a total.

    Keys may be strings or ints; both are accepted because JSONB
    round-trips integers as strings.
    """
    if not denominations:
        return Decimal("0.00")
    total = Decimal("0")
    for face, count in denominations.items():
        try:
            fv = int(face)
            cnt = int(count)
        except (TypeError, ValueError):
            raise CashError(
                "invalid_denomination",
                f"could not parse denomination {face!r}: {count!r}",
            )
        if fv <= 0 or cnt < 0:
            raise CashError(
                "invalid_denomination",
                f"denomination {fv} count {cnt} out of range",
            )
        total += Decimal(fv) * Decimal(cnt)
    return total.quantize(_CENT)


def validate_denominations(denominations: dict) -> None:
    """Reject denominations outside the UGX set (ADR-0027 §D7)."""
    if not denominations:
        return
    allowed = set(CASH_DENOMINATIONS)
    for face in denominations:
        try:
            fv = int(face)
        except (TypeError, ValueError):
            raise CashError(
                "invalid_denomination",
                f"non-integer face value {face!r}",
            )
        if fv not in allowed:
            raise CashError(
                "invalid_denomination",
                f"{fv} is not a UGX denomination",
            )


def compute_expected(
    *,
    opening_amount: Decimal,
    total_in: Decimal,
    total_out: Decimal,
) -> Decimal:
    return (Decimal(opening_amount) + Decimal(total_in) - Decimal(total_out)).quantize(
        _CENT, rounding=ROUND_HALF_UP
    )


def compute_variance(
    *,
    closing_amount: Decimal,
    expected: Decimal,
) -> Decimal:
    return (Decimal(closing_amount) - Decimal(expected)).quantize(
        _CENT,
        rounding=ROUND_HALF_UP,
    )


def is_within_tolerance(variance: Decimal, tolerance: int) -> bool:
    return abs(Decimal(variance)) <= Decimal(tolerance)


# ---------------------------------------------------------------------------
# Tenant policy
# ---------------------------------------------------------------------------


def get_tolerance(tenant_id: int) -> int:
    """Read the tenant's cash variance tolerance from settings.

    Default 1,000 UGX (ADR-0027 §D3). Any missing model, missing row,
    or non-integer value falls back to the default. A negative or
    non-numeric value also falls back — a bad config should never
    block a legitimate close.
    """
    try:
        from app.platform.tenants.models import TenantConfig
    except ImportError:
        return DEFAULT_TOLERANCE

    config = db.session.execute(
        select(TenantConfig).where(TenantConfig.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if config is None:
        return DEFAULT_TOLERANCE
    settings = getattr(config, "settings", None) or {}
    raw = settings.get("cash_variance_tolerance")
    if raw is None:
        return DEFAULT_TOLERANCE
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_TOLERANCE
    if value < 0:
        return DEFAULT_TOLERANCE
    return value


# ---------------------------------------------------------------------------
# Open
# ---------------------------------------------------------------------------


def open_session(
    *,
    teller_id: int,
    branch_id: int,
    opening_amount: object,
    opening_denominations: dict | None = None,
    opened_at: datetime | None = None,
) -> CashSession:
    """Open a new session for the teller.

    Refuses if the teller already has an open session
    (ADR-0027 §D6): the previous one must be closed first.

    If ``opening_denominations`` is supplied, its sum must equal
    ``opening_amount`` — the count and the total must agree.
    """
    tenant_id = get_tenant_id()

    # Amount.
    if opening_amount is None or isinstance(opening_amount, bool):
        raise CashError("invalid_amount", "opening amount must be a number")
    try:
        amount = Decimal(str(opening_amount))
    except (InvalidOperation, ValueError) as exc:
        raise CashError(
            "invalid_amount",
            "opening amount must be a number",
        ) from exc
    if not amount.is_finite() or amount < 0:
        raise CashError(
            "invalid_amount",
            "opening amount must be non-negative",
        )
    amount = amount.quantize(_CENT)

    # Denominations, if any.
    denoms = dict(opening_denominations or {})
    validate_denominations(denoms)
    if denoms:
        denom_total = denominations_total(denoms)
        if denom_total != amount:
            raise CashError(
                "denomination_total_mismatch",
                f"denominations sum to {denom_total}, " f"opening amount is {amount}",
            )

    # No open session for this teller.
    existing = db.session.execute(
        select(CashSession.id).where(
            CashSession.tenant_id == tenant_id,
            CashSession.teller_id == teller_id,
            CashSession.status == "open",
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise CashError(
            "session_already_open",
            f"teller {teller_id} already has an open session",
        )

    when = opened_at or datetime.now(UTC)
    session = CashSession(
        tenant_id=tenant_id,
        teller_id=teller_id,
        branch_id=branch_id,
        opened_at=when,
        opening_amount=amount,
        opening_denominations=denoms,
        status="open",
    )
    db.session.add(session)
    db.session.flush()
    return session


# ---------------------------------------------------------------------------
# Close
# ---------------------------------------------------------------------------


def close_session(
    *,
    session_id: int,
    closing_amount: object,
    closing_denominations: dict | None = None,
    variance_reason: str | None = None,
    approver_username: str | None = None,
    approver_password: str | None = None,
    actor_id: int | None = None,
    closed_at: datetime | None = None,
) -> CashSession:
    """Close the session. See module docstring for the flow."""
    session = _lock_session(session_id)
    _require_open(session)
    when = closed_at or datetime.now(UTC)

    # Amount.
    if closing_amount is None or isinstance(closing_amount, bool):
        raise CashError("invalid_amount", "closing amount must be a number")
    try:
        amount = Decimal(str(closing_amount))
    except (InvalidOperation, ValueError) as exc:
        raise CashError(
            "invalid_amount",
            "closing amount must be a number",
        ) from exc
    if not amount.is_finite() or amount < 0:
        raise CashError(
            "invalid_amount",
            "closing amount must be non-negative",
        )
    amount = amount.quantize(_CENT)

    # Denominations, if any.
    denoms = dict(closing_denominations or {})
    validate_denominations(denoms)
    if denoms:
        denom_total = denominations_total(denoms)
        if denom_total != amount:
            raise CashError(
                "denomination_total_mismatch",
                f"denominations sum to {denom_total}, " f"closing amount is {amount}",
            )

    # Expected and variance.
    total_in = _sum_movements(session.id, "in")
    total_out = _sum_movements(session.id, "out")
    expected = compute_expected(
        opening_amount=session.opening_amount,
        total_in=total_in,
        total_out=total_out,
    )
    variance = compute_variance(
        closing_amount=amount,
        expected=expected,
    )

    # Reason gate (§D2).
    reason = (variance_reason or "").strip() or None
    if variance != 0 and not reason:
        raise CashError(
            "variance_reason_required",
            "a reason is required when the variance is non-zero",
        )

    # Tolerance gate (§D3).
    tolerance = get_tolerance(session.tenant_id)
    approved_by: int | None = None
    approved_at: datetime | None = None
    if not is_within_tolerance(variance, tolerance):
        if not approver_username or not approver_password:
            raise CashError(
                "approver_required",
                f"variance {variance} exceeds tolerance {tolerance}",
            )
        approver_id = _verify_approver(
            tenant_id=session.tenant_id,
            username=approver_username,
            password=approver_password,
        )
        if approver_id is None:
            raise CashError(
                "approver_invalid_credentials",
                "approver username or password is incorrect",
            )
        if approver_id == session.teller_id:
            raise CashError(
                "approver_cannot_be_teller",
                "the approver cannot be the teller who owns the session",
            )
        approved_by = approver_id
        approved_at = when

    # Apply.
    session.closed_at = when
    session.closing_amount = amount
    session.closing_denominations = denoms
    session.expected_amount = expected
    session.variance = variance
    session.variance_reason = reason
    session.variance_approved_by = approved_by
    session.variance_approved_at = approved_at
    session.status = "closed"
    db.session.flush()

    # Post the variance (§D4/D5).
    if variance != 0:
        _post_variance(
            session=session,
            variance=variance,
            posting_date=when.date(),
        )

    return session


def _sum_movements(session_id: int, kind: str) -> Decimal:
    result = db.session.execute(
        select(func.coalesce(func.sum(CashMovement.amount), 0)).where(
            CashMovement.session_id == session_id,
            CashMovement.kind == kind,
        )
    ).scalar()
    return Decimal(result or 0).quantize(_CENT)


def _verify_approver(
    *,
    tenant_id: int,
    username: str,
    password: str,
) -> int | None:
    from app.core.security.passwords import verify_password
    from app.core.security.rbac import has_permission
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
    if getattr(user, "deleted_at", None) is not None:
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not has_permission(user, "cash.variance.override"):
        return None
    return user.id


def _post_variance(
    *,
    session: CashSession,
    variance: Decimal,
    posting_date,
) -> None:
    """Post the variance entry. Short debits 5050 / credits 1000.
    Over debits 1000 / credits 4030. (ADR-0027 §D4.)"""
    magnitude = abs(variance).quantize(_CENT)
    if variance < 0:
        source_kind = "cash.session.close.variance.short"
        lines = [
            {"code": "5050", "debit": magnitude},  # Cash Short
            {"code": "1000", "credit": magnitude},  # Cash on Hand
        ]
    else:
        source_kind = "cash.session.close.variance.over"
        lines = [
            {"code": "1000", "debit": magnitude},  # Cash on Hand
            {"code": "4030", "credit": magnitude},  # Cash Over
        ]
    GLService.post(
        source_kind=source_kind,
        source_id=session.id,
        posting_date=posting_date,
        lines=lines,
        tenant_id=session.tenant_id,
    )


# ---------------------------------------------------------------------------
# Force-close
# ---------------------------------------------------------------------------


def force_close_session(
    *,
    session_id: int,
    reason: str,
    actor_id: int,
    closing_amount: object | None = None,
    closing_denominations: dict | None = None,
) -> CashSession:
    """Close another teller's session on their behalf (ADR-0027 §D10).

    If ``closing_amount`` is supplied, the close proceeds with a real
    count: variance is computed, and if it exceeds tolerance the
    approver requirement still applies — the manager doing the force
    close is the approver.

    If ``closing_amount`` is not supplied, no physical count was
    performed. The ledger's expected closing is recorded as the
    actual closing, and the variance is set to zero. This is a
    deliberate limitation: the manager is asserting the ledger
    reflects reality, which is the best that can be done without a
    count.

    The actor cannot be the session's teller — a manager cannot use
    this to close their own session.
    """
    if not reason or not reason.strip():
        raise CashError(
            "force_close_reason_required",
            "a reason is required to force-close",
        )

    session = _lock_session(session_id)
    _require_open(session)

    if actor_id == session.teller_id:
        raise CashError(
            "force_close_cannot_be_self",
            "a manager cannot force-close their own session",
        )

    now = datetime.now(UTC)
    total_in = _sum_movements(session.id, "in")
    total_out = _sum_movements(session.id, "out")
    expected = compute_expected(
        opening_amount=session.opening_amount,
        total_in=total_in,
        total_out=total_out,
    )

    if closing_amount is None:
        amount = expected
        variance = Decimal("0.00")
        denoms: dict = {}
    else:
        if isinstance(closing_amount, bool):
            raise CashError("invalid_amount", "must be a number")
        try:
            amount = Decimal(str(closing_amount)).quantize(_CENT)
        except (InvalidOperation, ValueError) as exc:
            raise CashError("invalid_amount", "must be a number") from exc
        if not amount.is_finite() or amount < 0:
            raise CashError(
                "invalid_amount",
                "must be non-negative",
            )
        denoms = dict(closing_denominations or {})
        validate_denominations(denoms)
        if denoms and denominations_total(denoms) != amount:
            raise CashError(
                "denomination_total_mismatch",
                "denominations do not sum to the closing amount",
            )
        variance = compute_variance(
            closing_amount=amount,
            expected=expected,
        )

    session.closed_at = now
    session.closing_amount = amount
    session.closing_denominations = denoms
    session.expected_amount = expected
    session.variance = variance
    session.variance_reason = reason.strip()
    session.variance_approved_by = actor_id
    session.variance_approved_at = now
    session.status = "force_closed"
    session.force_close_reason = reason.strip()
    db.session.flush()

    if variance != 0:
        _post_variance(
            session=session,
            variance=variance,
            posting_date=now.date(),
        )

    return session


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def get_session(session_id: int) -> CashSession:
    tenant_id = get_tenant_id()
    s = db.session.execute(
        select(CashSession).where(
            CashSession.id == session_id,
            CashSession.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if s is None:
        raise CashError(
            "session_not_found",
            f"cash session {session_id} not found",
        )
    return s


def get_open_session_for_teller(
    teller_id: int,
) -> CashSession | None:
    tenant_id = get_tenant_id()
    return db.session.execute(
        select(CashSession).where(
            CashSession.tenant_id == tenant_id,
            CashSession.teller_id == teller_id,
            CashSession.status == "open",
        )
    ).scalar_one_or_none()


def list_sessions(
    *,
    teller_id: int | None = None,
    status: str | None = None,
) -> list[CashSession]:
    tenant_id = get_tenant_id()
    stmt = select(CashSession).where(CashSession.tenant_id == tenant_id)
    if teller_id is not None:
        stmt = stmt.where(CashSession.teller_id == teller_id)
    if status is not None:
        stmt = stmt.where(CashSession.status == status)
    stmt = stmt.order_by(CashSession.opened_at.desc())
    return list(db.session.execute(stmt).scalars().all())
