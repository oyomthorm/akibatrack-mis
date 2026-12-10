"""Egress-category anomaly rules (ADR-0055 D8 + R1).

Five batch-trigger rules over egress_events. None are event-triggered;
all run during the existing 04:00 batch scan via ADR-0052's registry
(D8: no new beat job, no _EVENT_TO_RULE entry).

Category "egress" was added to the registry in R1 sub-point 1.
Severities were mapped high/medium/low -> P1/P2/P3 in R1 sub-point 2:
  egress.host_novelty  P1
  egress.volume_spike  P1
  egress.auth_stripped P2
  egress.error_burst   P2
  egress.off_hours     P3

Rules query the DB under the caller's tenant context (matching the
batch-rule pattern in access_rules.access_unusual_login_time). Every
rule guards tenant_id is None -> return None.

egress.off_hours uses Africa/Kampala local time for "tenant-local";
today all tenants are Uganda (EAT, UTC+3). If a Tenant.timezone field
lands later, read it per tenant (R2 candidate).
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Integer, cast, func

from ..registry import register_rule
from ..types import AlertContext, AlertDraft

# --- novelty ---
_NOVELTY_HISTORY_DAYS = 30
_NOVELTY_RECENT_HOURS = 24

# --- volume spike ---
_VOLUME_WINDOW_MINUTES = 15
_VOLUME_HISTORY_DAYS = 30
_VOLUME_SPIKE_MULTIPLIER = 10

# --- auth stripped ---
_AUTH_RECENT_HOURS = 1

# --- error burst ---
_ERROR_BURST_WINDOW_MINUTES = 10
_ERROR_BURST_MIN_COUNT = 5

# --- off hours ---
_BUSINESS_HOURS_START = 7
_BUSINESS_HOURS_END = 20
_OFF_HOURS_RECENT_HOURS = 24
_OFF_HOURS_BASELINE_DAYS = 30
_OFF_HOURS_MIN_BASELINE_CALLS = 30
_OFF_HOURS_IN_HOURS_FRACTION = 0.7
_TENANT_LOCAL_TZ = ZoneInfo("Africa/Kampala")


def _allowed_hosts() -> set[str]:
    raw = os.getenv("EGRESS_ALLOWED_HOSTS", "")
    return {h.strip() for h in raw.split(",") if h.strip()}


def _bucket_epoch_15min(column):
    """Integer epoch of 15-min-aligned bucket (portable across PG versions)."""
    return cast(
        func.floor(func.extract("epoch", column) / (_VOLUME_WINDOW_MINUTES * 60))
        * (_VOLUME_WINDOW_MINUTES * 60),
        Integer(),
    )


@register_rule("egress.host_novelty", "egress", "P1", "batch")
def egress_host_novelty(ctx: AlertContext):
    """Host in last 24h not seen in prior 30d, and not allow-listed."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.core.egress.schema import EgressEvent

    now = datetime.now(UTC)
    recent_start = now - timedelta(hours=_NOVELTY_RECENT_HOURS)
    history_start = now - timedelta(days=_NOVELTY_HISTORY_DAYS)

    recent_hosts = {
        h
        for (h,) in (
            sess.query(EgressEvent.host)
            .filter(EgressEvent.tenant_id == ctx.tenant_id)
            .filter(EgressEvent.created_at >= recent_start)
            .distinct()
            .all()
        )
    }
    if not recent_hosts:
        return None

    history_hosts = {
        h
        for (h,) in (
            sess.query(EgressEvent.host)
            .filter(EgressEvent.tenant_id == ctx.tenant_id)
            .filter(EgressEvent.created_at >= history_start)
            .filter(EgressEvent.created_at < recent_start)
            .distinct()
            .all()
        )
    }

    allowed = _allowed_hosts()
    novel = sorted(recent_hosts - history_hosts - allowed)
    if not novel:
        return None

    worst = novel[0]
    return AlertDraft(
        rule_id="egress.host_novelty",
        tenant_id=ctx.tenant_id,
        category="egress",
        severity="P1",
        summary=f"Egress to novel host(s): {', '.join(novel[:3])}",
        detail={
            "novel_hosts": novel,
            "history_days": _NOVELTY_HISTORY_DAYS,
            "recent_hours": _NOVELTY_RECENT_HOURS,
            "allow_listed": sorted(allowed),
        },
        dedupe_key=f"egress.host_novelty:host={worst}",
    )


