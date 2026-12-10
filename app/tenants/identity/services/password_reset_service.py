"""
Password reset flow.

    request(email, tenant_id)
        -> create a PasswordReset row, return the plaintext token.

    validate(token, tenant_id)
        -> return the PasswordReset row if the token is valid.

    consume(token, new_password, tenant_id)
        -> update the user's password, mark the token used, revoke
           all sessions, bump token_version. Return the User.

Design rules:
  - Only the SHA-256 hash of the token is stored. The plaintext
    token exists only in the URL sent to the user.
  - ``request`` returns ``None`` if the user does not exist. Callers
    MUST return the same response either way (no enumeration).
  - Tokens expire after 1 hour.
  - Tokens are single-use: once consumed, ``used_at`` is set and the
    row cannot be reused.
  - On successful reset, all the user's sessions are revoked so an
    attacker who somehow knew the old password is logged out.

See docs/08_security.md §3.6 (session revocation) and §6
(data protection). Tenant scoping matches the rest of the codebase:
the PasswordReset row carries ``tenant_id``.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from ....core.security.passwords import hash_password
from ....extensions import db
from ..models import PasswordReset, User


class PasswordResetService:
    RESET_TTL = timedelta(hours=1)
    TOKEN_BYTES = 32  # ~43 chars in URL-safe base64

    # ------------------------------------------------------------------
    # Request
    # ------------------------------------------------------------------

    @staticmethod
    def request(email: str, tenant_id: int | None) -> tuple[str, User, datetime] | None:
        """Create a reset token for the user with this email.

        Returns ``(plaintext_token, user, expires_at)`` on success, or
        ``None`` if no active user exists with that email in that tenant.

        The caller is responsible for sending the email. This function
        does not send anything; it only stages the token.

        Platform staff have ``tenant_id = NULL``; the same rule applies.
        """
        normalized = (email or "").strip().lower()

        query = User.query.filter_by(email=normalized, deleted_at=None)
        if tenant_id is not None:
            query = query.filter_by(tenant_id=tenant_id)
        else:
            query = query.filter(User.tenant_id.is_(None))

        user = query.first()
        if user is None or not user.active:
            # Do NOT reveal this to the caller in a way that leaks
            # existence. The route returns the same response either way.
            return None

        plaintext = secrets.token_urlsafe(PasswordResetService.TOKEN_BYTES)
        token_hash = PasswordResetService.hash_token(plaintext)
        expires_at = datetime.now(UTC) + PasswordResetService.RESET_TTL

        # Invalidate any earlier unused tokens for this user. Only one
        # active reset link per user at a time.
        PasswordReset.query.filter_by(user_id=user.id, used_at=None).update(
            {"used_at": datetime.now(UTC)}
        )

        row = PasswordReset(
            tenant_id=user.tenant_id,
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.session.add(row)
        db.session.commit()

        return plaintext, user, expires_at

    # ------------------------------------------------------------------
    # Validate
    # ------------------------------------------------------------------

    @staticmethod
    def validate(token: str, tenant_id: int | None) -> PasswordReset | None:
        """Return the PasswordReset row if the token is valid.

        Valid means: hash matches, ``used_at IS NULL``, ``expires_at``
        is in the future, and (for tenant users) ``tenant_id`` matches.
        """
        if not token:
            return None

        token_hash = PasswordResetService.hash_token(token)

        query = PasswordReset.query.filter_by(token_hash=token_hash, used_at=None)
        if tenant_id is not None:
            query = query.filter_by(tenant_id=tenant_id)
        else:
            query = query.filter(PasswordReset.tenant_id.is_(None))

        row = query.first()
        if row is None:
            return None

        # Compare in UTC.
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires < datetime.now(UTC):
            return None

        return row

    # ------------------------------------------------------------------
    # Consume
    # ------------------------------------------------------------------

    @staticmethod
    def consume(token: str, new_password: str, tenant_id: int | None) -> User | None:
        """Validate the token, update the password, mark used, revoke.

        Returns the User on success, or None on any validation failure.
        """
        row = PasswordResetService.validate(token, tenant_id)
        if row is None:
            return None

        user = db.session.get(User, row.user_id)
        if user is None or not user.active or user.deleted_at is not None:
            return None

        # Set the tenant context so the UPDATE on `password_resets`
        # passes RLS. For a tenant user, that's the user's tenant.
        # For platform staff (tenant_id=None), we run under the
        # platform-admin flag via the caller's request context.
        if user.tenant_id is not None:
            from ....core.tenancy.context import set_tenant
            from ....platform.tenants.models import Tenant as _T

            tenant_obj = db.session.get(_T, user.tenant_id)
            if tenant_obj is not None:
                set_tenant(tenant_obj)
                db.session.execute(text(f"SET LOCAL app.current_tenant = {int(user.tenant_id)}"))

        # Update the password.
        user.password_hash = hash_password(new_password)
        user.failed_logins = 0
        user.locked_until = None

        # Bump the token version. This invalidates any JWT issued
        # under the old password (see docs/08_security.md §3.7).
        user.token_version = (user.token_version or 0) + 1

        # Mark the reset row as used.
        row.used_at = datetime.now(UTC)

        db.session.commit()

        # Revoke all sessions for the user. This is why we revoke
        # after the commit — a failure to revoke does not roll back
        # the password change. Better to have the password updated
        # and sessions stale than to have nothing updated.
        try:
            from .session_service import SessionService

            SessionService.revoke_all(user.id)
        except Exception:
            # Log but do not fail the reset. The user's password is
            # already changed; the sessions will expire naturally.
            import logging

            logging.getLogger(__name__).exception(
                "Failed to revoke sessions for user %s after password reset",
                user.id,
            )

        return user

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def hash_token(plaintext: str) -> str:
        """Return the SHA-256 hex digest of the plaintext token."""
        return hashlib.sha256(plaintext.encode()).hexdigest()
