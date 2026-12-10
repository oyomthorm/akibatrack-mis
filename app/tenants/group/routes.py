"""Group Edition routes.

Covers: dashboard, cycles, positions, meetings, attendance + entry grid.
Loan/fine/fund routes land in Parts 9d/9e.
"""

from decimal import Decimal

from flask import (
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from ...core.tenancy.context import get_tenant_id
from ...extensions import db
from ..members.models import Member
from .blueprint import bp
from .classification import (
    AttendanceStatus,
    CycleStatus,
    GroupError,
    MeetingStatus,
    PositionKind,
)
from .forms import CycleForm, MeetingCloseForm, PositionsForm
from .models import (
    GroupAttendance,
    GroupCycle,
    GroupFineApplied,
    GroupLoan,
    GroupMeeting,
    GroupMeetingEntry,
    GroupPosition,
)
from .permissions import (
    GROUP_CYCLE_MANAGE,
    GROUP_CYCLE_START,
    GROUP_MEETING_CLOSE,
    GROUP_MEETING_CONDUCT,
    GROUP_MEETING_SCHEDULE,
    GROUP_POSITION_MANAGE,
    GROUP_READ,
    require_permission,
)
from .services.attendance_service import AttendanceService
from .services.cycle_service import CycleService
from .services.fund_service import (
    SocialFundService,
    WelfareFundService,
)
from .services.meeting_service import MeetingService


def _tid() -> int:
    tid = get_tenant_id()
    if tid is None:
        abort(404)
    return tid


def _load_cycle_or_404(cycle_id: int) -> GroupCycle:
    cycle = GroupCycle.query.filter_by(tenant_id=_tid(), id=cycle_id).first()
    if cycle is None:
        abort(404)
    return cycle


def _load_meeting_or_404(meeting_id: int) -> GroupMeeting:
    meeting = GroupMeeting.query.filter_by(tenant_id=_tid(), id=meeting_id).first()
    if meeting is None:
        abort(404)
    return meeting


# --- Dashboard ---


@bp.route("/")
@login_required
@require_permission(GROUP_READ)
def dashboard():
    tid = _tid()
    active = GroupCycle.query.filter_by(tenant_id=tid, status=CycleStatus.ACTIVE.value).first()
    draft = (
        GroupCycle.query.filter_by(tenant_id=tid, status=CycleStatus.DRAFT.value)
        .order_by(GroupCycle.cycle_number.desc())
        .first()
    )
    member_count = Member.query.filter_by(tenant_id=tid).count()

    meetings_total = 0
    meetings_closed = 0
    active_meeting = None
    next_scheduled = None
    cash_on_hand = Decimal("0")
    loans_outstanding = Decimal("0")
    loans_count = 0
    pending_loans = 0
    fines_outstanding = Decimal("0")
    fines_count = 0
    social_fund = Decimal("0")
    welfare_fund = Decimal("0")

    if active is not None:
        meetings = (
            GroupMeeting.query.filter_by(cycle_id=active.id)
            .order_by(GroupMeeting.meeting_number)
            .all()
        )
        meetings_total = len(meetings)
        meetings_closed = sum(1 for m in meetings if m.status == "closed")
        for m in meetings:
            if m.status == "active" and active_meeting is None:
                active_meeting = m
            elif m.status == "scheduled" and next_scheduled is None:
                next_scheduled = m

        last_closed = None
        for m in reversed(meetings):
            if m.status == "closed":
                last_closed = m
                break
        if last_closed is not None:
            cash_on_hand = Decimal(last_closed.cash_closing_physical or 0)
        else:
            cash_on_hand = Decimal(active.opening_cash or 0)

        open_loans = (
            GroupLoan.query.filter_by(cycle_id=active.id)
            .filter(GroupLoan.status.in_(("pending", "active")))
            .all()
        )
        for loan in open_loans:
            loans_outstanding += Decimal(loan.balance_principal or 0) + Decimal(
                loan.balance_interest or 0
            )
            if loan.status == "pending":
                pending_loans += 1
        loans_count = len(open_loans)

        open_fines = (
            GroupFineApplied.query.filter_by(tenant_id=tid, waived=False)
            .filter(GroupFineApplied.settled_at.is_(None))
            .all()
        )
        for f in open_fines:
            fines_outstanding += Decimal(f.amount or 0)
        fines_count = len(open_fines)

        social_fund = SocialFundService.balance(active)
        welfare_fund = WelfareFundService.balance(active)

    return render_template(
        "group/dashboard.html",
        active=active,
        draft=draft,
        member_count=member_count,
        meetings_total=meetings_total,
        meetings_closed=meetings_closed,
        active_meeting=active_meeting,
        next_scheduled=next_scheduled,
        cash_on_hand=cash_on_hand,
        loans_outstanding=loans_outstanding,
        loans_count=loans_count,
        pending_loans=pending_loans,
        fines_outstanding=fines_outstanding,
        fines_count=fines_count,
        social_fund=social_fund,
        welfare_fund=welfare_fund,
    )


@bp.route("/cycles/")
@login_required
@require_permission(GROUP_READ)
def cycles_list():
    cycles = (
        GroupCycle.query.filter_by(tenant_id=_tid()).order_by(GroupCycle.cycle_number.desc()).all()
    )
    return render_template("group/cycles/list.html", cycles=cycles)


@bp.route("/cycles/new", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_CYCLE_MANAGE)
def cycle_new():
    form = CycleForm()
    if form.validate_on_submit():
        try:
            cycle = CycleService.create(
                label=form.label.data,
                start_date=form.start_date.data,
                end_date=form.end_date.data,
                share_price=form.share_price.data or Decimal("0"),
                opening_cash=form.opening_cash.data or Decimal("0"),
                default_interest_rate=form.default_interest_rate.data or Decimal("0"),
                user=current_user,
            )
            db.session.commit()
            flash(f"Cycle {cycle.cycle_number} created.", "success")
            return redirect(url_for("group.cycle_detail", cycle_id=cycle.id))
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template("group/cycles/new.html", form=form)


@bp.route("/cycles/<int:cycle_id>")
@login_required
@require_permission(GROUP_READ)
def cycle_detail(cycle_id):
    cycle = _load_cycle_or_404(cycle_id)
    meetings = (
        GroupMeeting.query.filter_by(cycle_id=cycle.id).order_by(GroupMeeting.meeting_number).all()
    )
    positions = (
        GroupPosition.query.filter_by(cycle_id=cycle.id).order_by(GroupPosition.position).all()
    )
    position_map = {p.position: p for p in positions}
    return render_template(
        "group/cycles/detail.html",
        cycle=cycle,
        meetings=meetings,
        position_map=position_map,
    )


@bp.route("/cycles/<int:cycle_id>/start", methods=["POST"])
@login_required
@require_permission(GROUP_CYCLE_START)
def cycle_start(cycle_id):
    cycle = _load_cycle_or_404(cycle_id)
    try:
        CycleService.start(cycle, user=current_user)
        db.session.commit()
        flash("Cycle started; weekly meetings scheduled.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.cycle_detail", cycle_id=cycle.id))


