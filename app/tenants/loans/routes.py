"""Loans blueprint routes.

Part 1: product CRUD.
Part 2: loan applications and guarantors.
Part 3: approval workflow (review, approve, reject, revise-rejected).
Part 4: loan accounts (create-from-application, disburse, schedule,
write off).

The application routes cover every state the state machine reaches;
the loan-account routes sit under `/loans/accounts/` and are gated by
`loans.disburse` and `loans.writeoff` as appropriate.
"""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.core.security.rbac import require_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.loans.blueprint import bp
from app.tenants.loans.forms import (
    CollateralForm,
    DisburseForm,
    GuarantorForm,
    LoanApplicationForm,
    LoanProductForm,
    RejectionForm,
    RepaymentForm,
    ReviewForm,
    WriteOffForm,
)
from app.tenants.loans.models import (
    Loan,
    LoanApplication,
    LoanProduct,
)
from app.tenants.loans.services import (
    application_service,
    approval_service,
    collateral_service as cs,
    guarantor_service,
    loan_service,
    product_service,
    repayment_service,
)
from app.tenants.loans.services.application_service import ApplicationError
from app.tenants.loans.services.collateral_service import CollateralError
from app.tenants.loans.services.guarantor_service import GuarantorError
from app.tenants.members.models import Member

# ---------------------------------------------------------------------------
# Products (Phase 4 Part 1)
# ---------------------------------------------------------------------------


@bp.route("/products/")
@login_required
@require_permission("loans.read")
def products_list():
    products = product_service.list_products()
    return render_template("loans/products/list.html", products=products)


@bp.route("/products/new", methods=["GET", "POST"])
@login_required
@require_permission("loans.product.manage")
def product_create():
    form = LoanProductForm()
    if form.validate_on_submit():
        try:
            product = product_service.create_product(form)
            flash(f"Product {product.code} created.", "success")
            return redirect(url_for("loans.product_detail", product_id=product.id))
        except ValueError as exc:
            flash(str(exc), "danger")
    return render_template("loans/products/form.html", form=form, product=None)


@bp.route("/products/<int:product_id>")
@login_required
@require_permission("loans.read")
def product_detail(product_id):
    product = db.session.get(LoanProduct, product_id)
    if product is None:
        abort(404)
    return render_template("loans/products/detail.html", product=product)


@bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission("loans.product.manage")
def product_edit(product_id):
    product = db.session.get(LoanProduct, product_id)
    if product is None:
        abort(404)
    form = LoanProductForm(obj=product)
    if form.validate_on_submit():
        try:
            product = product_service.update_product(product, form)
            flash(f"Product {product.code} updated.", "success")
            return redirect(url_for("loans.product_detail", product_id=product.id))
        except ValueError as exc:
            flash(str(exc), "danger")
    return render_template("loans/products/form.html", form=form, product=product)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _populate_application_choices(form: LoanApplicationForm) -> None:
    """Fill the member and product selectors for the current tenant.

    Called before `validate_on_submit()`. Without this, WTForms
    rejects the POSTed choice as "not a valid choice" because the
    choice list is empty at instantiation time.
    """
    members = (
        db.session.query(Member)
        .filter(
            Member.tenant_id == get_tenant_id(),
            Member.status == "active",
            Member.deleted_at.is_(None),
        )
        .order_by(Member.first_name, Member.last_name)
        .all()
    )
    form.member_id.choices = [
        (m.id, f"{m.member_no} — {m.first_name} {m.last_name}") for m in members
    ]

    products = (
        db.session.query(LoanProduct)
        .filter(
            LoanProduct.tenant_id == get_tenant_id(),
            LoanProduct.active.is_(True),
        )
        .order_by(LoanProduct.code)
        .all()
    )
    form.product_id.choices = [(p.id, f"{p.code} — {p.name}") for p in products]


def _populate_guarantor_choices(
    form: GuarantorForm,
    application: LoanApplication,
) -> None:
    """Fill the guarantor selector with active members, excluding the
    applicant (who cannot self-guarantee)."""
    members = (
        db.session.query(Member)
        .filter(
            Member.tenant_id == get_tenant_id(),
            Member.status == "active",
            Member.deleted_at.is_(None),
            Member.id != application.member_id,
        )
        .order_by(Member.first_name, Member.last_name)
        .all()
    )
    form.member_id.choices = [
        (m.id, f"{m.member_no} — {m.first_name} {m.last_name}") for m in members
    ]


