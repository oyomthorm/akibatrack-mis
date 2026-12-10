"""Data-category anomaly rules (ADR-0052 D8).

Two of the three D8 data rules land here. The third is deferred with
documented rationale (ADR-0052 R9):

  LANDED
    data.dsr_burst              (P2, event)  -- 5+ erasures by one
                                                user within 1h
    data.dsr_escrow_read_burst  (P1, event)  -- 3+ escrow reads by
                                                one user within 24h

  DEFERRED
    data.audit_export_burst     -- no audit-export feature exists (R9)

Event sources (wired in app/tenants/members/services/dsr_service.py):
  - DsrService.erase()          queue 'data.dsr_erasure'
  - DsrService.read_escrow()    queue 'data.escrow_read'

Both events carry actor_user_id; the rule skips when it is None
(auto-triggered erasures per ADR-0051 D11 are legitimate bulk ops
and must not alert). Both queries count the current event because
the rule runs post-commit; the count includes the triggering write.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func

from ..registry import register_rule
from ..types import AlertContext, AlertDraft

_DSR_BURST_MIN_COUNT = 5
_DSR_BURST_WINDOW_MINUTES = 60

_ESCROW_BURST_MIN_COUNT = 3
_ESCROW_BURST_WINDOW_HOURS = 24


@register_rule("data.dsr_burst", "data", "P2", "event")
def data_dsr_burst(ctx: AlertContext):
    """5+ DSR erasure requests by same user within 1h (T23 mitigation)."""
    payload = ctx.payload or {}
    user_id = payload.get("user_id")
    if user_id is None:
        # Auto-triggered erasures (ADR-0051 D11) have no actor; skip.
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.members.models import MemberDsrRequest

    cutoff = datetime.now(UTC) - timedelta(minutes=_DSR_BURST_WINDOW_MINUTES)
    count = (
        sess.query(func.count(MemberDsrRequest.id))
        .filter(MemberDsrRequest.requested_by_user_id == user_id)
        .filter(MemberDsrRequest.request_kind == "erase")
        .filter(MemberDsrRequest.requested_at >= cutoff)
        .scalar()
    )
    try:
        n = int(count or 0)
    except (ValueError, TypeError):
        return None
    if n < _DSR_BURST_MIN_COUNT:
        return None

    return AlertDraft(
        rule_id="data.dsr_burst",
        tenant_id=ctx.tenant_id,
        category="data",
        severity="P2",
        summary=(
            f"DSR burst: {n} erasures by user {user_id} " f"in {_DSR_BURST_WINDOW_MINUTES} min"
        ),
        detail={
            "user_id": user_id,
            "window_minutes": _DSR_BURST_WINDOW_MINUTES,
            "erasure_count": n,
            "current_member_id": payload.get("member_id"),
        },
        dedupe_key=f"data.dsr_burst:user={user_id}",
        entity_type="user",
        entity_id=user_id,
    )


@register_rule("data.dsr_escrow_read_burst", "data", "P1", "event")
def data_dsr_escrow_read_burst(ctx: AlertContext):
    """3+ escrow reads by same user within 24h (insider PII harvesting)."""
    payload = ctx.payload or {}
    user_id = payload.get("user_id")
    if user_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.members.models import MemberPiiEscrow

    cutoff = datetime.now(UTC) - timedelta(hours=_ESCROW_BURST_WINDOW_HOURS)
    rows = sess.query(MemberPiiEscrow).all()

    count = 0
    for escrow in rows:
        for entry in escrow.access_log or []:
            try:
                when_str = entry.get("accessed_at")
                if not when_str:
                    continue
                when = datetime.fromisoformat(when_str)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                if when < cutoff:
                    continue
                if entry.get("accessed_by_user_id") == user_id:
                    count += 1
            except (ValueError, TypeError, AttributeError):
                continue

    if count < _ESCROW_BURST_MIN_COUNT:
        return None

    return AlertDraft(
        rule_id="data.dsr_escrow_read_burst",
        tenant_id=ctx.tenant_id,
        category="data",
        severity="P1",
        summary=(
            f"Escrow read burst: {count} reads by user {user_id} "
            f"in {_ESCROW_BURST_WINDOW_HOURS}h"
        ),
        detail={
            "user_id": user_id,
            "window_hours": _ESCROW_BURST_WINDOW_HOURS,
            "read_count": count,
            "current_escrow_id": payload.get("escrow_id"),
        },
        dedupe_key=f"data.dsr_escrow_read_burst:user={user_id}",
        entity_type="user",
        entity_id=user_id,
    )
