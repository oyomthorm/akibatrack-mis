from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(3, 60)])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Sign in")


class TwoFactorForm(FlaskForm):
    code = StringField("6-digit code", validators=[DataRequired(), Length(6, 6)])
    submit = SubmitField("Verify")


class ChangePasswordForm(FlaskForm):
    current = PasswordField("Current password", validators=[DataRequired()])
    new = PasswordField("New password", validators=[DataRequired(), Length(8, 128)])
    confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new", message="Passwords must match")],
    )
    submit = SubmitField("Update password")


class ForgotPasswordForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Length(5, 120)])
    submit = SubmitField("Send reset link")


class ResetPasswordForm(FlaskForm):
    new = PasswordField("New password", validators=[DataRequired(), Length(8, 128)])
    confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new", message="Passwords must match")],
    )
    submit = SubmitField("Set new password")


class TwoFactorEnrollForm(FlaskForm):
    """Verify the first TOTP code during enrolment."""

    code = StringField("6-digit code", validators=[DataRequired(), Length(6, 6)])
    submit = SubmitField("Verify and enable 2FA")


class RecoveryCodeForm(FlaskForm):
    """Enter a recovery code instead of a TOTP code."""

    code = StringField(
        "Recovery code",
        validators=[DataRequired(), Length(10, 15)],
    )
    submit = SubmitField("Use recovery code")


class TwoFactorDisableForm(FlaskForm):
    """Disable 2FA. Requires the account password."""

    password = PasswordField("Confirm password", validators=[DataRequired()])
    submit = SubmitField("Disable 2FA")
