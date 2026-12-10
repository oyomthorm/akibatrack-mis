from flask_wtf import FlaskForm


class BaseForm(FlaskForm):
    """Common base for all forms; keeps CSRF enabled and centralizes tweaks."""
