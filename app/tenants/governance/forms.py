"""Governance WTForms (ADR-0057 D2, Phase 10.3a Session 2).

One form: AppointmentForm. body_code / position_code / person_user_id
are SelectFields whose `choices` are populated from the tenant's
catalogues at GET time by the route handler; the POST validator then
checks the submitted value against that list.
"""

from flask_wtf import FlaskForm
from wtforms import DateField, SelectField, SubmitField
from wtforms.validators import InputRequired, Optional


class AppointmentForm(FlaskForm):
    """Appoint a person to a governance body.

    `body_code`, `position_code`, and `person_user_id` have no static
    choices -- the route handler populates them from DB queries before
    render/validate. WTForms requires the choices list be non-empty for
    validation to accept any value.
    """

    body_code = SelectField(
        "Body",
        choices=[],
        validators=[InputRequired()],
    )
    position_code = SelectField(
        "Position",
        choices=[],
        validators=[InputRequired()],
    )
    person_user_id = SelectField(
        "Person",
        choices=[],
        coerce=int,
        validators=[InputRequired()],
    )
    term_start = DateField(
        "Term start",
        validators=[InputRequired()],
    )
    term_end = DateField(
        "Term end",
        validators=[Optional()],
    )
    submit = SubmitField("Appoint")