@register_rule("egress.volume_spike", "egress", "P1", "batch")
def egress_volume_spike(ctx: AlertContext):
    """bytes_sent in rolling 15-min window > 10x tenant's 30d p95."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.core.egress.schema import EgressEvent

    now = datetime.now(UTC)
    history_start = now - timedelta(days=_VOLUME_HISTORY_DAYS)
    bucket_expr = _bucket_epoch_15min(EgressEvent.created_at)

    rows = (
        sess.query(
            bucket_expr.label("bucket"),
            func.coalesce(func.sum(EgressEvent.bytes_sent), 0).label("total"),
        )
        .filter(EgressEvent.tenant_id == ctx.tenant_id)
        .filter(EgressEvent.created_at >= history_start)
        .group_by(bucket_expr)
        .all()
    )
    if len(rows) < 4:
        return None

    totals = sorted(int(t or 0) for _, t in rows)
    p95_idx = max(0, int(len(totals) * 0.95) - 1)
    p95 = totals[p95_idx]
    if p95 <= 0:
        return None

    current_start = now - timedelta(minutes=_VOLUME_WINDOW_MINUTES)
    current = (
        sess.query(func.coalesce(func.sum(EgressEvent.bytes_sent), 0))
        .filter(EgressEvent.tenant_id == ctx.tenant_id)
        .filter(EgressEvent.created_at >= current_start)
        .scalar()
    )
    current = int(current or 0)
    threshold = p95 * _VOLUME_SPIKE_MULTIPLIER
    if current <= threshold:
        return None

    return AlertDraft(
        rule_id="egress.volume_spike",
        tenant_id=ctx.tenant_id,
        category="egress",
        severity="P1",
        summary=(
            f"Egress volume spike: {current} bytes in last "
            f"{_VOLUME_WINDOW_MINUTES}min "
            f"(p95={p95}, 10x={threshold})"
        ),
        detail={
            "current_bytes": current,
            "p95_bytes": p95,
            "threshold_bytes": threshold,
            "window_minutes": _VOLUME_WINDOW_MINUTES,
            "history_days": _VOLUME_HISTORY_DAYS,
            "bucket_count": len(totals),
        },
        dedupe_key=f"egress.volume_spike:tenant={ctx.tenant_id}",
    )


@register_rule("egress.auth_stripped", "egress", "P2", "batch")
def egress_auth_stripped(ctx: AlertContext):
    """Allow-listed host received a call without Authorization header."""
    if ctx.tenant_id is None:
        return None
    allowed = _allowed_hosts()
    if not allowed:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.core.egress.schema import EgressEvent

    now = datetime.now(UTC)
    recent_start = now - timedelta(hours=_AUTH_RECENT_HOURS)
    rows = (
        sess.query(EgressEvent.host)
        .filter(EgressEvent.tenant_id == ctx.tenant_id)
        .filter(EgressEvent.created_at >= recent_start)
        .filter(EgressEvent.auth_present.is_(False))
        .filter(EgressEvent.host.in_(allowed))
        .all()
    )
    if not rows:
        return None

    hosts = sorted({h for (h,) in rows})
    worst = hosts[0]
    return AlertDraft(
        rule_id="egress.auth_stripped",
        tenant_id=ctx.tenant_id,
        category="egress",
        severity="P2",
        summary=(
            f"Egress to allow-listed host(s) without Authorization header: " f"{', '.join(hosts)}"
        ),
        detail={
            "hosts": hosts,
            "count": len(rows),
            "recent_hours": _AUTH_RECENT_HOURS,
        },
        dedupe_key=f"egress.auth_stripped:host={worst}",
    )


@register_rule("egress.error_burst", "egress", "P2", "batch")
def egress_error_burst(ctx: AlertContext):
    """5+ consecutive 5xx from same host within 10 min."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.core.egress.schema import EgressEvent

    now = datetime.now(UTC)
    recent_start = now - timedelta(minutes=_ERROR_BURST_WINDOW_MINUTES)
    rows = (
        sess.query(EgressEvent.host)
        .filter(EgressEvent.tenant_id == ctx.tenant_id)
        .filter(EgressEvent.created_at >= recent_start)
        .filter(EgressEvent.status_code >= 500)
        .all()
    )
    if not rows:
        return None

    per_host = defaultdict(int)
    for (h,) in rows:
        per_host[h] += 1

    hits = {h: n for h, n in per_host.items() if n >= _ERROR_BURST_MIN_COUNT}
    if not hits:
        return None

    worst_host = max(hits, key=hits.get)
    return AlertDraft(
        rule_id="egress.error_burst",
        tenant_id=ctx.tenant_id,
        category="egress",
        severity="P2",
        summary=(
            f"Egress 5xx burst: {hits[worst_host]} errors to {worst_host} "
            f"in {_ERROR_BURST_WINDOW_MINUTES}min"
        ),
        detail={
            "per_host": dict(hits),
            "window_minutes": _ERROR_BURST_WINDOW_MINUTES,
            "min_count": _ERROR_BURST_MIN_COUNT,
        },
        dedupe_key=f"egress.error_burst:host={worst_host}",
    )


