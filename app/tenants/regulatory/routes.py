"""Regulatory returns routes.

Part 1e: index page (list definitions + filed returns).
Part 1c (partial, D5-unblocked): CSV export of a filed return via the
adapter in app/tenants/regulatory/exports/csv.py. PDF export is
blocked on [NEEDS INPUT] submission format per docs/31_phase9_plan.md
lines 289-291.
"""

from flask import (
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.core.security.rbac import has_permission
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.regulatory.approval import ApprovalError
from app.tenants.regulatory.exports.csv import export_csv
from app.tenants.regulatory.models import Return
from app.tenants.regulatory.permissions import (
    REGULATORY_APPROVE,
    REGULATORY_READ,
)
from app.tenants.regulatory.service import RegulatoryError, ReturnService
from app.tenants.regulatory.services.dashboard_service import (
    list_definitions,
    list_returns,
)
from app.tenants.regulatory.transitions import InvalidTransition

from .blueprint import bp


@bp.route("/", strict_slashes=False)
@login_required
def index():
    if not has_permission(current_user, REGULATORY_READ):
        abort(403)
    from app.tenants.regulatory.services.dashboard_service import (
        compute_deadlines,
    )

    tenant_id = current_user.tenant_id
    return render_template(
        "regulatory/index.html",
        returns=list_returns(tenant_id),
        definitions=list_definitions(tenant_id),
        deadlines=compute_deadlines(tenant_id),
    )


@bp.route("/returns/<int:return_id>/export")
@login_required
def export_return(return_id):
    """Stream a filed return as a CSV download.

    Uses REGULATORY_READ (ADR-0046 does not split export from read;
    a future ADR may introduce REGULATORY_EXPORT if segregation of
    duties demands it -- see Phase 5 report.view/report.export
    precedent). Format is fixed to csv for now; PDF when 1c unblocks.
    """
    if not has_permission(current_user, REGULATORY_READ):
        abort(403)

    fmt = request.args.get("format", "csv")
    if fmt != "csv":
        abort(
            400,
            description=f"format={fmt!r} not supported; only csv is implemented",
        )

    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()

    if not return_.body:
        abort(400, description="return has no body to export")

    try:
        csv_text = export_csv(return_)
    except RegulatoryError as exc:
        current_app.logger.error(
            "regulatory_export_failed return_id=%s code=%s",
            return_id,
            exc.code,
        )
        abort(500, description=f"export failed: {exc.code}")

    return _csv_response(csv_text, filename=_export_filename(return_))


def _csv_response(content, *, filename):
    """CSV download response with Content-Disposition attachment.

    Matches reports/routes.py::_csv_response -- filename passed without
    extension, .csv appended here.
    """
    return Response(
        content,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={filename}.csv",
        },
    )


def _export_filename(return_):
    """Filename for a CSV export, without the .csv extension.

    Format: {code-with-dashes}-{period_start}-to-{period_end}
    Falls back to id-only when definition is None (RLS scope miss or
    partial catalogue row).
    """
    if return_.definition is None:
        return f"return-{return_.id}"
    code = return_.definition.code.replace(".", "-")
    return f"{code}-{return_.period_start.isoformat()}" f"-to-{return_.period_end.isoformat()}"


# ---------------------------------------------------------------------------
# Return lifecycle: detail + transitions (Phase 9 Part 1d)
# ---------------------------------------------------------------------------


@bp.route("/returns/<int:return_id>")
@login_required
def return_detail(return_id):
    """View a single return: body, status, submission history."""
    if not has_permission(current_user, REGULATORY_READ):
        abort(403)
    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()
    submissions = sorted(
        return_.submissions or [],
        key=lambda s: s.id,
        reverse=True,
    )
    return render_template(
        "regulatory/return_detail.html",
        return_=return_,
        submissions=submissions,
        can_approve=has_permission(current_user, REGULATORY_APPROVE),
    )


def _refuse_response(return_id, action, exc):
    """Common refusal path: rollback, flash error code, redirect to detail."""
    from app.extensions import db

    db.session.rollback()
    code = getattr(exc, "code", "error")
    flash(f"{action} refused: {code}", "danger")
    return redirect(url_for("regulatory.return_detail", return_id=return_id))


