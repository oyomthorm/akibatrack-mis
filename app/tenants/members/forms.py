"""WTForms for the Members module.

Part 2 provides ``MemberForm`` (create + edit). Parts 3–6 add KYC,
kin, beneficiaries, and document forms.
"""

from __future__ import annotations

from datetime import date

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    SelectField,
    StringField,
    SubmitField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

GENDER_CHOICES = [
    ("male", "Male"),
    ("female", "Female"),
    ("other", "Other"),
    ("undisclosed", "Prefer not to say"),
]


class MemberForm(FlaskForm):
    """Create or edit a member.

    Part 2 collects the phone as plaintext; the service encrypts it
    before persisting. NIN is optional and, if provided, is checked
    for format by ``KycService`` (ADR-0021 §D2, L1 only).
    """

    first_name = StringField(
        "First name",
        validators=[DataRequired(), Length(min=1, max=60)],
    )
    middle_name = StringField(
        "Middle name",
        validators=[Optional(), Length(max=60)],
    )
    last_name = StringField(
        "Last name",
        validators=[DataRequired(), Length(min=1, max=60)],
    )

    date_of_birth = DateField(
        "Date of birth",
        validators=[DataRequired()],
    )
    gender = SelectField(
        "Gender",
        choices=GENDER_CHOICES,
        validators=[DataRequired()],
    )

    phone = StringField(
        "Phone",
        validators=[DataRequired(), Length(min=7, max=20)],
        description=("Ugandan number, e.g. 0772 123 456 or +256772123456"),
    )
    email = StringField(
        "Email",
        validators=[Optional(), Email(), Length(max=120)],
    )
    address = StringField(
        "Address",
        validators=[Optional(), Length(max=200)],
    )
    nin = StringField(
        "NIN",
        validators=[Optional(), Length(min=14, max=14)],
        description=("Optional. Uganda National Identification Number, " "14 characters."),
    )

    submit = SubmitField("Save")

    # ------------------------------------------------------------------
    # Custom validators
    # ------------------------------------------------------------------

    def validate_date_of_birth(self, field):
        if field.data is None:
            return
        today = date.today()
        if field.data > today:
            raise ValidationError("Date of birth cannot be in the future.")
        if today.year - field.data.year > 120:
            raise ValidationError("Date of birth seems too far in the past.")

    def validate_nin(self, field):
        if not field.data:
            return
        from app.tenants.members.services.kyc_service import KycService

        ok, _reason = KycService.verify_nin(field.data)
        if not ok:
            raise ValidationError(
                "This does not look like a valid Uganda NIN. "
                "A NIN is 14 characters, starting with CM or CF."
            )

    def validate_nin(self, field):
        if not field.data:
            return
        from app.tenants.members.services.kyc_service import KycService

        ok, _reason = KycService.verify_nin(field.data)
        if not ok:
            raise ValidationError(
                "This does not look like a valid Uganda NIN. "
                "A NIN is 14 characters, starting with CM or CF."
            )

    def validate_phone(self, field):
        if not field.data:
            return
        from app.tenants.members.services.kyc_service import KycService

        ok, _reason = KycService.verify_phone(field.data)
        if not ok:
            raise ValidationError(
                "Phone must be a Uganda number, e.g. " "0772 123 456 or +256772123456."
            )


from app.tenants.members.models import MEMBER_STATUSES


class StatusChangeForm(FlaskForm):
    """Change a member's status (ADR-0023).

    The ``status`` choices are overridden per request by the route
    to the set of permitted transitions from the member's current
    status. The default list is a fallback.
    """

    status = SelectField(
        "New status",
        choices=[(s, s.replace("_", " ").title()) for s in MEMBER_STATUSES],
        validators=[DataRequired()],
    )
    reason = StringField(
        "Reason",
        validators=[Optional(), Length(max=200)],
        description=("Required for suspend, exit, and reinstate."),
    )
    submit = SubmitField("Change status")


class NextOfKinForm(FlaskForm):
    """Add or edit a next of kin (ADR-0023)."""

    full_name = StringField(
        "Full name",
        validators=[DataRequired(), Length(min=1, max=120)],
    )
    relationship = StringField(
        "Relationship",
        validators=[DataRequired(), Length(min=1, max=40)],
    )
    phone = StringField(
        "Phone",
        validators=[Optional(), Length(max=20)],
    )
    address = StringField(
        "Address",
        validators=[Optional(), Length(max=200)],
    )
    is_primary = BooleanField("Primary contact")
    submit = SubmitField("Save")


class BeneficiaryForm(FlaskForm):
    """Add or edit a beneficiary (ADR-0023)."""

    full_name = StringField(
        "Full name",
        validators=[DataRequired(), Length(min=1, max=120)],
    )
    relationship = StringField(
        "Relationship",
        validators=[DataRequired(), Length(min=1, max=40)],
    )
    phone = StringField(
        "Phone",
        validators=[Optional(), Length(max=20)],
    )
    share_percent = DecimalField(
        "Share (%)",
        places=2,
        validators=[
            DataRequired(),
            NumberRange(min=0.01, max=100),
        ],
        description="The share must add up to 100% across all " "beneficiaries.",
    )
    submit = SubmitField("Save")


from flask_wtf.file import FileAllowed, FileField, FileRequired


class ImportUploadForm(FlaskForm):
    """Upload an .xlsx file for bulk import."""

    file = FileField(
        "Excel file",
        validators=[
            FileRequired(),
            FileAllowed(["xlsx"], "Only .xlsx files are accepted."),
        ],
    )
    submit = SubmitField("Upload")
