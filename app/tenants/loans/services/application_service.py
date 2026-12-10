"""Loan application service. Phase 4 Part 2.

State machine (ADR-0036) enforced here, not at the route layer.
Each transition method:

  1. Asserts the current state allows the transition.
  2. Validates the business rules for that transition.
  3. Applies the change.
  4. Commits.

Part 2 supports these transitions:

    draft → submitted       (submit)
    submitted → withdrawn   (withdraw)
    under_review → withdrawn (withdraw)
    withdrawn → draft       (revise_from_withdrawn, within 30 days)

Part 3 adds:

    submitted → under_review (review)
    submitted → approved     (approve small)
    under_review → approved  (approve)
    submitted → rejected     (reject)
    under_review → rejected  (reject)
    rejected → draft         (revise_from_rejected)

Part 4 adds:

    approved → disbursed    (via loan_service, not application_service)

The _VALID_TRANSITIONS table below documents every legal
transition, including the ones Part 2 does not yet implement. It is
the single source of truth for future parts; the Part 2 methods
use _assert_status directly.

Snapshot semantics (ADR-0032 §D9): when an application is
submitted, the product's current terms and approval threshold are
frozen into `loan_applications.snapshot` and
`loan_applications.threshold_at_submission`. A later product edit
does not retroactively change an in-flight application's terms or
tier.

The snapshot is JSONB (not a separate table) because:
  - It is read-only after submit.
  - Its shape mirrors the product at a point in time; it is not
    queried relationally.
  - Storing it as a table would require a migration every time
    the product schema changes; JSONB reflects the schema at
    freeze time.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.loans.models import (
    LoanApplication,
    LoanProduct,
)
from app.tenants.members.models import Member
from app.tenants.savings.models import SavingsAccount

#: Full transition table across all Phase 4 parts. Part 2 methods
#: cover the first four; the rest are documented for Part 3 and
#: Part 4.
_VALID_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"submitted"},
    "submitted": {"under_review", "approved", "rejected", "withdrawn"},
    "under_review": {"approved", "rejected", "withdrawn"},
    "approved": {"disbursed"},
    "rejected": {"draft"},
    "withdrawn": {"draft"},
    "disbursed": set(),
}

#: ADR-0032 §D10 — a withdrawn application is reversible within
#: this window. After that, it is archived by a background job
#: (Phase 7).
_WITHDRAWAL_REVERSAL_DAYS = 30

#: ADR-0032 §D1 default. This value is not yet on the product row
#: (that column lands in `0032_loan_product_threshold` during
#: Part 3). Until then, every product uses the ADR default. The
#: snapshot records it; when `approval_service` reads the snapshot
#: in Part 3, the threshold it uses is the frozen value, not the
#: live product value, per ADR-0032 §D9.
_DEFAULT_APPROVAL_THRESHOLD = Decimal("500000.00")


class ApplicationError(Exception):
    """Raised when an application operation fails a business rule.

    `.code` is a stable string the route can flash or map to a
    response; `.message` is human-readable. Mirrors the
    CashError/MemberError pattern from Phases 2 and 3.
    """

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


# ---------------------------------------------------------------------------
# Create / update
# ---------------------------------------------------------------------------


def create(
    *,
    member_id: int,
    product_id: int,
    requested_amount: Decimal,
    requested_term_months: int,
    purpose: str | None = None,
) -> LoanApplication:
    """Create a draft application.

    Validates member active, product active, amount and term within
    product bounds, and savings-multiple cap. Does not check
    guarantor requirements — those are checked at submit, when the
    guarantor rows exist.

    Does not snapshot. Snapshot lands on submit.
    """
    amount = Decimal(str(requested_amount))
    member = db.session.get(Member, int(member_id))
    product = db.session.get(LoanProduct, int(product_id))

    _assert_member_active(member)
    _assert_product_active(product)
    _assert_amount_within_bounds(amount, product)
    _assert_term_within_bounds(int(requested_term_months), product)
    _assert_savings_multiple(amount, member, product)

    application = LoanApplication(
        tenant_id=get_tenant_id(),
        member_id=member.id,
        product_id=product.id,
        requested_amount=amount,
        requested_term_months=int(requested_term_months),
        purpose=(purpose or "").strip() or None,
        status="draft",
    )
    db.session.add(application)
    db.session.commit()
    return application


def update(
    application: LoanApplication,
    *,
    requested_amount: Decimal | None = None,
    requested_term_months: int | None = None,
    purpose: str | None = None,
) -> LoanApplication:
    """Update a draft application.

    Only legal in `draft`. Re-validates against the product's
    current bounds — if the product changed since the draft was
    created, the new values must still fit.
    """
    _assert_status(application, "draft")

    product = db.session.get(LoanProduct, application.product_id)
    _assert_product_active(product)

    if requested_amount is not None:
        amount = Decimal(str(requested_amount))
        _assert_amount_within_bounds(amount, product)
        member = db.session.get(Member, application.member_id)
        _assert_savings_multiple(amount, member, product)
        application.requested_amount = amount

    if requested_term_months is not None:
        _assert_term_within_bounds(int(requested_term_months), product)
        application.requested_term_months = int(requested_term_months)

    if purpose is not None:
        application.purpose = purpose.strip() or None

    db.session.commit()
    return application


# ---------------------------------------------------------------------------
# Lifecycle transitions supported in Part 2
# ---------------------------------------------------------------------------


def submit(
    application: LoanApplication,
    *,
    actor_id: int | None,
) -> LoanApplication:
    """Move an application from draft to submitted.

    Validations, in order:
      1. Current status is `draft`.
      2. Product is still active and the request still fits its
         bounds (product may have changed since the draft was
         created).
      3. Guarantor requirements are satisfied: the number of
         `accepted` guarantors is at least the product's
         `requires_guarantors`.
      4. The member still has enough savings to back the request
         under the product's `max_savings_multiple` cap.

    On success:
      - `status` becomes `submitted`.
      - `submitted_at` and `submitted_by` are stamped.
      - `snapshot` is populated with the product's current terms.
      - `threshold_at_submission` is frozen with the approval
        threshold (ADR-0032 §D9). A later product edit does not
        change this application's tier.
    """
    _assert_status(application, "draft")

    product = db.session.get(LoanProduct, application.product_id)
    _assert_product_active(product)
    _assert_amount_within_bounds(application.requested_amount, product)
    _assert_term_within_bounds(application.requested_term_months, product)

    member = db.session.get(Member, application.member_id)
    _assert_member_active(member)
    _assert_savings_multiple(application.requested_amount, member, product)
    _assert_guarantor_requirements(application, product)

    # Freeze the snapshot BEFORE mutating the application.
    #
    # `_freeze(product)` accesses `product.fees`, which triggers a
    # lazy load. That lazy load can trigger a session autoflush.
    # If the application has pending mutations at that moment and any
    # of them is invalid (e.g., a `submitted_by` FK that does not
    # resolve), the autoflush raises inside `_freeze` — far from the
    # call site. Freezing first avoids the autoflush entirely: the
    # application row is untouched when `product.fees` is queried.
    snapshot = _freeze(product)

    now = datetime.now(UTC)
    application.status = "submitted"
    application.submitted_at = now
    application.submitted_by = actor_id
    application.snapshot = snapshot
    threshold = getattr(product, "approval_threshold", None)
    if threshold is None:
        threshold = _DEFAULT_APPROVAL_THRESHOLD
    application.threshold_at_submission = threshold

    db.session.commit()
    return application


def withdraw(
    application: LoanApplication,
    *,
    actor_id: int | None,
) -> LoanApplication:
    """Withdraw a submitted or under-review application.

    Per ADR-0032 §D10, a withdrawn application is reversible within
    30 days. `withdrawn_at` records the timestamp; the reversal
    window is measured from it.

    No reason is required — a member who changes their mind owes no
    explanation. Rejection requires a reason (ADR-0032 §D5) because
    the SACCO owes the member one; withdrawal is the opposite
    direction.
    """
    _assert_status(application, "submitted", "under_review")

    application.status = "withdrawn"
    application.withdrawn_at = datetime.now(UTC)

    db.session.commit()
    return application


def revise_from_withdrawn(
    application: LoanApplication,
    *,
    actor_id: int | None,
) -> LoanApplication:
    """Reverse a withdrawal within the 30-day window.

    Moves the application back to `draft`, from which the applicant
    can edit and resubmit. `withdrawn_at` is cleared so the column
    reflects "currently withdrawn since" for any live row.

    Raises `withdrawal_window_expired` if 30 days have elapsed since
    withdrawal. The historical withdrawal is preserved in the audit
    log (each transition is an audited UPDATE on the row).
    """
    _assert_status(application, "withdrawn")

    if application.withdrawn_at is None:
        # Defensive: the column should always be set when status is
        # 'withdrawn'. If it is not, the row is in an impossible
        # state and we should refuse rather than guess.
        raise ApplicationError(
            "withdrawn_at_missing",
            "Application is in withdrawn state without a timestamp.",
        )

    cutoff = datetime.now(UTC) - timedelta(days=_WITHDRAWAL_REVERSAL_DAYS)
    if application.withdrawn_at < cutoff:
        raise ApplicationError(
            "withdrawal_window_expired",
            f"Withdrawal can only be reversed within " f"{_WITHDRAWAL_REVERSAL_DAYS} days.",
        )

    application.status = "draft"
    application.withdrawn_at = None

    db.session.commit()
    return application


def review(
    application: LoanApplication,
    *,
    actor_id: int | None,
    notes: str | None = None,
) -> LoanApplication:
    """Move a submitted application to under_review (ADR-0032 §D3).

    A reviewer picks it up, prepares the memo, and moves the
    application along. Review is not gated by the self-approval
    refusal — a loan officer may review their own submission; a
    manager then approves it.
    """
    _assert_status(application, "submitted")

    application.status = "under_review"
    application.reviewed_at = datetime.now(UTC)
    application.reviewed_by = actor_id
    if notes and notes.strip():
        application.review_notes = notes.strip()

    db.session.commit()
    return application


def approve(
    application: LoanApplication,
    *,
    actor,
) -> LoanApplication:
    """Move a submitted/under_review application to approved.

    All policy lives in `approval_service.assert_can_approve` —
    tier, permission, large-loan-still-submitted, self-approval.
    This method applies the transition after those checks pass.
    """
    from app.tenants.loans.services import approval_service

    approval_service.assert_can_approve(actor, application)
    _assert_status(application, "submitted", "under_review")

    application.status = "approved"
    application.approved_at = datetime.now(UTC)
    application.approved_by = getattr(actor, "id", None)

    db.session.commit()
    return application


def reject(
    application: LoanApplication,
    *,
    actor_id: int | None,
    code: str,
    reason: str,
) -> LoanApplication:
    """Move a submitted/under_review application to rejected (§D5).

    `validate_rejection` runs first so the row never enters
    `rejected` without both fields populated.
    """
    from app.tenants.loans.services import approval_service

    approval_service.validate_rejection(code, reason)
    _assert_status(application, "submitted", "under_review")

    application.status = "rejected"
    application.rejection_code = code
    application.rejection_reason = reason.strip()

    db.session.commit()
    return application


def revise_from_rejected(
    application: LoanApplication,
    *,
    actor_id: int | None,
) -> LoanApplication:
    """Return a rejected application to draft (ADR-0032 §D6).

    The rejection fields are cleared on the row; the audit log
    retains the history. A subsequent `submit()` re-snapshots the
    threshold per §D9 — Part 2's `submit()` already does that
    unconditionally on each submit.
    """
    _assert_status(application, "rejected")

    application.status = "draft"
    application.rejection_code = None
    application.rejection_reason = None

    db.session.commit()
    return application


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def get(application_id: int) -> LoanApplication | None:
    return db.session.get(LoanApplication, int(application_id))


def list_by_status(status: str | None = None) -> list[LoanApplication]:
    """List applications for the current tenant, optionally filtered
    by status. Ordered by most recent first.
    """
    q = db.session.query(LoanApplication).filter(
        LoanApplication.tenant_id == get_tenant_id(),
    )
    if status is not None:
        q = q.filter(LoanApplication.status == status)
    return q.order_by(LoanApplication.created_at.desc()).all()


def list_for_member(member_id: int) -> list[LoanApplication]:
    return (
        db.session.query(LoanApplication)
        .filter(
            LoanApplication.tenant_id == get_tenant_id(),
            LoanApplication.member_id == int(member_id),
        )
        .order_by(LoanApplication.created_at.desc())
        .all()
    )


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def _assert_status(application: LoanApplication, *allowed: str) -> None:
    if application.status not in allowed:
        raise ApplicationError(
            "invalid_state_transition",
            f"Application is in state {application.status!r}; " f"expected one of {allowed}.",
        )


def _assert_member_active(member: Member | None) -> None:
    if member is None:
        raise ApplicationError("member_not_found", "Member not found.")
    if getattr(member, "deleted_at", None) is not None:
        raise ApplicationError("member_inactive", "Member is deleted.")
    if member.status != "active":
        raise ApplicationError(
            "member_inactive",
            f"Member status is {member.status!r}; must be 'active'.",
        )


def _assert_product_active(product: LoanProduct | None) -> None:
    if product is None:
        raise ApplicationError("product_not_found", "Product not found.")
    if not product.active:
        raise ApplicationError(
            "product_inactive",
            f"Product {product.code!r} is not active.",
        )


def _assert_amount_within_bounds(amount: Decimal, product: LoanProduct) -> None:
    if amount <= 0:
        raise ApplicationError("amount_not_positive", "Amount must be > 0.")
    if amount < product.min_amount:
        raise ApplicationError(
            "amount_below_minimum",
            f"Amount {amount} is below the product minimum " f"{product.min_amount}.",
        )
    if amount > product.max_amount:
        raise ApplicationError(
            "amount_above_maximum",
            f"Amount {amount} is above the product maximum " f"{product.max_amount}.",
        )


def _assert_term_within_bounds(term: int, product: LoanProduct) -> None:
    if term < 1:
        raise ApplicationError("term_not_positive", "Term must be >= 1 month.")
    if term < product.min_term_months:
        raise ApplicationError(
            "term_below_minimum",
            f"Term {term} is below the product minimum " f"{product.min_term_months} months.",
        )
    if term > product.max_term_months:
        raise ApplicationError(
            "term_above_maximum",
            f"Term {term} is above the product maximum " f"{product.max_term_months} months.",
        )


def _assert_savings_multiple(
    amount: Decimal,
    member: Member,
    product: LoanProduct,
) -> None:
    """SACCO by-law pattern: loan ≤ max_savings_multiple × savings.

    A SACCO sets `max_savings_multiple` on the product; a member's
    total active savings must be at least `amount / multiple`.

    Not a hard rule in the abstract — a product can set
    `max_savings_multiple = 0` to disable the check. But when the
    product sets it, this service enforces it. A SACCO that wants
    override authority grants an override permission; that is a
    future ADR (see `docs/28_phase4_plan.md` §3.1).
    """
    multiple = product.max_savings_multiple
    if not multiple or multiple <= 0:
        return

    total_savings = _member_savings_total(member.id)
    max_loan = total_savings * Decimal(str(multiple))
    if amount > max_loan:
        raise ApplicationError(
            "exceeds_savings_multiple",
            f"Amount {amount} exceeds {multiple}x member savings "
            f"({total_savings}); maximum permitted is {max_loan}.",
        )


def _assert_guarantor_requirements(
    application: LoanApplication,
    product: LoanProduct,
) -> None:
    required = product.requires_guarantors or 0
    if required <= 0:
        return
    accepted = sum(1 for g in application.guarantors if g.status == "accepted")
    if accepted < required:
        raise ApplicationError(
            "insufficient_accepted_guarantors",
            f"Product requires {required} accepted guarantors; " f"application has {accepted}.",
        )


def _member_savings_total(member_id: int) -> Decimal:
    total = (
        db.session.query(func.coalesce(func.sum(SavingsAccount.balance), 0))
        .filter(
            SavingsAccount.member_id == int(member_id),
            SavingsAccount.status == "active",
        )
        .scalar()
    )
    return Decimal(str(total or 0))


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------


def _freeze(product: LoanProduct) -> dict:
    """Freeze the product's current terms into a JSON-serialisable dict.

    Read verbatim by Part 3's `approval_service` when it decides
    which tier the application belongs to. The `approval_threshold`
    key is the frozen tier boundary — using the product's live value
    in the future would violate ADR-0032 §D9.
    """
    return {
        "product_code": product.code,
        "product_name": product.name,
        "interest_method": product.interest_method,
        "interest_rate": str(product.interest_rate),
        "min_amount": str(product.min_amount),
        "max_amount": str(product.max_amount),
        "min_term_months": product.min_term_months,
        "max_term_months": product.max_term_months,
        "max_savings_multiple": str(product.max_savings_multiple),
        "requires_guarantors": product.requires_guarantors,
        "penalty_rate_per_day": (
            str(product.penalty_rate_per_day) if product.penalty_rate_per_day is not None else None
        ),
        "schedule_frequency": product.schedule_frequency,
        # ADR-0032 §D9 — the tier decision uses this snapshot,
        # not the live product value.
        "approval_threshold": str(
            getattr(product, "approval_threshold", None) or _DEFAULT_APPROVAL_THRESHOLD
        ),
        "fees": [
            {
                "code": f.code,
                "name": f.name,
                "basis": f.basis,
                "rate": str(f.rate),
                "timing": f.timing,
            }
            for f in product.fees
            if f.active
        ],
    }
