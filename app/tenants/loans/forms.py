"""WTForms for the loans module.

Part 1: product form.
Part 2: application and guarantor forms.
Part 3: review and rejection forms.
Part 4: disbursement and write-off forms.
Part 5: repayment form.
"""

from datetime import date

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import InputRequired, Length, NumberRange, Optional

from app.tenants.loans.services.approval_service import (
    REJECTION_CODE_LABELS,
    REJECTION_CODES,
)


class LoanProductForm(FlaskForm):
    """Product create/edit form.

    Numeric fields use `InputRequired`, not `DataRequired`. `DataRequired`
    checks that the parsed value is truthy — so it treats `0` and `0.00`
    as "missing" and refuses to submit them. Several fields on this form
    legitimately accept zero:

      - requires_guarantors = 0 (e.g. the seeded EMERG product)
      - interest_rate = 0 (fee-only product)
      - min_amount = 0 (no minimum)
      - max_savings_multiple = 0 (no savings cap)

    `InputRequired` checks that the field name appears in the POST body,
    regardless of the parsed value, which is the semantic we want: the
    field must be sent, but any value it sends is up to the other
    validators (`NumberRange`, `Length`).
    """

    code = StringField(
        "Code",
        validators=[InputRequired(), Length(max=20)],
    )
    name = StringField(
        "Name",
        validators=[InputRequired(), Length(max=80)],
    )
    interest_method = SelectField(
        "Interest method",
        choices=[
            ("flat", "Flat"),
            ("declining_balance", "Declining balance"),
        ],
        validators=[InputRequired()],
    )
    interest_rate = DecimalField(
        "Monthly interest rate (%)",
        validators=[InputRequired(), NumberRange(min=0, max=100)],
    )
    min_amount = DecimalField(
        "Minimum amount",
        validators=[InputRequired(), NumberRange(min=0)],
    )
    max_amount = DecimalField(
        "Maximum amount",
        validators=[InputRequired(), NumberRange(min=0)],
    )
    min_term_months = IntegerField(
        "Minimum term (months)",
        validators=[InputRequired(), NumberRange(min=1, max=240)],
    )
    max_term_months = IntegerField(
        "Maximum term (months)",
        validators=[InputRequired(), NumberRange(min=1, max=240)],
    )
    max_savings_multiple = DecimalField(
        "Max savings multiple",
        validators=[InputRequired(), NumberRange(min=0)],
    )
    requires_guarantors = IntegerField(
        "Guarantors required",
        validators=[InputRequired(), NumberRange(min=0, max=10)],
        default=0,
    )
    penalty_rate_per_day = DecimalField(
        "Penalty rate per day (%)",
        validators=[NumberRange(min=0)],
        default=0,
    )
    schedule_frequency = SelectField(
        "Schedule frequency",
        choices=[
            ("daily", "Daily"),
            ("weekly", "Weekly"),
            ("monthly", "Monthly"),
            ("bullet", "Bullet"),
        ],
        validators=[InputRequired()],
        default="monthly",
    )
    approval_threshold = DecimalField(
        "Approval threshold (UGX)",
        validators=[InputRequired(), NumberRange(min=0)],
        default=500000,
    )
    active = BooleanField("Active", default=True)


# ---------------------------------------------------------------------------
# Phase 4 Part 2 — application and guarantor forms
# ---------------------------------------------------------------------------


class LoanApplicationForm(FlaskForm):
    """Application create/edit form.

    `member_id` and `product_id` are SelectFields whose choices are
    populated by the route before `validate_on_submit()`. WTForms
    cannot know the tenant's members and products at class definition
    time.

    The product selector does not (yet) show the product's bounds
    dynamically. The form page includes a helper card that lists every
    active product's min/max amount and term, so the operator knows
    the bounds before typing. A live-updating selector is a Phase 5
    enhancement.
    """

    member_id = SelectField(
        "Member",
        coerce=int,
        validators=[InputRequired()],
    )
    product_id = SelectField(
        "Product",
        coerce=int,
        validators=[InputRequired()],
    )
    requested_amount = DecimalField(
        "Requested amount (UGX)",
        validators=[InputRequired(), NumberRange(min=0.01)],
    )
    requested_term_months = IntegerField(
        "Term (months)",
        validators=[InputRequired(), NumberRange(min=1, max=240)],
    )
    purpose = TextAreaField(
        "Purpose",
        validators=[Optional(), Length(max=2000)],
    )


