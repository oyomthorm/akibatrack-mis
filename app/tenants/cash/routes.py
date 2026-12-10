"""Routes for the Cash module (Part 7c).

Covers session list, detail, open, close, force-close, and manual
movement recording. The denomination form is a partial included by
both the open and close pages.

Blueprint: ``cash``, url_prefix ``/cash``.
"""

from __future__ import annotations

from flask import (
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.core.security.rbac import require_permission
from app.tenants.cash import permissions as perm
from app.tenants.cash.blueprint import bp
from app.tenants.cash.forms import (
    CloseSessionForm,
    ForceCloseForm,
    MovementForm,
    OpenSessionForm,
)
from app.tenants.cash.services import movement_service, session_service
from app.tenants.cash.services.movement_service import CashError
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"])
@login_required
@require_permission(perm.CASH_READ)
def index():
    return redirect(url_for("cash.list_sessions"))


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


@bp.route("/sessions", methods=["GET"])
@login_required
@require_permission(perm.CASH_READ)
def list_sessions():
    teller_id = request.args.get("teller_id", type=int)
    status = request.args.get("status") or None
    try:
        sessions = session_service.list_sessions(
            teller_id=teller_id,
            status=status,
        )
    except CashError as exc:
        flash(str(exc), "error")
        sessions = []
    return render_template(
        "cash/sessions.html",
        sessions=sessions,
        filter_teller_id=teller_id,
        filter_status=status,
    )


@bp.route("/sessions/<int:session_id>", methods=["GET"])
@login_required
@require_permission(perm.CASH_READ)
def session_detail(session_id: int):
    try:
        s = session_service.get_session(session_id)
    except CashError:
        abort(404)
    close_form = CloseSessionForm()
    force_form = ForceCloseForm()
    return render_template(
        "cash/session_detail.html",
        session=s,
        close_form=close_form,
        force_form=force_form,
    )


@bp.route("/sessions/new", methods=["GET", "POST"])
@login_required
@require_permission(perm.CASH_SESSION_OPEN)
def open_session():
    form = OpenSessionForm()
    branches = Branch.query.filter(Branch.active.is_(True)).all()
    form.branch_id.choices = [(b.id, b.name) for b in branches]

    if form.validate_on_submit():
        try:
            s = session_service.open_session(
                teller_id=getattr(current_user, "id", None),
                branch_id=form.branch_id.data,
                opening_amount=form.opening_amount.data,
                opening_denominations=form.denominations(),
            )
            flash("Session opened.", "success")
            return redirect(url_for("cash.session_detail", session_id=s.id))
        except CashError as exc:
            flash(_message(exc.code), "error")

    return render_template(
        "cash/session_open.html",
        form=form,
    )


@bp.route("/sessions/<int:session_id>/close", methods=["POST"])
@login_required
@require_permission(perm.CASH_SESSION_CLOSE)
def close_session(session_id: int):
    try:
        s = session_service.get_session(session_id)
    except CashError:
        abort(404)

    form = CloseSessionForm()
    if not form.validate_on_submit():
        flash("Please correct the close form.", "error")
        return redirect(url_for("cash.session_detail", session_id=s.id))

    try:
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount=form.closing_amount.data,
            closing_denominations=form.denominations(),
            variance_reason=form.variance_reason.data or None,
            approver_username=form.approver_username.data or None,
            approver_password=form.approver_password.data or None,
            actor_id=getattr(current_user, "id", None),
        )
        flash(
            f"Session closed. Variance: {closed.variance} UGX.",
            "success",
        )
        return redirect(url_for("cash.session_detail", session_id=closed.id))
    except CashError as exc:
        flash(_message(exc.code), "error")
        return redirect(url_for("cash.session_detail", session_id=s.id))


@bp.route(
    "/sessions/<int:session_id>/force-close",
    methods=["POST"],
)
@login_required
@require_permission(perm.CASH_VARIANCE_OVERRIDE)
def force_close_session(session_id: int):
    try:
        s = session_service.get_session(session_id)
    except CashError:
        abort(404)

    form = ForceCloseForm()
    if not form.validate_on_submit():
        flash("Please correct the force-close form.", "error")
        return redirect(url_for("cash.session_detail", session_id=s.id))

    try:
        closed = session_service.force_close_session(
            session_id=s.id,
            reason=form.reason.data,
            actor_id=getattr(current_user, "id", None),
            closing_amount=form.closing_amount.data,
        )
        flash("Session force-closed.", "warning")
        return redirect(url_for("cash.session_detail", session_id=closed.id))
    except CashError as exc:
        flash(_message(exc.code), "error")
        return redirect(url_for("cash.session_detail", session_id=s.id))


# ---------------------------------------------------------------------------
# Movements
# ---------------------------------------------------------------------------


@bp.route(
    "/sessions/<int:session_id>/movements/new",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.CASH_SESSION_OPEN)
def new_movement(session_id: int):
    try:
        s = session_service.get_session(session_id)
    except CashError:
        abort(404)

    if s.status != "open":
        flash("Cannot record a movement on a closed session.", "error")
        return redirect(url_for("cash.session_detail", session_id=s.id))

    form = MovementForm()
    if form.validate_on_submit():
        try:
            actor_id = getattr(current_user, "id", None)
            if form.kind.data == "in":
                movement_service.record_in(
                    session_id=s.id,
                    amount=form.amount.data,
                    actor_id=actor_id,
                    notes=form.notes.data or None,
                )
            else:
                movement_service.record_out(
                    session_id=s.id,
                    amount=form.amount.data,
                    actor_id=actor_id,
                    notes=form.notes.data or None,
                )
            flash(
                f"Movement recorded: {form.kind.data} " f"{form.amount.data}.",
                "success",
            )
            return redirect(url_for("cash.session_detail", session_id=s.id))
        except CashError as exc:
            flash(_message(exc.code), "error")

    return render_template(
        "cash/movements.html",
        form=form,
        session=s,
    )


# ---------------------------------------------------------------------------
# Error-code → user message
# ---------------------------------------------------------------------------


def _message(code: str) -> str:
    return {
        "invalid_amount": "The amount must be a non-negative number.",
        "invalid_denomination": "Denominations must be from the UGX set.",
        "denomination_total_mismatch": "The denomination count does not add up to the amount.",
        "session_already_open": "You already have an open session. Close it first.",
        "session_not_found": "Session not found.",
        "session_not_open": "The session is not open.",
        "variance_reason_required": "A reason is required when the variance is non-zero.",
        "approver_required": "The variance exceeds the tolerance. A manager must " "approve.",
        "approver_invalid_credentials": "Approver username or password is incorrect.",
        "approver_cannot_be_teller": "The approver cannot be the teller who owns the session.",
        "force_close_reason_required": "A reason is required to force-close.",
        "force_close_cannot_be_self": "You cannot force-close your own session.",
    }.get(code, f"Operation failed: {code}.")