@register_rule("egress.off_hours", "egress", "P3", "batch")
def egress_off_hours(ctx: AlertContext):
    """Egress outside 07-20 tenant-local when tenant normally runs in-hours."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.core.egress.schema import EgressEvent

    now = datetime.now(UTC)
    baseline_start = now - timedelta(days=_OFF_HOURS_BASELINE_DAYS)
    rows = (
        sess.query(EgressEvent.created_at)
        .filter(EgressEvent.tenant_id == ctx.tenant_id)
        .filter(EgressEvent.created_at >= baseline_start)
        .all()
    )
    if len(rows) < _OFF_HOURS_MIN_BASELINE_CALLS:
        return None

    in_hours_baseline = sum(
        1
        for (ts,) in rows
        if _BUSINESS_HOURS_START <= ts.astimezone(_TENANT_LOCAL_TZ).hour < _BUSINESS_HOURS_END
    )
    if in_hours_baseline / len(rows) < _OFF_HOURS_IN_HOURS_FRACTION:
        return None

    recent_start = now - timedelta(hours=_OFF_HOURS_RECENT_HOURS)
    off_hours = [
        ts
        for (ts,) in rows
        if ts >= recent_start
        and not (
            _BUSINESS_HOURS_START <= ts.astimezone(_TENANT_LOCAL_TZ).hour < _BUSINESS_HOURS_END
        )
    ]
    if not off_hours:
        return None

    earliest = min(off_hours)
    return AlertDraft(
        rule_id="egress.off_hours",
        tenant_id=ctx.tenant_id,
        category="egress",
        severity="P3",
        summary=(
            f"Off-hours egress: {len(off_hours)} calls outside "
            f"07:00-20:00 EAT in last {_OFF_HOURS_RECENT_HOURS}h"
        ),
        detail={
            "off_hours_count": len(off_hours),
            "recent_hours": _OFF_HOURS_RECENT_HOURS,
            "earliest": earliest.isoformat(),
            "tz": "Africa/Kampala",
        },
        dedupe_key=f"egress.off_hours:tenant={ctx.tenant_id}",
    )
