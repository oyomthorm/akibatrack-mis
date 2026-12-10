"""
Identity routes — login, 2FA, logout, profile, password reset.

The login view serves two kinds of users:

  - Tenant users, resolved by the subdomain or custom domain. Their
    login URL is `<slug>.domain/auth/login`. Tenant is required.
  - Platform admins, resolved by the bare domain (no subdomain). Their
    login URL is `domain/auth/login`. Tenant is not applicable; their
    `tenant_id` is `NULL`.

The same form, the same credentials check, and the same session
management apply. The only difference is the post-login redirect:
tenant users go to the dashboard, platform admins go to the console.
"""

import base64
import io

import qrcode
from flask import (
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    current_user,
    login_required,
    login_user,
    logout_user,
)

from ...core.security.session_guard import invalidate_all_sessions_for_user
from ...core.security.tokens import revoke_all
from ...core.tenancy.context import get_tenant
from ...extensions import db, limiter
from .blueprint import bp
from .forms import (
    ChangePasswordForm,
    ForgotPasswordForm,
    LoginForm,
    RecoveryCodeForm,
    ResetPasswordForm,
    TwoFactorDisableForm,
    TwoFactorEnrollForm,
    TwoFactorForm,
)
from .models import User
from .services.auth_service import AuthService
from .services.email_service import EmailService
from .services.password_reset_service import PasswordResetService
from .services.recovery_code_service import RecoveryCodeService
from .services.totp_service import TotpService

PRIVILEGED_ROLES = {"tenant_admin", "manager", "accountant", "platform_admin"}


# ===========================================================================
# Internal helpers
# ===========================================================================


def _load_user_for_2fa(user_id):
    """Load a user by id, bypassing the tenant RLS filter.

    The 2FA flow runs after a successful password check, at which
    point the user id is known to be legitimate. It then needs to
    read the user's ``totp_secret``.

    A platform admin has ``tenant_id = NULL``. The ``users`` RLS
    policy does not expose null-tenant rows to a tenant-scoped
    session, so a plain ``db.session.get`` returns ``None`` and the
    route silently redirects back to login. This helper reads with
    ``include_all_tenants=True`` for exactly that case.

    Not a general-purpose lookup. Tenant data reads must go through
    the ORM's normal filter.
    """
    from sqlalchemy import select

    stmt = select(User).where(User.id == user_id).execution_options(include_all_tenants=True)
    return db.session.execute(stmt).scalar_one_or_none()


# ===========================================================================
# Login
# ===========================================================================


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        role = getattr(current_user, "role", None)
        role_name = getattr(role, "name", None) if role else None
        if role_name == "platform_admin":
            return redirect(url_for("platform_admin.home"))
        if role_name.startswith("group_"):
            return redirect(url_for("group.dashboard"))
        return redirect(url_for("dashboard.index"))

    tenant = get_tenant()

    form = LoginForm()
    if form.validate_on_submit():
        tenant_id = tenant.id if tenant else None

        user, status, cached = AuthService.authenticate(
            username=form.username.data.strip(),
            password=form.password.data,
            tenant_id=tenant_id,
            ip=request.remote_addr or "",
        )
        if status == "ok":
            user_id, role_name, totp_secret = cached

            # A tenant user MUST have a tenant context.
            if tenant is None and role_name != "platform_admin":
                flash("Invalid credentials.", "danger")
                return render_template(
                    "identity/login.html",
                    form=form,
                    no_tenant=True,
                )

            # Privileged roles: require 2FA.
            if role_name in PRIVILEGED_ROLES:
                if totp_secret:
                    # Already enrolled — go to verification.
                    session["pending_2fa_user"] = user_id
                    return redirect(url_for("identity.two_factor"))

                if current_app.config.get("ENFORCE_2FA_FOR_PRIVILEGED", True):
                    # Not enrolled and enforcement is on — force
                    # enrolment before login completes.
                    session["pending_2fa_user"] = user_id
                    session["pending_2fa_enroll"] = True
                    return redirect(url_for("identity.two_factor_required"))
                # Enforcement is off (e.g. tests) — fall through and
                # log the user in without 2FA.

            # Restore cached identity attributes so Flask-Login doesn't
            # trigger a refresh after the commit inside `authenticate`.
            user.id = user_id
            user.active = True
            user.deleted_at = None

            login_user(user, remember=form.remember.data)

            # Snapshot the token version into the session so the
            # user_loader can reject cookies whose version is stale
            # (session invalidation on password change — see
            # core/security/session_guard.py and _load_user in
            # create_app).
            session["_tv"] = user.token_version or 0

            if role_name == "platform_admin":
                return redirect(url_for("platform_admin.home"))
            if role_name.startswith("group_"):
                return redirect(url_for("group.dashboard"))
            return redirect(url_for("dashboard.index"))

        if status == "locked":
            flash("Account temporarily locked. Try again later.", "danger")
        else:
            flash("Invalid credentials.", "danger")

    return render_template(
        "identity/login.html",
        form=form,
        no_tenant=(tenant is None),
    )


