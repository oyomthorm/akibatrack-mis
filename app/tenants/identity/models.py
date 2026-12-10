"""
Identity models — Role, User, UserSession, PasswordReset.

`Role` is a shared system catalogue (`tenant_id = NULL`) or a future
tenant-specific role. RLS is disabled — see ADR-0011.

`User`, `UserSession`, and `PasswordReset` are tenant-scoped and inherit
`TenantMixin`. Their `tenant_id` is **nullable** because platform staff
have no tenant (ADR-0017 §D3): their `tenant_id` is `NULL`. Tenant users
have a non-NULL `tenant_id`.
"""

from flask_login import UserMixin

from ...core.models.base import TenantMixin, TimestampMixin
from ...core.security.passwords import hash_password, verify_password
from ...extensions import db


class Role(db.Model, TimestampMixin):
    """Role is a shared system resource (tenant_id NULL) or tenant-specific."""

    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("tenants.id"), index=True)
    name = db.Column(db.String(40), nullable=False)
    description = db.Column(db.String(200))

    __table_args__ = (db.UniqueConstraint("tenant_id", "name", name="ux_role_tenant_name"),)

    def __repr__(self):
        return f"<Role {self.name}>"


class User(db.Model, UserMixin, TimestampMixin, TenantMixin):
    __tablename__ = "users"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "username", name="ux_user_tenant_username"),
        db.UniqueConstraint("tenant_id", "email", name="ux_user_tenant_email"),
    )

    id = db.Column(db.BigInteger, primary_key=True)

    # Platform staff (tenant_id = NULL) and tenant users (tenant_id = X).
    # See ADR-0017 §D3.
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=True,
        index=True,
    )

    username = db.Column(db.String(60), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120))
    phone_enc = db.Column(db.LargeBinary)
    phone_hash = db.Column(db.String(64), index=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"))
    branch_id = db.Column(db.BigInteger, db.ForeignKey("branches.id"))
    active = db.Column(db.Boolean, nullable=False, default=True)
    totp_secret = db.Column(db.String(64))
    token_version = db.Column(db.Integer, nullable=False, default=0)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime(timezone=True))
    last_login_at = db.Column(db.DateTime(timezone=True))
    last_login_ip = db.Column(db.String(45))
    anomaly_digest_opted_in = db.Column(db.Boolean, nullable=False, default=False)
    deleted_at = db.Column(db.DateTime(timezone=True))

    role = db.relationship("Role", lazy="joined")

    # ---- auth helpers ----
    def set_password(self, pw: str):
        self.password_hash = hash_password(pw)

    def check_password(self, pw: str) -> bool:
        return verify_password(pw, self.password_hash)

    @property
    def is_active(self):  # Flask-Login
        return bool(self.active and self.deleted_at is None)

    def has_role(self, *names) -> bool:
        return bool(self.role and self.role.name in names)

    def __repr__(self):
        return f"<User {self.username}@{self.tenant_id}>"


class UserSession(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "user_sessions"

    id = db.Column(db.BigInteger, primary_key=True)

    # Platform-admin sessions have no tenant (ADR-0017 §D3).
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=True,
        index=True,
    )

    user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    jti = db.Column(db.String(64), index=True)
    ip = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))
    revoked_at = db.Column(db.DateTime(timezone=True))
    expires_at = db.Column(db.DateTime(timezone=True))


class PasswordReset(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "password_resets"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    token_hash = db.Column(db.String(128), nullable=False, index=True)
    used_at = db.Column(db.DateTime(timezone=True))
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)


class MemberOtp(db.Model, TimestampMixin, TenantMixin):
    """Session-bound one-time password for the member portal
    (ADR-0050 §2.1).

    RLS: strict. Mirrors `PasswordReset` but binds to a `Member`
    rather than a `User`; there is no User row for portal members.
    Consumed by the OTP service (Phase 8.1 step 3) which enforces
    3 sends/member/hour and 5 verify attempts per row.

    `attempts` is not mirrored from `PasswordReset`; it tracks
    failed verify attempts so the service can retire a row after N
    bad tries rather than leaving it live until `expires_at`.
    """

    __tablename__ = "member_otp"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code_hash = db.Column(db.String(128), nullable=False, index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    consumed_at = db.Column(db.DateTime(timezone=True))
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)


class RecoveryCode(db.Model, TimestampMixin, TenantMixin):
    """Single-use recovery code for 2FA.

    One row per code. The plaintext code exists only in the response
    that renders it once after enrolment. Only the SHA-256 hash is
    stored. `used_at` is set when the code is consumed.

    Tenant-scoped: inherits TenantMixin, RLS-protected.
    """

    __tablename__ = "recovery_codes"
    __table_args__ = (
        db.Index(
            "ix_recovery_codes_user_active",
            "user_id",
            "used_at",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    code_hash = db.Column(db.String(128), nullable=False, index=True)
    used_at = db.Column(db.DateTime(timezone=True))
