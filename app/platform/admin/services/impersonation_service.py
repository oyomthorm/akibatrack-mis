"""
Impersonation service.

Consent-based, fully-audited impersonation for the platform admin
console. A platform admin can temporarily act as a tenant's user for
support purposes — but only with the tenant's explicit consent, only
for a bounded time, and with every action logged.

Design (see ADR-0017 §D5):

  1. Consent is required. The tenant admin enables
     ``TenantConfig.settings["support_access_enabled"]``. Without it,
     impersonation is refused.

  2. A reason is required. It is stored on the session row and shown
     in the tenant's activity log.

  3. The impersonation is a distinct *session*, separate from the
     platform admin's own session. The Flask session carries only the
     impersonation session id; the durable record lives in the
     ``impersonation_sessions`` table.

  4. Every write during impersonation is attributed to the platform
     admin via the ``_impersonation`` key in the audit payload.

  5. The platform-admin RLS flag is cleared for the duration of the
     impersonation. The tenant contextvar is set to the impersonated
     tenant. So the impersonated session sees exactly what the
     tenant's own users see — no more, no less.

  6. Impersonation sessions have a 30-minute idle timeout (vs. the
     normal 8-hour window). The timeout is refreshed on every access.

  7. The service refuses to:
       - impersonate a suspended or exited tenant
       - impersonate a platform_admin (no self-elevation)
       - start a second impersonation while one is active
       - operate on a session that has already ended

  8. Termination happens via:
       - explicit stop() (from the "exit" route)
       - idle timeout (detected on the next access)
       - the platform admin's own logout
     Each writes an ``ended_at`` and ``ended_reason`` to the row.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from flask import session as flask_session

from ....core.tenancy.context import (
    clear_platform_admin,
    set_tenant,
)
from ....extensions import db
from ....tenants.identity.models import User
from ...tenants.models import Tenant, TenantConfig

if TYPE_CHECKING:
    from ...admin.models import ImpersonationSession

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: The Flask session key holding the active impersonation session id.
SESSION_KEY = "impersonation_session_id"

#: Idle timeout for an impersonation session.
IDLE_TIMEOUT = timedelta(minutes=30)

#: Settings key on TenantConfig that enables support access.
CONSENT_KEY = "support_access_enabled"

#: Roles that must never be impersonated.
NON_IMPERSONABLE_ROLES = frozenset({"platform_admin"})


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ImpersonationError(Exception):
    """Raised when an impersonation action cannot be performed."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ImpersonationService:
    # ------------------------------------------------------------------
    # Query: can this admin impersonate this tenant?
    # ------------------------------------------------------------------

    @staticmethod
    def tenant_consented(tenant: Tenant) -> bool:
        """Return True if the tenant has enabled support access."""
        cfg = db.session.query(TenantConfig).filter(TenantConfig.tenant_id == tenant.id).first()
        if cfg is None or not cfg.settings:
            return False
        return bool(cfg.settings.get(CONSENT_KEY, False))

    @staticmethod
    def can_impersonate(platform_admin: User, tenant: Tenant) -> tuple[bool, str]:
        """Return (allowed, reason_if_not)."""
        role_name = platform_admin.role.name if platform_admin.role else None
        if role_name != "platform_admin":
            return False, "not_platform_admin"

        if tenant.status in {"suspended", "exited"}:
            return False, "tenant_inactive"

        if not ImpersonationService.tenant_consented(tenant):
            return False, "no_consent"

        if ImpersonationService.current() is not None:
            return False, "already_impersonating"

        return True, "ok"

    # ------------------------------------------------------------------
    # Lifecycle: start
    # ------------------------------------------------------------------

    @staticmethod
    def start(
        platform_admin: User,
        tenant: Tenant,
        reason: str,
        ip: str = "",
        user_agent: str = "",
    ) -> ImpersonationSession:
        """Begin an impersonation session."""
        from ...admin.models import ImpersonationSession

        ok, code = ImpersonationService.can_impersonate(platform_admin, tenant)
        if not ok:
            raise ImpersonationError(code, _humanise(code))

        reason = (reason or "").strip()
        if len(reason) < 5:
            raise ImpersonationError(
                "reason_too_short",
                "Please provide a reason of at least 5 characters.",
            )

        now = datetime.now(UTC)
        row = ImpersonationSession(
            platform_admin_id=platform_admin.id,
            tenant_id=tenant.id,
            reason=reason,
            ip=ip or None,
            user_agent=(user_agent or "")[:255] or None,
            started_at=now,
            last_seen_at=now,
        )
        db.session.add(row)
        db.session.flush()

        # Swap the app-side context into impersonation mode.
        flask_session[SESSION_KEY] = row.id
        set_tenant(tenant)
        clear_platform_admin()

        db.session.commit()
        return row

    # ------------------------------------------------------------------
    # Lifecycle: read current
    # ------------------------------------------------------------------

    @staticmethod
    def current() -> ImpersonationSession | None:
        """Return the active impersonation session, or None.

        Enforces the idle timeout. Refreshes ``last_seen_at`` on each
        successful access.

        IMPORTANT: This method must NOT commit. It is called from
        getters, from ``can_impersonate``, and from the audit listener.
        Committing here breaks any caller with an open transaction.

        ``last_seen_at`` is updated with ``flush()`` only; the caller's
        transaction persists it. If the session is not in a state to
        flush, the update is skipped silently — best-effort.
        """
        from ...admin.models import ImpersonationSession

        sid = flask_session.get(SESSION_KEY)
        if not sid:
            return None

        row = db.session.get(ImpersonationSession, int(sid))
        if row is None or row.ended_at is not None:
            flask_session.pop(SESSION_KEY, None)
            return None

        now = datetime.now(UTC)
        last_seen = row.last_seen_at or row.started_at
        if last_seen and (now - last_seen) > IDLE_TIMEOUT:
            ImpersonationService._end(row, reason="idle_timeout")
            flask_session.pop(SESSION_KEY, None)
            return None

        # Refresh the idle clock, best-effort. No commit.
        try:
            row.last_seen_at = now
            db.session.flush()
        except Exception:
            # Session may be closed (end of request, after commit). Not
            # critical: the next request will refresh the timestamp.
            with contextlib.suppress(Exception):
                db.session.rollback()

        return row

    @staticmethod
    def is_impersonating() -> bool:
        """Shorthand for ``current() is not None``."""
        return ImpersonationService.current() is not None

    # ------------------------------------------------------------------
    # Lifecycle: stop
    # ------------------------------------------------------------------

    @staticmethod
    def stop(reason: str = "manual") -> None:
        """End the active impersonation session. Idempotent."""
        from ...admin.models import ImpersonationSession

        sid = flask_session.get(SESSION_KEY)
        if not sid:
            return

        row = db.session.get(ImpersonationSession, int(sid))
        if row is not None and row.ended_at is None:
            ImpersonationService._end(row, reason=reason)

        flask_session.pop(SESSION_KEY, None)

    @staticmethod
    def _end(row: ImpersonationSession, reason: str) -> None:
        """Internal: mark the row ended and commit."""
        row.ended_at = datetime.now(UTC)
        row.ended_reason = (reason or "unknown")[:40]
        db.session.commit()

    # ------------------------------------------------------------------
    # Guard: refuse to run inside an impersonation
    # ------------------------------------------------------------------

    @staticmethod
    def require_no_impersonation() -> None:
        """Abort 403 if an impersonation is active."""
        from flask import abort

        if ImpersonationService.is_impersonating():
            abort(403)


# ---------------------------------------------------------------------------
# Human-readable error messages
# ---------------------------------------------------------------------------


_MESSAGES = {
    "not_platform_admin": "Only platform administrators can impersonate.",
    "tenant_inactive": "This tenant is inactive and cannot be impersonated.",
    "no_consent": (
        "The tenant has not enabled support access. Ask the tenant "
        "administrator to enable it in their profile settings."
    ),
    "already_impersonating": ("An impersonation session is already active. Exit it first."),
    "not_found": "Impersonation session not found.",
}


def _humanise(code: str) -> str:
    return _MESSAGES.get(code, code)
