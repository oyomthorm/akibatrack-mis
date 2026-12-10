"""AttendanceService — mark attendance, auto-fire fines (OQ-4).

mark() upserts the attendance row and (for absent_no_apology / late)
tries to auto-apply a fine via FineService. FineService is not yet
built (Phase 6 Part 4); the lazy import silently skips until it
lands. See ADR-0047 OQ-4.
"""

from ....extensions import db
from ..classification import AttendanceStatus, GroupError
from ..models import GroupAttendance


class AttendanceService:
    VALID_STATUSES: tuple[str, ...] = tuple(s.value for s in AttendanceStatus)

    AUTO_FINE_STATUSES: tuple[str, ...] = (
        AttendanceStatus.ABSENT_NO_APOLOGY.value,
        AttendanceStatus.LATE.value,
    )

    @classmethod
    def mark(
        cls,
        meeting,
        member,
        status: str,
        *,
        signed: bool = False,
        notes: str | None = None,
        user=None,
    ) -> GroupAttendance:
        if status not in cls.VALID_STATUSES:
            raise GroupError(
                "invalid_status",
                f"Invalid attendance status '{status}'. "
                f"Must be one of: {', '.join(cls.VALID_STATUSES)}.",
            )

        row = GroupAttendance.query.filter_by(
            meeting_id=meeting.id,
            member_id=member.id,
        ).first()

        if row is None:
            row = GroupAttendance(
                tenant_id=meeting.tenant_id,
                meeting_id=meeting.id,
                member_id=member.id,
                status=status,
                signed=signed,
                notes=notes,
            )
            db.session.add(row)
        else:
            row.status = status
            row.signed = signed
            row.notes = notes

        cls._maybe_apply_fine(meeting, member, status, user)
        db.session.flush()
        return row

    @classmethod
    def _maybe_apply_fine(cls, meeting, member, status, user):
        """OQ-4: fire the appropriate catalog fine.

        Note: absent_with_apology does NOT auto-fine. Also, transitioning
        OUT of absent/late does not reverse an applied fine — the chair
        waives manually via FineService if the member's status changes.
        """
        if status not in cls.AUTO_FINE_STATUSES:
            return
        try:
            from .fine_service import FineService
        except ImportError:
            return
        FineService.apply_attendance_fine(
            meeting,
            member,
            status,
            user=user,
        )
