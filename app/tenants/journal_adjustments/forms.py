"""WTForms for the journal-adjustment UI (Phase 5 Part 3).

The line-entry field is a textarea with `code,debit,credit` per line.
The service validates format and balances, so a malformed textarea
cannot create a bad journal entry — it produces a flash error naming
the failing line.
"""

from flask_wtf import FlaskForm
from wtforms import IntegerField, StringField, TextAreaField
from wtforms.validators import DataRequired, Length, NumberRange


class PrepareForm(FlaskForm):
    reference = StringField(
        "Reference",
        validators=[DataRequired(), Length(max=60)],
    )
    description = StringField(
        "Description",
        validators=[DataRequired(), Length(max=500)],
    )
    reason = TextAreaField("Reason for adjustment", validators=[DataRequired()])
    period_year = IntegerField(
        "Period year",
        validators=[DataRequired(), NumberRange(min=2000, max=2100)],
    )
    period_month = IntegerField(
        "Period month",
        validators=[DataRequired(), NumberRange(min=1, max=12)],
    )
    # Format: one line per row, "code,debit,credit" — e.g.
    #   1010,500.00,0
    #   4000,0,500.00
    lines = TextAreaField("Lines (code,debit,credit)", validators=[DataRequired()])


class RejectForm(FlaskForm):
    reason = TextAreaField("Rejection reason", validators=[DataRequired()])


class VoidForm(FlaskForm):
    reason = TextAreaField("Void reason", validators=[DataRequired()])
