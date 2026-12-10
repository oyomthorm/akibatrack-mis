"""Routes for the Shares module.

Part 5 delivers the product catalogue, share accounts, and the three
transaction flows (purchase, redeem with override, transfer).
Part 6a adds dividends; Part 6b adds certificates; Part 9 adds the
share statement.

Blueprint: ``shares``, url_prefix ``/shares``.

Transaction boundary
--------------------
The service layer uses ``flush()``, not ``commit()`` — the caller
owns the boundary. These routes therefore call ``db.session.commit()``
after each successful service invocation and before the redirect.
A missing commit here means the service's work is discarded when the
request context is torn down, even though the flash fires and the
redirect succeeds. See ``tests/integration/test_ui_smoke.py`` for the
regression test that catches this class of bug.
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
from sqlalchemy import select

from app.core.security.features import require_feature
from app.core.security.rbac import require_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.shares import permissions as perm
from app.tenants.shares.blueprint import bp
from app.tenants.shares.forms import (
    DividendDeclarationForm,
    PurchaseForm,
    RedeemForm,
    ShareProductForm,
    TransferForm,
)
from app.tenants.shares.models import (
    DividendAllocation,
    DividendDeclaration,
)
from app.tenants.shares.services import (
    account_service,
    certificate_service,
    dividend_service,
    product_service,
    statement_service,
    transaction_service,
)
from app.tenants.shares.services.account_service import (
    AccountNotFound,
)
from app.tenants.shares.services.certificate_service import (
    CertificateError,
)
from app.tenants.shares.services.dividend_service import DividendError
from app.tenants.shares.services.product_service import (
    ProductError,
    ProductNotFound,
)
from app.tenants.shares.services.transaction_service import SharesError

# ---------------------------------------------------------------------------
# Landing
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"])
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def index():
    return redirect(url_for("shares.list_products"))


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


@bp.route("/products", methods=["GET"])
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def list_products():
    products = product_service.list_products()
    return render_template(
        "shares/products/list.html",
        products=products,
    )


@bp.route("/products/new", methods=["GET", "POST"])
@login_required
@require_permission(perm.SHARES_PRODUCT_MANAGE)
@require_feature("shares")
def new_product():
    form = ShareProductForm()
    if form.validate_on_submit():
        try:
            product = product_service.create_product(
                code=form.code.data,
                name=form.name.data,
                par_value=form.par_value.data,
                description=form.description.data or None,
                minimum_shares=form.minimum_shares.data,
                active=form.active.data,
            )
            db.session.commit()
            flash(f"Product {product.code!r} created.", "success")
            return redirect(url_for("shares.edit_product", product_id=product.id))
        except ProductError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template(
        "shares/products/form.html",
        form=form,
        product=None,
    )


@bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(perm.SHARES_PRODUCT_MANAGE)
@require_feature("shares")
def edit_product(product_id: int):
    try:
        product = product_service.get_product(product_id)
    except ProductNotFound:
        abort(404)

    form = ShareProductForm(obj=product)
    if request.method == "GET":
        form.code.data = product.code

    if form.validate_on_submit():
        try:
            product_service.update_product(
                product.id,
                name=form.name.data,
                description=form.description.data or None,
                minimum_shares=form.minimum_shares.data,
            )
            db.session.commit()
            flash("Product updated.", "success")
            return redirect(url_for("shares.edit_product", product_id=product.id))
        except ProductError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template(
        "shares/products/form.html",
        form=form,
        product=product,
    )


@bp.route("/products/<int:product_id>/activate", methods=["POST"])
@login_required
@require_permission(perm.SHARES_PRODUCT_MANAGE)
@require_feature("shares")
def activate_product(product_id: int):
    try:
        product_service.activate_product(product_id)
    except ProductNotFound:
        abort(404)
    db.session.commit()
    flash("Product activated.", "success")
    return redirect(url_for("shares.list_products"))


@bp.route("/products/<int:product_id>/deactivate", methods=["POST"])
@login_required
@require_permission(perm.SHARES_PRODUCT_MANAGE)
@require_feature("shares")
def deactivate_product(product_id: int):
    try:
        product_service.deactivate_product(product_id)
    except ProductNotFound:
        abort(404)
    db.session.commit()
    flash("Product deactivated.", "success")
    return redirect(url_for("shares.list_products"))


# ---------------------------------------------------------------------------
# Accounts and register
# ---------------------------------------------------------------------------


@bp.route("/accounts", methods=["GET"])
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def list_accounts():
    member_id = request.args.get("member_id", type=int)
    product_id = request.args.get("product_id", type=int)
    accounts = account_service.list_accounts(
        member_id=member_id,
        product_id=product_id,
    )
    below = {a.id: account_service.below_minimum(a) for a in accounts}
    return render_template(
        "shares/accounts/list.html",
        accounts=accounts,
        below_minimum=below,
        filter_member_id=member_id,
        filter_product_id=product_id,
    )


@bp.route("/accounts/<int:account_id>", methods=["GET"])
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def account_detail(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)
    return render_template(
        "shares/accounts/detail.html",
        account=account,
        below_minimum=account_service.below_minimum(account),
    )


@bp.route("/register", methods=["GET"])
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def register():
    """The member holdings register: every account, grouped by member."""
    accounts = account_service.list_accounts()
    by_member: dict[int, list] = {}
    for acct in accounts:
        by_member.setdefault(acct.member_id, []).append(acct)
    return render_template(
        "shares/register.html",
        by_member=by_member,
    )


# ---------------------------------------------------------------------------
# Money movements
# ---------------------------------------------------------------------------


@bp.route(
    "/accounts/<int:account_id>/purchase",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.SHARES_TRANSACT)
@require_feature("shares")
def purchase(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    form = PurchaseForm()
    if form.validate_on_submit():
        try:
            txn = transaction_service.purchase(
                account_id=account.id,
                shares=form.shares.data,
                actor_id=getattr(current_user, "id", None),
                notes=form.notes.data or None,
            )
            db.session.commit()
            flash(
                f"Purchased {txn.shares} shares for " f"{txn.amount} UGX.",
                "success",
            )
            return redirect(url_for("shares.account_detail", account_id=account.id))
        except SharesError as exc:
            db.session.rollback()
            flash(_txn_message(exc.code), "error")

    return render_template(
        "shares/buy.html",
        form=form,
        account=account,
    )


@bp.route(
    "/accounts/<int:account_id>/redeem",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.SHARES_TRANSACT)
@require_feature("shares")
def redeem(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    form = RedeemForm()
    allows_override = transaction_service.tenant_allows_override(
        account.tenant_id,
    )
    actor_id = getattr(current_user, "id", None)

    if form.validate_on_submit():
        try:
            txn = transaction_service.redeem(
                account_id=account.id,
                shares=form.shares.data,
                actor_id=actor_id,
                override_username=form.override_username.data or None,
                override_password=form.override_password.data or None,
                override_reason=form.override_reason.data or None,
                notes=form.notes.data or None,
            )
            db.session.commit()
            flash(
                f"Redeemed {txn.shares} shares for " f"{txn.amount} UGX.",
                "success",
            )
            return redirect(url_for("shares.account_detail", account_id=account.id))
        except SharesError as exc:
            db.session.rollback()
            # Below minimum: if the tenant permits override and no
            # credentials were supplied yet, show the second step.
            if (
                exc.code == "below_share_minimum"
                and allows_override
                and not form.override_username.data
            ):
                return render_template(
                    "shares/redeem.html",
                    form=form,
                    account=account,
                    allows_override=True,
                    show_override=True,
                )
            flash(_txn_message(exc.code), "error")

    return render_template(
        "shares/redeem.html",
        form=form,
        account=account,
        allows_override=allows_override,
        show_override=False,
    )


@bp.route(
    "/accounts/<int:account_id>/transfer",
    methods=["GET", "POST"],
)
@login_required
@require_permission(perm.SHARES_TRANSACT)
@require_feature("shares")
def transfer(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    form = TransferForm()
    if form.validate_on_submit():
        try:
            t_out, _t_in = transaction_service.transfer(
                source_account_id=account.id,
                destination_member_id=form.destination_member_id.data,
                shares=form.shares.data,
                actor_id=getattr(current_user, "id", None),
                notes=form.notes.data or None,
            )
            db.session.commit()
            flash(
                f"Transferred {t_out.shares} shares to member "
                f"{form.destination_member_id.data}.",
                "success",
            )
            return redirect(url_for("shares.account_detail", account_id=account.id))
        except SharesError as exc:
            db.session.rollback()
            flash(_txn_message(exc.code), "error")

    return render_template(
        "shares/transfer.html",
        form=form,
        account=account,
    )


# ---------------------------------------------------------------------------
# Certificate (Part 6b, ADR-0030)
# ---------------------------------------------------------------------------


@bp.route(
    "/accounts/<int:account_id>/certificate",
    methods=["GET"],
)
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def certificate(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    try:
        ctx = certificate_service.certificate_context(account=account)
    except CertificateError as exc:
        flash(_certificate_message(exc.code), "error")
        return redirect(url_for("shares.account_detail", account_id=account.id))

    return render_template(
        "shares/certificate.html",
        account=account,
        **ctx,
    )


# ---------------------------------------------------------------------------
# Statement (Part 9)
# ---------------------------------------------------------------------------


@bp.route(
    "/accounts/<int:account_id>/statement",
    methods=["GET"],
)
@login_required
@require_permission(perm.SHARES_READ)
@require_feature("shares")
def statement(account_id: int):
    try:
        account = account_service.get_account(account_id)
    except AccountNotFound:
        abort(404)

    start = request.args.get("start", type=date.fromisoformat)
    end = request.args.get("end", type=date.fromisoformat)

    ctx = statement_service.statement_context(
        account=account,
        start=start,
        end=end,
    )
    _audit_print(
        action="shares.statement.print",
        entity_type="share_account",
        entity_id=account.id,
    )
    return render_template("shares/statement.html", **ctx)


# ---------------------------------------------------------------------------
# Dividends (Part 6a, ADR-0029)
# ---------------------------------------------------------------------------


@bp.route("/dividends", methods=["GET"])
@login_required
@require_permission(perm.SHARES_DIVIDEND_READ)
@require_feature("shares")
def list_dividends():
    tenant_id = get_tenant_id()
    declarations = (
        db.session.execute(
            select(DividendDeclaration)
            .where(DividendDeclaration.tenant_id == tenant_id)
            .order_by(DividendDeclaration.ex_date.desc())
        )
        .scalars()
        .all()
    )
    return render_template(
        "shares/dividends/list.html",
        declarations=declarations,
    )


@bp.route("/dividends/new", methods=["GET", "POST"])
@login_required
@require_permission(perm.SHARES_DIVIDEND_DECLARE)
@require_feature("shares")
def new_dividend():
    form = DividendDeclarationForm()
    if form.validate_on_submit():
        try:
            declaration = dividend_service.declare_and_allocate(
                total_amount=form.total_amount.data,
                declared_on=form.declared_on.data,
                ex_date=form.ex_date.data,
                declared_by_user_id=getattr(current_user, "id", None),
                notes=form.notes.data or None,
            )
            db.session.commit()
        except DividendError as exc:
            db.session.rollback()
            flash(_dividend_message(exc.code), "error")
        else:
            flash(
                f"Dividend #{declaration.id} allocated across "
                f"{len(declaration.allocations)} accounts.",
                "success",
            )
            return redirect(
                url_for(
                    "shares.dividend_detail",
                    declaration_id=declaration.id,
                )
            )
    return render_template(
        "shares/dividends/new.html",
        form=form,
    )


@bp.route(
    "/dividends/<int:declaration_id>",
    methods=["GET"],
)
@login_required
@require_permission(perm.SHARES_DIVIDEND_READ)
@require_feature("shares")
def dividend_detail(declaration_id: int):
    tenant_id = get_tenant_id()
    declaration = db.session.execute(
        select(DividendDeclaration).where(
            DividendDeclaration.tenant_id == tenant_id,
            DividendDeclaration.id == declaration_id,
        )
    ).scalar_one_or_none()
    if declaration is None:
        abort(404)
    allocations = (
        db.session.execute(
            select(DividendAllocation)
            .where(
                DividendAllocation.tenant_id == tenant_id,
                DividendAllocation.declaration_id == declaration.id,
            )
            .order_by(DividendAllocation.amount.desc())
        )
        .scalars()
        .all()
    )
    return render_template(
        "shares/dividends/detail.html",
        declaration=declaration,
        allocations=allocations,
    )


# ---------------------------------------------------------------------------
# Audit helper
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Error-code → user message
# ---------------------------------------------------------------------------


def _txn_message(code: str) -> str:
    return {
        "invalid_count": "The number of shares must be a positive integer.",
        "insufficient_shares": "The account does not hold that many shares.",
        "below_share_minimum": "This operation would leave the member below the "
        "product's minimum holding.",
        "override_reason_required": "An override requires a reason.",
        "override_invalid_credentials": "Approver credentials are incorrect.",
        "override_cannot_be_self": "The approver cannot be the person requesting the " "override.",
        "override_lacks_permission": "The approver does not hold shares.override_minimum.",
        "override_not_allowed": "This tenant does not permit below-minimum overrides.",
        "override_credentials_required": "Approver username and password are required.",
        "product_inactive": "The product is not active.",
        "account_not_found": "Share account not found.",
        "destination_member_not_active": "The destination member is not found or not active.",
    }.get(code, f"Operation failed: {code}.")


def _dividend_message(code: str) -> str:
    return {
        "invalid_amount": "The total amount must be greater than zero.",
        "ex_date_in_future": "The ex-date cannot be in the future.",
        "ex_date_before_declared_on": "The ex-date must be on or after the declared-on date.",
        "no_eligible_holders": "No share accounts held shares at the ex-date.",
        "allocation_residual_out_of_range": "The allocation produced an inconsistent residual; "
        "the declaration was not posted. Report this to the "
        "platform team.",
    }.get(code, "The dividend could not be declared.")


def _certificate_message(code: str) -> str:
    return {
        "no_shares_held": "The account holds no shares, so no certificate can be " "issued.",
        "below_share_minimum": "This holding is below the product's minimum. To obtain "
        "a certificate, buy more shares or exit the SACCO.",
        "product_not_found": "The share product could not be loaded.",
    }.get(code, "The certificate could not be issued.")
