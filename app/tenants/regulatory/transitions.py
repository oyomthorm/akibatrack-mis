"""State machine for regulatory returns (ADR-0046).

Pure transition logic plus the SQLAlchemy freeze guard. No session
writes, no transaction management - callers do that.

State diagram (ADR-0046, amended 2026-10-31):

    draft            -> ready_for_review
    ready_for_review -> approved, draft    (draft = send back for edit)
    approved         -> submitted, draft   (draft = send back for edit)
    submitted        -> acknowledged
    submitted        -> draft              (only via ReturnService.reject)

The two transitions marked "send back for edit" are additions to the
ADR state diagram. Without them, an approved return with a discovered
error has no path except submission. The ADR does not forbid them;
documented here so future readers see the choice.

``rejected`` is NOT a status (decision C, 2026-10-31). It is a
transient event: ``submitted -> draft`` happens atomically in
ReturnService.reject() with a rejection_reason recorded on the
ReturnSubmission row. The transition is refused here - only reject()
may take it, using REJECT_REOPEN as the guard.

Freeze predicate (D2 as amended):

    frozen = superseded_by_return_id IS NOT NULL
             OR a ReturnSubmission exists with rejection_reason IS NULL

is_frozen() implements this. Two enforcement layers use it:
  * Service layer refuses body writes to a frozen return.
  * The before_update listener below refuses at the ORM layer.
"""

from sqlalchemy import event, inspect, text

from app.tenants.regulatory.models import Return, ReturnSubmission

ALLOWED_TRANSITIONS = {
    "draft": frozenset({"ready_for_review"}),
    "ready_for_review": frozenset({"approved", "draft"}),
    "approved": frozenset({"submitted", "draft"}),
    "submitted": frozenset({"acknowledged"}),  # -> draft only via reject()
    "acknowledged": frozenset(),
}

#: Transitions blocked when is_stale is True. Belt-and-suspenders on top
#: of the service-layer guards in ReturnService (D3).
_STALE_BLOCKED_TRANSITIONS = frozenset(
    {
        ("draft", "ready_for_review"),
        ("approved", "submitted"),
    }
)

#: The reject-reopen edge. Bypasses assert_transition; only ReturnService
#: .reject() may take it.
REJECT_REOPEN = ("submitted", "draft")


class InvalidTransition(Exception):
    """Transition refused by the state machine."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class FrozenReturnError(Exception):
    """Body write refused because the return is frozen (D2)."""


def latest_submission(return_):
    """Return the most recent ReturnSubmission for ``return_``, or None."""
    if return_.id is None:
        return None
    return (
        ReturnSubmission.query.filter(ReturnSubmission.return_id == return_.id)
        .order_by(ReturnSubmission.id.desc())
        .first()
    )


def is_frozen(return_):
    """True when body mutations must be refused (D2 as amended).

    Frozen when (a) the row is superseded, or (b) any submission on the
    row has a NULL rejection_reason. A rejected submission releases the
    freeze: the row has been returned for edit and is back in draft.
    """
    if return_.superseded_by_return_id is not None:
        return True
    if return_.id is None:
        return False
    exists = ReturnSubmission.query.filter(
        ReturnSubmission.return_id == return_.id,
        ReturnSubmission.rejection_reason.is_(None),
    ).first()
    return exists is not None


def can_transition(return_, target):
    """True iff ``return_.status -> target`` is legal AND guards pass."""
    current = return_.status
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        return False
    return not (
        getattr(return_, "is_stale", False) and (current, target) in _STALE_BLOCKED_TRANSITIONS
    )


def assert_transition(return_, target):
    """Raise InvalidTransition unless the transition is legal."""
    current = return_.status
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise InvalidTransition(
            "invalid_transition",
            f"{current!r} -> {target!r} is not an allowed transition",
        )
    if getattr(return_, "is_stale", False) and (current, target) in _STALE_BLOCKED_TRANSITIONS:
        raise InvalidTransition(
            "stale_regenerate",
            f"{current!r} -> {target!r} blocked: return is stale; regenerate or re-point the period close first",
        )


def assert_reject_reopen(return_):
    """Raise InvalidTransition unless submit -> draft (reject-reopen) is legal."""
    if return_.status != "submitted":
        raise InvalidTransition(
            "invalid_transition",
            f"reject requires status 'submitted' (got {return_.status!r})",
        )
    sub = latest_submission(return_)
    if sub is None:
        raise InvalidTransition("no_submission", "no submission to reject")
    if sub.acknowledgement_ref is not None:
        raise InvalidTransition(
            "already_acknowledged",
            "submission is acknowledged; cannot reject",
        )
    if sub.rejection_reason is not None:
        raise InvalidTransition(
            "already_rejected",
            "submission is already rejected",
        )


# ---------------------------------------------------------------------------
# Freeze guard: refuse body writes to a frozen return (D2, ORM layer)
# ---------------------------------------------------------------------------


@event.listens_for(Return, "before_update")
def _guard_body_update(mapper, connection, target):
    """Refuse ORM-level body writes when the return is frozen.

    Uses ``connection`` rather than ``db.session`` to avoid triggering a
    lazy load during a mapper event. The query mirrors is_frozen() so
    the two stay in sync.
    """
    state = inspect(target)
    hist = state.attrs.body.history
    if not hist.has_changes():
        return
    if target.superseded_by_return_id is not None:
        raise FrozenReturnError(f"Return {target.id} body is frozen (superseded)")
    row = connection.execute(
        text(
            "SELECT 1 FROM return_submissions "
            "WHERE return_id=:rid AND rejection_reason IS NULL LIMIT 1"
        ),
        {"rid": target.id},
    ).first()
    if row is not None:
        raise FrozenReturnError(
            f"Return {target.id} body is frozen (non-rejected submission exists)"
        )
