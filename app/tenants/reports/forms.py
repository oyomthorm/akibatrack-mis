"""Forms for report period selection.

Used by the three statement routes. Defined here so the route modules
can import from a stable location.
"""

from __future__ import annotations

from datetime import date

from flask_wtf import FlaskForm
from wtforms import DateField
from wtforms.validators import DataRequired, ValidationError

from .services.period import ReportPeriod


class ReportPeriodForm(FlaskForm):
    start = DateField("From", validators=[DataRequired()])
    end = DateField("To", validators=[DataRequired()])

    def validate_end(self, field):
        if self.start.data and field.data and field.data < self.start.data:
            raise ValidationError("End date must be on or after start date.")

    def to_period(self) -> ReportPeriod:
        return ReportPeriod(start=self.start.data, end=self.end.data)


class ReportAsOfForm(FlaskForm):
    as_of = DateField("As of", validators=[DataRequired()])

    def default(self) -> date:
        return self.as_of.data or date.today()
