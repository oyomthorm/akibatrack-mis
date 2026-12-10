"""Loan guarantor service. Phase 4 Part 2.

A guarantor pledges part of their savings as collateral against
another member's loan. Per the SACCO by-law pattern
(`docs/28_phase4_plan.md` §3.1), guarantors are typically required
for loans above a small amount, and the pledge is a soft
reservation — the amount is recorded but the guarantor's savings
are not frozen until disbursement. Part 4 re-checks the
guarantors' balances at disbursement time.

Transitions:

    proposed → accepted   (guarantor consents)
    proposed → declined   (guarantor refuses)

Once accepted, a guarantor cannot be removed while the
application is out of `draft` (submitted, under_review, etc.) —
the guarantee is part of the submitted file. To change guarantors
after submit, the applicant must withdraw and revise.

Self-guarantee is refused. Duplicate pledges are refused.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.loans.models import (
    LoanApplication,
    LoanGuarantor,
)
from app.tenants.members.models import Member
from app.tenants.savings.models import SavingsAccount


class GuarantorError(Exception):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


# ---------------------------------------------------------------------------
# Add / remove
# ---------------------------------------------------------------------------


def add(
    application: LoanApplication,
    *,
    member_id: int,
    pledged_amount: Decimal,
    actor_id: int | None = None,
) -> LoanGuarantor:
    """Add a proposed guarantor to a draft application.

    Validations:
      - Application is in `draft`.
      - Member exists, is active, and is not the applicant.
      - No existing guarantor row for this member on this application.
      - Pledged amount is strictly positive.
      - Member's active savings total is at least the pledge (a
        guarantor who has pledged more than they hold has no real
        collateral).
    """
    if application.status != "draft":
        raise GuarantorError(
            "not_editable",
            "Guarantors can only be added while the application is " "in draft state.",
        )

    pledge = Decimal(str(pledged_amount))
    if pledge <= 0:
        raise GuarantorError("pledge_not_positive", "Pledge must be > 0.")

    member = db.session.get(Member, int(member_id))
    if member is None:
        raise GuarantorError("member_not_found", "Member not found.")
    if getattr(member, "deleted_at", None) is not None:
        raise GuarantorError("member_inactive", "Member is deleted.")
    if member.status != "active":
        raise GuarantorError(
            "member_inactive",
            f"Member status is {member.status!r}; must be 'active'.",
        )
    if member.id == application.member_id:
        raise GuarantorError(
            "self_guarantee_refused",
            "A member cannot guarantee their own loan.",
        )

    existing = (
        db.session.query(LoanGuarantor)
        .filter(
            LoanGuarantor.tenant_id == get_tenant_id(),
            LoanGuarantor.application_id == application.id,
            LoanGuarantor.member_id == member.id,
        )
        .first()
    )
    if existing is not None:
        raise GuarantorError(
            "duplicate_guarantor",
            f"Member {member.id} is already a guarantor on this " f"application.",
        )

    savings = _member_savings_total(member.id)
    if savings < pledge:
        raise GuarantorError(
            "insufficient_guarantor_savings",
            f"Guarantor has {savings} in active savings; " f"pledge requires {pledge}.",
        )

    guarantor = LoanGuarantor(
        tenant_id=get_tenant_id(),
        application_id=application.id,
        member_id=member.id,
        pledged_amount=pledge,
        status="proposed",
    )
    db.session.add(guarantor)
    db.session.commit()
    return guarantor


def remove(
    application: LoanApplication,
    *,
    guarantor_id: int,
) -> None:
    """Remove a proposed guarantor from a draft application.

    Only allowed while the application is in `draft`. An accepted
    guarantor on a submitted application cannot be removed — the
    guarantee is part of the file. Withdraw and revise instead.
    """
    if application.status != "draft":
        raise GuarantorError(
            "not_editable",
            "Guarantors can only be removed while the application is "
            "in draft state. Withdraw the application to change "
            "guarantors after submission.",
        )

    guarantor = db.session.get(LoanGuarantor, int(guarantor_id))
    if guarantor is None or guarantor.application_id != application.id:
        raise GuarantorError(
            "guarantor_not_found",
            "Guarantor not found on this application.",
        )

    if guarantor.status == "accepted":
        # Refuse to remove an accepted guarantor even in draft, because
        # the guarantor has taken on an obligation and the record of
        # their consent should persist through a submit/withdraw
        # cycle. Decline or revise the guarantee instead.
        raise GuarantorError(
            "cannot_remove_accepted",
            "An accepted guarantor cannot be removed from a draft. "
            "Ask the guarantor to decline, or delete and recreate the "
            "application.",
        )

    db.session.delete(guarantor)
    db.session.commit()


# ---------------------------------------------------------------------------
# Consent transitions
# ---------------------------------------------------------------------------


def accept(guarantor: LoanGuarantor, *, actor_id: int | None) -> LoanGuarantor:
    """Move a guarantor from proposed to accepted.

    The consenting actor must be the guarantor themselves. In a
    branch-based SACCO this is enforced by requiring a logged-in
    session as the guarantor's user; the platform records the actor
    for audit.
    """
    if guarantor.status != "proposed":
        raise GuarantorError(
            "invalid_state_transition",
            f"Guarantor is in state {guarantor.status!r}; " f"expected 'proposed'.",
        )
    guarantor.status = "accepted"
    db.session.commit()
    return guarantor


def decline(
    guarantor: LoanGuarantor,
    *,
    actor_id: int | None,
) -> LoanGuarantor:
    if guarantor.status != "proposed":
        raise GuarantorError(
            "invalid_state_transition",
            f"Guarantor is in state {guarantor.status!r}; " f"expected 'proposed'.",
        )
    guarantor.status = "declined"
    db.session.commit()
    return guarantor


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_for_application(application_id: int) -> list[LoanGuarantor]:
    return (
        db.session.query(LoanGuarantor)
        .filter(
            LoanGuarantor.tenant_id == get_tenant_id(),
            LoanGuarantor.application_id == int(application_id),
        )
        .order_by(LoanGuarantor.created_at)
        .all()
    )


def get(guarantor_id: int) -> LoanGuarantor | None:
    return db.session.get(LoanGuarantor, int(guarantor_id))


def list_for_guarantor(member_id: int) -> list[LoanGuarantor]:
    """Every guarantor row where the given member is the guarantor.

    No status filter -- the caller decides whether to narrow to pending
    (status='proposed') or include history. Newest-first.
    """
    return (
        db.session.query(LoanGuarantor)
        .filter(
            LoanGuarantor.tenant_id == get_tenant_id(),
            LoanGuarantor.member_id == int(member_id),
        )
        .order_by(LoanGuarantor.created_at.desc())
        .all()
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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
