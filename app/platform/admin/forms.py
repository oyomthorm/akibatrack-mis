"""
Forms for the platform admin console.

Each form corresponds to one route action. All are ``FlaskForm``
subclasses, so CSRF protection is automatic.

The permission mapping lives in the route; the form is only responsible
for validating input shape. See ADR-0017.
"""

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    Optional,
    Regexp,
)

# ---------------------------------------------------------------------------
# Tenant lifecycle
# ---------------------------------------------------------------------------


class SuspendForm(FlaskForm):
    """Suspend a tenant. The tenant keeps its data but cannot log in."""

    reason = TextAreaField(
        "Reason for suspension",
        validators=[
            DataRequired(message="Please give a reason."),
            Length(min=3, max=500, message="Reason must be 3–500 characters."),
        ],
        description=("Recorded in the audit log. Visible to platform staff only."),
    )
    submit = SubmitField("Suspend tenant")


class ExitForm(FlaskForm):
    """Mark a tenant as exited. This is a hard, irreversible action from
    the console's point of view; the tenant's data is retained per the
    retention policy but the tenant is no longer served."""

    reason = TextAreaField(
        "Reason for exit",
        validators=[
            DataRequired(message="Please give a reason."),
            Length(min=3, max=500, message="Reason must be 3–500 characters."),
        ],
        description="Recorded in the audit log.",
    )
    confirm = BooleanField(
        "I understand this action is irreversible from the console.",
        validators=[
            DataRequired(message="You must confirm before proceeding."),
        ],
    )
    submit = SubmitField("Mark tenant as exited")


class PlanChangeForm(FlaskForm):
    """Change a tenant's subscription plan.

    The plan choices are populated by the route from
    ``PlanService.list_active()``. The form does not import the plans
    module — that would couple the admin blueprint to plans.
    """

    plan_code = SelectField(
        "New plan",
        choices=[],  # populated by the route
        validators=[DataRequired(message="Please select a plan.")],
    )
    note = TextAreaField(
        "Note (optional)",
        validators=[
            Optional(),
            Length(max=500, message="Note must be 500 characters or fewer."),
        ],
        description="Will be attached to the subscription record.",
    )
    submit = SubmitField("Change plan")


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------


class ImpersonateForm(FlaskForm):
    """Start an impersonation session.

    Both a reason and an explicit consent confirmation are required.
    The tenant admin must have enabled the "allow support access"
    toggle in their profile; the route checks that before this form is
    even rendered. See ADR-0017 D5.
    """

    reason = TextAreaField(
        "Reason for impersonation",
        validators=[
            DataRequired(message="Please give a reason."),
            Length(min=5, max=500, message="Reason must be 5–500 characters."),
        ],
        description=("Recorded in the audit log. Visible to the tenant on request."),
    )
    confirm_consent = BooleanField(
        "The tenant has granted support access and I understand every " "action will be audited.",
        validators=[
            DataRequired(message="You must confirm consent before proceeding."),
        ],
    )
    submit = SubmitField("Start impersonation")


# ---------------------------------------------------------------------------
# Platform staff
# ---------------------------------------------------------------------------


class PlatformUserForm(FlaskForm):
    """Create or edit a platform staff account.

    On create: password and password_confirm are required.
    On edit: both are optional. If provided, the password is changed;
    if left blank, the existing hash is kept.

    The role is fixed to ``platform_admin`` — no other role can access
    this console. The form does not expose a role selector.
    """

    full_name = StringField(
        "Full name",
        validators=[
            DataRequired(message="Please enter a name."),
            Length(min=2, max=120),
        ],
    )
    email = StringField(
        "Email",
        validators=[
            DataRequired(message="Please enter an email."),
            Email(message="Please enter a valid email address."),
            Length(max=120),
        ],
    )
    username = StringField(
        "Username",
        validators=[
            DataRequired(message="Please choose a username."),
            Length(min=3, max=60),
            Regexp(
                r"^[a-z0-9][a-z0-9._-]*$",
                message=(
                    "Username must start with a lowercase letter or digit "
                    "and contain only lowercase letters, digits, dots, "
                    "underscores, and hyphens."
                ),
            ),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            Optional(),
            Length(min=8, max=128, message="Password must be at least 8 characters."),
        ],
        description=("Leave blank on edit to keep the current password."),
    )
    password_confirm = PasswordField(
        "Confirm password",
        validators=[
            Optional(),
            EqualTo("password", message="The two passwords must match."),
        ],
    )
    active = BooleanField(
        "Active",
        default=True,
        description="Inactive staff cannot log in.",
    )
    submit = SubmitField("Save")

    def __init__(self, *args, is_edit: bool = False, **kwargs):
        """``is_edit`` tells the form whether it is creating or editing.

        On create, the password fields are required. On edit, they are
        optional (leave blank to keep the current password).
        """
        super().__init__(*args, **kwargs)
        self.is_edit = is_edit

    def validate_password(self, field):
        """On create, password is required. On edit, it's optional."""
        if not self.is_edit and not field.data:
            raise ValueError("Password is required when creating a user.")
        return True

    def validate(self, extra_validators=None):
        """Override to add the conditional password requirement.

        WTForms' ``validate()`` runs all field validators, then calls
        ``validate_<field>`` methods. Our ``validate_password`` raises
        if create-mode and empty; this top-level validate wraps that
        into a proper form error.
        """
        ok = super().validate(extra_validators=extra_validators)

        if not self.is_edit and not (self.password.data or "").strip():
            self.password.errors.append("Password is required when creating a user.")
            ok = False

        if not self.is_edit and not (self.password_confirm.data or "").strip():
            self.password_confirm.errors.append("Please confirm the password.")
            ok = False

        return ok
