"""Forms for the branches CRUD."""

from flask_wtf import FlaskForm
from wtforms import BooleanField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional, Regexp


class BranchForm(FlaskForm):
    """Create or edit a branch.

    The `code` field is auto-uppercased and must match `^[A-Z0-9-]{2,20}$`.
    `name` is required. `address` and `phone` are optional.
    """

    code = StringField(
        "Code",
        validators=[
            DataRequired(),
            Length(2, 20),
            Regexp(
                r"^[A-Za-z0-9-]+$",
                message=("Use only letters, digits, and hyphens " "(no spaces or punctuation)."),
            ),
        ],
    )
    name = StringField(
        "Name",
        validators=[DataRequired(), Length(1, 120)],
    )
    address = TextAreaField(
        "Address",
        validators=[Optional(), Length(0, 200)],
    )
    phone = StringField(
        "Phone",
        validators=[Optional(), Length(0, 20)],
    )
    active = BooleanField("Active", default=True)
    submit = SubmitField("Save")


class DeleteBranchForm(FlaskForm):
    """Confirmation for hard-delete of a branch."""

    confirm = BooleanField(
        "I understand this cannot be undone",
        validators=[DataRequired(message="Please confirm.")],
    )
    submit = SubmitField("Delete branch")
