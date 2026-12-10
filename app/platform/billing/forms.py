from flask_wtf import FlaskForm
from wtforms import DecimalField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, NumberRange, Optional


class MarkPaidForm(FlaskForm):
    amount = DecimalField("Amount", validators=[DataRequired(), NumberRange(min=0)])
    method = SelectField(
        "Method",
        choices=[("momo", "MoMo"), ("bank", "Bank"), ("cash", "Cash")],
        validators=[DataRequired()],
    )
    reference = StringField("Reference", validators=[Optional(), Length(max=80)])
    notes = TextAreaField("Notes", validators=[Optional()])
    submit = SubmitField("Mark paid")


class VoidForm(FlaskForm):
    reason = TextAreaField("Reason", validators=[DataRequired()])
    submit = SubmitField("Void invoice")


class MomoForm(FlaskForm):
    msisdn = StringField("Phone (MSISDN)", validators=[DataRequired(), Length(max=20)])
    submit = SubmitField("Send MoMo request")
