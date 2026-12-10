"""WTForms for the Shares module (ADR-0026).

Three product/section forms and three transaction forms.
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    IntegerField,
    PasswordField,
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

_CODE_MAX = 20
_NAME_MAX = 80
_REASON_MAX = 200


class ShareProductForm(FlaskForm):
    """Create or edit a share product.

    ``code`` and ``par_value`` are immutable after creation. The
    route renders ``code`` read-only on edit; ``par_value`` is not
    editable at all.
    """

    code = StringField(
        "Code",
        validators=[DataRequired(), Length(min=1, max=_CODE_MAX)],
        description="Short identifier, e.g. ORDINARY. Immutable after create.",
    )
    name = StringField(
        "Name",
        validators=[DataRequired(), Length(min=1, max=_NAME_MAX)],
    )
    description = TextAreaField(
        "Description",
        validators=[Optional(), Length(max=2000)],
    )
    par_value = DecimalField(
        "Par value (UGX per share)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0.01)],
    )
    minimum_shares = IntegerField(
        "Minimum shares",
        validators=[DataRequired(), NumberRange(min=0)],
        default=0,
        description="Smallest holding a member may retain. 0 = no minimum.",
    )
    active = BooleanField("Active", default=True)
    submit = SubmitField("Save")


class PurchaseForm(FlaskForm):
    shares = IntegerField(
        "Number of shares",
        validators=[DataRequired(), NumberRange(min=1)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Buy")


class RedeemForm(FlaskForm):
    """Redeem shares. Optionally includes manager override fields.

    The override section is rendered when the tenant's policy flag
    permits it (ADR-0026 §D5). The fields are always present on the
    form object; the template controls visibility.
    """

    shares = IntegerField(
        "Number of shares",
        validators=[DataRequired(), NumberRange(min=1)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    override_username = StringField(
        "Approver username",
        validators=[Optional(), Length(max=80)],
    )
    override_password = PasswordField(
        "Approver password",
        validators=[Optional(), Length(max=200)],
    )
    override_reason = StringField(
        "Override reason",
        validators=[Optional(), Length(max=_REASON_MAX)],
    )
    submit = SubmitField("Redeem")


class TransferForm(FlaskForm):
    destination_member_id = IntegerField(
        "Destination member ID",
        validators=[DataRequired(), NumberRange(min=1)],
    )
    shares = IntegerField(
        "Number of shares",
        validators=[DataRequired(), NumberRange(min=1)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Transfer")


class DividendDeclarationForm(FlaskForm):
    declared_on = DateField(
        "Declared on",
        validators=[DataRequired()],
    )
    ex_date = DateField(
        "Ex-date (record date)",
        validators=[DataRequired()],
    )
    total_amount = DecimalField(
        "Total amount (UGX)",
        places=2,
        validators=[DataRequired()],
    )
    notes = TextAreaField("Notes", validators=[Optional()])
    submit = SubmitField("Declare and allocate")


# ---------------------------------------------------------------------------
# Dividends (Part 6a, ADR-0029)
# ---------------------------------------------------------------------------


class DividendDeclarationForm(FlaskForm):
    declared_on = DateField(
        "Declared on",
        validators=[DataRequired()],
    )
    ex_date = DateField(
        "Ex-date (record date)",
        validators=[DataRequired()],
    )
    total_amount = DecimalField(
        "Total amount (UGX)",
        places=2,
        validators=[DataRequired()],
    )
    notes = TextAreaField("Notes", validators=[Optional()])
    submit = SubmitField("Declare and allocate")
