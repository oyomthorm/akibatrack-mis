"""Fund routes — part of the group blueprint."""

from flask import abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from ...extensions import db
from ..members.models import Member
from ._helpers import active_cycle_or_404, tid
from .blueprint import bp
from .classification import GroupError
from .forms import FundTxnForm
from .permissions import GROUP_FUND_MANAGE, GROUP_READ, require_permission
from .services.fund_service import (
    SocialFundService,
    WelfareFundService,
)

_ALLOWED_FUNDS = ("social", "welfare")


def _service(fund):
    if fund == "social":
        return SocialFundService
    if fund == "welfare":
        return WelfareFundService
    abort(404)


@bp.route("/funds/")
@login_required
@require_permission(GROUP_READ)
def funds_overview():
    cycle = active_cycle_or_404()
    social = SocialFundService.balance(cycle)
    welfare = WelfareFundService.balance(cycle)
    return render_template(
        "group/funds/overview.html",
        cycle=cycle,
        social=social,
        welfare=welfare,
    )


@bp.route("/funds/<fund>/contribute", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_FUND_MANAGE)
def funds_contribute(fund):
    if fund not in _ALLOWED_FUNDS:
        abort(404)
    cycle = active_cycle_or_404()
    members = Member.query.filter_by(tenant_id=tid()).order_by(Member.id).all()
    form = FundTxnForm()
    form.member_id.choices = [(0, "— none —")] + [
        (m.id, f"{m.first_name} {m.last_name}") for m in members
    ]
    if form.validate_on_submit():
        member = db.session.get(Member, form.member_id.data) if form.member_id.data else None
        try:
            _service(fund).contribute(
                cycle=cycle,
                member=member,
                amount=form.amount.data,
                reason=form.reason.data or None,
                user=current_user,
            )
            db.session.commit()
            flash(f"{fund.title()} fund contribution recorded.", "success")
            return redirect(url_for("group.funds_overview"))
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template(
        "group/funds/form.html",
        form=form,
        cycle=cycle,
        fund=fund,
        action="contribute",
    )


@bp.route("/funds/<fund>/disburse", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_FUND_MANAGE)
def funds_disburse(fund):
    if fund not in _ALLOWED_FUNDS:
        abort(404)
    cycle = active_cycle_or_404()
    members = Member.query.filter_by(tenant_id=tid()).order_by(Member.id).all()
    form = FundTxnForm()
    form.member_id.choices = [(0, "— none —")] + [
        (m.id, f"{m.first_name} {m.last_name}") for m in members
    ]
    if form.validate_on_submit():
        if not (form.reason.data or "").strip():
            flash("A disbursement reason is required.", "danger")
        else:
            member = db.session.get(Member, form.member_id.data) if form.member_id.data else None
            try:
                _service(fund).disburse(
                    cycle=cycle,
                    member=member,
                    amount=form.amount.data,
                    reason=form.reason.data.strip(),
                    user=current_user,
                )
                db.session.commit()
                flash(f"{fund.title()} fund disbursement recorded.", "success")
                return redirect(url_for("group.funds_overview"))
            except GroupError as e:
                db.session.rollback()
                flash(str(e), "danger")
    return render_template(
        "group/funds/form.html",
        form=form,
        cycle=cycle,
        fund=fund,
        action="disburse",
    )


@bp.route("/funds/<fund>/refund", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_FUND_MANAGE)
def funds_refund(fund):
    if fund not in _ALLOWED_FUNDS:
        abort(404)
    cycle = active_cycle_or_404()
    members = Member.query.filter_by(tenant_id=tid()).order_by(Member.id).all()
    form = FundTxnForm()
    form.member_id.choices = [(0, "— none —")] + [
        (m.id, f"{m.first_name} {m.last_name}") for m in members
    ]
    if form.validate_on_submit():
        member = db.session.get(Member, form.member_id.data) if form.member_id.data else None
        try:
            _service(fund).refund(
                cycle=cycle,
                member=member,
                amount=form.amount.data,
                reason=form.reason.data or None,
                user=current_user,
            )
            db.session.commit()
            flash(f"{fund.title()} fund refund recorded.", "success")
            return redirect(url_for("group.funds_overview"))
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template(
        "group/funds/form.html",
        form=form,
        cycle=cycle,
        fund=fund,
        action="refund",
    )
