"""Routes for the Accounting module.

Phase 3 provides a single read-only viewer: the trial balance at
`/accounting/trial-balance`. Phase 5 will add the full accounting
UI: journal entry list and detail, manual journal entry, financial
statements, bank reconciliation, and fixed assets.
"""

from __future__ import annotations

from datetime import date, datetime

from flask import (
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.core.security.maker_checker import (
    ApproverError,
    validate_approver,
)
from app.core.security.rbac import require_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.blueprint import bp
from app.tenants.accounting.forms import ClosePeriodForm, ReopenPeriodForm
from app.tenants.accounting.models import AccountingPeriod
from app.tenants.accounting.permissions import (
    ACCOUNTING_READ,
    PERIOD_CLOSE,
    PERIOD_REOPEN,
)
from app.tenants.accounting.services.period_close_service import (
    PeriodCloseService,
    PeriodError,
    _fiscal_year_start_month,
)
from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
)


def _parse_date(raw: str | None) -> date | None:
    """Parse ``YYYY-MM-DD``. Returns None on anything else."""
    if not raw:
        return None
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


@bp.route("/", methods=["GET"])
@login_required
@require_permission(ACCOUNTING_READ)
def index():
    """Landing page for the accounting module.

    Redirects the caller to the trial balance — the only page that
    exists in Phase 3. Phase 5 will replace this with an accounting
    dashboard.
    """
    from flask import redirect, url_for

    return redirect(url_for("accounting.trial_balance"))


@bp.route("/trial-balance", methods=["GET"])
@login_required
@require_permission(ACCOUNTING_READ)
def trial_balance():
    """Show the trial balance as of a given date."""
    as_of = _parse_date(request.args.get("as_of"))
    include_zero = request.args.get("include_zero") in (
        "1",
        "true",
        "yes",
        "on",
    )

    tb = TrialBalanceService.compute(
        as_of=as_of,
        include_zero=include_zero,
    )

    return render_template(
        "accounting/trial_balance.html",
        tb=tb,
        include_zero=include_zero,
    )


# ---------------------------------------------------------------------------
# Accounting periods (Phase 5 Part 4, ADR-0044 §D11)
# ---------------------------------------------------------------------------


@bp.route("/periods", methods=["GET"])
@login_required
@require_permission(PERIOD_CLOSE)
def periods_list():
    """List the tenant's accounting periods (month and fiscal-year rows)."""
    tenant_id = get_tenant_id()
    periods = (
        AccountingPeriod.query.filter_by(tenant_id=tenant_id)
        .order_by(
            AccountingPeriod.start_date.desc(),
            AccountingPeriod.period_type,
        )
        .all()
    )
    return render_template("accounting/periods_list.html", periods=periods)


