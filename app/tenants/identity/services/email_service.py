"""
Transactional email for the identity module.

Small, self-contained. Uses Flask-Mail. In development, when
``MAIL_SUPPRESS_SEND`` is true, the mail body is logged to stdout
instead of being sent so the developer can click the reset link
without an SMTP server.

Design rules:
  - Never raise on SMTP failure. Log and continue. A password reset
    request must not return a 500 because the SMTP relay was slow.
  - The recipient address is always taken from the ``User`` object;
    callers never pass a raw string. This prevents a bug in a caller
    from sending email to the wrong address.
  - Templates live in ``app/core/templates/emails/`` so they are
    shared across modules and cannot be shadowed by a blueprint.

See docs/18_blueprint_conventions.md §12 for service boundaries.
"""

import logging

from flask import current_app, render_template
from flask_mail import Message

from ....extensions import mail

log = logging.getLogger(__name__)


class EmailService:
    @staticmethod
    def send(user, subject: str, template: str, **context) -> None:
        """Render ``template`` (html + txt variants) and send to ``user``.

        ``template`` is a base name without extension, e.g.
        ``"password_reset"``. The service looks for
        ``emails/<template>.html`` and ``emails/<template>.txt``.

        Never raises. On failure, logs the error and returns.
        """
        recipient = getattr(user, "email", None)
        if not recipient:
            log.warning("EmailService.send: user has no email; skipping")
            return

        try:
            html_body = render_template(f"emails/{template}.html", user=user, **context)
            text_body = render_template(f"emails/{template}.txt", user=user, **context)
        except Exception:
            log.exception("EmailService: template render failed for %s", template)
            return

        msg = Message(
            subject=subject,
            recipients=[recipient],
            html=html_body,
            body=text_body,
        )

        # In dev/test, log the message instead of sending it. This is
        # the single place where a developer sees the reset link.
        if current_app.config.get("MAIL_SUPPRESS_SEND"):
            log.info(
                "EMAIL SUPPRESSED — to=%s subject=%r\n%s",
                recipient,
                subject,
                text_body,
            )
            return

        try:
            mail.send(msg)
        except Exception:
            # Log but never raise. The caller may be a route handler
            # and must always return the same neutral response to the
            # user, whether or not the send succeeded.
            log.exception("EmailService: send failed to %s", recipient)

    # ------------------------------------------------------------------
    # Convenience wrappers for common emails
    # ------------------------------------------------------------------

    @staticmethod
    def send_password_reset(user, reset_url: str, expires_at) -> None:
        """Send the password-reset email. ``expires_at`` is a datetime."""
        EmailService.send(
            user,
            subject="Reset your SACCO MIS password",
            template="password_reset",
            reset_url=reset_url,
            expires_at=expires_at,
        )
