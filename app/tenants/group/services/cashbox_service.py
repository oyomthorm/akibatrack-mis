"""CashboxService — D5 primitive.

Computes the cash a meeting SHOULD have at close (from its entries) and
records the physical count the treasurer actually counted.

D5's invariant: physical == expected at close, else close is blocked.
The block itself lives in MeetingService.close() — this service only
does the math.
"""

from decimal import Decimal

from ....extensions import db
from ..classification import GroupError
from ..models import GroupMeetingEntry


class CashboxService:
    @classmethod
    def compute_breakdown(cls, meeting) -> tuple[Decimal, Decimal]:
        """Return (collections, disbursements) summed from this meeting's entries.

        collections  = savings + loan_repayment + fine + social + welfare
        disbursements = loan_taken
        """
        row = (
            db.session.query(
                db.func.coalesce(
                    db.func.sum(
                        GroupMeetingEntry.savings_amount
                        + GroupMeetingEntry.loan_repayment_amount
                        + GroupMeetingEntry.fine_amount
                        + GroupMeetingEntry.social_contribution
                        + GroupMeetingEntry.welfare_contribution
                    ),
                    0,
                ).label("collections"),
                db.func.coalesce(
                    db.func.sum(GroupMeetingEntry.loan_taken_amount),
                    0,
                ).label("disbursements"),
            )
            .filter(GroupMeetingEntry.meeting_id == meeting.id)
            .one()
        )

        return Decimal(row.collections), Decimal(row.disbursements)

    @classmethod
    def compute_expected(cls, meeting) -> Decimal:
        """cash_opening + collections - disbursements."""
        collections, disbursements = cls.compute_breakdown(meeting)
        opening = Decimal(meeting.cash_opening or 0)
        return opening + collections - disbursements

    @classmethod
    def compute_variance(cls, meeting, physical: Decimal) -> Decimal:
        """Preview only; does not mutate the meeting."""
        return Decimal(physical) - cls.compute_expected(meeting)

    @classmethod
    def record_physical(cls, meeting, physical: Decimal) -> Decimal:
        """Persist physical count, compute expected + variance, return variance."""
        phys = Decimal(physical)
        if phys < 0:
            raise GroupError(
                "negative_physical",
                f"Physical count {phys} cannot be negative.",
            )
        collections, disbursements = cls.compute_breakdown(meeting)
        opening = Decimal(meeting.cash_opening or 0)
        expected = opening + collections - disbursements

        meeting.cash_collections = collections
        meeting.cash_disbursements = disbursements
        meeting.cash_closing_expected = expected
        meeting.cash_closing_physical = phys
        meeting.cash_variance = phys - expected
        return meeting.cash_variance
