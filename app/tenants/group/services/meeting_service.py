"""MeetingService — schedule, start, close, cancel VSLA meetings.

State machine (ADR-0047 D3, D5):

    scheduled ──start──▶ active ──close──▶ closed
         │
         └──cancel──▶ cancelled

D3 — schedule_cycle() creates one row per week from cycle.start_date
     to cycle.end_date, meeting_number sequential from 1.
D5 — close() hard-blocks on cash variance; see CashboxService.

cash_opening is set at START (not schedule) from the prior closed
meeting's cash_closing_physical, or from the parent cycle's
opening_cash if this is the first meeting to be started.
"""

from datetime import UTC, datetime, time, timedelta

from ....extensions import db
from ..classification import GroupError, MeetingStatus
from ..models import GroupCycle, GroupMeeting
from .cashbox_service import CashboxService


class MeetingService:
    @classmethod
    def schedule_cycle(cls, cycle) -> list[GroupMeeting]:
        existing = (
            db.session.query(db.func.count(GroupMeeting.id))
            .filter(GroupMeeting.cycle_id == cycle.id)
            .scalar()
        )
        if existing:
            raise GroupError(
                "already_scheduled",
                f"Cycle {cycle.id} already has {existing} meeting(s) scheduled.",
            )
        if cycle.start_date > cycle.end_date:
            raise GroupError(
                "invalid_dates",
                f"Cycle start_date ({cycle.start_date}) is after " f"end_date ({cycle.end_date}).",
            )

        meetings = []
        current = cycle.start_date
        number = 1
        while current <= cycle.end_date:
            m = GroupMeeting(
                tenant_id=cycle.tenant_id,
                cycle_id=cycle.id,
                meeting_number=number,
                scheduled_at=datetime.combine(current, time(10, 0)),
                status=MeetingStatus.SCHEDULED.value,
                cash_opening=0,
            )
            db.session.add(m)
            meetings.append(m)
            current += timedelta(days=7)
            number += 1
        db.session.flush()
        return meetings

    @classmethod
    def start(cls, meeting, *, held_at=None, user=None) -> GroupMeeting:
        if meeting.status != MeetingStatus.SCHEDULED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot start a meeting in status '{meeting.status}' " f"(must be 'scheduled').",
            )

        prior = (
            db.session.query(GroupMeeting)
            .filter(
                GroupMeeting.cycle_id == meeting.cycle_id,
                GroupMeeting.meeting_number < meeting.meeting_number,
                GroupMeeting.status == MeetingStatus.CLOSED.value,
            )
            .order_by(GroupMeeting.meeting_number.desc())
            .first()
        )
        if prior is not None:
            meeting.cash_opening = prior.cash_closing_physical or 0
        else:
            cycle = db.session.get(GroupCycle, meeting.cycle_id)
            meeting.cash_opening = (cycle.opening_cash if cycle else 0) or 0

        meeting.held_at = held_at or datetime.now(UTC).replace(tzinfo=None)
        meeting.conducted_by_user_id = getattr(user, "id", None) if user else None
        meeting.status = MeetingStatus.ACTIVE.value
        db.session.flush()
        return meeting

    @classmethod
    def close(cls, meeting, *, physical, user=None) -> GroupMeeting:
        if meeting.status != MeetingStatus.ACTIVE.value:
            raise GroupError(
                "invalid_status",
                f"Cannot close a meeting in status '{meeting.status}' " f"(must be 'active').",
            )

        variance = CashboxService.record_physical(meeting, physical)
        if variance != 0:
            raise GroupError(
                "cashbox_variance",
                f"Physical {physical} does not match expected "
                f"{meeting.cash_closing_expected} (variance {variance}).",
            )

        meeting.status = MeetingStatus.CLOSED.value
        meeting.closed_by_user_id = getattr(user, "id", None) if user else None
        meeting.closed_at = datetime.now(UTC).replace(tzinfo=None)
        db.session.flush()
        return meeting

    @classmethod
    def cancel(cls, meeting, *, user=None) -> GroupMeeting:
        if meeting.status != MeetingStatus.SCHEDULED.value:
            raise GroupError(
                "invalid_status",
                f"Cannot cancel a meeting in status '{meeting.status}' " f"(must be 'scheduled').",
            )
        meeting.status = MeetingStatus.CANCELLED.value
        db.session.flush()
        return meeting
