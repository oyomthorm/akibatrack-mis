"""WTForms for the bank reconciliation UI (Phase 5 Part 2)."""

from decimal import Decimal

from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    IntegerField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional


class ImportForm(FlaskForm):
    """CSV upload + bank-account picker.

    Choices for `bank_account_id` are populated in the route — they
    depend on the current tenant, which the form doesn't know about.
    """

    file = FileField(
        "Statement CSV",
        validators=[FileRequired(), FileAllowed(["csv"], "CSV files only")],
    )
    bank_account_id = SelectField(
        "Bank account",
        coerce=int,
        validators=[DataRequired()],
    )


class ManualMatchForm(FlaskForm):
    """Manual match — the user types a journal-entry id.

    A proper dropdown of candidate entries lands in Part 5's UI
    polish. For Part 2 this proves the plumbing.
    """

    journal_entry_id = IntegerField(
        "Journal entry ID",
        validators=[DataRequired(), NumberRange(min=1)],
    )


# ---------------------------------------------------------------------------
# ADR-0045 Part 5 - bank account CRUD
# ---------------------------------------------------------------------------

#: Values permitted by ck_bank_accounts_type (0026).
ACCOUNT_TYPE_CHOICES = [
    ("current", "Current"),
    ("savings", "Savings"),
    ("fixed_deposit", "Fixed deposit"),
    ("loan", "Loan account"),
    ("momo", "Mobile money"),
]


class BankAccountForm(FlaskForm):
    """Create form for a bank account (ADR-0045 D4).

    `gl_code` is user-supplied, pre-populated by the route with the
    next available 10XX code. The edit route reuses this form but
    ignores `gl_code` (D9: GL is immutable after creation).
    """

    bank_name = StringField(
        "Bank name",
        validators=[DataRequired(), Length(max=120)],
    )
    branch_name = StringField(
        "Branch",
        validators=[Optional(), Length(max=120)],
    )
    account_name = StringField(
        "Account name (as on statements)",
        validators=[Optional(), Length(max=200)],
    )
    account_number = StringField(
        "Account number",
        validators=[DataRequired(), Length(max=40)],
    )
    account_type = SelectField(
        "Account type",
        choices=ACCOUNT_TYPE_CHOICES,
        default="current",
        validators=[DataRequired()],
    )
    currency = StringField(
        "Currency (ISO 4217)",
        default="UGX",
        validators=[DataRequired(), Length(min=3, max=3)],
    )
    gl_code = StringField(
        "GL code (asset account)",
        validators=[DataRequired(), Length(min=3, max=10)],
    )
    opening_balance = DecimalField(
        "Opening balance",
        default=Decimal("0.00"),
        places=2,
        validators=[Optional()],
    )
    opening_balance_date = DateField(
        "Opening balance date",
        validators=[Optional()],
    )
    notes = TextAreaField("Notes", validators=[Optional()])
    force_placeholder = BooleanField(
        'Allow placeholder values ("Bank - Main" / "TBD")',
        description=(
            "Only check this if you need to bootstrap a bank account "
            "before you have its real name and number."
        ),
    )
