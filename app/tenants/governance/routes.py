"""Governance blueprint routes (ADR-0057 D14, Phase 10.3a Session 2).

Seven route functions:
  GET  /                              governance_list
  GET  /expiry                        governance_expiry
  GET  /conflicts                     governance_conflicts  (placeholder)
  GET  /history                       governance_history     (?as_of=YYYY-MM-DD)
  GET+POST /new                       governance_appoint
  POST /<int:member_id>/remove        governance_remove
  POST /conflicts/<int:id>/dismiss    governance_dismiss_conflict (stub)

Permission gates: read routes -> governance.read; write routes -> governance.manage;
conflict dismissal -> governance.override_sod.

v1 (Session 2) notes:
  - /conflicts is a placeholder: D5 soft-flag rules (delinquency, relationship,
    term-limit) depend on audit_log.event_code which is deferred (debt at 10.3a
    close). Dismissal route exists but returns 400 "no active conflict".
  - /history reads from governance_members directly (D15's row-carries-history
    contract), not from audit_log.
"""

from __future__ import annotations

import datetime as dt

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from app.core.security.rbac import require_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.governance.blueprint import bp
from app.tenants.governance.forms import AppointmentForm
from app.tenants.governance.models import (
    BodyCatalogue,
    GovernanceMember,
    PositionCatalogue,
)
from app.tenants.governance.services import governance_service as gs
from app.tenants.identity.models import User

_REMOVE_REASONS = (
    "resignation",
    "removal-by-GM",
    "removal-by-Registrar",
    "death",
    "disqualification",
    "disciplinary",
)


def _populate_choices(form, tenant_id):
    """Fill SelectField choices from the tenant's catalogues + users.

    Called on both GET and POST; on POST it must run BEFORE
    form.validate_on_submit(), otherwise the submitted values fail
    choice validation.
    """
    bodies = (
        db.session.query(BodyCatalogue)
        .filter_by(tenant_id=tenant_id)
        .order_by(BodyCatalogue.display_name)
        .all()
    )
    positions = (
        db.session.query(PositionCatalogue)
        .filter_by(tenant_id=tenant_id)
        .order_by(PositionCatalogue.display_name)
        .all()
    )
    users = (
        db.session.query(User)
        .filter_by(tenant_id=tenant_id, active=True)
        .order_by(User.username)
        .all()
    )
    form.body_code.choices = [(b.code, b.display_name) for b in bodies]
    form.position_code.choices = [(p.code, p.display_name) for p in positions]
    form.person_user_id.choices = [(u.id, u.username) for u in users]


# ---------------------------------------------------------------------------
# Read routes
# ---------------------------------------------------------------------------


@bp.route("/")
@login_required
@require_permission("governance.read")
def governance_list():
    tid = get_tenant_id()
    rows = (
        db.session.query(GovernanceMember)
        .filter_by(tenant_id=tid, status="ACTIVE")
        .order_by(GovernanceMember.body_code, GovernanceMember.position_code)
        .all()
    )
    return render_template("governance/list.html", rows=rows)


@bp.route("/expiry")
@login_required
@require_permission("governance.read")
def governance_expiry():
    tid = get_tenant_id()
    cutoff = dt.date.today() + dt.timedelta(days=90)
    rows = (
        db.session.query(GovernanceMember)
        .filter(
            GovernanceMember.tenant_id == tid,
            GovernanceMember.status == "ACTIVE",
            GovernanceMember.term_end.isnot(None),
            GovernanceMember.term_end <= cutoff,
        )
        .order_by(GovernanceMember.term_end, GovernanceMember.body_code)
        .all()
    )
    return render_template(
        "governance/expiry.html",
        rows=rows,
        cutoff=cutoff,
    )


@bp.route("/conflicts")
@login_required
@require_permission("governance.read")
def governance_conflicts():
    # Placeholder: D5 soft-flag rules deferred (debt at 10.3a close).
    return render_template("governance/conflicts.html", conflicts=[])


