"""
Platform user service.

CRUD for platform staff accounts — the users who can log into the
platform admin console.

Per ADR-0017 §D3, platform staff live in the ``users`` table with
``tenant_id = NULL`` and ``role.name = 'platform_admin'``. This service
is the only sanctioned way to create or modify them.

Critical rule (enforced here):

    You cannot deactivate the last active platform admin.

Without this guard, a platform admin could accidentally lock every
staff member out of the console — an irrecoverable state without
direct database access.

Uniqueness note:

    The ``users`` table has ``UNIQUE (tenant_id, username)`` and
    ``UNIQUE (tenant_id, email)``. In Postgres, ``NULL`` values are
    considered distinct, so those constraints do **not** prevent two
    platform staff with the same username from existing (both have
    ``tenant_id = NULL``). This service therefore checks uniqueness
    explicitly.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ....core.utils.validators import (
    is_valid_slug,
    normalize_phone,
)
from ....extensions import db
from ....tenants.identity.models import Role, User

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class PlatformUserError(Exception):
    """Raised when a platform-user action cannot be performed.

    ``code`` is a stable string for routes to branch on:

      not_found              — the user id doesn't exist
      not_platform_admin     — the user exists but isn't a platform admin
      username_taken         — a platform admin already has this username
      email_taken            — a platform admin already has this email
      invalid_username       — username fails the format rule
      invalid_email          — email fails basic validation
      weak_password          — password under the minimum length
      last_active_admin      — refusing to deactivate the last active admin
      self_deactivate        — an admin tried to deactivate themselves
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PLATFORM_ROLE = "platform_admin"
MIN_PASSWORD_LENGTH = 8


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------


def list_staff(*, active_only: bool = False) -> list[User]:
    """Return all platform staff, ordered by full name.

    Platform staff are identified by ``role.name = 'platform_admin'``.
    Their ``tenant_id`` is ``NULL``. We do NOT filter by tenant here —
    this service is called from the platform admin context, where the
    RLS policy allows ``tenant_id IS NULL`` rows.
    """
    stmt = (
        select(User)
        .join(Role, Role.id == User.role_id)
        .where(Role.name == PLATFORM_ROLE)
        .order_by(User.full_name, User.username)
    )
    if active_only:
        stmt = stmt.where(User.active.is_(True), User.deleted_at.is_(None))
    return list(db.session.scalars(stmt))


def get(user_id: int) -> User:
    """Fetch a platform staff member by id. Raise ``not_found`` if absent."""
    user = db.session.get(User, user_id)
    if user is None:
        raise PlatformUserError("not_found")
    if not _is_platform_admin(user):
        raise PlatformUserError("not_platform_admin")
    return user


