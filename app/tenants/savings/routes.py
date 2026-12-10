"""Routes for the Savings module.

Part 2 delivers the product catalogue and the account lifecycle.
Part 3 adds deposit and withdrawal; Part 4 adds interest posting;
Part 9 adds the passbook.

Blueprint: ``savings``, url_prefix ``/savings``.
"""

from __future__ import annotations

from datetime import date

from flask import (
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.core.security.features import require_feature
from app.core.security.rbac import require_permission
from app.tenants.members.services.member_service import MemberService
from app.tenants.savings import permissions as perm
from app.tenants.savings.blueprint import bp
from app.tenants.savings.forms import (
    CloseAccountForm,
    DepositForm,
    OpenAccountForm,
    ProductForm,
    RateForm,
    WithdrawForm,
)
from app.tenants.savings.services import (
    account_service,
    maker_checker_service,
    passbook_service,
    product_service,
    transaction_service,
)
from app.tenants.savings.services.account_service import (
    AccountError,
    AccountNotFound,
)
from app.tenants.savings.services.maker_checker_service import (
    MakerCheckerError,
)
from app.tenants.savings.services.product_service import (
    ProductError,
    ProductNotFound,
)
from app.tenants.savings.services.transaction_service import (
    TransactionError,
)

# ---------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"])
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def index():
    """Redirect the module root to the product list."""
    return redirect(url_for("savings.list_products"))


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


@bp.route("/products", methods=["GET"])
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def list_products():
    products = product_service.list_products()
    return render_template(
        "savings/products/list.html",
        products=products,
    )


@bp.route("/products/new", methods=["GET", "POST"])
@login_required
@require_permission(perm.SAVINGS_PRODUCT_MANAGE)
@require_feature("savings")
def new_product():
    form = ProductForm()
    if form.validate_on_submit():
        try:
            product = product_service.create_product(
                code=form.code.data,
                name=form.name.data,
                description=form.description.data or None,
                interest_method=form.interest_method.data,
                interest_rate=form.interest_rate.data,
                minimum_balance=form.minimum_balance.data,
                monthly_fee=form.monthly_fee.data,
                term_months=form.term_months.data or None,
                active=form.active.data,
            )
            flash(f"Product {product.code!r} created.", "success")
            return redirect(url_for("savings.product_detail", product_id=product.id))
        except ProductError as exc:
            flash(str(exc), "error")
    return render_template(
        "savings/products/form.html",
        form=form,
        product=None,
    )


@bp.route("/products/<int:product_id>", methods=["GET"])
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def product_detail(product_id: int):
    try:
        product = product_service.get_product(product_id)
    except ProductNotFound:
        abort(404)
    rates = product_service.rate_history(product.id)
    rate_form = RateForm()
    return render_template(
        "savings/products/detail.html",
        product=product,
        rates=rates,
        rate_form=rate_form,
    )


@bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(perm.SAVINGS_PRODUCT_MANAGE)
@require_feature("savings")
def edit_product(product_id: int):
    try:
        product = product_service.get_product(product_id)
    except ProductNotFound:
        abort(404)

    form = ProductForm(obj=product)
    # ``code`` is immutable; keep it displayed but do not let the user
    # submit a change through the form.
    if request.method == "GET":
        form.code.data = product.code
    if form.validate_on_submit():
        try:
            product_service.update_product(
                product.id,
                name=form.name.data,
                description=form.description.data or None,
                interest_method=form.interest_method.data,
                minimum_balance=form.minimum_balance.data,
                monthly_fee=form.monthly_fee.data,
                term_months=form.term_months.data or None,
            )
            flash("Product updated.", "success")
            return redirect(url_for("savings.product_detail", product_id=product.id))
        except ProductError as exc:
            flash(str(exc), "error")
    return render_template(
        "savings/products/form.html",
        form=form,
        product=product,
    )


@bp.route("/products/<int:product_id>/activate", methods=["POST"])
@login_required
@require_permission(perm.SAVINGS_PRODUCT_MANAGE)
@require_feature("savings")
def activate_product(product_id: int):
    try:
        product_service.activate_product(product_id)
    except ProductNotFound:
        abort(404)
    flash("Product activated.", "success")
    return redirect(url_for("savings.product_detail", product_id=product_id))


@bp.route("/products/<int:product_id>/deactivate", methods=["POST"])
@login_required
@require_permission(perm.SAVINGS_PRODUCT_MANAGE)
@require_feature("savings")
def deactivate_product(product_id: int):
    try:
        product_service.deactivate_product(product_id)
    except ProductNotFound:
        abort(404)
    flash("Product deactivated.", "success")
    return redirect(url_for("savings.product_detail", product_id=product_id))


@bp.route("/products/<int:product_id>/rates/new", methods=["POST"])
@login_required
@require_permission(perm.SAVINGS_PRODUCT_MANAGE)
@require_feature("savings")
def add_rate(product_id: int):
    try:
        product_service.get_product(product_id)
    except ProductNotFound:
        abort(404)
    form = RateForm()
    if form.validate_on_submit():
        try:
            product_service.set_rate(
                product_id,
                annual_rate=form.annual_rate.data,
                effective_from=form.effective_from.data,
            )
            flash("Rate added.", "success")
        except ProductError as exc:
            flash(str(exc), "error")
    else:
        flash("Please correct the rate form.", "error")
    return redirect(url_for("savings.product_detail", product_id=product_id))


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------


@bp.route("/accounts", methods=["GET"])
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def list_accounts():
    member_id = request.args.get("member_id", type=int)
    product_id = request.args.get("product_id", type=int)
    status = request.args.get("status") or None
    try:
        accounts = account_service.list_accounts(
            member_id=member_id,
            product_id=product_id,
            status=status,
        )
    except AccountError as exc:
        flash(str(exc), "error")
        accounts = []
    return render_template(
        "savings/accounts/list.html",
        accounts=accounts,
        filter_member_id=member_id,
        filter_product_id=product_id,
        filter_status=status,
    )


@bp.route("/accounts/new", methods=["GET", "POST"])
@login_required
@require_permission(perm.SAVINGS_TRANSACT)
@require_feature("savings")
def new_account():
    form = OpenAccountForm()

    # Product choices — the tenant's active products.
    products = product_service.list_products(active_only=True)
    form.product_id.choices = [(p.id, f"{p.code} — {p.name}") for p in products]

    # Member choices — active members of the current tenant. The
    # dropdown is capped at a reasonable size; a SACCO with many
    # thousands of members should get a searchable picker rather
    # than a dropdown, which is a Phase 4 or later improvement.
    members, _total = MemberService.list_for_tenant(
        status="active",
        per_page=500,
    )
    form.member_id.choices = [
        (m.id, f"{m.member_no} — {m.first_name} {m.last_name}") for m in members
    ]

    if form.validate_on_submit():
        try:
            account = account_service.open_account(
                member_id=form.member_id.data,
                product_id=form.product_id.data,
                account_no=form.account_no.data or None,
            )
            flash(
                f"Account {account.account_no} opened.",
                "success",
            )
            return redirect(url_for("savings.account_detail", account_id=account.id))
        except AccountError as exc:
            flash(str(exc), "error")

    return render_template(
        "savings/accounts/form.html",
        form=form,
    )


@bp.route("/accounts/<int:account_id>", methods=["GET"])
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def account_detail(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)
    close_form = CloseAccountForm()
    return render_template(
        "savings/accounts/detail.html",
        account=account,
        close_form=close_form,
    )


@bp.route("/accounts/<int:account_id>/close", methods=["POST"])
@login_required
@require_permission(perm.SAVINGS_APPROVE)
@require_feature("savings")
def close_account(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)
    form = CloseAccountForm()
    if not form.validate_on_submit():
        abort(400)
    try:
        account_service.close_account(
            account_id,
            closed_by_user_id=getattr(current_user, "id", None),
            force=form.force.data,
        )
        flash("Account closed.", "success")
    except AccountError as exc:
        flash(str(exc), "error")
    return redirect(url_for("savings.account_detail", account_id=account.id))


# ---------------------------------------------------------------------------
# Money movements
# ---------------------------------------------------------------------------


@bp.route(
    "/accounts/<int:account_id>/deposit",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.SAVINGS_TRANSACT)
@require_feature("savings")
def deposit(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    form = DepositForm()
    if form.validate_on_submit():
        try:
            txn = transaction_service.deposit(
                account_id=account.id,
                amount=form.amount.data,
                actor_id=getattr(current_user, "id", None),
                notes=form.notes.data or None,
            )
            flash(
                f"Deposit of {txn.amount} posted to " f"{account.account_no}.",
                "success",
            )
            return redirect(
                url_for(
                    "savings.account_detail",
                    account_id=account.id,
                )
            )
        except TransactionError as exc:
            flash(str(exc), "error")

    return render_template(
        "savings/accounts/deposit.html",
        form=form,
        account=account,
    )


@bp.route(
    "/accounts/<int:account_id>/withdraw",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.SAVINGS_TRANSACT)
@require_feature("savings")
def withdraw(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    form = WithdrawForm()
    maker_id = getattr(current_user, "id", None)

    if form.validate_on_submit():
        amount = form.amount.data
        needs_approval = maker_checker_service.is_required(
            account.tenant_id,
            amount,
        )

        # Step 1 of an above-threshold withdrawal: re-render with the
        # approver section visible. Nothing is created yet (ADR-0025 §D9).
        if needs_approval and not form.approver_username.data:
            return render_template(
                "savings/accounts/withdraw.html",
                form=form,
                account=account,
                approval_required=True,
            )

        try:
            approver_id = maker_checker_service.require_approval(
                tenant_id=account.tenant_id,
                amount=amount,
                maker_user_id=maker_id,
                approver_username=form.approver_username.data or None,
                approver_password=form.approver_password.data or None,
            )
            txn = transaction_service.withdraw(
                account_id=account.id,
                amount=amount,
                actor_id=maker_id,
                approver_id=approver_id,
                approval_reason=form.approval_reason.data or None,
                notes=form.notes.data or None,
                override_minimum=form.override_minimum.data,
            )
            flash(
                f"Withdrawal of {txn.amount} posted from " f"{account.account_no}.",
                "success",
            )
            return redirect(
                url_for(
                    "savings.account_detail",
                    account_id=account.id,
                )
            )
        except MakerCheckerError as exc:
            flash(_approval_message(exc.code), "error")
            return render_template(
                "savings/accounts/withdraw.html",
                form=form,
                account=account,
                approval_required=needs_approval,
            )
        except TransactionError as exc:
            flash(str(exc), "error")

    return render_template(
        "savings/accounts/withdraw.html",
        form=form,
        account=account,
        approval_required=False,
    )


def _approval_message(code: str) -> str:
    """Map a MakerCheckerError code to a user-facing message."""
    return {
        "approval_required": "This withdrawal exceeds the approval threshold. "
        "An approver must sign.",
        "approval_invalid_credentials": "Approver credentials are incorrect.",
        "self_approval_refused": "The approver cannot be the person who initiated "
        "the withdrawal.",
        "approver_lacks_permission": "The approver does not have permission to approve "
        "withdrawals.",
    }.get(code, f"Approval failed: {code}.")


# ---------------------------------------------------------------------------
# Passbook (Part 9)
# ---------------------------------------------------------------------------


@bp.route(
    "/accounts/<int:account_id>/passbook",
    methods=["GET"],
)
@login_required
@require_permission(perm.SAVINGS_READ)
@require_feature("savings")
def passbook(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    start = request.args.get("start", type=date.fromisoformat)
    end = request.args.get("end", type=date.fromisoformat)

    ctx = passbook_service.passbook_context(
        account=account,
        start=start,
        end=end,
    )
    _audit_print(
        action="savings.passbook.print",
        entity_type="savings_account",
        entity_id=account.id,
    )
    return render_template("savings/passbook.html", **ctx)


def _audit_print(
    *,
    action: str,
    entity_type: str,
    entity_id: int,
) -> None:
    """Record an audit row for a statement print.

    Best-effort: if the audit service is not importable (e.g. during
    a partial deployment), log and continue rather than fail the
    print. A missing audit row is recoverable; a failed print is not.
    """
    try:
        from app.tenants.audit.services.audit_service import (
            AuditService,
        )

        AuditService.record(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_user_id=getattr(current_user, "id", None),
        )
    except (ImportError, AttributeError):
        from flask import current_app

        current_app.logger.warning(
            "audit_service_unavailable_for_statement_print action=%s",
            action,
        )