@bp.route("/history")
@login_required
@require_permission("governance.read")
def governance_history():
    tid = get_tenant_id()
    as_of_raw = (request.args.get("as_of") or "").strip()
    if as_of_raw:
        try:
            as_of = dt.date.fromisoformat(as_of_raw)
        except ValueError:
            flash(f"Invalid as_of date: {as_of_raw!r}", "danger")
            return redirect(url_for("governance.governance_history"))
    else:
        as_of = dt.date.today()

    rows = (
        db.session.query(GovernanceMember)
        .filter(
            GovernanceMember.tenant_id == tid,
            GovernanceMember.term_start <= as_of,
            or_(
                GovernanceMember.term_end.is_(None),
                GovernanceMember.term_end >= as_of,
            ),
        )
        .order_by(
            GovernanceMember.body_code,
            GovernanceMember.term_start.desc(),
        )
        .all()
    )
    return render_template(
        "governance/history.html",
        rows=rows,
        as_of=as_of,
    )


# ---------------------------------------------------------------------------
# Write routes
# ---------------------------------------------------------------------------


@bp.route("/new", methods=["GET", "POST"])
@login_required
@require_permission("governance.manage")
def governance_appoint():
    tid = get_tenant_id()
    form = AppointmentForm()
    _populate_choices(form, tid)

    if form.validate_on_submit():
        try:
            gs.appoint(
                tenant_id=tid,
                body_code=form.body_code.data,
                position_code=form.position_code.data,
                person_user_id=form.person_user_id.data,
                term_start=form.term_start.data,
                term_end=form.term_end.data,
                appointment_source="ELECTED",
                actor_id=(current_user.id if current_user.is_authenticated else None),
            )
            db.session.commit()
            flash("Appointment recorded.", "success")
            return redirect(url_for("governance.governance_list"))
        except gs.GovernanceError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    return render_template("governance/form.html", form=form)


@bp.route("/<int:member_id>/remove", methods=["POST"])
@login_required
@require_permission("governance.manage")
def governance_remove(member_id):
    tid = get_tenant_id()

    reason = request.form.get("removed_reason", "resignation")
    if reason not in _REMOVE_REASONS:
        flash(f"Invalid removal reason: {reason!r}", "danger")
        return redirect(url_for("governance.governance_list"))

    row = db.session.get(GovernanceMember, member_id)
    if row is None or row.tenant_id != tid:
        abort(404)

    try:
        gs.remove(
            member_id=member_id,
            removed_reason=reason,
            actor_id=current_user.id if current_user.is_authenticated else None,
        )
        db.session.commit()
        flash("Appointment removed.", "success")
    except gs.GovernanceError as exc:
        db.session.rollback()
        flash(str(exc), "danger")

    return redirect(url_for("governance.governance_list"))


@bp.route("/conflicts/<int:conflict_id>/dismiss", methods=["POST"])
@login_required
@require_permission("governance.override_sod")
def governance_dismiss_conflict(conflict_id):
    # Placeholder: no conflicts exist in v1 (soft-flag mechanism deferred).
    flash(
        f"No active conflict with id {conflict_id}; nothing to dismiss.",
        "warning",
    )
    return redirect(url_for("governance.governance_conflicts"))


@bp.route("/mode", methods=["GET"])
@login_required
@require_permission("governance.read")
def mode():
    from app.core.security.sod import (
        DEFAULT_GRADUATION_TRIGGER,
        SOD_FULL,
        current_sod_mode,
        is_graduation_eligible,
        privileged_user_count,
    )

    tid = get_tenant_id()
    if tid is None:
        abort(403)

    current = current_sod_mode(tid)
    return render_template(
        "governance/mode.html",
        current_mode=current,
        is_full=current == SOD_FULL,
        is_eligible=is_graduation_eligible(tid),
        privileged_count=privileged_user_count(tid),
        trigger=DEFAULT_GRADUATION_TRIGGER,
    )


@bp.route("/mode/change", methods=["POST"])
@login_required
@require_permission("governance.manage")
def mode_change():
    from app.core.security.sod import (
        SodError,
        current_sod_mode,
        set_sod_mode,
    )

    tid = get_tenant_id()
    if tid is None:
        abort(403)

    new_mode = (request.form.get("mode") or "").strip()
    prior = current_sod_mode(tid)

    try:
        set_sod_mode(
            tid,
            new_mode,
            actor_user_id=(current_user.id if current_user.is_authenticated else None),
        )
        db.session.commit()
    except SodError as exc:
        db.session.rollback()
        flash(f"Mode change refused: {exc.code}", "danger")
        return redirect(url_for("governance.mode"))

    if prior == new_mode:
        flash(f"Mode unchanged ({prior}).", "info")
    else:
        flash(f"Mode changed {prior} -> {new_mode}.", "success")
    return redirect(url_for("governance.mode"))