def _active_products_for_hint() -> list[LoanProduct]:
    """Return active products for the create-form's "Product terms"
    helper card. Same list as `_populate_application_choices`, no
    duplication of the query in the template."""
    return (
        db.session.query(LoanProduct)
        .filter(
            LoanProduct.tenant_id == get_tenant_id(),
            LoanProduct.active.is_(True),
        )
        .order_by(LoanProduct.code)
        .all()
    )


# ---------------------------------------------------------------------------
# Applications — list and create (Phase 4 Part 2)
# ---------------------------------------------------------------------------


@bp.route("/applications/")
@login_required
@require_permission("loans.read")
def applications_list():
    status = request.args.get("status") or None
    applications = application_service.list_by_status(status=status)
    rows = []
    for app in applications:
        member = db.session.get(Member, app.member_id)
        product = db.session.get(LoanProduct, app.product_id)
        rows.append({"application": app, "member": member, "product": product})
    return render_template(
        "loans/applications/list.html",
        rows=rows,
        status_filter=status,
    )


@bp.route("/applications/new", methods=["GET", "POST"])
@login_required
@require_permission("loans.apply")
def application_create():
    form = LoanApplicationForm()
    _populate_application_choices(form)

    if form.validate_on_submit():
        try:
            application = application_service.create(
                member_id=int(form.member_id.data),
                product_id=int(form.product_id.data),
                requested_amount=form.requested_amount.data,
                requested_term_months=int(form.requested_term_months.data),
                purpose=form.purpose.data,
            )
            flash(
                f"Application #{application.id} created in draft.",
                "success",
            )
            return redirect(
                url_for(
                    "loans.application_detail",
                    application_id=application.id,
                )
            )
        except ApplicationError as exc:
            flash(exc.message, "danger")

    return render_template(
        "loans/applications/form.html",
        form=form,
        application=None,
        products_hint=_active_products_for_hint(),
    )


# ---------------------------------------------------------------------------
# Applications — detail and edit
# ---------------------------------------------------------------------------


