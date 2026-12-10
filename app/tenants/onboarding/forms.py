"""
Three forms, one per wizard step.

Each form only validates its own fields. Session carries state between
steps. On the final step, the wizard hands the staged data to
SignupService.
"""

import re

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
    ValidationError,
)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
UG_PHONE_RE = re.compile(r"^\+?256(7\d{8}|[23]\d{8})$")


class Step1Form(FlaskForm):
    name = StringField(
        "SACCO / group name",
        validators=[DataRequired(message="Please enter your SACCO or group name."), Length(3, 120)],
        description="The name your members will see.",
    )
    slug = StringField(
        "Web address",
        validators=[DataRequired(message="Please choose a web address."), Length(3, 40)],
        description="This becomes part of your login URL.",
    )
    edition = SelectField(
        "What kind of organisation?",
        choices=[
            ("sacco", "SACCO (regulated cooperative)"),
            ("group", "Savings group (VSLA, SILC, ROSCA)"),
            ("moneylender", "Money lender"),
            ("hybrid", "Both / mixed"),
        ],
        default="sacco",
    )
    legal_name = StringField(
        "Registered name",
        validators=[Optional(), Length(0, 200)],
        description="Optional. Same as above if unregistered.",
    )
    umra_license_no = StringField(
        "UMRA license number",
        validators=[Optional(), Length(0, 60)],
    )
    tin = StringField(
        "TIN",
        validators=[Optional(), Length(0, 20)],
    )
    submit = SubmitField("Continue")

    def validate_slug(self, field):
        slug = (field.data or "").strip().lower()
        if not SLUG_RE.match(slug):
            raise ValidationError(
                "Use 3-40 lowercase letters, numbers, or hyphens. "
                "Must start and end with a letter or number."
            )
        from ...platform.tenants.models import Tenant
        from .models import TenantSignup

        if Tenant.query.filter_by(slug=slug).first():
            raise ValidationError("This web address is already taken.")
        if (
            TenantSignup.query.filter_by(slug=slug)
            .filter(TenantSignup.status.in_(("pending", "verified")))
            .first()
        ):
            raise ValidationError("A signup for this web address is already in progress.")


class Step2Form(FlaskForm):
    admin_full_name = StringField(
        "Your full name",
        validators=[DataRequired(message="Please enter your name."), Length(2, 120)],
    )
    admin_email = StringField(
        "Email",
        validators=[
            DataRequired(message="Please enter your email."),
            Email(message="Please enter a valid email address."),
            Length(0, 120),
        ],
        description="You'll use this to sign in and receive important notices.",
    )
    admin_phone = StringField(
        "Phone (optional)",
        validators=[Optional(), Length(0, 20)],
        description="Ugandan mobile number, e.g. +256 700 000 000.",
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Please choose a password."),
            Length(8, 128, message="Password must be at least 8 characters."),
        ],
    )
    password_confirm = PasswordField(
        "Confirm password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords do not match."),
        ],
    )
    accept_terms = BooleanField(
        "I agree to the Terms of Service and Privacy Policy",
        validators=[DataRequired(message="You must accept the terms to continue.")],
    )
    submit = SubmitField("Continue")

    def validate_admin_phone(self, field):
        v = (field.data or "").strip()
        if not v:
            return
        normalized = v.replace(" ", "").replace("-", "")
        if not UG_PHONE_RE.match(normalized):
            raise ValidationError("Please enter a Ugandan number in the form +2567XXXXXXXX.")


class Step3Form(FlaskForm):
    plan_code = SelectField("Plan", choices=[])
    confirm = SubmitField("Create my account")
    cf_turnstile_response = StringField(validators=[Optional()])