@bp.route("/cycles/<int:cycle_id>/positions", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_POSITION_MANAGE)
def cycle_positions(cycle_id):
    cycle = _load_cycle_or_404(cycle_id)
    members = Member.query.filter_by(tenant_id=_tid()).order_by(Member.id).all()
    choices = [(m.id, f"{m.first_name} {m.last_name}") for m in members]

    form = PositionsForm()
    form.chair_id.choices = choices
    form.secretary_id.choices = choices
    form.treasurer_id.choices = choices

    existing = {
        p.position: p.member_id for p in GroupPosition.query.filter_by(cycle_id=cycle.id).all()
    }
    if request.method == "GET":
        if "chair" in existing:
            form.chair_id.data = existing["chair"]
        if "secretary" in existing:
            form.secretary_id.data = existing["secretary"]
        if "treasurer" in existing:
            form.treasurer_id.data = existing["treasurer"]

    if form.validate_on_submit():
        # Only one member per position — upsert, replace on change
        for kind, member_id in (
            (PositionKind.CHAIR.value, form.chair_id.data),
            (PositionKind.SECRETARY.value, form.secretary_id.data),
            (PositionKind.TREASURER.value, form.treasurer_id.data),
        ):
            row = GroupPosition.query.filter_by(
                cycle_id=cycle.id,
                position=kind,
            ).first()
            if row is None:
                row = GroupPosition(
                    tenant_id=_tid(),
                    cycle_id=cycle.id,
                    position=kind,
                    member_id=member_id,
                    since_date=cycle.start_date,
                )
                db.session.add(row)
            else:
                row.member_id = member_id
        db.session.commit()
        flash("Positions saved.", "success")
        return redirect(url_for("group.cycle_detail", cycle_id=cycle.id))

    return render_template(
        "group/cycles/positions.html",
        cycle=cycle,
        form=form,
    )


# --- Meetings ---


@bp.route("/meetings/<int:meeting_id>")
@login_required
@require_permission(GROUP_READ)
def meeting_detail(meeting_id):
    meeting = _load_meeting_or_404(meeting_id)
    cycle = _load_cycle_or_404(meeting.cycle_id)
    members = Member.query.filter_by(tenant_id=_tid()).order_by(Member.id).all()
    attendance = {
        a.member_id: a for a in GroupAttendance.query.filter_by(meeting_id=meeting.id).all()
    }
    entries = {
        e.member_id: e for e in GroupMeetingEntry.query.filter_by(meeting_id=meeting.id).all()
    }
    close_form = MeetingCloseForm()
    return render_template(
        "group/meetings/detail.html",
        meeting=meeting,
        cycle=cycle,
        members=members,
        attendance=attendance,
        entries=entries,
        close_form=close_form,
        attendance_statuses=[s.value for s in AttendanceStatus],
    )


