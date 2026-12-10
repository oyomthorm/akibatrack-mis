"""Approval policy for loan applications (ADR-0032).

Owns four decisions:

  * **Tier** (§D1) — small vs large, using the snapshot threshold
    frozen at submit time (§D9), not the live product value.
  * **Permission** (§D2) — which of `loans.approve` /
    `loans.approve.large` gates a given tier, plus the ADR §D3
    rule that a large loan cannot go straight from submitted to
    approved.
  * **Self-approval refusal** (§D4), with the narrow tenant_admin
    exception.
  * **Rejection codes** (§D5) — the fixed set plus the requirement
    that a free-form reason accompanies them.

The application_service owns the state machine and calls into
this module. The routes call `available_actions()` to decide which
buttons to render — that keeps the template free of policy.

ApprovalError subclasses ApplicationError so a single catch in the
route handles both workflow and policy failures.
"""

from __future__ import annotations

from decimal import Decimal

from app.core.security.rbac import has_permission
from app.tenants.loans.services.application_service import (
    ApplicationError,
)

TIER_SMALL = "small"
TIER_LARGE = "large"

#: ADR-0032 §D5 — the code is one of these seven; the free-form
#: note is separate. Both are stored on the application row.
REJECTION_CODES: tuple[str, ...] = (
    "insufficient_savings",
    "insufficient_guarantors",
    "poor_repayment_history",
    "exceeds_product_limit",
    "member_not_eligible",
    "business_not_viable",
    "other",
)

REJECTION_CODE_LABELS: dict[str, str] = {
    "insufficient_savings": "Insufficient savings",
    "insufficient_guarantors": "Insufficient guarantors",
    "poor_repayment_history": "Poor repayment history",
    "exceeds_product_limit": "Exceeds product limit",
    "member_not_eligible": "Member not eligible",
    "business_not_viable": "Business not viable",
    "other": "Other",
}


class ApprovalError(ApplicationError):
    """A policy refusal from the approval workflow."""


# ---------------------------------------------------------------------------
# Tier
# ---------------------------------------------------------------------------


def tier_for(application) -> str:
    """Return 'small' if amount <= threshold_at_submission, else 'large'."""
    threshold = application.threshold_at_submission
    if threshold is None:
        raise ApprovalError(
            "missing_threshold_snapshot",
            "Application was submitted without a threshold snapshot.",
        )
    amount = Decimal(str(application.requested_amount))
    return TIER_SMALL if amount <= Decimal(str(threshold)) else TIER_LARGE


def tier_for_safe(application) -> str | None:
    """`tier_for`, but returns None for a draft (no snapshot yet)."""
    if application.threshold_at_submission is None:
        return None
    return tier_for(application)


def required_approval_permission(tier: str) -> str:
    if tier == TIER_SMALL:
        return "loans.approve"
    if tier == TIER_LARGE:
        return "loans.approve.large"
    raise ApprovalError("unknown_tier", f"Unknown tier {tier!r}.")


# ---------------------------------------------------------------------------
# Pre-approval gate
# ---------------------------------------------------------------------------


def assert_can_approve(actor, application) -> str:
    """Raise ApprovalError if `actor` may not approve `application`.

    Returns the tier on success, so callers can log it.
    """
    tier = tier_for(application)

    if not has_permission(actor, required_approval_permission(tier)):
        raise ApprovalError(
            "permission_denied",
            f"Approval requires {required_approval_permission(tier)}.",
        )

    # ADR-0032 §D3 — a large loan must pass through under_review so
    # the memo is written before the committee decides.
    if tier == TIER_LARGE and application.status == "submitted":
        raise ApprovalError(
            "large_loan_requires_review",
            "Large loans must be moved to 'under review' before approval.",
        )

    # ADR-0032 §D4 — no self-approval, except the tenant_admin exception.
    if _is_self_approval(actor, application) and not _self_approval_allowed(
        actor, application, tier
    ):
        raise ApprovalError(
            "self_approval_refused",
            "You cannot approve an application you submitted.",
        )

    return tier


def _is_self_approval(actor, application) -> bool:
    return (
        application.submitted_by is not None
        and getattr(actor, "id", None) is not None
        and int(actor.id) == int(application.submitted_by)
    )


def _self_approval_allowed(actor, application, tier: str) -> bool:
    """ADR-0032 §D4 exception, mode-gated (ADR-0058 D2, D7).

    A tenant_admin may approve their own small loan only when the
    tenant operates in LIMITED mode. The prior
    ``allow_self_approval_small`` flag (ADR-0032 §D4) was retired by
    ADR-0058 D7; its semantics moved to the operating mode.
    """
    if tier != TIER_SMALL:
        return False

    role = getattr(actor, "role", None)
    role_name = getattr(role, "name", None) or role
    if role_name != "tenant_admin":
        return False

    from app.core.security.sod import SOD_LIMITED, current_sod_mode

    return current_sod_mode(application.tenant_id) == SOD_LIMITED


# ---------------------------------------------------------------------------
# Rejection validation
# ---------------------------------------------------------------------------


def validate_rejection(code: str, reason: str) -> None:
    if not code or code not in REJECTION_CODES:
        raise ApprovalError(
            "invalid_rejection_code",
            f"Unknown rejection code {code!r}.",
        )
    if not reason or not reason.strip():
        raise ApprovalError(
            "rejection_reason_required",
            "A rejection reason is required.",
        )


# ---------------------------------------------------------------------------
# Template helper
# ---------------------------------------------------------------------------


def available_actions(application, actor) -> dict:
    """Decide which buttons the detail/review pages should render.

    Returns a dict the template can consume without re-implementing
    the policy. Kept in the service so a change to §D3/§D4 never
    has to be mirrored in Jinja.
    """
    tier = tier_for_safe(application)
    status = application.status

    can_review = False
    can_approve = False
    can_reject = False
    can_revise_from_rejected = False

    if status == "submitted":
        can_review = has_permission(actor, "loans.review")
        can_reject = has_permission(actor, "loans.reject")
        try:
            assert_can_approve(actor, application)
            can_approve = True
        except ApprovalError:
            can_approve = False
    elif status == "under_review":
        can_reject = has_permission(actor, "loans.reject")
        try:
            assert_can_approve(actor, application)
            can_approve = True
        except ApprovalError:
            can_approve = False
    elif status == "rejected":
        can_revise_from_rejected = has_permission(actor, "loans.apply")

    return {
        "tier": tier,
        "can_review": can_review,
        "can_approve": can_approve,
        "can_reject": can_reject,
        "can_revise_from_rejected": can_revise_from_rejected,
    }
