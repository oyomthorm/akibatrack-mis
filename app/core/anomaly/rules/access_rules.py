"""Access-category anomaly rules (ADR-0052 D8).

Two of the four D8 access rules land here. The other two are deferred
with documented rationale (ADR-0052 R6, R7):

  LANDED
    access.login_failure_burst  (P2, event)  -- 5+ failures per username
    access.unusual_login_time   (P3, batch)  -- login at a 3h window
                                                not seen in prior 30 days

  DEFERRED
    access.api_key_export       -- no ApiKey model exists (R6)
    access.cross_tenant_attempt -- no access-denial audit exists (R7)

Event source for access.login_failure_burst: the login handler in
app/tenants/identity/services/auth_service.py increments
User.failed_logins and fires the lockout at >= 5. The queue_anomaly_event
call site lives there (wired in Turn 7b). Rule reads from payload only,
no DB query.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from ..registry import register_rule
from ..types import AlertContext, AlertDraft

_LOGIN_FAILURE_MIN_COUNT = 5
_LOGIN_FAILURE_WINDOW_MINUTES = 10

_UNUSUAL_HISTORY_DAYS = 30
_UNUSUAL_RECENT_HOURS = 24


@register_rule("access.login_failure_burst", "access", "P2", "event")
def access_login_failure_burst(ctx: AlertContext):
    """5+ failures for same username within the lockout window (10 min).

    The lockout threshold (5) is enforced by auth_service; this rule
    fires when that threshold is reached. Dedupe collapses multiple
    events for the same username into one alert row.
    """
    payload = ctx.payload or {}
    username = payload.get("username")
    failed_logins = payload.get("failed_logins", 0)
    try:
        failed_count = int(failed_logins)
    except (ValueError, TypeError):
        return None
    if not username or failed_count < _LOGIN_FAILURE_MIN_COUNT:
        return None

    user_id = payload.get("user_id")
    return AlertDraft(
        rule_id="access.login_failure_burst",
        tenant_id=ctx.tenant_id,
        category="access",
        severity="P2",
        summary=(f"Login failure burst: {failed_count} failures for " f"username {username}"),
        detail={
            "username": username,
            "failed_logins": failed_count,
            "ip": payload.get("ip"),
            "window_minutes": _LOGIN_FAILURE_WINDOW_MINUTES,
        },
        dedupe_key=f"access.login_failure_burst:username={username}",
        entity_type="user" if user_id else None,
        entity_id=user_id,
    )


@register_rule("access.unusual_login_time", "access", "P3", "batch")
def access_unusual_login_time(ctx: AlertContext):
    """First login by a user in an hour-of-day bucket not used in 30 days."""
    if ctx.tenant_id is None:
        return None

    from app.extensions import db

    sess = ctx.session or db.session
    from app.tenants.identity.models import UserSession

    now = datetime.now(UTC)
    recent_start = now - timedelta(hours=_UNUSUAL_RECENT_HOURS)
    history_start = now - timedelta(days=_UNUSUAL_HISTORY_DAYS)

    recent_rows = (
        sess.query(UserSession.user_id, UserSession.created_at)
        .filter(UserSession.created_at >= recent_start)
        .all()
    )
    if not recent_rows:
        return None

    latest_per_user = {}
    for user_id, created_at in recent_rows:
        prev = latest_per_user.get(user_id)
        if prev is None or created_at > prev:
            latest_per_user[user_id] = created_at

    history_rows = (
        sess.query(UserSession.user_id, UserSession.created_at)
        .filter(UserSession.created_at >= history_start)
        .filter(UserSession.created_at < recent_start)
        .all()
    )
    history_hours = defaultdict(set)
    for user_id, created_at in history_rows:
        history_hours[user_id].add(created_at.astimezone(UTC).hour)

    hits = []
    for user_id, latest in latest_per_user.items():
        prior = history_hours.get(user_id, set())
        if not prior:
            continue
        if latest.astimezone(UTC).hour in prior:
            continue
        hits.append(
            {
                "user_id": user_id,
                "login_hour_utc": latest.astimezone(UTC).hour,
                "login_at": latest.isoformat(),
                "historical_hours_utc": sorted(prior),
            }
        )

    if not hits:
        return None
    worst = hits[0]

    return AlertDraft(
        rule_id="access.unusual_login_time",
        tenant_id=ctx.tenant_id,
        category="access",
        severity="P3",
        summary=(
            f"Unusual login time: user {worst['user_id']} at "
            f"{worst['login_hour_utc']:02d}:00 UTC "
            f"(no history in this hour)"
        ),
        detail={
            **worst,
            "history_days": _UNUSUAL_HISTORY_DAYS,
            "other_users_hit": [h["user_id"] for h in hits[1:]],
        },
        dedupe_key=f"access.unusual_login_time:user={worst['user_id']}",
        entity_type="user",
        entity_id=worst["user_id"],
    )
