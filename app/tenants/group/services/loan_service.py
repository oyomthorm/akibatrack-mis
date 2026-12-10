"""GroupLoanService — create, approve/disburse, repay, write off (OQ-1/2/3).

State machine (ADR-0047 §State machines):

    pending ──approve_and_disburse──▶ active ──repay──▶ closed
                                           └──write_off──▶ written_off

Interest model (OQ-3): `principal * interest_rate * (term_meetings / 52)`,
i.e. `interest_rate` is annualised and `term_meetings` is measured in
weeks. The result is Decimal-rounded to 2 places.

Repayment split (interest-first, VSLA convention): a payment is
allocated to `balance_interest` first, then `balance_principal`.
Overpayment (> balance_principal + balance_interest) is rejected.

OQ-2 (one concurrent loan per member) is enforced both by the service
check and by the partial unique index ux_group_loans_one_open_per_member.
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from flask import current_app
from sqlalchemy.exc import IntegrityError

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..classification import GroupError, LoanStatus
from ..models import GroupLoan, GroupLoanRepayment, GroupMeeting

_TWO_PLACES = Decimal("0.01")


def _money(x) -> Decimal:
    return Decimal(x).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


class GroupLoanService:
    VALID_TERMS = (1, 2, 3)

    @classmethod
    def compute_interest(
        cls,
        principal,
        rate,
        term_meetings: int,
    ) -> Decimal:
        """Annualised rate × (term_meetings / 52)."""
        p = Decimal(principal)
        r = Decimal(rate)
        return _money(p * r * Decimal(term_meetings) / Decimal(52))

    @classmethod
    def create(
        cls,
        *,
        cycle,
        member,
        principal,
        term_meetings: int,
        interest_rate=None,
        purpose_text: str | None = None,
        user=None,
    ) -> GroupLoan:
        if term_meetings not in cls.VALID_TERMS:
            raise GroupError(
                "invalid_term",
                f"term_meetings must be one of {cls.VALID_TERMS}; " f"got {term_meetings}.",
            )

        try:
            p = _money(principal)
        except Exception:
            raise GroupError("invalid_principal", f"Invalid principal: {principal!r}")
        if p <= 0:
            raise GroupError(
                "principal_not_positive",
                f"Principal {p} must be greater than zero.",
            )

        r = (
            Decimal(interest_rate)
            if interest_rate is not None
            else Decimal(cycle.default_interest_rate or 0)
        )
        if r < 0:
            raise GroupError("negative_rate", f"Interest rate {r} cannot be negative.")

        # OQ-2: one concurrent loan per member
        existing = (
            db.session.query(GroupLoan)
            .filter(
                GroupLoan.tenant_id == get_tenant_id(),
                GroupLoan.member_id == member.id,
                GroupLoan.status.in_((LoanStatus.PENDING.value, LoanStatus.ACTIVE.value)),
            )
            .first()
        )
        if existing is not None:
            raise GroupError(
                "concurrent_loan",
                f"Member already has an open loan (#{existing.id}).",
            )

        interest = cls.compute_interest(p, r, term_meetings)

        loan = GroupLoan(
            tenant_id=get_tenant_id(),
            member_id=member.id,
            cycle_id=cycle.id,
            principal=p,
            interest_rate=r,
            interest_amount=interest,
            term_meetings=term_meetings,
            purpose_text=purpose_text,
            status=LoanStatus.PENDING.value,
            balance_principal=p,
            balance_interest=interest,
        )
        db.session.add(loan)

        try:
            db.session.flush()
        except IntegrityError as e:
            db.session.rollback()
            raise GroupError(
                "concurrent_loan",
                "Member already has an open loan (unique constraint).",
            ) from e

        return loan

    @classmethod
    def approve_and_disburse(
        cls,
        loan: GroupLoan,
        *,
        meeting: GroupMeeting,
        user,
    ) -> GroupLoan:
        if loan.status != LoanStatus.PENDING.value:
            raise GroupError(
                "invalid_status",
                f"Cannot approve a loan in status '{loan.status}' " f"(must be 'pending').",
            )
        if meeting is None:
            raise GroupError("meeting_required", "A disbursement meeting is required.")

        now = datetime.now(UTC).replace(tzinfo=None)
        loan.approved_at = now
        loan.approved_by_user_id = getattr(user, "id", None) if user else None
        loan.disbursed_meeting_id = meeting.id
        loan.disbursed_at = now
        loan.status = LoanStatus.ACTIVE.value

        maturity_number = meeting.meeting_number + loan.term_meetings - 1
        maturity = (
            db.session.query(GroupMeeting)
            .filter(
                GroupMeeting.cycle_id == loan.cycle_id,
                GroupMeeting.meeting_number == maturity_number,
            )
            .first()
        )
        if maturity is not None:
            loan.maturity_meeting_id = maturity.id

        db.session.flush()

        # Phase 7.4b: enqueue the loan_approved SMS in the same transaction.
        # Lazy import avoids a top-level cycle. try/except so a missing
        # template or SMS hiccup does not block the loan from disbursing.
        # VSLA loans are due at a meeting, not a calendar date, so pass a
        # descriptive due_date string instead of a specific date.
        try:
            from ...members.models import Member
            from ...notifications.services.sms_service import SmsService

            member = db.session.get(Member, loan.member_id)
            if member is not None:
                SmsService.enqueue(
                    member=member,
                    event_code="loan_approved",
                    context={
                        "first_name": member.first_name,
                        "amount": str(loan.principal),
                        "due_date": f"in {loan.term_meetings} meeting(s)",
                        "loan_id": loan.id,
                    },
                    dedupe_key=f"loan_approved:{loan.id}",
                )
        except Exception:
            current_app.logger.exception(
                "GroupLoanService.approve_and_disburse: SMS enqueue failed "
                "for loan %s (loan still disbursed)",
                loan.id,
            )

        return loan

    @classmethod
    def repay(
        cls,
        loan: GroupLoan,
        *,
        amount,
        meeting: GroupMeeting | None = None,
        user=None,
    ) -> GroupLoanRepayment:
        if loan.status != LoanStatus.ACTIVE.value:
            raise GroupError(
                "invalid_status",
                f"Cannot repay a loan in status '{loan.status}' " f"(must be 'active').",
            )

        amt = _money(amount)
        if amt <= 0:
            raise GroupError("amount_not_positive", f"Amount {amt} must be greater than zero.")

        total_owed = Decimal(loan.balance_principal) + Decimal(loan.balance_interest)
        if amt > total_owed:
            raise GroupError(
                "overpayment",
                f"Amount {amt} exceeds outstanding balance {total_owed}.",
            )

        # Interest-first allocation
        remaining = amt
        interest_paid = Decimal("0")
        if loan.balance_interest > 0:
            interest_paid = min(remaining, Decimal(loan.balance_interest))
            remaining -= interest_paid
        principal_paid = remaining

        loan.balance_interest = Decimal(loan.balance_interest) - interest_paid
        loan.balance_principal = Decimal(loan.balance_principal) - principal_paid

        now = datetime.now(UTC).replace(tzinfo=None)
        repayment = GroupLoanRepayment(
            tenant_id=loan.tenant_id,
            loan_id=loan.id,
            meeting_id=meeting.id if meeting else None,
            amount=amt,
            interest_paid=interest_paid,
            principal_paid=principal_paid,
            posted_at=now,
            posted_by_user_id=getattr(user, "id", None) if user else None,
        )
        db.session.add(repayment)

        if loan.balance_principal == 0 and loan.balance_interest == 0:
            loan.status = LoanStatus.CLOSED.value

        db.session.flush()
        return repayment

    @classmethod
    def write_off(
        cls,
        loan: GroupLoan,
        *,
        reason: str,
        user=None,
    ) -> GroupLoan:
        if loan.status != LoanStatus.ACTIVE.value:
            raise GroupError(
                "invalid_status",
                f"Cannot write off a loan in status '{loan.status}' " f"(must be 'active').",
            )
        if not reason or not reason.strip():
            raise GroupError("reason_required", "A write-off reason is required.")
        loan.status = LoanStatus.WRITTEN_OFF.value
        loan.written_off_at = datetime.now(UTC).replace(tzinfo=None)
        loan.written_off_reason = reason.strip()
        db.session.flush()
        return loan
