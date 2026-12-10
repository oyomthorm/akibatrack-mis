"""Shareout routes — part of the group blueprint."""

from datetime import UTC, datetime

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ...extensions import db
from ..members.models import Member
from ._helpers import tid
from .blueprint import bp
from .classification import CycleStatus, GroupError
from .models import GroupCycle, GroupShareoutPayout, GroupShareoutRun
from .permissions import (
    GROUP_CYCLE_SHAREOUT,
    GROUP_READ,
    GROUP_SHAREOUT_EXECUTE,
    require_permission,
)
from .services.cycle_service import CycleService
from .services.shareout_service import ShareoutService


def _closing_or_shareout_cycle():
    """Return the cycle currently in closing / shareout state."""
    cycle = (
        GroupCycle.query.filter(
            GroupCycle.tenant_id == tid(),
            GroupCycle.status.in_((CycleStatus.CLOSING.value, CycleStatus.CLOSED.value)),
        )
        .order_by(GroupCycle.cycle_number.desc())
        .first()
    )
    if cycle is None:
        abort(404)
    return cycle


def _run_or_404(run_id):
    run = GroupShareoutRun.query.filter_by(tenant_id=tid(), id=run_id).first()
    if run is None:
        abort(404)
    return run


def _payouts(run):
    return (
        GroupShareoutPayout.query.filter_by(shareout_run_id=run.id)
        .order_by(GroupShareoutPayout.id)
        .all()
    )


@bp.route("/shareout/")
@login_required
@require_permission(GROUP_READ)
def shareout_overview():
    cycle = _closing_or_shareout_cycle()
    run = GroupShareoutRun.query.filter_by(cycle_id=cycle.id).first()
    if run is not None:
        payouts = _payouts(run)
        member_ids = {p.member_id for p in payouts}
        members = (
            {m.id: m for m in Member.query.filter(Member.id.in_(member_ids)).all()}
            if member_ids
            else {}
        )
        return render_template(
            "group/shareout/detail.html",
            cycle=cycle,
            run=run,
            payouts=payouts,
            members=members,
        )
    return render_template(
        "group/shareout/detail.html",
        cycle=cycle,
        run=None,
        payouts=[],
        members={},
    )


@bp.route("/shareout/initiate", methods=["POST"])
@login_required
@require_permission(GROUP_CYCLE_SHAREOUT)
def shareout_initiate():
    cycle = _closing_or_shareout_cycle()
    if cycle.status == CycleStatus.ACTIVE.value:
        try:
            CycleService.initiate_shareout(cycle, user=current_user)
            db.session.commit()
            flash("Cycle moved to closing; create the share-out run.", "success")
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
        return redirect(url_for("group.cycle_detail", cycle_id=cycle.id))
    flash("Cycle is already in closing.", "info")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/create", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_create():
    cycle = _closing_or_shareout_cycle()
    try:
        run = ShareoutService.create_run(cycle, user=current_user)
        db.session.commit()
        flash(
            f"Share-out run created. Total pool: {run.total_pool}.",
            "success",
        )
        return redirect(url_for("group.shareout_overview"))
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/<int:run_id>/review", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_review(run_id):
    run = _run_or_404(run_id)
    try:
        ShareoutService.review(run, user=current_user)
        db.session.commit()
        flash("Share-out run reviewed.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/<int:run_id>/approve", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_approve(run_id):
    run = _run_or_404(run_id)
    try:
        ShareoutService.approve(run, user=current_user)
        db.session.commit()
        flash("Share-out run approved. Numbers locked.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/<int:run_id>/revert", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_revert(run_id):
    run = _run_or_404(run_id)
    try:
        ShareoutService.revert_to_draft(run, user=current_user)
        db.session.commit()
        flash("Share-out run reverted to draft.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/<int:run_id>/distribute", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_distribute(run_id):
    run = _run_or_404(run_id)
    try:
        ShareoutService.distribute(run, user=current_user)
        db.session.commit()
        flash("Share-out run in distribution. Record each payout as paid.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))


@bp.route(
    "/shareout/<int:run_id>/payout/<int:payout_id>/mark-paid",
    methods=["POST"],
)
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_mark_paid(run_id, payout_id):
    run = _run_or_404(run_id)
    payout = GroupShareoutPayout.query.filter_by(
        tenant_id=tid(),
        id=payout_id,
        shareout_run_id=run.id,
    ).first()
    if payout is None:
        abort(404)
    payout.paid_at = datetime.now(UTC).replace(tzinfo=None)
    payout.paid_by_user_id = getattr(current_user, "id", None)
    sig = (request.form.get("signature_ref") or "").strip()
    if sig:
        payout.signature_ref = sig[:120]
    db.session.commit()
    flash("Payout marked paid.", "success")
    return redirect(url_for("group.shareout_overview"))


@bp.route("/shareout/<int:run_id>/close", methods=["POST"])
@login_required
@require_permission(GROUP_SHAREOUT_EXECUTE)
def shareout_close(run_id):
    run = _run_or_404(run_id)
    try:
        ShareoutService.close(run, user=current_user)
        # Also transition the cycle to closed (D6: shareout_complete)
        cycle = db.session.get(GroupCycle, run.cycle_id)
        if cycle is not None and cycle.status == CycleStatus.CLOSING.value:
            CycleService.complete_shareout(cycle, user=current_user)
        db.session.commit()
        flash("Share-out closed; cycle closed.", "success")
        return redirect(url_for("group.dashboard"))
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.shareout_overview"))
