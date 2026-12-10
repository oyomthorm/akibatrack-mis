"""
Tenant signup staging model.

Records every public signup attempt. The row is created when the user
completes the wizard (Step 3). It is provisioned into a live tenant
when the user clicks the verification link (or immediately, if email
verification is disabled — see `SIGNUP_REQUIRE_EMAIL_VERIFICATION`).

This table is PLATFORM-SCOPED: there is no tenant yet, so there is no
`tenant_id` column used for RLS. It is the root object of the signup
process, not tenant data.

The field names here match the pre-existing SignupService and the
existing signup-related routes, so the service can be extended rather
than rewritten.
"""

import hashlib
import secrets
from datetime import UTC, datetime

from ...core.models.base import TimestampMixin
from ...extensions import db

SIGNUP_STATUSES = (
    "pending",  # recorded, verification email sent
    "verified",  # email ownership proven (link clicked)
    "provisioned",  # tenant created
    "expired",  # token expired before use
    "cancelled",  # user abandoned or admin rejected
)


class TenantSignup(db.Model, TimestampMixin):
    __tablename__ = "tenant_signups"

    id = db.Column(db.BigInteger, primary_key=True)

    # ---- What the user entered ----
    organization_name = db.Column(db.String(120), nullable=False)
    slug = db.Column(db.String(40), nullable=False, index=True)
    edition = db.Column(db.String(20), nullable=False, default="sacco")
    plan_code = db.Column(db.String(20), nullable=False, default="free")

    admin_full_name = db.Column(db.String(120), nullable=False)
    admin_email = db.Column(db.String(120), nullable=False, index=True)
    admin_phone = db.Column(db.String(20))
    admin_password_hash = db.Column(db.String(255), nullable=False)

    # ---- Optional registration details ----
    legal_name = db.Column(db.String(200))
    umra_license_no = db.Column(db.String(60))
    tin = db.Column(db.String(20))

    # ---- Lifecycle ----
    status = db.Column(db.String(20), nullable=False, default="pending")

    token_hash = db.Column(db.String(128), nullable=False, index=True)
    token_expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    verified_at = db.Column(db.DateTime(timezone=True))

    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))

    # ---- Result after provisioning ----
    tenant_id = db.Column(db.BigInteger, db.ForeignKey("tenants.id"), nullable=True)
    provisioned_at = db.Column(db.DateTime(timezone=True))

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('pending','verified','provisioned','expired','cancelled')",
            name="ck_tenant_signups_status",
        ),
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def generate_token() -> tuple[str, str]:
        """Return (plaintext_token, sha256_hex_hash). Only the hash is stored."""
        plaintext = secrets.token_urlsafe(32)
        digest = hashlib.sha256(plaintext.encode()).hexdigest()
        return plaintext, digest

    @staticmethod
    def hash_token(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode()).hexdigest()

    @property
    def is_expired(self) -> bool:
        if self.token_expires_at is None:
            return True
        expires = self.token_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        return expires < datetime.now(UTC)

    def mark_verified(self):
        self.status = "verified"
        self.verified_at = datetime.now(UTC)

    def mark_provisioned(self, tenant_id: int):
        self.status = "provisioned"
        self.tenant_id = tenant_id
        self.provisioned_at = datetime.now(UTC)

    def __repr__(self):
        return f"<TenantSignup {self.slug} ({self.status})>"
