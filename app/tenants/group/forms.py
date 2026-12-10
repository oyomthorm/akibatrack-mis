"""Group Edition forms."""

from flask_wtf import FlaskForm
from wtforms import (
    DateField,
    DecimalField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional


class CycleForm(FlaskForm):
    label = StringField("Label", validators=[DataRequired(), Length(1, 120)])
    start_date = DateField("Start date", validators=[DataRequired()])
    end_date = DateField("End date", validators=[DataRequired()])
    share_price = DecimalField(
        "Share price", places=2, validators=[DataRequired(), NumberRange(min=0)]
    )
    opening_cash = DecimalField(
        "Opening cash", places=2, validators=[Optional(), NumberRange(min=0)], default=0
    )
    default_interest_rate = DecimalField(
        "Default interest rate (annualised, 0.10 = 10%)",
        places=4,
        validators=[Optional(), NumberRange(min=0, max=10)],
        default=0,
    )
    submit = SubmitField("Create cycle")


class PositionsForm(FlaskForm):
    chair_id = SelectField("Chair", coerce=int, validators=[DataRequired()])
    secretary_id = SelectField("Secretary", coerce=int, validators=[DataRequired()])
    treasurer_id = SelectField("Treasurer", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Save positions")


class MeetingCloseForm(FlaskForm):
    # InputRequired, not DataRequired: Decimal("0.00") is falsy and
    # would be rejected by DataRequired. Zero cash is a legitimate
    # state (fresh cycle, or after full disbursement). See item 9.
    physical = DecimalField("Physical cash count", places=2, validators=[InputRequired()])
    submit = SubmitField("Close meeting")


class LoanForm(FlaskForm):
    member_id = SelectField("Member", coerce=int, validators=[DataRequired()])
    principal = DecimalField(
        "Principal", places=2, validators=[DataRequired(), NumberRange(min=0.01)]
    )
    term_meetings = SelectField(
        "Term (meetings)",
        choices=[("1", "1"), ("2", "2"), ("3", "3")],
        default="1",
        validators=[DataRequired()],
    )
    interest_rate = DecimalField(
        "Interest rate (annualised, blank = cycle default)",
        places=4,
        validators=[Optional(), NumberRange(min=0, max=10)],
    )
    purpose_text = TextAreaField("Purpose", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Create loan (pending)")


class LoanRepayForm(FlaskForm):
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    submit = SubmitField("Record repayment")


class LoanWriteOffForm(FlaskForm):
    reason = TextAreaField("Write-off reason", validators=[DataRequired(), Length(1, 500)])
    submit = SubmitField("Write off")


class FineCatalogForm(FlaskForm):
    code = StringField("Code", validators=[DataRequired(), Length(1, 40)])
    name = StringField("Name", validators=[DataRequired(), Length(1, 120)])
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0)])
    reason_type = SelectField(
        "Reason type",
        choices=[
            ("late", "Late"),
            ("absent_no_apology", "Absent (no apology)"),
            ("absent_with_apology", "Absent (with apology)"),
            ("other", "Other (manual only)"),
        ],
        validators=[DataRequired()],
    )
    submit = SubmitField("Save")


class FineWaiveForm(FlaskForm):
    reason = TextAreaField("Waiver reason", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Waive")


class FundTxnForm(FlaskForm):
    member_id = SelectField("Member (optional)", coerce=int, validators=[Optional()])
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    reason = TextAreaField("Reason", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Submit")
