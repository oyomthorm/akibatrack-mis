"""
Platform admin models.

Currently holds only ``ImpersonationSession``. Future platform-scoped
tables (announcements, incidents, platform-wide feature flags) will
live here.

These tables are **platform-scoped** — no ``TenantMixin``, no RLS.
Only platform admins read them, and only from the admin console.
Writes are captured by the audit listener (see
``app/core/security/audit.py`` and ``AUDITED_TABLES``).
"""

from ...core.models.base import TimestampMixin
from ...extensions import db

#: Valid values for ``ImpersonationSession.ended_reason``.
IMPERSONATION_END_REASONS = (
    "manual",  # admin clicked "exit"
    "idle_timeout",  # 30-minute idle window expired
    "logout",  # admin logged out
    "admin_disabled",  # platform staff account deactivated mid-session
    "tenant_inactive",  # tenant suspended/exited mid-session
)


class ImpersonationSession(db.Model, TimestampMixin):
    """One row per impersonation attempt.

    Created by ``ImpersonationService.start()`` and closed by
    ``ImpersonationService.stop()`` or the idle-timeout check.

    RLS: disabled (platform-scoped). Reads are restricted to
    ``platform_admin`` at the route layer.

    Audit: writes are captured by the audit listener. The
    ``impersonated_by`` attribution on every *other* audited write
    during the session is handled separately — see
    ``ImpersonationService.impersonation_context()``.
    """

    __tablename__ = "impersonation_sessions"
    __table_args__ = (
        db.Index(
            "ix_impersonation_sessions_admin_active",
            "platform_admin_id",
            "ended_at",
        ),
        db.Index(
            "ix_impersonation_sessions_tenant",
            "tenant_id",
            "started_at",
        ),
        db.CheckConstraint(
            "ended_at IS NULL OR ended_reason IS NOT NULL",
            name="ck_impersonation_session_end_consistency",
        ),
        db.CheckConstraint(
            "ended_reason IS NULL OR ended_reason IN "
            "('manual','idle_timeout','logout','admin_disabled','tenant_inactive')",
            name="ck_impersonation_session_end_reason",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)

    # Who is doing the impersonating (a platform_admin user).
    platform_admin_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    # Which tenant they are impersonating.
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    # Why — required, enforced at the service layer, kept for audit.
    reason = db.Column(db.Text, nullable=False)

    # Where they started it from.
    ip = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))

    # Lifecycle. ``started_at`` is required; ``last_seen_at`` is
    # refreshed on every access by the service.
    started_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
    )
    last_seen_at = db.Column(db.DateTime(timezone=True), nullable=False)
    ended_at = db.Column(db.DateTime(timezone=True))
    ended_reason = db.Column(db.String(40))

    def __repr__(self) -> str:
        state = "active" if self.ended_at is None else f"ended({self.ended_reason})"
        return (
            f"<ImpersonationSession #{self.id} "
            f"admin={self.platform_admin_id} "
            f"tenant={self.tenant_id} {state}>"
        )
