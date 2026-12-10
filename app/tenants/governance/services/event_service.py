"""Layer 2: derived semantic governance events from audit_log (ADR-0057 D15).

Reads existing audit_log rows (written by s49 appoint/remove and s50
expire) and classifies them into the four D15 named events:
  governance.appointed      <- action='create' on governance_member
  governance.removed        <- action='update', new_value.status='REMOVED'
  governance.expired        <- action='update', new_value.status='EXPIRED'
  governance.sod_overridden <- TODO [55], not in v1

Zero-migration per docs/debt/52-decision.md Option D (derived, not stored).
Read-only: does NOT write audit rows or modify governance_members.

Caller must set tenant context (set_tenant) before calling.

Limitations (recorded deliberately, not as bugs):
  - body_code/position_code/person_user_id come from the joined
    GovernanceMember row (current state), not from the audit row's
    historical snapshot. Assumes these attributes are immutable per
    ADR-0057 D2; a reassignment would be a new term, new row, new id.
  - as_of uses UTC day boundaries (AuditLog.created_at is server-side
    date). A tenant operating in a non-UTC timezone gets UTC-day
    semantics. Revisit if a pilot tenant complains.
  - Unrecognized action=update with non-REMOVED/EXPIRED status is
    silently skipped. In v1 no such event exists; TODO [55] lands
    the sod_overridden classifier.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass

from sqlalchemy import func

from ....extensions import db
from ...audit.models import AuditLog
from ..models import GovernanceMember


@dataclass(frozen=True)
class Event:
    """One derived semantic governance event (ADR-0057 D15).

    Fields:
      event_type:     one of "governance.appointed", ".removed", ".expired".
      occurred_at:    AuditLog.created_at (UTC-normalized to tz-aware).
      actor_user_id:  AuditLog.user_id; None for system events (expired).
      entity_id:      governance_members.id (== AuditLog.entity_id).
      body_code:      from joined GovernanceMember.
      position_code:  from joined GovernanceMember.
      person_user_id: from joined GovernanceMember.
      detail:         full parsed new_value dict from the audit row.
    """

    event_type: str
    occurred_at: dt.datetime
    actor_user_id: int | None
    entity_id: int
    body_code: str
    position_code: str
    person_user_id: int
    detail: dict


def _classify(action: str, new_value: dict) -> str | None:
    """Map an audit row to a D15 event type, or None if not a governance event."""
    if action == "create":
        return "governance.appointed"
    if action == "update":
        status = new_value.get("status")
        if status == "REMOVED":
            return "governance.removed"
        if status == "EXPIRED":
            return "governance.expired"
        # TODO [55]: governance.sod_overridden once [55] lands.
    return None


def derived_events(
    tenant_id: int,
    body_code: str | None = None,
    as_of: dt.date | None = None,
) -> list[Event]:
    """Return derived governance events for a tenant, optionally filtered.

    Args:
      tenant_id: the tenant whose audit_log to read.
      body_code: if not None, restrict to events for this body.
      as_of:     if not None, restrict to events on or before this date
                 (UTC day boundary; inclusive).

    Returns:
      Chronologically ordered list of Event, ordered by AuditLog.id asc.
      Empty list if no matching events.
    """
    q = (
        db.session.query(AuditLog, GovernanceMember)
        .join(GovernanceMember, GovernanceMember.id == AuditLog.entity_id)
        .filter(
            AuditLog.tenant_id == tenant_id,
            GovernanceMember.tenant_id == tenant_id,
            AuditLog.entity == "governance_member",
        )
    )
    if body_code is not None:
        q = q.filter(GovernanceMember.body_code == body_code)
    if as_of is not None:
        q = q.filter(func.date(AuditLog.created_at) <= as_of)
    q = q.order_by(AuditLog.id.asc())

    events: list[Event] = []
    for audit_row, member in q.all():
        if not audit_row.new_value:
            continue
        try:
            parsed = json.loads(audit_row.new_value)
        except (json.JSONDecodeError, TypeError):
            continue
        etype = _classify(audit_row.action, parsed)
        if etype is None:
            continue
        occurred = audit_row.created_at
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=dt.UTC)
        events.append(
            Event(
                event_type=etype,
                occurred_at=occurred,
                actor_user_id=audit_row.user_id,
                entity_id=audit_row.entity_id,
                body_code=member.body_code,
                position_code=member.position_code,
                person_user_id=member.person_user_id,
                detail=parsed,
            )
        )
    return events
