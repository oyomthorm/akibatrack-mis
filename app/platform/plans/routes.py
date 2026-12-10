from flask import abort, flash, redirect, render_template, url_for
from flask_login import login_required

from ...core.security.rbac import require_permission
from ...extensions import db
from .blueprint import bp
from .forms import PlanFeatureForm, PlanForm
from .models import Plan
from .permissions import PLANS_READ, PLANS_WRITE
from .services.plan_service import PlanService, SubscriptionService


@bp.route("/")
@login_required
@require_permission(PLANS_READ)
def list_plans():
    plans = Plan.query.order_by(Plan.sort_order, Plan.monthly_price).all()
    counts = {p.id: SubscriptionService.subscriber_count(p.id) for p in plans}
    return render_template("plans/list.html", plans=plans, counts=counts)


@bp.route("/new", methods=["GET", "POST"])
@login_required
@require_permission(PLANS_WRITE)
def create_plan():
    form = PlanForm()
    if form.validate_on_submit():
        data = form.data
        for k in ("submit", "csrf_token"):
            data.pop(k, None)
        plan = PlanService.create_plan(data)
        flash(f"Plan '{plan.name}' created.", "success")
        return redirect(url_for("plans.view_plan", plan_id=plan.id))
    return render_template("plans/form.html", form=form, plan=None)


@bp.route("/<int:plan_id>")
@login_required
@require_permission(PLANS_READ)
def view_plan(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    form = PlanFeatureForm()
    counts = SubscriptionService.subscriber_count(plan.id)
    return render_template("plans/detail.html", plan=plan, form=form, subscribers=counts)


@bp.route("/<int:plan_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(PLANS_WRITE)
def edit_plan(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    form = PlanForm(obj=plan)
    if form.validate_on_submit():
        data = form.data
        for k in ("submit", "csrf_token"):
            data.pop(k, None)
        PlanService.update_plan(plan, data)
        flash("Plan updated.", "success")
        return redirect(url_for("plans.view_plan", plan_id=plan.id))
    return render_template("plans/form.html", form=form, plan=plan)


@bp.route("/<int:plan_id>/features", methods=["POST"])
@login_required
@require_permission(PLANS_WRITE)
def add_feature(plan_id):
    plan = db.session.get(Plan, plan_id) or abort(404)
    form = PlanFeatureForm()
    if form.validate_on_submit():
        data = form.data
        for k in ("submit", "csrf_token"):
            data.pop(k, None)
        PlanService.add_feature(plan, data)
        flash(f"Feature '{data['code']}' added.", "success")
    else:
        flash("Invalid feature.", "danger")
    return redirect(url_for("plans.view_plan", plan_id=plan.id))


@bp.route("/<int:plan_id>/features/<feature_code>/delete", methods=["POST"])
@login_required
@require_permission(PLANS_WRITE)
def remove_feature(plan_id, feature_code):
    plan = db.session.get(Plan, plan_id) or abort(404)
    if PlanService.remove_feature(plan, feature_code):
        flash(f"Feature '{feature_code}' removed.", "info")
    else:
        flash("Feature not found.", "warning")
    return redirect(url_for("plans.view_plan", plan_id=plan.id))
