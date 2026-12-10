"""Audit viewer forms — filter form for the list view."""

from flask_wtf import FlaskForm
from wtforms import SelectField, StringField, SubmitField
from wtforms.validators import Optional


class AuditFilterForm(FlaskForm):
    """Filter form for the audit list view.

    All fields are optional. An empty field means "no filter for this
    dimension".
    """

    date_from = StringField("From (YYYY-MM-DD)", validators=[Optional()])
    date_to = StringField("To (YYYY-MM-DD)", validators=[Optional()])
    entity = SelectField(
        "Entity",
        choices=[],  # populated per request from the DB
        validators=[Optional()],
    )
    action = SelectField(
        "Action",
        choices=[
            ("", "Any"),
            ("insert", "Insert"),
            ("update", "Update"),
            ("delete", "Delete"),
        ],
        validators=[Optional()],
    )
    user_id = StringField("User ID", validators=[Optional()])
    submit = SubmitField("Filter")
