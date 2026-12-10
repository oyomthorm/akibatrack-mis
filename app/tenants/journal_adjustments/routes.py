"""Journal-adjustment routes (Phase 5 Part 3, ADR-0043).

Same permission-check pattern as the bank module: a `before_request`
hook resolves the current user and aborts early on total denial.
Per-route permission requirements (prepare vs approve) are checked
inside each handler because they differ by action.
"""

from __future__ import annotations

from flask import (
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user

from app.core.security.rbac import has_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.journal_adjustments.blueprint import bp
from app.tenants.journal_adjustments.classification import (
    STATUS_BADGES,
    STATUS_LABELS,
    JournalAdjustmentError,
)
from app.tenants.journal_adjustments.forms import (
    PrepareForm,
    RejectForm,
    VoidForm,
)
from app.tenants.journal_adjustments.models import JournalAdjustment
from app.tenants.journal_adjustments.permissions import (
    JOURNAL_APPROVE,
    JOURNAL_PREPARE,
    JOURNAL_READ,
)
from app.tenants.journal_adjustments.services import adjustment_service


def _resolve_current_user():
    try:
        if current_user and getattr(current_user, "is_authenticated", False):
            return current_user
    except (RuntimeError, AttributeError):
        pass
    for attr in ("current_user", "user"):
        u = getattr(g, attr, None)
        if u is not None:
            return u
    return None


def _require(permission: str) -> None:
    user = _resolve_current_user()
    if user is None or not has_permission(user, permission):
        abort(403)


@bp.before_request
def _require_any_journal_permission():
    if get_tenant_id() is None:
        abort(404)
    user = _resolve_current_user()
    if user is None:
        abort(403)
    if not (
        has_permission(user, JOURNAL_READ)
        or has_permission(user, JOURNAL_PREPARE)
        or has_permission(user, JOURNAL_APPROVE)
    ):
        abort(403)


def _actor_id() -> int | None:
    user = _resolve_current_user()
    return getattr(user, "id", None) if user is not None else None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"], strict_slashes=False)
def index():
    tenant_id = get_tenant_id()
    rows = (
        db.session.query(JournalAdjustment)
        .filter_by(tenant_id=tenant_id)
        .order_by(JournalAdjustment.id.desc())
        .limit(100)
        .all()
    )
    return render_template(
        "journal_adjustments/index.html",
        adjustments=rows,
        status_labels=STATUS_LABELS,
        status_badges=STATUS_BADGES,
        can_prepare=has_permission(_resolve_current_user(), JOURNAL_PREPARE),
    )


@bp.route("/new", methods=["GET", "POST"])
def new():
    _require(JOURNAL_PREPARE)
    tenant_id = get_tenant_id()
    form = PrepareForm()

    # Prefill from query params on GET. This is the Part 2.5 wiring
    # (ADR-0042 §D11): the bank module's `prepare_adjustment` route
    # redirects here with `reference`, `description`, `reason`,
    # `period_year`, `period_month`, and `lines_hint`. Only the first
    # time — once the form is submitted, `request.args` is empty and
    # the form's own POST data takes over.
    if request.method == "GET":
        prefill = request.args
        if "reference" in prefill:
            form.reference.data = prefill["reference"]
        if "description" in prefill:
            form.description.data = prefill["description"]
        if "reason" in prefill:
            form.reason.data = prefill["reason"]
        if "period_year" in prefill:
            try:
                form.period_year.data = int(prefill["period_year"])
            except (ValueError, TypeError):
                pass
        if "period_month" in prefill:
            try:
                form.period_month.data = int(prefill["period_month"])
            except (ValueError, TypeError):
                pass
        if "lines_hint" in prefill:
            form.lines.data = prefill["lines_hint"]

    if form.validate_on_submit():
        try:
            adj = adjustment_service.prepare(
                tenant_id,
                reference=form.reference.data,
                description=form.description.data,
                reason=form.reason.data,
                period_year=form.period_year.data,
                period_month=form.period_month.data,
                lines=form.lines.data,
                actor_id=_actor_id(),
            )
            db.session.commit()
            flash(
                f"Draft adjustment #{adj.id} created — submit it for approval.",
                "success",
            )
            return redirect(url_for("journal_adjustments.detail", adjustment_id=adj.id))
        except JournalAdjustmentError as exc:
            db.session.rollback()
            flash(f"Prepare failed — {exc}", "danger")

    return render_template("journal_adjustments/new.html", form=form)


@bp.route("/<int:adjustment_id>", methods=["GET"])
def detail(adjustment_id):
    tenant_id = get_tenant_id()
    adj = db.session.get(JournalAdjustment, adjustment_id)
    if adj is None or adj.tenant_id != tenant_id:
        abort(404)

    user = _resolve_current_user()
    return render_template(
        "journal_adjustments/detail.html",
        adj=adj,
        status_labels=STATUS_LABELS,
        status_badges=STATUS_BADGES,
        reject_form=RejectForm(),
        void_form=VoidForm(),
        can_prepare=has_permission(user, JOURNAL_PREPARE),
        can_approve=has_permission(user, JOURNAL_APPROVE),
    )


@bp.route("/<int:adjustment_id>/submit", methods=["POST"])
def submit(adjustment_id):
    _require(JOURNAL_PREPARE)
    tenant_id = get_tenant_id()
    try:
        adj = adjustment_service.submit(tenant_id, adjustment_id, actor_id=_actor_id())
        db.session.commit()
        flash(f"Adjustment #{adj.id} submitted for approval.", "success")
    except JournalAdjustmentError as exc:
        db.session.rollback()
        flash(f"Submit failed — {exc}", "danger")
    return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))


