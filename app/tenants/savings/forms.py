"""WTForms for the Savings module.

Part 2 delivers:
  * ``ProductForm`` — create and edit a product
  * ``RateForm`` — append a rate row (ADR-0024 §D4)
  * ``OpenAccountForm`` — open a savings account for a member
  * ``CloseAccountForm`` — close an account

Follows the members module's conventions: ``FlaskForm`` with WTForms
validators, custom ``validate_*`` methods for domain rules.
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Length,
    NumberRange,
    Optional,
)

# Human-readable labels for the interest-method enum.
_INTEREST_CHOICES = [
    ("flat", "Flat"),
    ("average_daily_balance", "Average daily balance"),
    ("tiered", "Tiered"),
]

# Column limits (must match the model).
_CODE_MAX = 20
_NAME_MAX = 80
_ACCOUNT_NO_MAX = 20


class ProductForm(FlaskForm):
    """Create or edit a savings product."""

    code = StringField(
        "Code",
        validators=[DataRequired(), Length(min=1, max=_CODE_MAX)],
        description=(
            "Short identifier, e.g. regular, junior, fixed_deposit. " "Immutable after creation."
        ),
    )
    name = StringField(
        "Name",
        validators=[DataRequired(), Length(min=1, max=_NAME_MAX)],
    )
    description = TextAreaField(
        "Description",
        validators=[Optional(), Length(max=2000)],
    )
    interest_method = SelectField(
        "Interest method",
        choices=_INTEREST_CHOICES,
        validators=[DataRequired()],
    )
    interest_rate = DecimalField(
        "Interest rate (% per year)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0, max=999.99)],
        description="Stored as the display cache; the rate history "
        "is what the accrual engine reads.",
    )
    minimum_balance = DecimalField(
        "Minimum balance",
        places=2,
        validators=[DataRequired(), NumberRange(min=0)],
    )
    monthly_fee = DecimalField(
        "Monthly fee",
        places=2,
        validators=[DataRequired(), NumberRange(min=0)],
    )
    term_months = IntegerField(
        "Term (months)",
        validators=[Optional(), NumberRange(min=1)],
        description="Leave blank for a non-term product.",
    )
    active = BooleanField("Active", default=True)
    submit = SubmitField("Save")


class RateForm(FlaskForm):
    """Append a rate row to a product's history."""

    annual_rate = DecimalField(
        "Annual rate (%)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0, max=999.99)],
    )
    effective_from = DateField(
        "Effective from",
        validators=[DataRequired()],
        description=("The first day this rate applies. One rate per day per " "product."),
    )
    submit = SubmitField("Add rate")


class OpenAccountForm(FlaskForm):
    """Open a savings account for a member.

    ``member_id`` and ``product_id`` are ``SelectField``s whose
    choices the route populates from the current tenant's active
    members and products respectively.
    """

    member_id = SelectField(
        "Member",
        coerce=int,
        validators=[DataRequired()],
    )
    product_id = SelectField(
        "Product",
        coerce=int,
        validators=[DataRequired()],
    )
    account_no = StringField(
        "Account number",
        validators=[Optional(), Length(min=1, max=_ACCOUNT_NO_MAX)],
        description="Leave blank to auto-generate.",
    )
    submit = SubmitField("Open account")


class CloseAccountForm(FlaskForm):
    """Close a savings account.

    ``force`` allows closing with a non-zero balance; only managers
    should see or use this checkbox. The route gates on
    ``savings.approve``.
    """

    force = BooleanField(
        "Force close with non-zero balance",
    )
    submit = SubmitField("Close account")


class DepositForm(FlaskForm):
    """Record a deposit. No approval required (ADR-0025 §D2, §D14)."""

    amount = DecimalField(
        "Amount",
        places=2,
        validators=[DataRequired(), NumberRange(min=0.01)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Deposit")


class WithdrawForm(FlaskForm):
    """Record a withdrawal.

    Two-step for amounts above the tenant threshold (ADR-0025 §D6):

      * Step 1 — the teller submits amount and notes. If the amount
        exceeds the threshold, the route re-renders with the approver
        fields visible. Nothing is created yet.
      * Step 2 — the manager types their username and password on the
        same form; the teller submits again. Only then does the
        withdrawal post.

    The approver fields are always present on the form so the same
    POST handler can serve both steps. They are only *required* on
    the second step, and the route enforces that via the maker-checker
    service, not via WTForms validators.
    """

    amount = DecimalField(
        "Amount",
        places=2,
        validators=[DataRequired(), NumberRange(min=0.01)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    override_minimum = BooleanField(
        "Override product minimum balance",
        description=(
            "Only use when a manager approves. Bypasses the " "product's minimum-balance floor."
        ),
    )

    approver_username = StringField(
        "Approver username",
        validators=[Optional(), Length(max=80)],
    )
    approver_password = PasswordField(
        "Approver password",
        validators=[Optional(), Length(max=200)],
    )
    approval_reason = StringField(
        "Approval reason",
        validators=[Optional(), Length(max=200)],
        description="Optional note from the approver.",
    )

    submit = SubmitField("Withdraw")
