"""
Forms for the platform tenants module.

Four forms:
  - TenantSignupForm        : the public signup wizard
  - TenantCreateForm        : create a tenant directly (platform admin)
  - TenantSuspendForm       : suspend a tenant (platform admin)
  - TenantResumeForm        : resume a suspended tenant (platform admin)
"""

from datetime import UTC, datetime

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    Optional,
    Regexp,
    ValidationError,
)

from ...core.utils.validators import is_valid_slug, normalize_phone
from ...tenants.onboarding.models import TenantSignup
from ..plans.services.plan_service import PlanService
from .models import Tenant

# ---------------------------------------------------------------------------
# Public signup
# ---------------------------------------------------------------------------


class TenantSignupForm(FlaskForm):
    """
    Public signup form.

    Fields are grouped into three logical sections in the template
    (organization, admin account, plan). All are submitted together.
    """

    # --- Organization ---
    organization_name = StringField(
        "Organization name",
        validators=[DataRequired(), Length(3, 120)],
    )
    slug = StringField(
        "Subdomain",
        validators=[
            DataRequired(),
            Length(3, 40),
            Regexp(
                r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$",
                message="Lowercase letters, digits and hyphens only; must start and end with a letter or digit.",
            ),
        ],
    )
    edition = SelectField(
        "Edition",
        choices=[
            ("sacco", "SACCO"),
            ("group", "Savings Group"),
            ("moneylender", "Money lender"),
            ("hybrid", "SACCO with group products"),
        ],
        default="sacco",
    )
    legal_name = StringField(
        "Registered name (optional)",
        validators=[Optional(), Length(0, 200)],
    )

    # --- Admin account ---
    admin_full_name = StringField(
        "Your full name",
        validators=[DataRequired(), Length(2, 120)],
    )
    admin_email = StringField(
        "Your email",
        validators=[DataRequired(), Email(), Length(5, 120)],
    )
    admin_phone = StringField(
        "Your phone (optional)",
        validators=[Optional(), Length(0, 20)],
    )
    admin_password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(8, 128)],
    )
    admin_password_confirm = PasswordField(
        "Confirm password",
        validators=[
            DataRequired(),
            EqualTo("admin_password", message="Passwords must match."),
        ],
    )

    # --- Plan ---
    plan_code = SelectField(
        "Plan",
        choices=[],  # populated in __init__
        default="free",
    )

    # --- Anti-bot (Turnstile token) ---
    turnstile_token = StringField(
        "cf-turnstile-response",
        validators=[Optional()],
    )

    accept_terms = BooleanField(
        "I accept the Terms of Service and the Data Processing Agreement",
        validators=[DataRequired(message="You must accept the terms to continue.")],
    )

    submit = SubmitField("Create my account")

    # ------------------------------------------------------------------
    # Dynamic choices + validation
    # ------------------------------------------------------------------

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only public plans are offered in self-signup.
        #
        # PlanService.list_public() encodes the filter (active=True,
        # is_public=True) and the ordering (sort_order). Delegating
        # avoids the duplicate query and the field-name drift that
        # made this form crash before the fix: the local query used
        # `is_active`, which is not a Plan column. See ADR-0013 §4.
        plans = PlanService.list_public()
        self.plan_code.choices = [(p.code, p.name) for p in plans]

    def validate_slug(self, field):
        if not is_valid_slug(field.data):
            raise ValidationError("Invalid subdomain format.")
        slug = field.data.strip().lower()

        # Reserved for the platform itself
        reserved = {
            "www",
            "api",
            "app",
            "platform",
            "status",
            "admin",
            "mail",
            "smtp",
            "static",
            "cdn",
        }
        if slug in reserved:
            raise ValidationError("This subdomain is reserved.")

        # Already taken by a tenant
        if Tenant.query.filter_by(slug=slug).first():
            raise ValidationError("This subdomain is already taken.")

        # Already reserved by a pending signup
        existing = (
            TenantSignup.query.filter_by(slug=slug, status="pending")
            .filter(TenantSignup.token_expires_at > datetime_utcnow())
            .first()
        )
        if existing:
            raise ValidationError("This subdomain is currently reserved.")

    def validate_admin_phone(self, field):
        if field.data:
            field.data = normalize_phone(field.data)

    def validate_admin_email(self, field):
        email = field.data.strip().lower()

        # Already an admin of an existing tenant
        from ...tenants.identity.models import User

        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            # We don't error — the same person may administer several
            # SACCOs. But we lowercase for consistency.
            pass

        field.data = email


