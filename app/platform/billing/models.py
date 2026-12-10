"""
Billing models.

Invoices, invoice lines, and payments. All three are **tenant-scoped**
and inherit `TenantMixin`, which wires:

  - automatic `tenant_id` stamping on insert (from the contextvar)
  - automatic `WHERE tenant_id = :current` injection on read

Postgres RLS provides the second, database-level guarantee (ADR-0002).

See ADR-0014 for the invoice numbering scheme and the Billing-vs-Payments
table naming split.
"""

from decimal import Decimal

from ...core.models.base import TenantMixin, TimestampMixin
from ...core.utils.money import to_money
from ...extensions import db

INVOICE_STATUSES = ("draft", "issued", "paid", "overdue", "void")
PAYMENT_METHODS = ("momo", "bank", "cash")


class Invoice(db.Model, TimestampMixin, TenantMixin):
    """One row per billing period per subscription. RLS: strict.

    Unique: `(tenant_id, invoice_number)`.
    """

    __tablename__ = "invoices"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "invoice_number",
            name="ux_invoice_number_per_tenant",
        ),
        db.Index("ix_invoices_tenant_status", "tenant_id", "status"),
        db.CheckConstraint(
            "status IN ('draft','issued','paid','overdue','void')",
            name="ck_invoices_status",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    subscription_id = db.Column(
        db.BigInteger,
        db.ForeignKey("subscriptions.id"),
        nullable=True,
        index=True,
    )
    invoice_number = db.Column(db.String(40), nullable=False)
    period_start = db.Column(db.DateTime(timezone=True), nullable=False)
    period_end = db.Column(db.DateTime(timezone=True), nullable=False)
    issue_date = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.func.now(),
    )
    due_date = db.Column(db.DateTime(timezone=True))
    subtotal = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    tax = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    total = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    currency = db.Column(db.String(3), nullable=False, default="UGX")
    status = db.Column(db.String(20), nullable=False, default="draft")
    notes = db.Column(db.Text)

    lines = db.relationship(
        "InvoiceLine",
        back_populates="invoice",
        cascade="all, delete-orphan",
        lazy="joined",
    )
    payments = db.relationship(
        "Payment",
        back_populates="invoice",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __repr__(self):
        return f"<Invoice {self.invoice_number} t={self.tenant_id} {self.status}>"

    @property
    def amount_paid(self) -> Decimal:
        return to_money(sum((p.amount for p in self.payments), start=Decimal("0.00")))

    @property
    def balance(self) -> Decimal:
        return to_money((self.total or Decimal("0.00")) - self.amount_paid)

    def recalc_totals(self) -> None:
        """Recompute subtotal and total from lines. Rounds half-up."""
        self.subtotal = to_money(sum((line.amount for line in self.lines), start=Decimal("0.00")))
        self.total = to_money(self.subtotal + (self.tax or Decimal("0.00")))

    def to_dict(self):
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "invoice_number": self.invoice_number,
            "period_start": (self.period_start.isoformat() if self.period_start else None),
            "period_end": (self.period_end.isoformat() if self.period_end else None),
            "subtotal": str(self.subtotal),
            "tax": str(self.tax),
            "total": str(self.total),
            "currency": self.currency,
            "status": self.status,
        }


class InvoiceLine(db.Model, TimestampMixin, TenantMixin):
    """A single billable item on an invoice. RLS: strict.

    `quantity` is an integer — months, units, one-off items. If a future
    pricing model needs fractional quantities, migrate to `Numeric(10, 4)`
    and update `compute_amount` accordingly.
    """

    __tablename__ = "invoice_lines"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    invoice_id = db.Column(
        db.BigInteger,
        db.ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    description = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    amount = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    invoice = db.relationship("Invoice", back_populates="lines")

    def compute_amount(self) -> None:
        """Recompute `amount` from `quantity * unit_price`. Rounds half-up."""
        self.amount = to_money(Decimal(self.quantity or 0) * (self.unit_price or Decimal("0.00")))


class Payment(db.Model, TimestampMixin, TenantMixin):
    """A payment against an invoice. RLS: strict.

    `provider_ref` is unique — enforced by the UNIQUE constraint created
    in migration `0007_billing`. Idempotency for provider callbacks
    relies on it (ADR-0014).

    Multiple NULL refs are allowed (manual cash payments with no
    provider reference); duplicate non-NULL refs are rejected.
    """

    __tablename__ = "payments"
    __table_args__ = (
        db.UniqueConstraint("provider_ref", name="ux_payments_provider_ref"),
        db.CheckConstraint(
            "method IN ('momo','bank','cash')",
            name="ck_payments_method",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    invoice_id = db.Column(
        db.BigInteger,
        db.ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    amount = db.Column(db.Numeric(18, 2), nullable=False)
    method = db.Column(db.String(20), nullable=False)
    provider_ref = db.Column(db.String(80), nullable=True, index=True)
    paid_at = db.Column(db.DateTime(timezone=True))
    notes = db.Column(db.Text)

    invoice = db.relationship("Invoice", back_populates="payments")