@bp.route("/meetings/<int:meeting_id>/start", methods=["POST"])
@login_required
@require_permission(GROUP_MEETING_SCHEDULE)
def meeting_start(meeting_id):
    meeting = _load_meeting_or_404(meeting_id)
    try:
        MeetingService.start(meeting, user=current_user)
        db.session.commit()
        flash("Meeting started.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.meeting_detail", meeting_id=meeting.id))


@bp.route("/meetings/<int:meeting_id>/cancel", methods=["POST"])
@login_required
@require_permission(GROUP_MEETING_SCHEDULE)
def meeting_cancel(meeting_id):
    meeting = _load_meeting_or_404(meeting_id)
    try:
        MeetingService.cancel(meeting, user=current_user)
        db.session.commit()
        flash("Meeting cancelled.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(
        url_for("group.cycle_detail", cycle_id=meeting.cycle_id),
    )


def _persist_meeting_inputs(meeting, members):
    """Read attendance + entry fields from request.form and upsert.
    Shared by /save and /close so the same UI drives both actions.
    Returns a list of human-readable error messages (empty = clean).
    Callers decide whether to commit (save) or abort (close).
    """
    errors = []
    for m in members:
        label = getattr(m, "full_name", None) or getattr(m, "name", None) or f"Member #{m.id}"
        status_val = request.form.get(f"attendance_{m.id}")
        if status_val:
            try:
                AttendanceService.mark(
                    meeting,
                    m,
                    status_val,
                    user=current_user,
                )
            except GroupError as exc:
                errors.append(f"{label}: invalid attendance " f"status {status_val!r} ({exc})")

        entry = GroupMeetingEntry.query.filter_by(
            meeting_id=meeting.id,
            member_id=m.id,
        ).first()
        if entry is None:
            entry = GroupMeetingEntry(
                tenant_id=_tid(),
                meeting_id=meeting.id,
                member_id=m.id,
            )
            db.session.add(entry)
        entry.posted_by_user_id = getattr(current_user, "id", None)
        for attr, prefix in (
            ("savings_amount", "savings"),
            ("loan_repayment_amount", "loan_repayment"),
            ("fine_amount", "fine"),
            ("social_contribution", "social"),
            ("welfare_contribution", "welfare"),
            ("loan_taken_amount", "loan_taken"),
        ):
            raw = request.form.get(f"{prefix}_{m.id}") or "0"
            try:
                setattr(entry, attr, Decimal(raw))
            except (ValueError, ArithmeticError) as exc:
                errors.append(f"{label}: {attr} invalid {raw!r} ({exc})")

    return errors


@bp.route("/meetings/<int:meeting_id>/save", methods=["POST"])
@login_required
@require_permission(GROUP_MEETING_CONDUCT)
def meeting_save(meeting_id):
    meeting = _load_meeting_or_404(meeting_id)
    if meeting.status != MeetingStatus.ACTIVE.value:
        flash("Meeting must be active to save entries.", "warning")
        return redirect(url_for("group.meeting_detail", meeting_id=meeting.id))
    members = Member.query.filter_by(tenant_id=_tid()).order_by(Member.id).all()
    try:
        errors = _persist_meeting_inputs(meeting, members)
        db.session.commit()
        if errors:
            for e in errors:
                flash(e, "warning")
            flash("Meeting inputs saved with warnings.", "warning")
        else:
            flash("Meeting inputs saved.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Save failed: {e}", "danger")
    return redirect(url_for("group.meeting_detail", meeting_id=meeting.id))


@bp.route("/meetings/<int:meeting_id>/close", methods=["POST"])
@login_required
@require_permission(GROUP_MEETING_CLOSE)
def meeting_close(meeting_id):
    meeting = _load_meeting_or_404(meeting_id)
    form = MeetingCloseForm()
    if not form.validate_on_submit():
        flash("Physical cash count is required.", "danger")
        return redirect(url_for("group.meeting_detail", meeting_id=meeting.id))

    members = Member.query.filter_by(tenant_id=_tid()).order_by(Member.id).all()
    try:
        errors = _persist_meeting_inputs(meeting, members)
        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "danger")
            flash("Fix the errors above before closing.", "danger")
            return redirect(
                url_for("group.meeting_detail", meeting_id=meeting.id),
            )
        MeetingService.close(
            meeting,
            physical=form.physical.data,
            user=current_user,
        )
        db.session.commit()
        flash("Meeting closed.", "success")
        return redirect(
            url_for("group.cycle_detail", cycle_id=meeting.cycle_id),
        )
    except (GroupError, ValueError, ArithmeticError) as e:
        db.session.rollback()
        flash(f"Close failed: {e}", "danger")
    return redirect(url_for("group.meeting_detail", meeting_id=meeting.id))


# Importing sub-route modules registers their @bp.route decorators
# against the shared blueprint. Order does not matter (each is
# independent) but they must come after this module's own routes.
from . import (  # noqa: E402
    fines_routes,  # noqa: F401
    funds_routes,  # noqa: F401
    loans_routes,  # noqa: F401
    shareout_routes,  # noqa: F401
)
