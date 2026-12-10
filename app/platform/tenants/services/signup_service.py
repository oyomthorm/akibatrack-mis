"""
Tenant signup service.

Handles two signup paths:

  1. **Quick path** (`create_signup`) — provisions the tenant
     immediately. Used by the invite/internal flow at
     `/platform/tenants/signup`.

  2. **Wizard path** (`create_pending_signup` + `verify_and_provision`) —
     records the attempt in `tenant_signups`, sends a verification
     link, and only provisions the tenant when the link is clicked.
     Used by the public wizard at `/signup/`.

Both paths delegate the actual tenant creation to the RLS-aware
`provision_tenant()` in `app.core.tenancy.provisioning`.
"""

import secrets
from datetime import UTC, datetime, timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

from ....core.security.passwords import hash_password
from ....core.tenancy.provisioning import provision_tenant
from ....extensions import db
from ....signals import tenant_provisioned
from ....tenants.onboarding.models import TenantSignup
from ...plans.models import Plan, Subscription
from ..models import Tenant


class SignupServiceError(Exception):
    """Raised when signup fails in a way we can describe to the user."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


class SignupService:
    """Stateless service. All methods take explicit inputs; no request
    globals. Routes pass `form.data` and the current user (if any)."""

    # ---- Quick path (immediate provisioning) --------------------------

    @staticmethod
    def preview_slug(slug: str) -> dict:
        """Return whether a slug is available and suggest alternatives."""
        slug = (slug or "").strip().lower()
        if not slug:
            return {"available": False, "reason": "empty"}
        if not _valid_slug(slug):
            return {"available": False, "reason": "invalid"}

        exists = Tenant.query.filter_by(slug=slug).first() is not None
        if exists:
            return {
                "available": False,
                "reason": "taken",
                "suggestions": _suggest_slugs(slug),
            }
        return {"available": True}

    @staticmethod
    def create_signup(form_data: dict, actor_id: int | None = None) -> Tenant:
        """Provision a new tenant immediately.

        `form_data` is the dict from `TenantSignupForm.data` (WTForms).
        Keys used: slug, name, edition, admin_email, admin_password,
        legal_name, umra_license_no, tin, plan_code (optional).
        """
        # ---- 1. Normalise + validate ----
        slug = (form_data.get("slug") or "").strip().lower()
        name = (form_data.get("name") or "").strip()
        edition = (form_data.get("edition") or "sacco").strip()
        admin_email = (form_data.get("admin_email") or "").strip().lower()
        admin_password = form_data.get("admin_password") or ""
        legal_name = (form_data.get("legal_name") or "").strip() or None
        umra = (form_data.get("umra_license_no") or "").strip() or None
        tin = (form_data.get("tin") or "").strip() or None
        plan_code = (form_data.get("plan_code") or "free").strip().lower()

        _validate_common(slug, name, admin_email, admin_password, edition)

        if Tenant.query.filter_by(slug=slug).first():
            raise SignupServiceError(f"Tenant slug '{slug}' is already taken.", code="slug_taken")

        plan = Plan.query.filter_by(code=plan_code, active=True).first()
        if not plan:
            raise SignupServiceError(
                f"Unknown or inactive plan '{plan_code}'.", code="invalid_plan"
            )

        # ---- 2. Provision ----
        try:
            tenant, _admin = provision_tenant(
                slug=slug,
                name=name,
                edition=edition,
                admin_email=admin_email,
                admin_password=admin_password,
                plan=plan.code,
                legal_name=legal_name,
                umra_license_no=umra,
                tin=tin,
            )
        except IntegrityError as e:
            db.session.rollback()
            current_app.logger.warning(
                "Signup provisioning conflict for slug=%s email=%s: %s",
                slug,
                admin_email,
                e,
            )
            raise SignupServiceError(
                "A record with these details already exists.", code="conflict"
            ) from e
        except ValueError as e:
            db.session.rollback()
            current_app.logger.warning(
                "Signup provisioning rejected for slug=%s email=%s: %s",
                slug,
                admin_email,
                e,
            )
            raise SignupServiceError(str(e), code="provisioning_failed") from e
        except Exception as e:
            db.session.rollback()
            current_app.logger.exception("Signup provisioning crashed for slug=%s: %s", slug, e)
            raise SignupServiceError(
                "Provisioning failed. Please contact support.",
                code="provisioning_crashed",
            ) from e

        # ---- 3. Attach subscription (non-fatal if it fails) ----
        try:
            db.session.add(Subscription(tenant_id=tenant.id, plan_id=plan.id, status="active"))
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception(
                "Failed to attach subscription for tenant=%s plan=%s",
                tenant.id,
                plan.code,
            )

        # ---- 4. Emit signal ----
        try:
            tenant_provisioned.send(
                tenant=tenant,
                admin_email=admin_email,
                actor_id=actor_id,
                source="public_signup_quick",
            )
        except Exception:
            current_app.logger.exception(
                "tenant_provisioned signal handler failed for tenant=%s", tenant.slug
            )

        return tenant

    # ---- Wizard path (staged + verify) --------------------------------

    @staticmethod
    def create_pending_signup(
        form_data: dict,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[TenantSignup, str]:
        """Stage a signup for verification.

        Returns (signup, plaintext_token). The caller emails the token
        as part of a verification link. Only the hash is stored.

        Raises SignupServiceError on validation failure.
        """
        slug = (form_data.get("slug") or "").strip().lower()
        organization_name = (form_data.get("name") or "").strip()
        edition = (form_data.get("edition") or "sacco").strip()
        admin_email = (form_data.get("admin_email") or "").strip().lower()
        admin_full_name = (form_data.get("admin_full_name") or "").strip()
        admin_phone = (form_data.get("admin_phone") or "").strip() or None
        admin_password = form_data.get("admin_password") or ""
        legal_name = (form_data.get("legal_name") or "").strip() or None
        umra = (form_data.get("umra_license_no") or "").strip() or None
        tin = (form_data.get("tin") or "").strip() or None
        plan_code = (form_data.get("plan_code") or "free").strip().lower()

        _validate_common(slug, organization_name, admin_email, admin_password, edition)
        if not admin_full_name:
            raise SignupServiceError("Admin full name is required.", code="missing_name")

        if Tenant.query.filter_by(slug=slug).first():
            raise SignupServiceError(f"Subdomain '{slug}' is already taken.", code="slug_taken")
        if (
            TenantSignup.query.filter_by(slug=slug)
            .filter(TenantSignup.status.in_(("pending", "verified")))
            .first()
        ):
            raise SignupServiceError(
                "A signup for this subdomain is already in progress.",
                code="slug_pending",
            )
        if (
            TenantSignup.query.filter_by(admin_email=admin_email)
            .filter(TenantSignup.status.in_(("pending", "verified")))
            .first()
        ):
            raise SignupServiceError(
                "A signup for this email is already in progress.",
                code="email_pending",
            )

        plan = Plan.query.filter_by(code=plan_code, active=True).first()
        if not plan:
            raise SignupServiceError(
                f"Unknown or inactive plan '{plan_code}'.", code="invalid_plan"
            )

        plaintext_token, token_hash = TenantSignup.generate_token()
        expires_at = datetime.now(UTC) + timedelta(hours=24)

        signup = TenantSignup(
            organization_name=organization_name,
            slug=slug,
            edition=edition,
            plan_code=plan.code,
            admin_full_name=admin_full_name,
            admin_email=admin_email,
            admin_phone=admin_phone,
            admin_password_hash=hash_password(admin_password),
            legal_name=legal_name,
            umra_license_no=umra,
            tin=tin,
            status="pending",
            token_hash=token_hash,
            token_expires_at=expires_at,
            ip_address=ip_address,
            user_agent=(user_agent or "")[:250] or None,
        )
        db.session.add(signup)
        db.session.commit()

        return signup, plaintext_token

    @staticmethod
    def find_pending_by_token(plaintext_token: str) -> TenantSignup | None:
        """Look up a signup by its plaintext verification token."""
        token_hash = TenantSignup.hash_token(plaintext_token)
        return TenantSignup.query.filter_by(token_hash=token_hash).first()

    @staticmethod
    def verify_and_provision(signup: TenantSignup) -> Tenant:
        """Called when the user clicks the verification link.

        Provisions the tenant from the staged signup and marks the
        signup as provisioned. Idempotent: if the signup is already
        provisioned, returns the existing tenant.
        """
        if signup.status == "provisioned" and signup.tenant_id:
            existing = db.session.get(Tenant, signup.tenant_id)
            if existing:
                return existing

        if signup.status == "expired" or signup.is_expired:
            signup.status = "expired"
            db.session.commit()
            raise SignupServiceError(
                "This verification link has expired. Please sign up again.",
                code="token_expired",
            )

        if signup.status == "cancelled":
            raise SignupServiceError("This signup has been cancelled.", code="signup_cancelled")

        # Guard against slug collision at provision time (the slug may
        # have been taken between signup and verification).
        if Tenant.query.filter_by(slug=signup.slug).first():
            raise SignupServiceError(
                f"Subdomain '{signup.slug}' was taken while you were away. "
                "Please choose another.",
                code="slug_taken_after_signup",
            )

        # Mark as verified (email ownership confirmed)
        signup.mark_verified()
        db.session.commit()

        # Provision the tenant using the pre-hashed password
        try:
            tenant, _admin = provision_tenant(
                slug=signup.slug,
                name=signup.organization_name,
                edition=signup.edition,
                admin_email=signup.admin_email,
                # NOTE: `provision_tenant` currently hashes the password it
                # receives. We pass the plaintext at creation time. For the
                # wizard path we already hashed at signup time, so we need
                # to bypass the re-hash. See the note below.
                admin_password=None,  # placeholder, replaced by _apply_hashed
                plan=signup.plan_code,
                legal_name=signup.legal_name,
                umra_license_no=signup.umra_license_no,
                tin=signup.tin,
            )
        except Exception as e:
            db.session.rollback()
            current_app.logger.exception(
                "verify_and_provision failed for signup=%s: %s", signup.id, e
            )
            raise SignupServiceError(
                "Provisioning failed. Please contact support.",
                code="provisioning_failed",
            ) from e

        # Apply the pre-hashed password to the admin user
        try:
            from ....tenants.identity.models import User  # lazy import

            admin = User.query.filter_by(tenant_id=tenant.id, username="admin").first()
            if admin:
                admin.password_hash = signup.admin_password_hash
                db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.exception(
                "Failed to apply pre-hashed admin password for tenant=%s", tenant.id
            )

        # Attach subscription
        plan = Plan.query.filter_by(code=signup.plan_code, active=True).first()
        if plan:
            try:
                db.session.add(Subscription(tenant_id=tenant.id, plan_id=plan.id, status="active"))
                db.session.commit()
            except Exception:
                db.session.rollback()
                current_app.logger.exception(
                    "Failed to attach subscription for tenant=%s", tenant.id
                )

        # Mark signup provisioned
        signup.mark_provisioned(tenant.id)
        db.session.commit()

        # Emit signal
        try:
            tenant_provisioned.send(
                tenant=tenant,
                admin_email=signup.admin_email,
                actor_id=None,
                source="public_signup_wizard",
            )
        except Exception:
            current_app.logger.exception(
                "tenant_provisioned signal handler failed for tenant=%s", tenant.slug
            )

        return tenant

    # ---- Support tools -------------------------------------------------

    @staticmethod
    def rotate_admin_password(tenant: Tenant, new_password: str) -> None:
        """Rotate the admin password for an existing tenant."""
        from ....tenants.identity.models import User  # lazy import

        if len(new_password) < 8:
            raise SignupServiceError(
                "Password must be at least 8 characters.", code="weak_password"
            )

        admin = User.query.filter_by(tenant_id=tenant.id, username="admin").first()
        if not admin:
            raise SignupServiceError("Tenant has no 'admin' user to rotate.", code="no_admin")
        admin.set_password(new_password)
        db.session.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _valid_slug(slug: str) -> bool:
    if not slug or len(slug) < 3 or len(slug) > 40:
        return False
    if not slug[0].isalnum() or not slug[-1].isalnum():
        return False
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-")
    return all(c in allowed for c in slug)


def _validate_common(slug, name, admin_email, admin_password, edition) -> None:
    if not _valid_slug(slug):
        raise SignupServiceError(
            "Subdomain must be 3-40 lowercase letters, digits, or hyphens.",
            code="invalid_slug",
        )
    if not name:
        raise SignupServiceError("Organisation name is required.", code="missing_name")
    if not admin_email:
        raise SignupServiceError("Admin email is required.", code="missing_email")
    if len(admin_password) < 8:
        raise SignupServiceError("Password must be at least 8 characters.", code="weak_password")
    if edition not in ("sacco", "group", "moneylender", "hybrid"):
        raise SignupServiceError(f"Unknown edition '{edition}'.", code="invalid_edition")


def _suggest_slugs(base: str, count: int = 3) -> list[str]:
    """Suggest a few alternative slugs when `base` is taken."""
    out: list[str] = []
    for _ in range(count):
        suffix = secrets.token_hex(2)
        candidate = f"{base}-{suffix}"
        if len(candidate) > 40:
            candidate = candidate[:40].rstrip("-")
        if not Tenant.query.filter_by(slug=candidate).first():
            out.append(candidate)
    return out