def count_active(exclude_id: int | None = None) -> int:
    """Number of active platform admins, optionally excluding one.

    Used by ``deactivate()`` to refuse the last-admin case.
    """
    stmt = (
        select(func.count(User.id))
        .join(Role, Role.id == User.role_id)
        .where(
            Role.name == PLATFORM_ROLE,
            User.active.is_(True),
            User.deleted_at.is_(None),
        )
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return int(db.session.scalar(stmt) or 0)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def create(
    *,
    full_name: str,
    username: str,
    email: str,
    password: str,
    phone: str | None = None,
    active: bool = True,
) -> User:
    """Create a new platform staff account.

    Raises a ``PlatformUserError`` on validation failure or a
    uniqueness conflict.
    """
    full_name = (full_name or "").strip()
    username = (username or "").strip().lower()
    email = (email or "").strip().lower()

    _validate_username(username)
    _validate_email(email)
    _validate_password(password)

    if _username_taken(username):
        raise PlatformUserError("username_taken")
    if _email_taken(email):
        raise PlatformUserError("email_taken")

    role = _platform_role()

    user = User(
        tenant_id=None,  # platform staff have no tenant
        username=username,
        email=email,
        full_name=full_name or None,
        role_id=role.id,
        active=bool(active),
    )
    user.set_password(password)

    if phone:
        normalized = normalize_phone(phone)
        if normalized:
            # We store the raw normalized phone in phone_enc via the
            # model's encryption (see ADR-0006). For now, set the hash;
            # the app-side encryption hook fills phone_enc on flush.

            from ....core.security.crypto import blind_index

            # Platform staff have no tenant for the blind index; use 0.
            user.phone_hash = blind_index(normalized, tenant_id=0)

    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        # Fallback: if a race caused a unique violation, surface it.
        raise PlatformUserError("username_taken") from exc

    return user


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


def update(
    user_id: int,
    *,
    full_name: str | None = None,
    email: str | None = None,
    password: str | None = None,
    active: bool | None = None,
) -> User:
    """Update a platform staff account.

    All arguments are optional. Passing ``None`` leaves the field
    unchanged. Passing ``password`` changes the password (and must meet
    the length rule).
    """
    user = get(user_id)

    if full_name is not None:
        user.full_name = full_name.strip() or None

    if email is not None:
        email_norm = email.strip().lower()
        if email_norm != (user.email or "").lower():
            _validate_email(email_norm)
            if _email_taken(email_norm, exclude_id=user.id):
                raise PlatformUserError("email_taken")
            user.email = email_norm

    if password is not None and password != "":
        _validate_password(password)
        user.set_password(password)
        # Bump token version to invalidate existing sessions.
        user.token_version = (user.token_version or 0) + 1

    if active is not None:
        if not active:
            # Deactivating via update is allowed if there's another active admin.
            if count_active(exclude_id=user.id) == 0:
                raise PlatformUserError("last_active_admin")
        user.active = bool(active)

    db.session.commit()
    return user


# ---------------------------------------------------------------------------
# Deactivate / reactivate
# ---------------------------------------------------------------------------


def deactivate(user_id: int, *, actor: User | None = None) -> User:
    """Deactivate a platform staff account.

    Refuses if:

      - the user is the only active platform admin, or
      - the user is the actor (self-deactivation via this method).
    """
    user = get(user_id)

    if actor is not None and user.id == actor.id:
        raise PlatformUserError("self_deactivate")

    if count_active(exclude_id=user.id) == 0:
        raise PlatformUserError(
            "last_active_admin",
            "Cannot deactivate the last active platform admin.",
        )

    user.active = False
    # Invalidate any live sessions.
    user.token_version = (user.token_version or 0) + 1
    db.session.commit()
    return user


def reactivate(user_id: int) -> User:
    """Reactivate a previously deactivated platform staff account."""
    user = get(user_id)
    user.active = True
    db.session.commit()
    return user


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _platform_role() -> Role:
    """The platform_admin system role. Raises if it doesn't exist."""
    role = (
        db.session.query(Role).filter(Role.name == PLATFORM_ROLE, Role.tenant_id.is_(None)).first()
    )
    if role is None:
        raise PlatformUserError(
            "role_missing",
            f"System role {PLATFORM_ROLE!r} not found. Run `flask seed-platform`.",
        )
    return role


def _is_platform_admin(user: User) -> bool:
    role = getattr(user, "role", None)
    return bool(role and role.name == PLATFORM_ROLE)


def _username_taken(username: str, *, exclude_id: int | None = None) -> bool:
    """Check whether a platform staff username is taken.

    Because platform staff have ``tenant_id = NULL``, the unique
    constraint on ``(tenant_id, username)`` doesn't apply (Postgres
    treats NULLs as distinct). We check explicitly.
    """
    stmt = (
        select(User.id)
        .join(Role, Role.id == User.role_id)
        .where(
            Role.name == PLATFORM_ROLE,
            func.lower(User.username) == username.lower(),
        )
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return db.session.scalar(stmt.limit(1)) is not None


def _email_taken(email: str, *, exclude_id: int | None = None) -> bool:
    """Check whether a platform staff email is taken. Same NULL caveat."""
    stmt = (
        select(User.id)
        .join(Role, Role.id == User.role_id)
        .where(
            Role.name == PLATFORM_ROLE,
            func.lower(User.email) == email.lower(),
        )
    )
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return db.session.scalar(stmt.limit(1)) is not None


def _validate_username(username: str) -> None:
    if not username:
        raise PlatformUserError("invalid_username", "Username is required.")
    if not is_valid_slug(username):
        # `is_valid_slug` enforces lowercase + hyphens, similar to what
        # we want for usernames. Same format, reusable rule.
        raise PlatformUserError(
            "invalid_username",
            "Username must be lowercase, 3-40 characters, and use only "
            "letters, digits, dots, underscores, or hyphens.",
        )


def _validate_email(email: str) -> None:
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        raise PlatformUserError("invalid_email", "Please provide a valid email.")


def _validate_password(password: str) -> None:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise PlatformUserError(
            "weak_password",
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
        )
