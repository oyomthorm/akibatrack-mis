"""Loan routes — part of the group blueprint."""

from flask import abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from ...extensions import db
from ..members.models import Member
from ._helpers import active_cycle_or_404, tid
from .blueprint import bp
from .classification import GroupError
from .forms import LoanForm, LoanRepayForm, LoanWriteOffForm
from .models import GroupLoan, GroupMeeting
from .permissions import (
    GROUP_LOAN_APPROVE,
    GROUP_LOAN_DISBURSE,
    GROUP_READ,
    require_permission,
)
from .services.loan_service import GroupLoanService


def _loan_or_404(loan_id):
    loan = GroupLoan.query.filter_by(tenant_id=tid(), id=loan_id).first()
    if loan is None:
        abort(404)
    return loan


@bp.route("/loans/")
@login_required
@require_permission(GROUP_READ)
def loans_list():
    cycle = active_cycle_or_404()
    loans = (
        GroupLoan.query.filter_by(tenant_id=tid(), cycle_id=cycle.id)
        .order_by(GroupLoan.id.desc())
        .all()
    )
    member_ids = {l.member_id for l in loans}
    members = (
        {m.id: m for m in Member.query.filter(Member.id.in_(member_ids)).all()}
        if member_ids
        else {}
    )
    return render_template(
        "group/loans/list.html",
        cycle=cycle,
        loans=loans,
        members=members,
    )


@bp.route("/loans/new", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_LOAN_APPROVE)
def loan_new():
    cycle = active_cycle_or_404()
    members = Member.query.filter_by(tenant_id=tid()).order_by(Member.id).all()
    form = LoanForm()
    form.member_id.choices = [(m.id, f"{m.first_name} {m.last_name}") for m in members]
    if form.validate_on_submit():
        member = db.session.get(Member, form.member_id.data)
        if member is None:
            flash("Member not found.", "danger")
            return render_template("group/loans/new.html", form=form, cycle=cycle)
        try:
            loan = GroupLoanService.create(
                cycle=cycle,
                member=member,
                principal=form.principal.data,
                term_meetings=int(form.term_meetings.data),
                interest_rate=form.interest_rate.data,
                purpose_text=form.purpose_text.data or None,
                user=current_user,
            )
            db.session.commit()
            flash(f"Loan #{loan.id} created (pending).", "success")
            return redirect(url_for("group.loan_detail", loan_id=loan.id))
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template("group/loans/new.html", form=form, cycle=cycle)


@bp.route("/loans/<int:loan_id>")
@login_required
@require_permission(GROUP_READ)
def loan_detail(loan_id):
    loan = _loan_or_404(loan_id)
    member = db.session.get(Member, loan.member_id)
    meetings = (
        GroupMeeting.query.filter(
            GroupMeeting.cycle_id == loan.cycle_id,
            GroupMeeting.status.in_(("scheduled", "active")),
        )
        .order_by(GroupMeeting.meeting_number)
        .all()
    )
    repay_form = LoanRepayForm()
    writeoff_form = LoanWriteOffForm()
    return render_template(
        "group/loans/detail.html",
        loan=loan,
        member=member,
        meetings=meetings,
        repay_form=repay_form,
        writeoff_form=writeoff_form,
    )


@bp.route("/loans/<int:loan_id>/approve", methods=["POST"])
@login_required
@require_permission(GROUP_LOAN_APPROVE)
def loan_approve(loan_id):
    loan = _loan_or_404(loan_id)
    from flask import request

    meeting_id = request.form.get("meeting_id", type=int)
    meeting = None
    if meeting_id:
        meeting = GroupMeeting.query.filter_by(
            tenant_id=tid(),
            id=meeting_id,
        ).first()
    if meeting is None:
        # fall back to nearest active meeting
        meeting = GroupMeeting.query.filter_by(cycle_id=loan.cycle_id, status="active").first()
    if meeting is None:
        flash("A meeting is required for disbursement.", "danger")
        return redirect(url_for("group.loan_detail", loan_id=loan.id))
    try:
        GroupLoanService.approve_and_disburse(
            loan,
            meeting=meeting,
            user=current_user,
        )
        db.session.commit()
        flash(
            f"Loan #{loan.id} approved and disbursed at meeting {meeting.meeting_number}.",
            "success",
        )
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.loan_detail", loan_id=loan.id))


@bp.route("/loans/<int:loan_id>/repay", methods=["POST"])
@login_required
@require_permission(GROUP_LOAN_DISBURSE)
def loan_repay(loan_id):
    loan = _loan_or_404(loan_id)
    form = LoanRepayForm()
    if not form.validate_on_submit():
        flash("Enter an amount > 0.", "danger")
        return redirect(url_for("group.loan_detail", loan_id=loan.id))
    meeting = GroupMeeting.query.filter_by(cycle_id=loan.cycle_id, status="active").first()
    try:
        GroupLoanService.repay(
            loan,
            amount=form.amount.data,
            meeting=meeting,
            user=current_user,
        )
        db.session.commit()
        flash("Repayment recorded.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.loan_detail", loan_id=loan.id))


@bp.route("/loans/<int:loan_id>/write-off", methods=["POST"])
@login_required
@require_permission(GROUP_LOAN_APPROVE)
def loan_write_off(loan_id):
    loan = _loan_or_404(loan_id)
    form = LoanWriteOffForm()
    if not form.validate_on_submit():
        flash("A write-off reason is required.", "danger")
        return redirect(url_for("group.loan_detail", loan_id=loan.id))
    try:
        GroupLoanService.write_off(loan, reason=form.reason.data, user=current_user)
        db.session.commit()
        flash("Loan written off.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.loan_detail", loan_id=loan.id))