# ===========================================================================
# 2FA verification (existing)
# ===========================================================================


@bp.route("/2fa", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def two_factor():
    uid = session.get("pending_2fa_user")
    if not uid:
        return redirect(url_for("identity.login"))
    user = _load_user_for_2fa(uid)
    if not user:
        return redirect(url_for("identity.login"))

    form = TwoFactorForm()
    if form.validate_on_submit():
        if TotpService.verify(user.totp_secret, form.code.data):
            session.pop("pending_2fa_user", None)
            login_user(user)
            session["_tv"] = user.token_version or 0
            role_name = user.role.name if user.role else None
            if role_name == "platform_admin":
                return redirect(url_for("platform_admin.home"))
            if role_name.startswith("group_"):
                return redirect(url_for("group.dashboard"))
            return redirect(url_for("dashboard.index"))
        flash("Invalid code.", "danger")
    return render_template("identity/two_factor.html", form=form)


@bp.route("/2fa/setup")
@login_required
def two_factor_setup():
    """Legacy setup page for voluntary 2FA enrolment."""
    tenant = get_tenant()
    issuer = tenant.name if tenant else "SACCO MIS"
    if not current_user.totp_secret:
        current_user.totp_secret = TotpService.generate_secret()
        db.session.commit()

    uri = TotpService.provisioning_uri(current_user.totp_secret, current_user.email, issuer)
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_b64 = base64.b64encode(buf.getvalue()).decode()
    return render_template(
        "identity/two_factor_setup.html",
        qr=qr_b64,
        secret=current_user.totp_secret,
    )


# ===========================================================================
# 2FA enrolment
# ===========================================================================


@bp.route("/2fa/required")
def two_factor_required():
    """Page shown to a privileged user with no TOTP secret."""
    uid = session.get("pending_2fa_user")
    if not uid:
        return redirect(url_for("identity.login"))
    user = _load_user_for_2fa(uid)
    if not user:
        session.pop("pending_2fa_user", None)
        return redirect(url_for("identity.login"))

    if user.totp_secret:
        session.pop("pending_2fa_enroll", None)
        return redirect(url_for("identity.two_factor"))

    return render_template("identity/two_factor_required.html", user=user)


@bp.route("/2fa/enroll", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def two_factor_enroll():
    """Enrol a privileged user in TOTP 2FA."""
    uid = session.get("pending_2fa_user")
    if not uid:
        return redirect(url_for("identity.login"))
    user = _load_user_for_2fa(uid)
    if not user:
        session.pop("pending_2fa_user", None)
        return redirect(url_for("identity.login"))

    tenant = get_tenant()
    issuer = tenant.name if tenant else "SACCO MIS"

    secret = session.get("pending_2fa_secret")
    if not secret:
        secret = TotpService.generate_secret()
        session["pending_2fa_secret"] = secret

    uri = TotpService.provisioning_uri(secret, user.email, issuer)

    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_b64 = base64.b64encode(buf.getvalue()).decode()

    form = TwoFactorEnrollForm()
    if form.validate_on_submit():
        if TotpService.verify(secret, form.code.data):
            user.totp_secret = secret
            db.session.commit()
            session.pop("pending_2fa_secret", None)
            session.pop("pending_2fa_enroll", None)

            plaintext = RecoveryCodeService.generate(user)
            session["recovery_codes_once"] = plaintext

            session.pop("pending_2fa_user", None)
            login_user(user)
            session["_tv"] = user.token_version or 0
            return redirect(url_for("identity.two_factor_recovery_codes"))
        else:
            flash("Invalid code. Try again.", "danger")

    return render_template(
        "identity/two_factor_enroll.html",
        form=form,
        qr=qr_b64,
        secret=secret,
    )


@bp.route("/2fa/recovery-codes")
@login_required
def two_factor_recovery_codes():
    """One-time display of recovery codes just issued."""
    codes = session.pop("recovery_codes_once", None)
    if not codes:
        return redirect(url_for("identity.profile"))
    return render_template("identity/recovery_codes.html", codes=codes)


@bp.route("/2fa/regenerate-codes", methods=["POST"])
@login_required
def two_factor_regenerate_codes():
    """Rotate recovery codes."""
    if not current_user.totp_secret:
        flash("Enable 2FA first.", "warning")
        return redirect(url_for("identity.profile"))

    plaintext = RecoveryCodeService.generate(current_user)
    session["recovery_codes_once"] = plaintext
    flash("New recovery codes issued. Old codes are now invalid.", "info")
    return redirect(url_for("identity.two_factor_recovery_codes"))


@bp.route("/2fa/disable", methods=["GET", "POST"])
@login_required
def two_factor_disable():
    """Disable 2FA. Requires the account password."""
    form = TwoFactorDisableForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.password.data):
            flash("Password is incorrect.", "danger")
        else:
            current_user.totp_secret = None
            db.session.commit()
            RecoveryCodeService.revoke_all(current_user)
            flash("Two-factor authentication disabled.", "info")
            return redirect(url_for("identity.profile"))

    return render_template("identity/two_factor_disable.html", form=form)


# ===========================================================================
# Recovery code entry at login
# ===========================================================================


@bp.route("/2fa/recovery", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def two_factor_recovery():
    """Enter a recovery code instead of a TOTP code at login."""
    uid = session.get("pending_2fa_user")
    if not uid:
        return redirect(url_for("identity.login"))
    user = _load_user_for_2fa(uid)
    if not user:
        session.pop("pending_2fa_user", None)
        return redirect(url_for("identity.login"))

    form = RecoveryCodeForm()
    if form.validate_on_submit():
        if RecoveryCodeService.verify(user, form.code.data):
            session.pop("pending_2fa_user", None)
            login_user(user)
            session["_tv"] = user.token_version or 0
            role_name = user.role.name if user.role else None
            if role_name == "platform_admin":
                return redirect(url_for("platform_admin.home"))
            if role_name.startswith("group_"):
                return redirect(url_for("group.dashboard"))
            return redirect(url_for("dashboard.index"))
        flash("Invalid or already-used recovery code.", "danger")

    return render_template("identity/two_factor_recovery.html", form=form)


# ===========================================================================
# Logout
# ===========================================================================


@bp.route("/logout")
@login_required
def logout():
    try:
        from ...platform.admin.services.impersonation_service import (
            ImpersonationService,
        )

        if ImpersonationService.is_impersonating():
            ImpersonationService.stop(reason="logout")
    except Exception:
        pass

    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("identity.login"))


@bp.route("/logout-all", methods=["POST"])
@login_required
def logout_all():
    revoke_all(current_user)
    logout_user()
    flash("All sessions revoked.", "info")
    return redirect(url_for("identity.login"))


# ===========================================================================
# Profile / password
# ===========================================================================


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current.data):
            flash("Current password is incorrect.", "danger")
        else:
            current_user.set_password(form.new.data)
            # Invalidate every existing session for this user, including
            # any other browser or device. Bumps token_version (JWT
            # path) and deletes user_sessions rows (Flask-Login path
            # via the _tv check in _load_user).
            invalidate_all_sessions_for_user(current_user.id)
            db.session.commit()
            flash("Password updated. Please sign in again.", "success")
            return redirect(url_for("identity.logout"))

    recovery_codes_remaining = (
        RecoveryCodeService.remaining(current_user) if current_user.totp_secret else None
    )

    return render_template(
        "identity/profile.html",
        form=form,
        recovery_codes_remaining=recovery_codes_remaining,
    )