@bp.route("/periods/close", methods=["GET", "POST"])
@login_required
@require_permission(PERIOD_CLOSE)
def periods_close():
    """Close a month (lock only) or a fiscal year (lock + closing entry).

    Two-step form (ADR-0058 D4): period selection first, then approver
    credentials on a re-render. Approver must be distinct from the
    initiator and hold ``period.close``. First submit short-circuits
    before calling the service; second submit validates the approver
    then closes.
    """
    form = ClosePeriodForm()

    # Step 1: user filled period details but no approver yet.
    if form.validate_on_submit() and not form.approver_username.data:
        return render_template(
            "accounting/period_close.html",
            form=form,
            approval_required=True,
        )

    if form.validate_on_submit():
        tenant_id = get_tenant_id()

        # Step 2: validate the distinct approver (ADR-0058 D4).
        try:
            approver_id = validate_approver(
                tenant_id=tenant_id,
                originator_user_id=current_user.id,
                required_permission=PERIOD_CLOSE,
                approver_username=form.approver_username.data,
                approver_password=form.approver_password.data,
            )
        except ApproverError as exc:
            _msgs = {
                "approval_required": ("Approver credentials are required for period close."),
                "approval_invalid_credentials": ("Approver credentials are incorrect."),
                "self_approval_refused": (
                    "The approver cannot be the same person as the " "close initiator."
                ),
                "approver_lacks_permission": (
                    "The approver does not have permission to close " "periods."
                ),
            }
            flash(_msgs.get(exc.code, f"Approval failed: {exc.code}."), "error")
            return render_template(
                "accounting/period_close.html",
                form=form,
                approval_required=True,
            )

        try:
            from app.core.security.audit import emit_audit_event

            if form.period_type.data == "month":
                emit_audit_event(
                    action="sod.critical_path_approved",
                    entity="accounting_periods",
                    entity_id=None,
                    old_value=None,
                    new_value={
                        "operation": "close_month",
                        "period_type": "month",
                        "year": form.year.data,
                        "month": form.month.data,
                        "initiated_by": current_user.id,
                        "approved_by": approver_id,
                    },
                    tenant_id=tenant_id,
                    actor_user_id=approver_id,
                )
                period = PeriodCloseService.close_month(
                    tenant_id=tenant_id,
                    year=form.year.data,
                    month=form.month.data,
                    user=current_user,
                    approver_id=approver_id,
                )
                flash(f"Closed {period.label}.", "success")
            else:
                fsm = _fiscal_year_start_month(tenant_id)
                start = date(form.year.data, fsm, 1)
                emit_audit_event(
                    action="sod.critical_path_approved",
                    entity="accounting_periods",
                    entity_id=None,
                    old_value=None,
                    new_value={
                        "operation": "close_year",
                        "period_type": "year",
                        "year": form.year.data,
                        "fiscal_year_start_month": fsm,
                        "initiated_by": current_user.id,
                        "approved_by": approver_id,
                    },
                    tenant_id=tenant_id,
                    actor_user_id=approver_id,
                )
                period = PeriodCloseService.close_year(
                    tenant_id=tenant_id,
                    fiscal_year_start=start,
                    user=current_user,
                    approver_id=approver_id,
                )
                note = (
                    f" with closing entry #{period.closing_entry_id}"
                    if period.closing_entry_id
                    else " (no entry — zero activity)"
                )
                flash(f"Closed {period.label}{note}.", "success")
            db.session.commit()
            return redirect(url_for("accounting.periods_list"))
        except PeriodError as e:
            db.session.rollback()
            flash(f"Cannot close: {e.code} - {e}", "error")
            return render_template(
                "accounting/period_close.html",
                form=form,
                approval_required=True,
            )

    return render_template(
        "accounting/period_close.html",
        form=form,
        approval_required=False,
    )


@bp.route("/periods/<int:period_id>", methods=["GET"])
@login_required
@require_permission(PERIOD_CLOSE)
def period_detail(period_id: int):
    """Detail for one period. Shows closing entry link for fiscal years."""
    tenant_id = get_tenant_id()
    period = AccountingPeriod.query.filter_by(
        tenant_id=tenant_id,
        id=period_id,
    ).first_or_404()
    return render_template("accounting/period_detail.html", period=period)


@bp.route("/periods/<int:period_id>/reopen", methods=["GET", "POST"])
@login_required
@require_permission(PERIOD_REOPEN)
def period_reopen(period_id: int):
    """Reopen a closed period. Fiscal years reverse their closing entry."""
    tenant_id = get_tenant_id()
    period = AccountingPeriod.query.filter_by(
        tenant_id=tenant_id,
        id=period_id,
    ).first_or_404()
    form = ReopenPeriodForm()
    if form.validate_on_submit():
        try:
            PeriodCloseService.reopen(
                period=period,
                user=current_user,
                reason=form.reason.data,
            )
            db.session.commit()
            flash(f"Reopened {period.label}.", "success")
            return redirect(url_for("accounting.periods_list"))
        except PeriodError as e:
            db.session.rollback()
            flash(f"Cannot reopen: {e.code} - {e}", "error")
    return render_template(
        "accounting/period_reopen.html",
        form=form,
        period=period,
    )
