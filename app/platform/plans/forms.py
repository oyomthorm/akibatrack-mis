from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DecimalField,
    IntegerField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional


class PlanForm(FlaskForm):
    code = StringField("Code", validators=[DataRequired(), Length(2, 40)])
    name = StringField("Name", validators=[DataRequired(), Length(2, 80)])
    description = TextAreaField("Description", validators=[Optional()])
    monthly_price = DecimalField(
        "Monthly price",
        validators=[DataRequired(), NumberRange(min=0)],
        places=2,
    )
    currency = StringField("Currency", default="UGX", validators=[DataRequired(), Length(3, 3)])
    max_members = IntegerField(
        "Max members", validators=[DataRequired(), NumberRange(min=0)], default=50
    )
    max_branches = IntegerField(
        "Max branches", validators=[DataRequired(), NumberRange(min=0)], default=1
    )
    max_users = IntegerField(
        "Max staff users", validators=[DataRequired(), NumberRange(min=0)], default=3
    )
    is_public = BooleanField("Visible to public signup", default=True)
    sort_order = IntegerField(
        "Sort order", validators=[DataRequired(), NumberRange(min=0)], default=100
    )
    active = BooleanField("Active", default=True)
    submit = SubmitField("Save plan")


class PlanFeatureForm(FlaskForm):
    code = StringField("Feature code", validators=[DataRequired(), Length(2, 40)])
    enabled = BooleanField("Enabled", default=True)
    limit_value = IntegerField(
        "Numeric limit (optional)", validators=[Optional(), NumberRange(min=0)]
    )
    description = StringField("Description", validators=[Optional(), Length(0, 200)])
    submit = SubmitField("Add feature")
