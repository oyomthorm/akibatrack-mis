"""Invoice generation, payment, and lifecycle."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func

from ....core.tenancy.context import get_tenant_id
from ....extensions import db
from ..models import Invoice, InvoiceLine, Payment


class InvoiceService:
    # ---- numbering -----------------------------------------------------

    @staticmethod
    def _next_invoice_number(tenant_id: int, issue_year: int | None = None) -> str:
        """Sequential per tenant, e.g. INV-2026-000001."""
        year = issue_year or datetime.now(UTC).year
        prefix = f"INV-{year}-"
        last = (
            db.session.query(Invoice.invoice_number)
            .filter(Invoice.tenant_id == tenant_id, Invoice.invoice_number.like(prefix + "%"))
            .order_by(Invoice.invoice_number.desc())
            .limit(1)
            .scalar()
        )
        if last:
            try:
                seq = int(last.rsplit("-", 1)[-1]) + 1
            except ValueError:
                seq = 1
        else:
            seq = 1
        return f"{prefix}{seq:06d}"

    # ---- generation ----------------------------------------------------

    @staticmethod
    def generate_for_subscription(sub, period_start, period_end) -> Invoice:
        """
        Create a draft invoice for a subscription over [period_start, period_end).
        One line for the plan's monthly fee (prorated by day count for partial months).
        """
        tenant_id = sub.tenant_id
        plan = sub.plan
        days = max((period_end - period_start).days, 1)

        invoice = Invoice(
            tenant_id=tenant_id,
            subscription_id=sub.id,
            invoice_number=InvoiceService._next_invoice_number(tenant_id),
            period_start=period_start,
            period_end=period_end,
            issue_date=datetime.now(UTC),
            due_date=period_start + timedelta(days=7),
            currency=plan.currency if plan else "UGX",
            status="draft",
            subtotal=0,
            tax=0,
            total=0,
        )
        db.session.add(invoice)
        db.session.flush()  # get invoice.id

        if plan and plan.monthly_price:
            unit = plan.monthly_price
            line = InvoiceLine(
                tenant_id=tenant_id,
                invoice_id=invoice.id,
                description=f"{plan.name} plan â€” {days} day(s)",
                quantity=days,
                unit_price=(unit / 30) if days != 30 else unit,
            )
            line.compute_amount()
            db.session.add(line)

        invoice.recalc_totals()
        invoice.status = "issued"
        db.session.commit()
        return invoice

    # ---- payment -------------------------------------------------------

    @staticmethod
    def mark_paid(
        invoice: Invoice, method: str, reference: str, actor_id: int | None = None, amount=None
    ) -> Invoice:
        """
        Record a payment against an invoice. Idempotent: if the invoice is
        already paid, or a payment with the same provider_ref already exists,
        this is a no-op.
        """
        if invoice.status == "paid":
            return invoice
        if reference:
            existing = Payment.query.filter_by(
                invoice_id=invoice.id, provider_ref=reference
            ).first()
            if existing:
                invoice.status = "paid"
                db.session.commit()
                return invoice

        if amount is None:
            amount = invoice.balance or invoice.total or 0

        payment = Payment(
            tenant_id=invoice.tenant_id,
            invoice_id=invoice.id,
            amount=amount,
            method=method,
            provider_ref=reference,
            paid_at=datetime.now(UTC),
        )
        db.session.add(payment)
        db.session.flush()

        if (invoice.amount_paid or 0) >= (invoice.total or 0):
            invoice.status = "paid"

        db.session.commit()
        return invoice

    @staticmethod
    def void(invoice: Invoice, actor_id: int | None, reason: str) -> Invoice:
        if invoice.status == "void":
            return invoice
        invoice.status = "void"
        note = f"[voided by {actor_id or 'system'}] {reason or ''}".strip()
        invoice.notes = (invoice.notes + "\n" + note) if invoice.notes else note
        db.session.commit()
        return invoice

    # ---- queries -------------------------------------------------------

    @staticmethod
    def list_for_tenant(tenant_id: int | None = None, status: str | None = None):
        tid = tenant_id or get_tenant_id()
        q = Invoice.query
        if tid:
            q = q.filter(Invoice.tenant_id == tid)
        if status:
            q = q.filter(Invoice.status == status)
        return q.order_by(Invoice.issue_date.desc(), Invoice.id.desc()).all()

    @staticmethod
    def get(invoice_id: int) -> Invoice | None:
        return db.session.get(Invoice, invoice_id)

    @staticmethod
    def overdue_count(tenant_id: int | None = None) -> int:
        tid = tenant_id or get_tenant_id()
        return (
            db.session.query(func.count(Invoice.id))
            .filter(
                Invoice.tenant_id == tid,
                Invoice.status == "issued",
                Invoice.due_date < datetime.now(UTC),
            )
            .scalar()
        )
