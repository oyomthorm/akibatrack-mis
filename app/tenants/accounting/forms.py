"""WTForms for the Accounting module (Phase 5 Part 4).

Only the period-close UI lives here so far. The trial balance viewer
uses query-string parameters directly, not a FlaskForm.

`ClosePeriodForm` has both `year` and `month` fields, but which are
required depends on `period_type`. The route validates the combination
and reports a clean flash error if a month close is requested without
a month (or a year close is requested with `month` set, which is
harmless but ignored).
"""

from flask_wtf import FlaskForm
from wtforms import (
    IntegerField,
    PasswordField,
    RadioField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional

_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


class ClosePeriodForm(FlaskForm):
    period_type = RadioField(
        "Close",
        choices=[("month", "A month"), ("year", "A fiscal year")],
        default="month",
        validators=[DataRequired()],
    )
    year = IntegerField(
        "Year",
        validators=[DataRequired(), NumberRange(min=2000, max=2100)],
    )
    month = SelectField(
        "Month (only for a month close)",
        choices=[(str(i), name) for i, name in enumerate(_MONTHS, 1)],
        coerce=int,
        validators=[Optional()],
    )

    # ADR-0058 D4: critical-path dual control. Three approver fields
    # mirror the savings WithdrawForm pattern (Phase 3 precedent).
    # Optional at WTForms level; the route enforces "provided on the
    # second step, not the first" via the two-step flow
    # (validate_approver call site). The route is the enforcement
    # point; the form is the carriage.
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


class ReopenPeriodForm(FlaskForm):
    reason = TextAreaField(
        "Reason for reopening",
        validators=[DataRequired(), Length(min=15)],
    )
