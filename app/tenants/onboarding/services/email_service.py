"""
Verification email dispatch.

In dev, prints the verification link to the console. In staging and
production, sends via the configured mail provider.

This is intentionally thin. A richer templated email system arrives in
Phase 7 (notifications). For now, a plain-text email is sufficient.
"""

from flask import current_app, url_for


class VerificationEmailService:
    @staticmethod
    def send(signup, plaintext_token: str) -> None:
        """Send (or log) the verification link for a signup."""
        try:
            link = url_for(
                "onboarding.verify",
                token=plaintext_token,
                _external=True,
            )
        except Exception:
            # url_for with _external can fail outside a request context.
            link = f"/signup/verify/{plaintext_token}"

        if (
            current_app.config.get("MAIL_SUPPRESS_SEND")
            or current_app.config.get("FLASK_ENV") == "dev"
        ):
            current_app.logger.info(
                "[SIGNUP-EMAIL-DEV] to=%s subject=Verify your SACCO MIS " "account link=%s",
                signup.admin_email,
                link,
            )
            return

        from flask_mail import Message

        from ....extensions import mail  # lazy import

        msg = Message(
            subject="Verify your SACCO MIS account",
            recipients=[signup.admin_email],
            body=(
                f"Hello {signup.admin_full_name},\n\n"
                f"Please confirm your email address to finish creating "
                f"your SACCO MIS account for {signup.organization_name}.\n\n"
                f"Click this link within 24 hours:\n{link}\n\n"
                f"If you did not request this, you can ignore this email.\n\n"
                f"— SACCO MIS"
            ),
        )
        try:
            mail.send(msg)
            current_app.logger.info("Signup verification email sent to %s", signup.admin_email)
        except Exception:
            current_app.logger.exception(
                "Failed to send verification email to %s", signup.admin_email
            )
            # Not fatal — the user can request a resend.
