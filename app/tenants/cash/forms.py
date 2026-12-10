"""WTForms for the Cash module (ADR-0027).

Three forms:

  * ``OpenSessionForm`` — count the opening drawer.
  * ``CloseSessionForm`` — count the closing drawer, record variance
    reason, optionally provide approver credentials.
  * ``MovementForm`` — record a manual cash in or out.

Denomination fields are enumerated explicitly rather than generated
from ``CASH_DENOMINATIONS``. WTForms prefers class-level declarations
over dynamic field creation, and nine is small enough to write out.
The ``denominations()`` helper returns the map in the shape the service
expects.
"""

from __future__ import annotations

from flask_wtf import FlaskForm
from wtforms import (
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


class _DenominationsMixin:
    """Nine UGX denomination fields, in descending order.

    Provides ``denominations()`` for the service layer, which expects
    a ``{face_value: count}`` dict. Faces with count 0 are still
    included; the service sums them to 0 and accepts the map.
    """

    d_50000 = IntegerField(
        "50,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_20000 = IntegerField(
        "20,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_10000 = IntegerField(
        "10,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_5000 = IntegerField(
        "5,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_2000 = IntegerField(
        "2,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_1000 = IntegerField(
        "1,000",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_500 = IntegerField(
        "500",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_200 = IntegerField(
        "200",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )
    d_100 = IntegerField(
        "100",
        default=0,
        validators=[Optional(), NumberRange(min=0)],
    )

    #: Ordered so a template can iterate without hard-coding.
    DENOM_FIELD_NAMES = (
        "d_50000",
        "d_20000",
        "d_10000",
        "d_5000",
        "d_2000",
        "d_1000",
        "d_500",
        "d_200",
        "d_100",
    )

    def denominations(self) -> dict[int, int]:
        return {
            50000: self.d_50000.data or 0,
            20000: self.d_20000.data or 0,
            10000: self.d_10000.data or 0,
            5000: self.d_5000.data or 0,
            2000: self.d_2000.data or 0,
            1000: self.d_1000.data or 0,
            500: self.d_500.data or 0,
            200: self.d_200.data or 0,
            100: self.d_100.data or 0,
        }


class OpenSessionForm(_DenominationsMixin, FlaskForm):
    """Open a cash drawer for the day.

    ``branch_id`` choices are populated by the route with the tenant's
    active branches. If there is only one, the route preselects it.
    """

    branch_id = SelectField(
        "Branch",
        coerce=int,
        validators=[DataRequired()],
    )
    opening_amount = DecimalField(
        "Opening amount (UGX)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0)],
        description="Total cash in the drawer at open.",
    )
    submit = SubmitField("Open session")


class CloseSessionForm(_DenominationsMixin, FlaskForm):
    """Close a cash drawer.

    The approver fields are always present on the form object; the
    template decides whether to render them. They become required at
    the service layer only when the variance exceeds the tenant's
    tolerance (ADR-0027 §D3).
    """

    closing_amount = DecimalField(
        "Closing amount (UGX)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0)],
        description="Total cash counted in the drawer.",
    )
    variance_reason = StringField(
        "Variance reason",
        validators=[Optional(), Length(max=500)],
        description=("Required when the closing count differs from expected."),
    )
    approver_username = StringField(
        "Approver username",
        validators=[Optional(), Length(max=80)],
    )
    approver_password = PasswordField(
        "Approver password",
        validators=[Optional(), Length(max=200)],
    )
    submit = SubmitField("Close session")


class ForceCloseForm(FlaskForm):
    """Force-close another teller's session (ADR-0027 §D10).

    ``closing_amount`` is optional. If left blank, the service records
    the ledger's expected closing as the actual closing and sets
    variance to zero. If supplied, a real count is used.
    """

    reason = StringField(
        "Reason",
        validators=[DataRequired(), Length(min=1, max=500)],
        description="Why the session is being closed on the teller's behalf.",
    )
    closing_amount = DecimalField(
        "Closing amount (optional)",
        places=2,
        validators=[Optional(), NumberRange(min=0)],
        description=(
            "Leave blank to record the ledger's expected closing as " "the actual closing."
        ),
    )
    submit = SubmitField("Force close")


class MovementForm(FlaskForm):
    """Record a manual cash in or out.

    System transactions (savings deposit, share purchase) record
    their own movements automatically; this form is for cash that
    isn't tied to a system transaction.
    """

    kind = SelectField(
        "Direction",
        choices=[("in", "Cash in"), ("out", "Cash out")],
        validators=[DataRequired()],
    )
    amount = DecimalField(
        "Amount (UGX)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0.01)],
    )
    notes = TextAreaField(
        "Notes",
        validators=[Optional(), Length(max=500)],
    )
    submit = SubmitField("Record movement")
