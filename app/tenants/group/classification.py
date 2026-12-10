"""Group Edition classification, enums, and error base.

GroupError is the group context's error root (ADR-0047 OQ-8). All
group services raise GroupError (or a subclass); the blueprint's
error handler catches it and flashes the message.

Status enums mirror the CHECK constraints in
app/tenants/group/models.py. They are StrEnum subclasses so the
values are the string literals the DB stores.
"""

from enum import StrEnum


class GroupError(Exception):
    """Raised by group services on validation or state conflicts.

    Carries a stable ``code`` (checkable programmatically) and an
    optional human-readable ``message``.
    """

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {message}" if message else code)


class CycleStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSING = "closing"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class MeetingStatus(StrEnum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class AttendanceStatus(StrEnum):
    PRESENT = "present"
    LATE = "late"
    ABSENT_WITH_APOLOGY = "absent_with_apology"
    ABSENT_NO_APOLOGY = "absent_no_apology"


class PositionKind(StrEnum):
    CHAIR = "chair"
    SECRETARY = "secretary"
    TREASURER = "treasurer"


class LoanStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    CLOSED = "closed"
    WRITTEN_OFF = "written_off"


class ShareoutStatus(StrEnum):
    DRAFT = "draft"
    REVIEWED = "reviewed"
    APPROVED = "approved"
    DISTRIBUTED = "distributed"
    CLOSED = "closed"


class FundKind(StrEnum):
    SOCIAL = "social"
    WELFARE = "welfare"


class FundTransactionKind(StrEnum):
    CONTRIBUTION = "contribution"
    DISBURSEMENT = "disbursement"
    REFUND = "refund"
    ROLLFORWARD = "rollforward"
