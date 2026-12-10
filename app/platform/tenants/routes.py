"""
Platform tenants routes.

Public (no login, no tenant):
  GET  /platform/tenants/signup
  POST /platform/tenants/signup
  GET  /platform/tenants/signup/verify/<token>
  GET  /platform/tenants/signup/verify-sent
  GET  /platform/tenants/signup/check-slug
  GET  /platform/tenants/signup/resend
  POST /platform/tenants/signup/resend

Platform admin (login + platform.* permission):
  GET  /platform/tenants/
  GET  /platform/tenants/new
  POST /platform/tenants/new
  GET  /platform/tenants/<id>
  GET  /platform/tenants/<id>/suspend
  POST /platform/tenants/<id>/suspend
  GET  /platform/tenants/<id>/resume
  POST /platform/tenants/<id>/resume
"""

from flask import (
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from ...core.security.limiter import limiter
from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import (
    TenantCreateForm,
    TenantResumeForm,
    TenantSignupForm,
    TenantSuspendForm,
)
from .models import Tenant
from .permissions import (
    PLATFORM_TENANTS_READ,
    PLATFORM_TENANTS_WRITE,
)
from .services.provisioning_service import ProvisioningService
from .services.signup_service import SignupService, SignupServiceError
from .services.tenant_service import TenantService

# ---------------------------------------------------------------------------
# Public signup
# ---------------------------------------------------------------------------


@bp.route("/signup", methods=["GET", "POST"])
@limiter.limit("10/hour", methods=["POST"])
def signup():
    """
    Public tenant signup.

    No login. No tenant context. The request body is validated by
    WTForms; anti-bot is handled by Cloudflare Turnstile at the edge.
    """
    form = TenantSignupForm()

    if form.validate_on_submit():
        try:
            signup_row = SignupService.reserve(
                form=form,
                ip=request.remote_addr or "",
                user_agent=request.headers.get("User-Agent", ""),
            )
            return redirect(
                url_for(
                    "platform_tenants.signup_verify_sent",
                    email=signup_row.admin_email,
                )
            )
        except SignupServiceError as e:
            current_app.logger.warning(
                "signup reserve failed: code=%s msg=%s",
                e.code,
                e.message,
            )
            flash(e.message, "danger")
        except Exception as e:
            current_app.logger.exception(
                "signup reserve crashed: %s",
                e,
            )
            flash("Something went wrong. Please try again.", "danger")

    return render_template(
        "tenants/signup.html",
        form=form,
    )


@bp.route("/signup/verify/<token>")
def signup_verify(token):
    """Verify a signup token and provision the tenant. Public."""
    try:
        tenant = SignupService.verify(token)
    except SignupServiceError as e:
        current_app.logger.warning(
            "signup verify failed: code=%s msg=%s",
            e.code,
            e.message,
        )
        return render_template(
            "tenants/signup_verify.html",
            success=False,
            error=e.message,
            error_code=e.code,
        )
    except Exception as e:
        current_app.logger.exception(
            "signup verify crashed: %s",
            e,
        )
        return render_template(
            "tenants/signup_verify.html",
            success=False,
            error="Verification failed. Please contact support.",
            error_code="crashed",
        )

    base_domain = request.host.split(":")[0]
    login_url = f"{request.scheme}://{tenant.slug}.{base_domain}/auth/login"
    return render_template(
        "tenants/signup_verify.html",
        success=True,
        tenant=tenant,
        login_url=login_url,
    )


@bp.route("/signup/verify-sent")
def signup_verify_sent():
    """Show 'check your email' page."""
    email = request.args.get("email", "")
    return render_template(
        "tenants/signup_verify.html",
        success=None,
        email=email,
    )


@bp.route("/signup/resend", methods=["GET", "POST"])
@limiter.limit("5/hour", methods=["POST"])
def signup_resend():
    """Request a fresh verification email (enumeration-safe)."""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        try:
            SignupService.resend(email)
        except Exception as e:
            current_app.logger.exception(
                "signup resend crashed for %s: %s",
                email,
                e,
            )
        flash(
            "If that email has a pending signup, a new link is on the way.",
            "info",
        )
        return redirect(url_for("platform_tenants.signup_resend"))
    return render_template("tenants/signup_resend.html")


@bp.route("/signup/check-slug")
@limiter.limit("60/hour")
def signup_check_slug():
    """Live slug availability check (AJAX)."""
    slug = (request.args.get("slug") or "").strip().lower()
    if not slug:
        return jsonify({"available": False, "reason": "empty"})
    if len(slug) < 3 or len(slug) > 40:
        return jsonify({"available": False, "reason": "length"})

    import re

    if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", slug):
        return jsonify({"available": False, "reason": "format"})

    reserved = {
        "www",
        "api",
        "app",
        "platform",
        "status",
        "admin",
        "mail",
        "smtp",
        "static",
        "cdn",
    }
    if slug in reserved:
        return jsonify({"available": False, "reason": "reserved"})

    if Tenant.query.filter_by(slug=slug).first():
        return jsonify({"available": False, "reason": "taken"})

    return jsonify({"available": True})


# ---------------------------------------------------------------------------
# Platform admin
# ---------------------------------------------------------------------------


@bp.route("/")
@login_required
@require_permission(PLATFORM_TENANTS_READ)
def list_tenants():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    query = Tenant.query
    if q:
        like = f"%{q}%"
        query = query.filter((Tenant.name.ilike(like)) | (Tenant.slug.ilike(like)))
    if status:
        query = query.filter_by(status=status)
    tenants = query.order_by(Tenant.id.desc()).limit(200).all()
    return render_template(
        "tenants/list.html",
        tenants=tenants,
        q=q,
        status=status,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def new_tenant():
    """Create a tenant directly, without the public signup flow.

    Platform-admin only. Bypasses email verification and the
    pending-signup reservation table; the admin is trusted and the
    provisioning is synchronous. The public signup flow
    (`SignupService`) remains the correct path for self-service.

    Delegates to `ProvisioningService.create()`, which wraps
    `core.tenancy.provisioning.provision_tenant()`. That function
    raises `ValueError` on duplicate slug; we surface that as a
    flash message.
    """
    form = TenantCreateForm()
    if form.validate_on_submit():
        try:
            tenant, admin = ProvisioningService.create(
                slug=form.slug.data,
                name=form.organization_name.data,
                edition=form.edition.data,
                admin_email=form.admin_email.data,
                admin_password=form.admin_password.data,
                plan=form.plan_code.data,
                legal_name=form.legal_name.data or None,
                umra_license_no=form.umra_license_no.data or None,
                tin=form.tin.data or None,
                primary_domain=form.primary_domain.data or None,
            )
            flash(
                f"Tenant '{tenant.slug}' created. " f"Admin: {admin.username} <{admin.email}>.",
                "success",
            )
            return redirect(
                url_for(
                    "platform_tenants.view_tenant",
                    tenant_id=tenant.id,
                )
            )
        except ValueError as e:
            flash(str(e), "danger")
        except Exception:
            current_app.logger.exception(
                "tenant create failed for slug=%s",
                form.slug.data,
            )
            flash("Something went wrong. Please try again.", "danger")

    return render_template("tenants/create.html", form=form)


@bp.route("/<int:tenant_id>")
@login_required
@require_permission(PLATFORM_TENANTS_READ)
def view_tenant(tenant_id):
    tenant = Tenant.query.get_or_404(tenant_id)
    return render_template("tenants/detail.html", tenant=tenant)


@bp.route("/<int:tenant_id>/suspend", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def suspend_tenant(tenant_id):
    tenant = Tenant.query.get_or_404(tenant_id)
    form = TenantSuspendForm()
    if form.validate_on_submit():
        TenantService.suspend(
            tenant,
            reason=form.reason.data,
            notify=form.notify_admin.data,
            by=current_user.id,
        )
        flash(f"Tenant '{tenant.slug}' suspended.", "warning")
        return redirect(
            url_for(
                "platform_tenants.view_tenant",
                tenant_id=tenant.id,
            )
        )
    return render_template(
        "tenants/suspend.html",
        form=form,
        tenant=tenant,
    )


@bp.route("/<int:tenant_id>/resume", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def resume_tenant(tenant_id):
    tenant = Tenant.query.get_or_404(tenant_id)
    form = TenantResumeForm()
    if form.validate_on_submit():
        TenantService.activate(
            tenant,
            reason=form.reason.data,
            notify=form.notify_admin.data,
            by=current_user.id,
        )
        flash(f"Tenant '{tenant.slug}' resumed.", "success")
        return redirect(
            url_for(
                "platform_tenants.view_tenant",
                tenant_id=tenant.id,
            )
        )
    return render_template(
        "tenants/resume.html",
        form=form,
        tenant=tenant,
    )
