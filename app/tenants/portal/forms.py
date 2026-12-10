"""Portal WTForms (ADR-0050 section 3.1)."""

from flask_wtf import FlaskForm
from wtforms import (
    DecimalField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    InputRequired,
    Length,
    NumberRange,
    Optional,
)


class PortalLoginForm(FlaskForm):
    member_no = StringField(
        "Member number",
        validators=[DataRequired(), Length(max=20)],
    )
    submit = SubmitField("Send code")


class PortalVerifyForm(FlaskForm):
    code = StringField(
        "6-digit code",
        validators=[DataRequired(), Length(min=6, max=6)],
    )
    submit = SubmitField("Sign in")


class PortalLoanApplicationForm(FlaskForm):
    """Portal member loan application form (ADR-0050 section 3.2).

    Creates a *draft* application. Guarantor nomination and submit are
    deferred to sub-phases 8.2.2 and 8.2.3 (see ADR-0050 R4).
    Product bounds (min/max amount, term range, savings-multiple cap)
    are validated server-side by application_service.create(). The
    template shows a helper card listing every active product's bounds
    so the member knows the numbers before submitting.
    """

    product_id = SelectField(
        "Loan product",
        coerce=int,
        validators=[InputRequired()],
        choices=[],
    )
    requested_amount = DecimalField(
        "Amount requested (UGX)",
        validators=[InputRequired(), NumberRange(min=0.01)],
    )
    requested_term_months = IntegerField(
        "Term (months)",
        validators=[InputRequired(), NumberRange(min=1, max=120)],
    )
    purpose = TextAreaField(
        "Purpose (optional)",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Submit application")


class PortalGuarantorForm(FlaskForm):
    """Portal member adds a proposed guarantor to their own draft
    application (ADR-0050 section 3.2, sub-phase 8.2.2).

    The applicant enters a guarantor's member_no, not a select-box.
    Rationale: showing every tenant member's name in a dropdown would
    leak the roster to anyone logged into the portal. The
    member-number approach requires an existing relationship to know
    the number — matching how SACCO members actually talk to each
    other.

    Server-side validation delegates to guarantor_service.add():
    guarantor must exist, be active, not be the applicant, and hold
    savings >= pledged_amount.
    """

    member_no = StringField(
        "Guarantor member number",
        validators=[InputRequired(), Length(min=1, max=20)],
    )
    pledged_amount = DecimalField(
        "Pledged amount (UGX)",
        validators=[InputRequired(), NumberRange(min=0.01)],
    )
    submit = SubmitField("Add guarantor")