# ---------------------------------------------------------------------------
# Platform admin: create a tenant directly
# ---------------------------------------------------------------------------


class TenantCreateForm(FlaskForm):
    """Platform-admin form: provision a tenant without the signup wizard.

    Unlike `TenantSignupForm`, this form does not use email
    verification, does not require Turnstile, and offers every
    active plan (not just public ones) — the admin is trusted and
    may put a new tenant onto an internal tier.
    """

    # --- Organization ---
    organization_name = StringField(
        "Organization name",
        validators=[DataRequired(), Length(3, 120)],
    )
    slug = StringField(
        "Subdomain",
        validators=[
            DataRequired(),
            Length(3, 40),
            Regexp(
                r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$",
                message="Lowercase letters, digits and hyphens only.",
            ),
        ],
    )
    edition = SelectField(
        "Edition",
        choices=[
            ("sacco", "SACCO"),
            ("group", "Savings Group"),
            ("moneylender", "Money lender"),
            ("hybrid", "SACCO with group products"),
        ],
        default="sacco",
    )
    legal_name = StringField(
        "Registered name (optional)",
        validators=[Optional(), Length(0, 200)],
    )
    umra_license_no = StringField(
        "UMRA licence (optional)",
        validators=[Optional(), Length(0, 60)],
    )
    tin = StringField(
        "TIN (optional)",
        validators=[Optional(), Length(0, 20)],
    )
    primary_domain = StringField(
        "Primary domain (optional)",
        validators=[Optional(), Length(0, 120)],
    )

    # --- Admin account ---
    admin_email = StringField(
        "Admin email",
        validators=[DataRequired(), Email(), Length(5, 120)],
    )
    admin_password = PasswordField(
        "Admin password",
        validators=[DataRequired(), Length(8, 128)],
    )
    admin_password_confirm = PasswordField(
        "Confirm password",
        validators=[
            DataRequired(),
            EqualTo("admin_password", message="Passwords must match."),
        ],
    )

    # --- Plan ---
    plan_code = SelectField(
        "Plan",
        choices=[],  # populated in __init__
        default="free",
    )

    submit = SubmitField("Create tenant")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # All active plans — the admin may assign an internal tier
        # (e.g. enterprise, which has is_public=False).
        plans = PlanService.list_active()
        self.plan_code.choices = [(p.code, p.name) for p in plans]

    def validate_slug(self, field):
        if not is_valid_slug(field.data):
            raise ValidationError("Invalid subdomain format.")
        slug = field.data.strip().lower()
        field.data = slug

        reserved = {
            "www",
            "api",
            "app",
            "platform",
            "status",
            "admin",
            "mail",
            "smtp",
            "static",
            "cdn",
        }
        if slug in reserved:
            raise ValidationError("This subdomain is reserved.")

        if Tenant.query.filter_by(slug=slug).first():
            raise ValidationError("This subdomain is already taken.")

    def validate_admin_email(self, field):
        field.data = field.data.strip().lower()


# ---------------------------------------------------------------------------
# Platform admin actions
# ---------------------------------------------------------------------------


class TenantSuspendForm(FlaskForm):
    reason = StringField(
        "Reason (visible to platform staff; not shared with the tenant)",
        validators=[DataRequired(), Length(10, 200)],
    )
    notify_admin = BooleanField(
        "Notify the tenant admin by email",
        default=True,
    )
    submit = SubmitField("Suspend tenant")


class TenantResumeForm(FlaskForm):
    reason = StringField(
        "Reason",
        validators=[DataRequired(), Length(5, 200)],
    )
    notify_admin = BooleanField("Notify the tenant admin", default=True)
    submit = SubmitField("Resume tenant")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def datetime_utcnow():
    return datetime.now(UTC)