@bp.route("/<int:adjustment_id>/approve", methods=["POST"])
def approve(adjustment_id):
    _require(JOURNAL_APPROVE)
    tenant_id = get_tenant_id()
    try:
        adj = adjustment_service.approve(tenant_id, adjustment_id, actor_id=_actor_id())
        db.session.commit()
        flash(
            f"Adjustment #{adj.id} approved and posted to the GL.",
            "success",
        )
    except JournalAdjustmentError as exc:
        db.session.rollback()
        flash(f"Approve failed — {exc}", "danger")
    return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))


@bp.route("/<int:adjustment_id>/reject", methods=["POST"])
def reject(adjustment_id):
    _require(JOURNAL_APPROVE)
    tenant_id = get_tenant_id()
    form = RejectForm()
    if not form.validate_on_submit():
        flash("Rejection reason required.", "danger")
        return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))
    try:
        adj = adjustment_service.reject(
            tenant_id,
            adjustment_id,
            actor_id=_actor_id(),
            reason=form.reason.data,
        )
        db.session.commit()
        flash(f"Adjustment #{adj.id} rejected.", "warning")
    except JournalAdjustmentError as exc:
        db.session.rollback()
        flash(f"Reject failed — {exc}", "danger")
    return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))


@bp.route("/<int:adjustment_id>/void", methods=["POST"])
def void(adjustment_id):
    _require(JOURNAL_APPROVE)
    tenant_id = get_tenant_id()
    form = VoidForm()
    if not form.validate_on_submit():
        flash("Void reason required.", "danger")
        return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))
    try:
        adj = adjustment_service.void(
            tenant_id,
            adjustment_id,
            actor_id=_actor_id(),
            reason=form.reason.data,
        )
        db.session.commit()
        flash(
            f"Adjustment #{adj.id} voided; journal entry reversed.",
            "warning",
        )
    except JournalAdjustmentError as exc:
        db.session.rollback()
        flash(f"Void failed — {exc}", "danger")
    return redirect(url_for("journal_adjustments.detail", adjustment_id=adjustment_id))
