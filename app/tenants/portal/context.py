"""Portal session + current_member ContextVar (ADR-0050 R1.2, R3.1, R3.3).

Single Flask session cookie, distinct keys:

  session["portal_member_id"]      int  — the member
  session["portal_expires_at"]     str  — ISO-8601 UTC; 4h TTL (R3.1)
  session["portal_pending_member_no"] str — between login POST and verify

`current_member` is a real ContextVar, populated at the start of each
portal request by blueprint._load_portal_session and cleared at
teardown. Not a Flask-Login LocalProxy (R1.2). Staff sessions are
unaffected — different session keys, same cookie (R3.3).
"""

from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from flask import session

PORTAL_MEMBER_KEY = "portal_member_id"
PORTAL_EXPIRES_KEY = "portal_expires_at"
PORTAL_PENDING_KEY = "portal_pending_member_no"
PORTAL_TTL = timedelta(hours=4)

_current_member: ContextVar = ContextVar("portal_current_member", default=None)


def get_current_member():
    return _current_member.get()


def clear_current_member() -> None:
    _current_member.set(None)


def set_member_session(member_id: int) -> None:
    """Persist portal session and refresh the expires timestamp."""
    session[PORTAL_MEMBER_KEY] = int(member_id)
    session[PORTAL_EXPIRES_KEY] = (datetime.now(UTC) + PORTAL_TTL).isoformat()


def clear_member_session() -> None:
    session.pop(PORTAL_MEMBER_KEY, None)
    session.pop(PORTAL_EXPIRES_KEY, None)
    session.pop(PORTAL_PENDING_KEY, None)


def set_pending_member_no(member_no: str) -> None:
    """Remember the member_no between POST /login and GET /verify."""
    session[PORTAL_PENDING_KEY] = member_no


def pop_pending_member_no() -> str | None:
    return session.pop(PORTAL_PENDING_KEY, None)


def peek_pending_member_no() -> str | None:
    return session.get(PORTAL_PENDING_KEY)


def load_from_session() -> None:
    """Populate current_member from session. Clear stale keys. Never raises.

    Expired / malformed / unknown member -> contextvar stays None.
    Auth fails closed; the @portal_login_required decorator handles
    redirects.
    """
    mid = session.get(PORTAL_MEMBER_KEY)
    if mid is None:
        _current_member.set(None)
        return

    expires_raw = session.get(PORTAL_EXPIRES_KEY)
    if not expires_raw:
        clear_member_session()
        _current_member.set(None)
        return

    try:
        expires = datetime.fromisoformat(str(expires_raw))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        clear_member_session()
        _current_member.set(None)
        return

    if expires < datetime.now(UTC):
        clear_member_session()
        _current_member.set(None)
        return

    from app.extensions import db
    from app.tenants.members.models import Member

    try:
        member = db.session.get(Member, int(mid))
    except Exception:
        member = None

    if member is None or getattr(member, "deleted_at", None) is not None:
        clear_member_session()
        _current_member.set(None)
        return

    _current_member.set(member)
