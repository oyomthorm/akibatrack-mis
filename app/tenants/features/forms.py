"""Forms for the features module."""

from flask_wtf import FlaskForm
from wtforms import BooleanField, SubmitField


class ToggleFeatureForm(FlaskForm):
    """Toggle a tenant-manageable feature on or off."""

    enabled = BooleanField("Enabled")
    submit = SubmitField("Save")
