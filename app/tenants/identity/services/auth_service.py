"""
Authentication service.

Verifies credentials, updates lockout state, and emits login signals.

Note on reads after commit:
    After `db.session.commit()`, SQLAlchemy expires every attribute on
    every instance in the identity map. Any subsequent read triggers a
    refresh SELECT. If the refresh runs without a valid RLS tenant
    context — a common occurrence mid-request — the row is invisible
    and SQLAlchemy raises `ObjectDeletedError`.

    We therefore read every attribute the caller needs **before** the
    commit and cache the values in locals. The pattern is applied
    consistently in both the failure and success paths.

Note on tenant_id:
    Platform staff have `tenant_id = NULL` (ADR-0017 §D3). Passing
    `tenant_id=None` skips the tenant filter and matches users with
    `tenant_id IS NULL`, so the same login flow serves both tenant
    users and platform admins.
"""

from datetime import UTC, datetime, timedelta

from app.core.anomaly import queue_anomaly_event

from ....extensions import db
from ..models import User

LOCK_AFTER = 5
LOCK_MINUTES = 15


class AuthService:
    @classmethod
    def authenticate(cls, username, password, tenant_id, ip):
        """Authenticate a user. Returns (user, status, cached).

        ``status`` is one of ``"ok"``, ``"invalid"``, ``"locked"``.
        ``cached`` is a ``(user_id, role_name, totp_secret)`` tuple
        on success, ``None`` otherwise.

        The lookup is a two-step query rather than a single OR:

          1. Match a tenant-scoped user in the resolved tenant.
          2. If none, match a null-tenant platform admin.

        Both queries run with ``include_all_tenants=True`` because
        the resolver runs before any tenant context exists, and RLS
        would otherwise hide the row. Two queries keeps the result
        deterministic: a platform admin can exist alongside a
        same-named tenant user, and the tenant user should win.
        """
        from sqlalchemy import select

        user = None

        # Step 1 — tenant-scoped user in the resolved tenant.
        if tenant_id is not None:
            stmt = (
                select(User)
                .where(
                    User.username == username,
                    User.tenant_id == tenant_id,
                )
                .execution_options(include_all_tenants=True)
            )
            user = db.session.execute(stmt).scalar_one_or_none()

        # Step 2 — platform admin (null tenant).
        if user is None:
            stmt = (
                select(User)
                .where(
                    User.username == username,
                    User.tenant_id.is_(None),
                )
                .execution_options(include_all_tenants=True)
            )
            user = db.session.execute(stmt).scalar_one_or_none()

        if user is None:
            return None, "invalid", None

        if not user.active or user.deleted_at is not None:
            return None, "invalid", None

        now = datetime.now(UTC)
        if user.locked_until and user.locked_until > now:
            return None, "locked", None

        if not user.check_password(password):
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= 5:
                user.locked_until = now + timedelta(minutes=15)
            # ADR-0052: queue access.login_failed for post-commit rule eval.
            # Rollback discards the queue (engine after_rollback listener).
            # try/except so anomaly-system regressions never break auth:
            # the failed_logins counter MUST commit even if dispatch fails.
            try:
                queue_anomaly_event(
                    "access.login_failed",
                    {
                        "username": username,
                        "user_id": user.id,
                        "failed_logins": user.failed_logins,
                        "ip": ip,
                    },
                )
            except Exception:
                pass
            db.session.commit()
            return None, "invalid", None

        # Successful login: update metadata and clear the lock.
        user.last_login_at = now
        user.last_login_ip = ip or None
        user.failed_logins = 0
        user.locked_until = None
        db.session.commit()

        cached = (
            user.id,
            user.role.name if user.role else None,
            user.totp_secret,
        )
        return user, "ok", cached
