from flask import redirect, render_template, url_for
from flask_login import current_user, login_required

from app.core.security.rbac import has_permission

from .blueprint import bp
from .services.sacco_dashboard_service import SaccoDashboardService


@bp.route("/")
@login_required
def index():
    # Group-edition users landing on / (bookmark, back button, external
    # link) must not see the empty SACCO shell. Mirrors the login-time
    # redirect in identity.routes.login.
    role = getattr(current_user, "role", None)
    role_name = getattr(role, "name", None) if role else None
    if role_name and role_name.startswith("group_"):
        return redirect(url_for("group.dashboard"))

    # Phase 13a F1/F2 hotfix (s54 audit, docs/phase13_gating_audit.md):
    # gate SACCO-wide KPI totals on report.view. Teller / loan_officer /
    # member land here post-login but must not see total_savings,
    # loans_outstanding, cash_on_hand, or member_count. Passing
    # kpis=None keeps index.html's {% if kpis %} block empty, so we
    # skip all four aggregate queries for unauthorized callers.
    if has_permission(current_user, "report.view"):
        data = SaccoDashboardService.summary()
    else:
        data = {"kpis": None}
    return render_template("dashboard/index.html", **data)