@bp.route("/applications/<int:application_id>")
@login_required
@require_permission("loans.read")
def application_detail(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    member = db.session.get(Member, application.member_id)
    product = db.session.get(LoanProduct, application.product_id)
    guarantor_form = GuarantorForm()
    if application.status == "draft":
        _populate_guarantor_choices(guarantor_form, application)
    actions = approval_service.available_actions(application, current_user)
    return render_template(
        "loans/applications/detail.html",
        application=application,
        member=member,
        product=product,
        guarantor_form=guarantor_form,
        actions=actions,
        items=cs.list_for_application(application_id),
    )


@bp.route("/applications/<int:application_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission("loans.apply")
def application_edit(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    if application.status != "draft":
        flash("Only draft applications can be edited.", "warning")
        return redirect(
            url_for(
                "loans.application_detail",
                application_id=application.id,
            )
        )

    if request.method == "GET":
        form = LoanApplicationForm(obj=application)
    else:
        form = LoanApplicationForm()
    _populate_application_choices(form)

    if form.validate_on_submit():
        try:
            application = application_service.update(
                application,
                requested_amount=form.requested_amount.data,
                requested_term_months=int(form.requested_term_months.data),
                purpose=form.purpose.data,
            )
            flash("Application updated.", "success")
            return redirect(
                url_for(
                    "loans.application_detail",
                    application_id=application.id,
                )
            )
        except ApplicationError as exc:
            flash(exc.message, "danger")

    return render_template(
        "loans/applications/form.html",
        form=form,
        application=application,
        products_hint=_active_products_for_hint(),
    )


# ---------------------------------------------------------------------------
# Applications — Part 2 state transitions (POST-only)
# ---------------------------------------------------------------------------


@bp.route("/applications/<int:application_id>/submit", methods=["POST"])
@login_required
@require_permission("loans.apply")
def application_submit(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        application_service.submit(
            application,
            actor_id=current_user.id,
        )
        flash(
            f"Application #{application.id} submitted for review.",
            "success",
        )
    except ApplicationError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


@bp.route("/applications/<int:application_id>/withdraw", methods=["POST"])
@login_required
@require_permission("loans.apply")
def application_withdraw(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        application_service.withdraw(
            application,
            actor_id=current_user.id,
        )
        flash(
            f"Application #{application.id} withdrawn.",
            "success",
        )
    except ApplicationError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


@bp.route("/applications/<int:application_id>/revise", methods=["POST"])
@login_required
@require_permission("loans.apply")
def application_revise(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        application_service.revise_from_withdrawn(
            application,
            actor_id=current_user.id,
        )
        flash(
            f"Application #{application.id} returned to draft.",
            "success",
        )
    except ApplicationError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


# ---------------------------------------------------------------------------
# Guarantors (Phase 4 Part 2)
# ---------------------------------------------------------------------------


@bp.route(
    "/applications/<int:application_id>/guarantors/new",
    methods=["POST"],
)
@login_required
@require_permission("loans.apply")
def guarantor_add(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)

    form = GuarantorForm()
    _populate_guarantor_choices(form, application)
    if form.validate_on_submit():
        try:
            guarantor_service.add(
                application,
                member_id=int(form.member_id.data),
                pledged_amount=form.pledged_amount.data,
                actor_id=current_user.id,
            )
            flash("Guarantor added.", "success")
        except GuarantorError as exc:
            flash(exc.message, "danger")
    else:
        for errors in form.errors.values():
            for err in errors:
                flash(err, "danger")

    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


@bp.route(
    "/applications/<int:application_id>/guarantors/<int:guarantor_id>/delete",
    methods=["POST"],
)
@login_required
@require_permission("loans.apply")
def guarantor_remove(application_id, guarantor_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        guarantor_service.remove(
            application,
            guarantor_id=guarantor_id,
        )
        flash("Guarantor removed.", "success")
    except GuarantorError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


@bp.route("/guarantors/<int:guarantor_id>/accept", methods=["POST"])
@login_required
@require_permission("loans.apply")
def guarantor_accept(guarantor_id):
    guarantor = guarantor_service.get(guarantor_id)
    if guarantor is None:
        abort(404)
    try:
        guarantor_service.accept(guarantor, actor_id=current_user.id)
        flash("Guarantee accepted.", "success")
    except GuarantorError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=guarantor.application_id,
        )
    )


@bp.route("/guarantors/<int:guarantor_id>/decline", methods=["POST"])
@login_required
@require_permission("loans.apply")
def guarantor_decline(guarantor_id):
    guarantor = guarantor_service.get(guarantor_id)
    if guarantor is None:
        abort(404)
    try:
        guarantor_service.decline(guarantor, actor_id=current_user.id)
        flash("Guarantee declined.", "success")
    except GuarantorError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=guarantor.application_id,
        )
    )


# ---------------------------------------------------------------------------
# Applications — approval workflow (Phase 4 Part 3)
# ---------------------------------------------------------------------------


@bp.route("/applications/<int:application_id>/review", methods=["GET", "POST"])
@login_required
@require_permission("loans.review")
def application_review(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    form = ReviewForm()
    if request.method == "POST" and form.validate_on_submit():
        try:
            application_service.review(
                application,
                actor_id=current_user.id,
                notes=form.review_notes.data,
            )
            flash(
                f"Application #{application.id} moved to under review.",
                "success",
            )
        except ApplicationError as exc:
            flash(exc.message, "danger")
        return redirect(
            url_for(
                "loans.application_detail",
                application_id=application.id,
            )
        )
    return render_template(
        "loans/applications/review.html",
        application=application,
        form=form,
    )


@bp.route("/applications/<int:application_id>/reject", methods=["GET", "POST"])
@login_required
@require_permission("loans.reject")
def application_reject(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    form = RejectionForm()
    if request.method == "POST" and form.validate_on_submit():
        try:
            application_service.reject(
                application,
                actor_id=current_user.id,
                code=form.rejection_code.data,
                reason=form.rejection_reason.data,
            )
            flash(
                f"Application #{application.id} rejected.",
                "success",
            )
        except ApplicationError as exc:
            flash(exc.message, "danger")
        return redirect(
            url_for(
                "loans.application_detail",
                application_id=application.id,
            )
        )
    return render_template(
        "loans/applications/reject.html",
        application=application,
        form=form,
    )


@bp.route("/applications/<int:application_id>/approve", methods=["POST"])
@login_required
@require_permission("loans.read")
def application_approve(application_id):
    """POST-only. The route's base permission is `loans.read`; the
    tier-specific approval permission is asserted by the service.

    A tier-permission failure aborts 403 (matches the RBAC
    convention on every other route). Other refusals — large loan
    still in submitted, self-approval — flash and redirect, because
    they are business-state refusals, not access refusals.
    """
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        application_service.approve(application, actor=current_user)
        flash(
            f"Application #{application.id} approved.",
            "success",
        )
    except ApplicationError as exc:
        if exc.code == "permission_denied":
            abort(403)
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


@bp.route(
    "/applications/<int:application_id>/revise-rejected",
    methods=["POST"],
)
@login_required
@require_permission("loans.apply")
def application_revise_rejected(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    try:
        application_service.revise_from_rejected(
            application,
            actor_id=current_user.id,
        )
        flash(
            f"Application #{application.id} returned to draft.",
            "success",
        )
    except ApplicationError as exc:
        flash(exc.message, "danger")
    return redirect(
        url_for(
            "loans.application_detail",
            application_id=application.id,
        )
    )


# ---------------------------------------------------------------------------
# Loans — Phase 4 Part 4
#
# Every render_template path drops the redundant `loans/` prefix
# (the blueprint template root is `templates/`). Every url_for to
# `application_detail` uses `application_id`, matching the endpoint
# signature. On service refusals the routes redirect back to the
# detail page after flashing — same shape as `application_approve` —
# so the user cannot re-submit the same form and re-trigger the same
# refusal.
# ---------------------------------------------------------------------------


@bp.route("/accounts/", methods=["GET"])
@login_required
@require_permission("loans.read")
def list_loans():
    loans = Loan.query.order_by(Loan.created_at.desc()).all()
    return render_template("loans/list.html", loans=loans)


@bp.route("/accounts/<int:loan_id>", methods=["GET"])
@login_required
@require_permission("loans.read")
def loan_detail(loan_id):
    loan = db.get_or_404(Loan, loan_id)
    member = db.session.get(Member, loan.member_id)
    product = db.session.get(LoanProduct, loan.product_id)
    return render_template(
        "loans/detail.html",
        loan=loan,
        member=member,
        product=product,
    )


@bp.route("/accounts/<int:loan_id>/schedule", methods=["GET"])
@login_required
@require_permission("loans.read")
def loan_schedule(loan_id):
    loan = db.get_or_404(Loan, loan_id)
    return render_template("loans/schedule.html", loan=loan)


@bp.route("/accounts/from-application/<int:app_id>", methods=["POST"])
@login_required
@require_permission("loans.disburse")
def create_loan_from_application(app_id):
    application = db.get_or_404(LoanApplication, app_id)
    try:
        loan = loan_service.create_from_application(
            application,
            actor_id=current_user.id,
        )
        db.session.commit()
    except loan_service.LoanServiceError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(
            url_for(".application_detail", application_id=app_id),
        )
    return redirect(url_for(".loan_detail", loan_id=loan.id))


@bp.route("/accounts/<int:loan_id>/disburse", methods=["GET", "POST"])
@login_required
@require_permission("loans.disburse")
def disburse_loan(loan_id):
    loan = db.get_or_404(Loan, loan_id)
    form = DisburseForm()
    if form.validate_on_submit():
        try:
            loan_service.disburse(
                loan,
                disbursement_date=form.disbursement_date.data,
                first_due_date=form.first_due_date.data,
                actor_id=current_user.id,
            )
            db.session.commit()
            flash("Loan disbursed.", "success")
        except loan_service.LoanServiceError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        return redirect(url_for(".loan_detail", loan_id=loan.id))
    return render_template("loans/disburse.html", loan=loan, form=form)


@bp.route("/accounts/<int:loan_id>/write-off", methods=["GET", "POST"])
@login_required
@require_permission("loans.writeoff")
def write_off_loan(loan_id):
    loan = db.get_or_404(Loan, loan_id)
    form = WriteOffForm()
    if form.validate_on_submit():
        try:
            loan_service.write_off(
                loan,
                reason=form.reason.data,
                actor_id=current_user.id,
            )
            db.session.commit()
            flash("Loan written off.", "success")
        except loan_service.LoanServiceError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        return redirect(url_for(".loan_detail", loan_id=loan.id))
    return render_template("loans/writeoff.html", loan=loan, form=form)


@bp.route("/accounts/<int:loan_id>/repay", methods=["GET", "POST"])
@login_required
@require_permission("loans.repay")
def repay_loan(loan_id):
    loan = db.get_or_404(Loan, loan_id)
    form = RepaymentForm()
    if form.validate_on_submit():
        try:
            repayment_service.post(
                loan,
                amount=form.amount.data,
                posting_date=form.repayment_date.data,
                actor_id=current_user.id,
            )
            db.session.commit()
            flash("Repayment posted.", "success")
        except loan_service.LoanServiceError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        return redirect(url_for(".loan_detail", loan_id=loan.id))
    return render_template("loans/repay.html", loan=loan, form=form)


# ---------------------------------------------------------------------------
# Reports — ADR-0035 §D10 (read-only, never posts)
# ---------------------------------------------------------------------------


@bp.route("/reports/aging")
@login_required
@require_permission("loans.read")  # match existing loans index gate
def aging_report():
    """Aging distribution + required allowance as of today.

    Read-only (ADR-0035 §D10). Never posts. The month-end posting is
    `flask loans provision`; this route just shows what the next run
    would compute.
    """
    from datetime import date as _date
    from decimal import Decimal

    from sqlalchemy import func

    from app.core.tenancy.context import get_tenant_id
    from app.tenants.accounting.models import GLAccount, JournalLine
    from app.tenants.loans.models import Loan
    from app.tenants.loans.services import aging, provision_service

    tenant_id = get_tenant_id()
    as_of = _date.today()
    rates = provision_service._load_rates(tenant_id)

    # Aggregate by bucket. Same query/filter as provision_service.run_provision
    # so the report and the run cannot diverge on scope.
    buckets: dict[str, dict] = {
        b: {
            "bucket": b,
            "label": _BUCKET_LABELS[b],
            "dpd_range": _BUCKET_RANGES[b],
            "rate": rates.get(b, Decimal("0")),
            "loan_count": 0,
            "outstanding_principal": Decimal("0"),
            "required_amount": Decimal("0"),
        }
        for b in ("1", "2", "3", "4", "5")
    }

    loans = (
        db.session.query(Loan)
        .filter(
            Loan.tenant_id == tenant_id,
            Loan.status.in_(("active", "in_arrears", "suspended")),
            Loan.balance_principal > 0,
        )
        .all()
    )

    total_required = Decimal("0")
    for loan in loans:
        # Match provision_service.run_provision: suspended loans keep
        # their frozen DPD; everyone else is recomputed as-of today.
        if loan.status != "suspended":
            dpd = aging.compute_dpd(loan, as_of=as_of)
        else:
            dpd = loan.days_past_due or 0

        bucket = aging.aging_bucket(dpd)
        required = provision_service.compute_required(
            principal=loan.balance_principal,
            bucket=bucket,
            rates=rates,
        )
        agg = buckets[bucket]
        agg["loan_count"] += 1
        agg["outstanding_principal"] += Decimal(str(loan.balance_principal))
        agg["required_amount"] += required
        total_required += required

    # Current allowance = DR-CR on 1090, negated (allowance is CR-built).
    gl = db.session.query(GLAccount).filter_by(tenant_id=tenant_id, code="1090").first()
    current_allowance = Decimal("0")
    if gl is not None:
        dr, cr = (
            db.session.query(
                func.coalesce(func.sum(JournalLine.debit), 0),
                func.coalesce(func.sum(JournalLine.credit), 0),
            )
            .filter(
                JournalLine.tenant_id == tenant_id,
                JournalLine.account_id == gl.id,
            )
            .first()
        )
        current_allowance = Decimal(str(cr)) - Decimal(str(dr))

    gap = total_required - current_allowance

    return render_template(
        "loans/reports/aging.html",
        as_of=as_of,
        buckets=list(buckets.values()),
        total_required=total_required,
        current_allowance=current_allowance,
        gap=gap,
        loan_count=len(loans),
    )


_BUCKET_LABELS = {
    "1": "Performing",
    "2": "Watch",
    "3": "Substandard",
    "4": "Doubtful",
    "5": "Loss",
}
_BUCKET_RANGES = {
    "1": "0–30",
    "2": "31–90",
    "3": "91–180",
    "4": "181–365",
    "5": "365+",
}

# ---------------------------------------------------------------------------
# Phase 10.1 -- collateral register (ADR-0053 D7)
# ---------------------------------------------------------------------------


@bp.route("/applications/<int:application_id>/collateral")
@login_required
@require_permission("loans.read")
def collateral_list(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)
    items = cs.list_for_application(application_id)
    return render_template(
        "loans/collateral/list.html",
        application=application,
        items=items,
    )


@bp.route(
    "/applications/<int:application_id>/collateral/new",
    methods=["GET", "POST"],
)
@login_required
@require_permission("loans.collateral.manage")
def collateral_new(application_id):
    application = application_service.get(application_id)
    if application is None:
        abort(404)

    form = CollateralForm()
    if form.validate_on_submit():
        try:
            cs.create_for_application(
                application,
                kind=form.collateral_kind.data,
                description=form.description.data,
                owner_name=form.owner_name.data,
                estimated_value=form.estimated_value.data,
                valuation_date=form.valuation_date.data,
                registration_number=form.registration_number.data or None,
                is_insured=bool(form.is_insured.data),
                insurance_expiry=form.insurance_expiry.data,
                notes=form.notes.data or None,
                actor_id=current_user.id,
            )
            flash("Collateral recorded.", "success")
            return redirect(
                url_for(
                    "loans.application_detail",
                    application_id=application.id,
                )
            )
        except CollateralError as exc:
            flash(exc.message, "danger")

    return render_template(
        "loans/collateral/form.html",
        application=application,
        form=form,
    )


@bp.route("/collateral/<int:collateral_id>")
@login_required
@require_permission("loans.read")
def collateral_detail(collateral_id):
    c = cs.get(collateral_id)
    if c is None:
        abort(404)
    application = application_service.get(c.loan_application_id) if c.loan_application_id else None
    loan = db.session.get(Loan, c.loan_id) if c.loan_id else None
    return render_template(
        "loans/collateral/detail.html",
        collateral=c,
        application=application,
        loan=loan,
    )


@bp.route("/collateral/<int:collateral_id>/release", methods=["POST"])
@login_required
@require_permission("loans.collateral.manage")
def collateral_release(collateral_id):
    c = cs.get(collateral_id)
    if c is None:
        abort(404)
    try:
        cs.release(
            c,
            actor_id=current_user.id,
            reason="Manually released",
        )
        flash("Collateral released.", "success")
    except CollateralError as exc:
        flash(exc.message, "danger")
    return redirect(url_for("loans.collateral_detail", collateral_id=c.id))


@bp.route("/collateral/<int:collateral_id>/foreclose", methods=["POST"])
@login_required
@require_permission("loans.collateral.manage")
def collateral_foreclose(collateral_id):
    c = cs.get(collateral_id)
    if c is None:
        abort(404)
    try:
        cs.mark_foreclosed(
            c,
            actor_id=current_user.id,
            reason="Loan defaulted",
        )
        flash("Collateral marked as foreclosed.", "success")
    except CollateralError as exc:
        flash(exc.message, "danger")
    return redirect(url_for("loans.collateral_detail", collateral_id=c.id))


@bp.route("/collateral/<int:collateral_id>/attach", methods=["POST"])
@login_required
@require_permission("loans.collateral.manage")
def collateral_attach(collateral_id):
    c = cs.get(collateral_id)
    if c is None:
        abort(404)
    loan_id = request.form.get("loan_id", type=int)
    if not loan_id:
        flash("Loan ID is required to attach collateral.", "danger")
        return redirect(url_for("loans.collateral_detail", collateral_id=c.id))
    loan = db.session.get(Loan, loan_id)
    if loan is None:
        abort(404)
    try:
        cs.attach_to_loan(c, loan=loan, actor_id=current_user.id)
        flash("Collateral attached to loan.", "success")
    except CollateralError as exc:
        flash(exc.message, "danger")
    return redirect(url_for("loans.collateral_detail", collateral_id=c.id))