@bp.route("/returns/<int:return_id>/ready-for-review", methods=["POST"])
@login_required
def ready_for_review_return(return_id):
    if not has_permission(current_user, REGULATORY_READ):
        abort(403)
    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()
    # mark_ready_for_review requires a closed period id covering the
    # return's period_end. Draft returns have period_close_id=None by
    # the ck_returns_draft_no_close constraint, so we look up the
    # covering closed period here.
    close = (
        AccountingPeriod.query.filter(
            AccountingPeriod.tenant_id == current_user.tenant_id,
            AccountingPeriod.status == "closed",
            AccountingPeriod.start_date <= return_.period_end,
            AccountingPeriod.end_date >= return_.period_end,
        )
        .order_by(AccountingPeriod.start_date.desc())
        .first()
    )
    if close is None:
        flash(
            "Ready-for-review refused: no closed period covers the return end date",
            "danger",
        )
        return redirect(url_for("regulatory.return_detail", return_id=return_id))

    try:
        ReturnService.mark_ready_for_review(
            return_,
            period_close_id=close.id,
        )
        from app.extensions import db

        db.session.commit()
        flash("Return marked ready for review.", "success")
    except (RegulatoryError, InvalidTransition, ApprovalError) as exc:
        return _refuse_response(return_id, "Ready-for-review", exc)
    return redirect(url_for("regulatory.return_detail", return_id=return_id))


@bp.route("/returns/<int:return_id>/approve", methods=["POST"])
@login_required
def approve_return(return_id):
    if not has_permission(current_user, REGULATORY_APPROVE):
        abort(403)
    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()
    try:
        ReturnService.approve(return_, approver=current_user)
        from app.extensions import db

        db.session.commit()
        flash("Return approved.", "success")
    except (RegulatoryError, InvalidTransition, ApprovalError) as exc:
        return _refuse_response(return_id, "Approve", exc)
    return redirect(url_for("regulatory.return_detail", return_id=return_id))


@bp.route("/returns/<int:return_id>/submit", methods=["POST"])
@login_required
def submit_return(return_id):
    if not has_permission(current_user, REGULATORY_APPROVE):
        abort(403)
    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()
    try:
        ReturnService.submit(return_, submitter=current_user)
        from app.extensions import db

        db.session.commit()
        flash("Return submitted.", "success")
    except (RegulatoryError, InvalidTransition, ApprovalError) as exc:
        return _refuse_response(return_id, "Submit", exc)
    return redirect(url_for("regulatory.return_detail", return_id=return_id))


@bp.route("/returns/<int:return_id>/acknowledge", methods=["POST"])
@login_required
def acknowledge_return(return_id):
    if not has_permission(current_user, REGULATORY_APPROVE):
        abort(403)
    return_ = Return.query.filter_by(
        id=return_id,
        tenant_id=current_user.tenant_id,
    ).first_or_404()
    ack_ref = (request.form.get("ack_ref") or "").strip() or None
    try:
        ReturnService.acknowledge(
            return_,
            ack_ref=ack_ref,
            actor_id=current_user.id,
        )
        from app.extensions import db

        db.session.commit()
        flash("Return acknowledged.", "success")
    except (RegulatoryError, InvalidTransition, ApprovalError) as exc:
        return _refuse_response(return_id, "Acknowledge", exc)
    return redirect(url_for("regulatory.return_detail", return_id=return_id))


# ---------------------------------------------------------------------------
# Platform-admin cross-tenant dashboard (Part 1e)
# ---------------------------------------------------------------------------


@bp.route("/admin/dashboard")
@login_required
def admin_dashboard():
    """Cross-tenant filing status for platform admins (tenant_id is None).

    RLS-bypassed via set_platform_admin(True) for the duration of the
    request -- the query iterates all active tenants. The contextvar is
    cleared on the way out so subsequent requests in the same thread
    are unaffected (though Flask request teardown also clears it).
    """
    if current_user.tenant_id is not None:
        abort(403)

    from app.core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
    )
    from app.tenants.regulatory.services.dashboard_service import (
        compute_admin_summary,
    )

    try:
        set_platform_admin(True)
        summary = compute_admin_summary()
    finally:
        clear_platform_admin()

    return render_template(
        "regulatory/admin_dashboard.html",
        summary=summary,
    )
