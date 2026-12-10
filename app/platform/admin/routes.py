"""
Platform admin console — routes.

Every route requires the ``platform_admin`` role. The console runs
without a resolved tenant (platform staff have ``tenant_id = NULL``);
the RLS policy grants cross-tenant visibility via the
``app.is_platform_admin`` flag (ADR-0018).

Impersonation is the one place the console gains a tenant context. While
impersonating, the flag is off and ``app.current_tenant`` is set to the
impersonated tenant — so the session sees exactly what that tenant sees.
See `docs/07_multi_tenancy.md` §3 and ADR-0017 §D5.

The yellow "Impersonating {tenant}" banner is rendered by
`layouts/base.html` (both tenant-side and admin-side). Its data comes
from the `impersonation_banner` Jinja global registered in
`app/__init__.py`.
"""

from __future__ import annotations

from flask import (
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import (
    ExitForm,
    ImpersonateForm,
    PlanChangeForm,
    PlatformUserForm,
    SuspendForm,
)
from .permissions import (
    PLATFORM_ADMIN,
    PLATFORM_IMPERSONATE,
    PLATFORM_TENANTS_READ,
    PLATFORM_TENANTS_WRITE,
    PLATFORM_USERS_READ,
    PLATFORM_USERS_WRITE,
)
from .services import admin_service, platform_user_service
from .services.admin_service import AdminServiceError
from .services.impersonation_service import (
    ImpersonationError,
    ImpersonationService,
)
from .services.platform_user_service import PlatformUserError

# ===========================================================================
# Landing
# ===========================================================================


@bp.route("/")
@login_required
@require_permission(PLATFORM_ADMIN)
def home():
    metrics = admin_service.platform_metrics()
    return render_template("admin/home.html", metrics=metrics)


# ===========================================================================
# Tenants
# ===========================================================================


@bp.route("/tenants/")
@login_required
@require_permission(PLATFORM_TENANTS_READ)
def tenants_list():
    status = request.args.get("status") or None
    edition = request.args.get("edition") or None
    plan_code = request.args.get("plan") or None
    q = request.args.get("q") or None

    summaries = admin_service.list_tenants(
        status=status,
        edition=edition,
        plan_code=plan_code,
        q=q,
    )

    return render_template(
        "admin/tenants/list.html",
        tenants=summaries,
        filters={
            "status": status,
            "edition": edition,
            "plan": plan_code,
            "q": q,
        },
    )


@bp.route("/tenants/<int:tenant_id>")
@login_required
@require_permission(PLATFORM_TENANTS_READ)
def tenant_detail(tenant_id: int):
    try:
        detail = admin_service.get_tenant_detail(tenant_id)
    except AdminServiceError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.tenants_list"))

    consented = ImpersonationService.tenant_consented(detail.tenant)

    return render_template(
        "admin/tenants/detail.html",
        detail=detail,
        consented=consented,
    )


@bp.route("/tenants/<int:tenant_id>/suspend", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def tenant_suspend(tenant_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        detail = admin_service.get_tenant_detail(tenant_id)
    except AdminServiceError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.tenants_list"))

    form = SuspendForm()
    if form.validate_on_submit():
        try:
            admin_service.suspend_tenant(tenant_id, form.reason.data, actor=current_user)
            from ...extensions import db

            db.session.commit()
        except AdminServiceError as exc:
            flash(exc.message, "danger")
            return render_template("admin/tenants/suspend.html", form=form, detail=detail)
        flash(f"Tenant {detail.tenant.slug} suspended.", "success")
        return redirect(url_for("platform_admin.tenant_detail", tenant_id=tenant_id))

    return render_template("admin/tenants/suspend.html", form=form, detail=detail)


@bp.route("/tenants/<int:tenant_id>/exit", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def tenant_exit(tenant_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        detail = admin_service.get_tenant_detail(tenant_id)
    except AdminServiceError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.tenants_list"))

    form = ExitForm()
    if form.validate_on_submit():
        try:
            admin_service.exit_tenant(tenant_id, form.reason.data, actor=current_user)
            from ...extensions import db

            db.session.commit()
        except AdminServiceError as exc:
            flash(exc.message, "danger")
            return render_template("admin/tenants/exit.html", form=form, detail=detail)
        flash(f"Tenant {detail.tenant.slug} marked as exited.", "warning")
        return redirect(url_for("platform_admin.tenant_detail", tenant_id=tenant_id))

    return render_template("admin/tenants/exit.html", form=form, detail=detail)


@bp.route("/tenants/<int:tenant_id>/plan", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_TENANTS_WRITE)
def tenant_change_plan(tenant_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        detail = admin_service.get_tenant_detail(tenant_id)
    except AdminServiceError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.tenants_list"))

    from ..plans.services.plan_service import PlanService

    form = PlanChangeForm()
    form.plan_code.choices = [
        (p.code, f"{p.name} ({p.monthly_price} {p.currency})") for p in PlanService.list_active()
    ]

    if form.validate_on_submit():
        try:
            admin_service.change_tenant_plan(
                tenant_id,
                form.plan_code.data,
                form.note.data or None,
                actor=current_user,
            )
            from ...extensions import db

            db.session.commit()
        except AdminServiceError as exc:
            flash(exc.message, "danger")
            return render_template(
                "admin/tenants/plan_change.html",
                form=form,
                detail=detail,
            )
        flash(
            f"Plan for {detail.tenant.slug} changed to {form.plan_code.data}.",
            "success",
        )
        return redirect(url_for("platform_admin.tenant_detail", tenant_id=tenant_id))

    # Pre-select the current plan on GET.
    if request.method == "GET" and detail.plan:
        form.plan_code.data = detail.plan.code

    return render_template("admin/tenants/plan_change.html", form=form, detail=detail)


# ===========================================================================
# Impersonation
# ===========================================================================


@bp.route("/impersonate/<int:tenant_id>", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_IMPERSONATE)
def impersonate_start(tenant_id: int):
    """Begin an impersonation session for a tenant.

    The tenant admin must have enabled support access in their profile.
    If not, the form is not shown.
    """
    from ...extensions import db
    from ...platform.tenants.models import Tenant

    tenant = db.session.get(Tenant, tenant_id)
    if tenant is None:
        flash("Tenant not found.", "danger")
        return redirect(url_for("platform_admin.tenants_list"))

    if ImpersonationService.is_impersonating():
        flash(
            "An impersonation session is already active. Exit it first.",
            "warning",
        )
        return redirect(url_for("platform_admin.impersonate_exit"))

    # Consent is required before the form is even shown.
    if not ImpersonationService.tenant_consented(tenant):
        return render_template("admin/impersonate/no_consent.html", tenant=tenant)

    form = ImpersonateForm()
    if form.validate_on_submit():
        try:
            ImpersonationService.start(
                platform_admin=current_user,
                tenant=tenant,
                reason=form.reason.data,
                ip=request.remote_addr or "",
                user_agent=request.headers.get("User-Agent", ""),
            )
        except ImpersonationError as exc:
            flash(exc.message, "danger")
            return render_template("admin/impersonate/start.html", form=form, tenant=tenant)

        # After `start`, the tenant context is active. Redirect to the
        # tenant's dashboard so the admin can act.
        flash(
            f"Impersonating {tenant.name}. Every action is audited.",
            "warning",
        )
        return redirect(url_for("dashboard.index"))

    return render_template("admin/impersonate/start.html", form=form, tenant=tenant)


@bp.route("/impersonate/exit", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_IMPERSONATE)
def impersonate_exit():
    """End the current impersonation session. Idempotent."""
    if not ImpersonationService.is_impersonating():
        flash("No impersonation session is active.", "info")
        return redirect(url_for("platform_admin.home"))

    ImpersonationService.stop(reason="manual")
    flash("Impersonation session ended.", "success")
    return redirect(url_for("platform_admin.home"))


# ===========================================================================
# Platform staff
# ===========================================================================


@bp.route("/users/")
@login_required
@require_permission(PLATFORM_USERS_READ)
def users_list():
    staff = platform_user_service.list_staff()
    return render_template("admin/users/list.html", staff=staff)


@bp.route("/users/new", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_USERS_WRITE)
def user_new():
    ImpersonationService.require_no_impersonation()

    form = PlatformUserForm(is_edit=False)
    if form.validate_on_submit():
        try:
            user = platform_user_service.create(
                full_name=form.full_name.data,
                username=form.username.data,
                email=form.email.data,
                password=form.password.data,
                active=form.active.data,
            )
        except PlatformUserError as exc:
            flash(exc.message, "danger")
            return render_template("admin/users/form.html", form=form, is_edit=False)

        flash(f"Created platform staff account {user.username}.", "success")
        return redirect(url_for("platform_admin.users_list"))

    return render_template("admin/users/form.html", form=form, is_edit=False)


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(PLATFORM_USERS_WRITE)
def user_edit(user_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        user = platform_user_service.get(user_id)
    except PlatformUserError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.users_list"))

    form = PlatformUserForm(is_edit=True, obj=user)
    if form.validate_on_submit():
        try:
            platform_user_service.update(
                user_id=user.id,
                full_name=form.full_name.data,
                email=form.email.data,
                password=form.password.data or None,
                active=form.active.data,
            )
        except PlatformUserError as exc:
            flash(exc.message, "danger")
            return render_template("admin/users/form.html", form=form, is_edit=True, user=user)
        flash(f"Updated {user.username}.", "success")
        return redirect(url_for("platform_admin.users_list"))

    return render_template("admin/users/form.html", form=form, is_edit=True, user=user)


@bp.route("/users/<int:user_id>/deactivate", methods=["POST"])
@login_required
@require_permission(PLATFORM_USERS_WRITE)
def user_deactivate(user_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        user = platform_user_service.deactivate(user_id, actor=current_user)
    except PlatformUserError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.users_list"))

    flash(f"Deactivated {user.username}.", "warning")
    return redirect(url_for("platform_admin.users_list"))


@bp.route("/users/<int:user_id>/reactivate", methods=["POST"])
@login_required
@require_permission(PLATFORM_USERS_WRITE)
def user_reactivate(user_id: int):
    ImpersonationService.require_no_impersonation()

    try:
        user = platform_user_service.reactivate(user_id)
    except PlatformUserError as exc:
        flash(exc.message, "danger")
        return redirect(url_for("platform_admin.users_list"))

    flash(f"Reactivated {user.username}.", "success")
    return redirect(url_for("platform_admin.users_list"))