class GuarantorForm(FlaskForm):
    """Add a proposed guarantor to a draft application."""

    member_id = SelectField(
        "Guarantor",
        coerce=int,
        validators=[InputRequired()],
    )
    pledged_amount = DecimalField(
        "Pledged amount (UGX)",
        validators=[InputRequired(), NumberRange(min=0.01)],
    )


# ---------------------------------------------------------------------------
# Phase 4 Part 3 — approval workflow forms
# ---------------------------------------------------------------------------


class ReviewForm(FlaskForm):
    """Optional review note on the /review screen."""

    review_notes = TextAreaField(
        "Review notes (optional)",
        validators=[Optional(), Length(max=2000)],
    )


class RejectionForm(FlaskForm):
    """Select a §D5 code and write the free-form reason."""

    rejection_code = SelectField(
        "Rejection code",
        choices=[(c, REJECTION_CODE_LABELS[c]) for c in REJECTION_CODES],
        validators=[InputRequired()],
    )
    rejection_reason = TextAreaField(
        "Detailed reason",
        validators=[InputRequired(), Length(min=3, max=4000)],
    )


# ---------------------------------------------------------------------------
# Phase 4 Part 4 — loan account forms
# ---------------------------------------------------------------------------


class DisburseForm(FlaskForm):
    disbursement_date = DateField(
        "Disbursement date",
        validators=[InputRequired()],
    )
    first_due_date = DateField(
        "First installment due",
        validators=[InputRequired()],
    )
    submit = SubmitField("Disburse")


class WriteOffForm(FlaskForm):
    reason = TextAreaField(
        "Reason",
        validators=[InputRequired(), Length(max=1000)],
    )
    submit = SubmitField("Write off")


# ---------------------------------------------------------------------------
# Phase 4 Part 5 — repayment form
# ---------------------------------------------------------------------------


class RepaymentForm(FlaskForm):
    """Post a repayment against an active loan (ADR-0033)."""

    amount = DecimalField(
        "Amount (UGX)",
        validators=[InputRequired(), NumberRange(min=0.01)],
    )
    repayment_date = DateField(
        "Repayment date",
        validators=[InputRequired()],
        default=date.today,
    )
    submit = SubmitField("Post repayment")


# ---------------------------------------------------------------------------
# Phase 10.1 -- collateral register form (ADR-0053 D7)
# ---------------------------------------------------------------------------


class CollateralForm(FlaskForm):
    """Create a collateral row for an application or a loan.

    `collateral_kind` choices mirror the CHECK constraint on
    loan_collaterals.collateral_kind. If the CHECK ever gains a new
    value, this list must be updated -- form, service, and migration
    are three deliberate mirrors of the same canonical set.

    `estimated_value` and `valuation_date` are optional: a collateral
    row may be recorded before the value is appraised (title deed
    lodged, valuation pending). coverage_ratio_for_loan() handles the
    null-value case -- it returns None if all held collateral lacks a
    value, Decimal("0") if there is no held collateral at all.
    """

    collateral_kind = SelectField(
        "Collateral type",
        choices=[
            ("title_deed", "Title deed"),
            ("vehicle", "Vehicle"),
            ("salary_assignment", "Salary assignment"),
            ("guarantor_deed", "Guarantor deed"),
            ("other", "Other"),
        ],
        validators=[InputRequired()],
    )
    description = TextAreaField(
        "Description",
        validators=[InputRequired(), Length(min=3, max=2000)],
    )
    owner_name = StringField(
        "Owner name",
        validators=[InputRequired(), Length(max=200)],
    )
    estimated_value = DecimalField(
        "Estimated value (UGX, optional)",
        validators=[Optional(), NumberRange(min=0)],
    )
    valuation_date = DateField(
        "Valuation date (optional)",
        validators=[Optional()],
    )
    registration_number = StringField(
        "Registration number (optional)",
        validators=[Optional(), Length(max=80)],
    )
    is_insured = BooleanField("Insured", default=False)
    insurance_expiry = DateField(
        "Insurance expiry (optional)",
        validators=[Optional()],
    )
    notes = TextAreaField(
        "Notes (optional)",
        validators=[Optional(), Length(max=2000)],
    )
    submit = SubmitField("Save collateral")