# ===========================================================================
# Password reset
# ===========================================================================


@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        tenant = get_tenant()
        tenant_id = tenant.id if tenant else None

        result = PasswordResetService.request(email=form.email.data, tenant_id=tenant_id)

        if result is not None:
            token, user, expires_at = result
            reset_url = url_for(
                "identity.reset_password",
                token=token,
                _external=True,
            )
            EmailService.send_password_reset(user, reset_url, expires_at)

        flash(
            "If that address is registered, a reset link has been sent. "
            "Check your inbox (and spam folder).",
            "info",
        )
        return redirect(url_for("identity.login"))

    return render_template("identity/forgot_password.html", form=form)


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def reset_password(token):
    tenant = get_tenant()
    tenant_id = tenant.id if tenant else None

    pending = PasswordResetService.validate(token, tenant_id)
    if pending is None:
        flash(
            "This reset link is invalid or has expired. " "Please request a new one.",
            "danger",
        )
        return redirect(url_for("identity.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user = PasswordResetService.consume(
            token=token,
            new_password=form.new.data,
            tenant_id=tenant_id,
        )
        if user is None:
            flash(
                "Password reset failed. Please request a new link.",
                "danger",
            )
            return redirect(url_for("identity.forgot_password"))

        # Invalidate every existing session for the user whose password
        # was just reset. Kills the attacker's stolen session along
        # with every legitimate one.
        invalidate_all_sessions_for_user(user.id)
        db.session.commit()

        flash(
            "Password updated. Please sign in with your new password.",
            "success",
        )
        return redirect(url_for("identity.login"))

    return render_template("identity/reset_password.html", form=form)
