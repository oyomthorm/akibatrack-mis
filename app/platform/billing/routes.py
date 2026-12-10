from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import MarkPaidForm, MomoForm, VoidForm
from .permissions import BILLING_READ, BILLING_WRITE
from .services.invoice_service import InvoiceService
from .services.momo_billing_service import MomoBillingService


@bp.route("/")
@login_required
@require_permission(BILLING_READ)
def list_invoices():
    status = request.args.get("status") or None
    invoices = InvoiceService.list_for_tenant(status=status)
    return render_template("billing/list.html", invoices=invoices, status=status)


@bp.route("/<int:invoice_id>")
@login_required
@require_permission(BILLING_READ)
def view_invoice(invoice_id):
    invoice = InvoiceService.get(invoice_id) or abort(404)
    return render_template(
        "billing/detail.html",
        invoice=invoice,
        mark_form=MarkPaidForm(),
        void_form=VoidForm(),
        momo_form=MomoForm(),
    )


@bp.route("/<int:invoice_id>/mark-paid", methods=["POST"])
@login_required
@require_permission(BILLING_WRITE)
def mark_paid(invoice_id):
    invoice = InvoiceService.get(invoice_id) or abort(404)
    form = MarkPaidForm()
    if form.validate_on_submit():
        InvoiceService.mark_paid(
            invoice,
            method=form.method.data,
            reference=form.reference.data or None,
            actor_id=getattr(current_user, "id", None),
            amount=form.amount.data,
        )
        flash("Invoice marked paid.", "success")
    else:
        flash("Invalid payment data.", "danger")
    return redirect(url_for("billing.view_invoice", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/void", methods=["POST"])
@login_required
@require_permission(BILLING_WRITE)
def void_invoice(invoice_id):
    invoice = InvoiceService.get(invoice_id) or abort(404)
    form = VoidForm()
    if form.validate_on_submit():
        InvoiceService.void(
            invoice,
            actor_id=getattr(current_user, "id", None),
            reason=form.reason.data,
        )
        flash("Invoice voided.", "info")
    else:
        flash("A reason is required to void an invoice.", "danger")
    return redirect(url_for("billing.view_invoice", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/pay-momo", methods=["POST"])
@login_required
@require_permission(BILLING_WRITE)
def pay_momo(invoice_id):
    invoice = InvoiceService.get(invoice_id) or abort(404)
    form = MomoForm()
    if form.validate_on_submit():
        payload = MomoBillingService.initiate_payment(invoice, form.msisdn.data)
        flash(f"MoMo request sent (ref {payload['reference']}).", "success")
    else:
        flash("Invalid phone number.", "danger")
    return redirect(url_for("billing.view_invoice", invoice_id=invoice.id))


@bp.route("/<int:invoice_id>/receipt")
@login_required
@require_permission(BILLING_READ)
def receipt(invoice_id):
    invoice = InvoiceService.get(invoice_id) or abort(404)
    return render_template("billing/receipt.html", invoice=invoice)
