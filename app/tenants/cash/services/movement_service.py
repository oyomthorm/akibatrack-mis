"""Cash movements through a teller's drawer.

Not a GL posting. ADR-0027 §D5: the GL entry for the underlying
transaction was written when that transaction happened. This module
records that the cash passed through a specific drawer, so the
session's expected closing is computable.

Movements are only allowed on an open session. A closed session is
immutable (ADR-0027 §D9).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import lazyload

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.cash.models import CashMovement, CashSession

_MONEY = Decimal("0.01")


class CashError(Exception):
    """A cash operation cannot be completed as requested."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _validate_amount(value: object) -> Decimal:
    if value is None or isinstance(value, bool):
        raise CashError("invalid_amount", "amount must be a number")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise CashError("invalid_amount", "amount must be a number") from exc
    if not amount.is_finite():
        raise CashError("invalid_amount", "amount must be finite")
    if amount <= 0:
        raise CashError("invalid_amount", "amount must be positive")
    return amount.quantize(_MONEY)


def _lock_session(session_id: int) -> CashSession:
    """Read the session with ``FOR UPDATE``; lazyload the joined rels.

    The ``lazyload`` options override the model's ``lazy="joined"`` on
    ``teller`` and ``branch`` for this query, so Postgres accepts
    ``FOR UPDATE`` on a plain single-table row lock.
    """
    tenant_id = get_tenant_id()
    s = db.session.execute(
        select(CashSession)
        .options(
            lazyload(CashSession.teller),
            lazyload(CashSession.branch),
        )
        .where(
            CashSession.id == session_id,
            CashSession.tenant_id == tenant_id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if s is None:
        raise CashError(
            "session_not_found",
            f"cash session {session_id} not found",
        )
    return s


def _require_open(session: CashSession) -> None:
    if session.status != "open":
        raise CashError(
            "session_not_open",
            f"session is {session.status}, not open",
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def record_in(
    *,
    session_id: int,
    amount: object,
    actor_id: int | None,
    source_kind: str | None = None,
    source_id: int | None = None,
    notes: str | None = None,
    posted_at: datetime | None = None,
) -> CashMovement:
    """Record cash received into the drawer.

    Used for savings deposits, share purchases, loan repayments, and
    any other cash-in event routed through this drawer.
    """
    clean = _validate_amount(amount)
    session = _lock_session(session_id)
    _require_open(session)

    when = posted_at or datetime.now(UTC)
    movement = CashMovement(
        tenant_id=session.tenant_id,
        session_id=session.id,
        kind="in",
        amount=clean,
        posted_at=when,
        posted_by_user_id=actor_id,
        source_kind=source_kind,
        source_id=source_id,
        notes=notes,
    )
    db.session.add(movement)
    db.session.flush()
    return movement


def record_out(
    *,
    session_id: int,
    amount: object,
    actor_id: int | None,
    source_kind: str | None = None,
    source_id: int | None = None,
    notes: str | None = None,
    posted_at: datetime | None = None,
) -> CashMovement:
    """Record cash paid out of the drawer."""
    clean = _validate_amount(amount)
    session = _lock_session(session_id)
    _require_open(session)

    when = posted_at or datetime.now(UTC)
    movement = CashMovement(
        tenant_id=session.tenant_id,
        session_id=session.id,
        kind="out",
        amount=clean,
        posted_at=when,
        posted_by_user_id=actor_id,
        source_kind=source_kind,
        source_id=source_id,
        notes=notes,
    )
    db.session.add(movement)
    db.session.flush()
    return movement


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def movements_total(*, session_id: int, kind: str) -> Decimal:
    """Sum the movements of one kind for a session.

    Reads committed rows only; uncommitted movements in the current
    transaction are not yet visible. Callers that need the live total
    within a transaction should aggregate in memory or flush first.
    """
    if kind not in ("in", "out"):
        raise CashError("invalid_kind", "kind must be 'in' or 'out'")
    from sqlalchemy import func

    result = db.session.execute(
        select(func.coalesce(func.sum(CashMovement.amount), 0)).where(
            CashMovement.session_id == session_id,
            CashMovement.kind == kind,
        )
    ).scalar()
    return Decimal(result or 0).quantize(_MONEY)
