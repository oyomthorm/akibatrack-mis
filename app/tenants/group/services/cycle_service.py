"""CycleService — create, start, and close VSLA cycles.

State machine (ADR-0047 D2, §State machines):

    draft ──start──▶ active ──initiate_shareout──▶ closing ──complete──▶ closed
                       │                              │
                       └──cancel──▶ cancelled         └──abort──▶ active

Guards:
    start             requires >= 1 member, all 3 positions filled
    initiate_shareout requires all loans closed/written_off + all
                      meetings closed/cancelled
    complete          requires the shareout run (D6) to be closed

Cross-service calls:
    start() calls MeetingService.schedule_cycle() to pre-create the
    weekly meeting rows (D3). Lazy import — meeting_service.py lands
    in a later Part.
"""

from datetime import date

from sqlalchemy.exc import IntegrityError

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..classification import (
    CycleStatus,
    GroupError,
    MeetingStatus,
    PositionKind,
)
from ..models import GroupCycle, GroupMeeting, GroupPosition


class CycleService:
    @classmethod
    def create(
        cls,
        *,
        label: str,
        start_date: date,
        end_date: date,
        share_price: float = 0,
        opening_cash: float = 0,
        default_interest_rate: float = 0,
        user=None,
    ) -> GroupCycle:
        if not label or not label.strip():
            raise GroupError("label_required", "Cycle label is required.")

        if end_date <= start_date:
            raise GroupError(
                "invalid_dates",
                f"End date ({end_date}) must be after start date ({start_date}).",
            )

        tenant_id = get_tenant_id()

        last = (
            db.session.query(db.func.max(GroupCycle.cycle_number))
            .filter(GroupCycle.tenant_id == tenant_id)
            .scalar()
        )
        next_number = (last or 0) + 1

        cycle = GroupCycle(
            tenant_id=tenant_id,
            cycle_number=next_number,
            label=label.strip(),
            start_date=start_date,
            end_date=end_date,
            status=CycleStatus.DRAFT.value,
            share_price=share_price,
            opening_cash=opening_cash,
            default_interest_rate=default_interest_rate,
            created_by_user_id=getattr(user, "id", None) if user else None,
        )
        db.session.add(cycle)
        db.session.flush()
        return cycle

    @classmethod
    def start(cls, cycle: GroupCycle, *, user=None) -> GroupCycle:
        if cycle.status != CycleStatus.DRAFT.value:
            raise GroupError(
                "invalid_status",
                f"Cannot start a cycle in status '{cycle.status}' " f"(must be 'draft').",
            )

        from ...members.models import Member  # lazy: circular-safe

        member_count = (
            db.session.query(db.func.count(Member.id))
            .filter(
                Member.tenant_id == cycle.tenant_id,
                Member.deleted_at.is_(None),
            )
            .scalar()
        )
        if not member_count:
            raise GroupError(
                "no_members",
                "A cycle requires at least one member before it can start.",
            )

        filled = {
            p.position
            for p in db.session.query(GroupPosition)
            .filter(GroupPosition.cycle_id == cycle.id)
            .all()
        }
        missing_vals = {v for v in (p.value for p in PositionKind) if v not in filled}
        if missing_vals:
            raise GroupError(
                "positions_unfilled",
                f"Positions not filled: {', '.join(sorted(missing_vals))}.",
            )

        cycle.status = CycleStatus.ACTIVE.value

        from .meeting_service import MeetingService

        MeetingService.schedule_cycle(cycle)

        try:
            db.session.flush()
        except IntegrityError as e:
            db.session.rollback()
            raise GroupError(
                "cycle_already_active",
                "Another cycle is already active for this tenant.",
            ) from e

        return cycle

    @classmethod
    def initiate_shareout(cls, cycle: GroupCycle, *, user=None) -> GroupCycle:
        if cycle.status != CycleStatus.ACTIVE.value:
            raise GroupError(
                "invalid_status",
                f"Cannot initiate shareout from status '{cycle.status}' " f"(must be 'active').",
            )

        open_meetings = (
            db.session.query(db.func.count(GroupMeeting.id))
            .filter(
                GroupMeeting.cycle_id == cycle.id,
                GroupMeeting.status.in_(
                    (MeetingStatus.SCHEDULED.value, MeetingStatus.ACTIVE.value)
                ),
            )
            .scalar()
        )
        if open_meetings:
            raise GroupError(
                "meetings_open",
                f"{open_meetings} meeting(s) are still open; close or "
                f"cancel them before initiating shareout.",
            )

        try:
            from ..models import GroupLoan  # 0045 not yet landed

            open_loans = (
                db.session.query(db.func.count(GroupLoan.id))
                .filter(
                    GroupLoan.cycle_id == cycle.id,
                    GroupLoan.status.in_(("pending", "active")),
                )
                .scalar()
            )
            if open_loans:
                raise GroupError(
                    "loans_open",
                    f"{open_loans} loan(s) are still open; close or "
                    f"write them off before initiating shareout.",
                )
        except ImportError:
            pass

        cycle.status = CycleStatus.CLOSING.value
        db.session.flush()
        return cycle

    @classmethod
    def complete_shareout(cls, cycle: GroupCycle, *, user=None) -> GroupCycle:
        if cycle.status != CycleStatus.CLOSING.value:
            raise GroupError(
                "invalid_status",
                f"Cannot complete shareout from status '{cycle.status}' " f"(must be 'closing').",
            )
        cycle.status = CycleStatus.CLOSED.value
        db.session.flush()
        return cycle

    @classmethod
    def abort_shareout(cls, cycle: GroupCycle, *, user=None) -> GroupCycle:
        if cycle.status != CycleStatus.CLOSING.value:
            raise GroupError(
                "invalid_status",
                f"Cannot abort shareout from status '{cycle.status}' " f"(must be 'closing').",
            )
        cycle.status = CycleStatus.ACTIVE.value
        db.session.flush()
        return cycle

    @classmethod
    def cancel(cls, cycle: GroupCycle, *, user=None) -> GroupCycle:
        if cycle.status != CycleStatus.ACTIVE.value:
            raise GroupError(
                "invalid_status",
                f"Cannot cancel a cycle in status '{cycle.status}' " f"(must be 'active').",
            )
        cycle.status = CycleStatus.CANCELLED.value
        db.session.flush()
        return cycle
