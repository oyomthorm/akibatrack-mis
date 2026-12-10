"""Savings models — Product, ProductRate, Account, Transaction.

Four tables, all tenant-scoped, strict RLS. Introduced in Phase 3
(migration `0018_savings`).

Design decisions encoded here:

  - `SavingsProductRate` — rate history (ADR-0024 §D4). The
    authoritative rate is chosen by `effective_from`; the
    denormalised `interest_rate` on the product is a cache of the
    latest value, used for display.
  - `SavingsAccount.interest_accrued_unposted` — daily accrual
    buffer (ADR-0024 §D8). Reset to zero at each monthly posting.
  - `SavingsTransaction.approved_by_user_id` — maker-checker
    attribution (ADR-0025 §D8).
  - `SavingsTransaction.reversed_by_transaction_id` /
    `reversal_reason` — the reversal pattern from ADR-0028 §D4
    applied to money movements.
"""

from __future__ import annotations

from decimal import Decimal

from ...core.models.base import (
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
)
from ...extensions import db

# Value tuples referenced by CHECK constraints in the migration.
INTEREST_METHODS = ("flat", "average_daily_balance", "tiered")
ACCOUNT_STATUSES = ("active", "closed", "dormant")
TRANSACTION_KINDS = (
    "deposit",
    "withdrawal",
    "interest",
    "fee",
    "adjustment",
)


class SavingsProduct(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A savings product. RLS: strict.

    Unique: `(tenant_id, code)`.
    """

    __tablename__ = "savings_products"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "code",
            name="ux_savings_products_tenant_code",
        ),
        db.CheckConstraint(
            "interest_method IN " "('flat', 'average_daily_balance', 'tiered')",
            name="ck_savings_products_interest_method",
        ),
        db.CheckConstraint(
            "interest_rate >= 0",
            name="ck_savings_products_rate_nonneg",
        ),
        db.CheckConstraint(
            "minimum_balance >= 0",
            name="ck_savings_products_min_balance_nonneg",
        ),
        db.CheckConstraint(
            "monthly_fee >= 0",
            name="ck_savings_products_fee_nonneg",
        ),
        db.CheckConstraint(
            "term_months IS NULL OR term_months > 0",
            name="ck_savings_products_term_positive",
        ),
        db.Index("ix_savings_products_tenant", "tenant_id"),
        db.Index(
            "ix_savings_products_tenant_active",
            "tenant_id",
            "active",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    code = db.Column(db.String(20), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=True)

    interest_method = db.Column(
        db.String(30),
        nullable=False,
        default="average_daily_balance",
    )
    interest_rate = db.Column(
        db.Numeric(5, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    minimum_balance = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    monthly_fee = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    term_months = db.Column(db.Integer, nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)

    rates = db.relationship(
        "SavingsProductRate",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="SavingsProductRate.effective_from",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<SavingsProduct {self.code} {self.name}>"


class SavingsProductRate(db.Model, TimestampMixin, TenantMixin):
    """Rate history for a savings product (ADR-0024 §D4).

    One row per rate change. The accrual engine, for a given day,
    selects the row with the most recent `effective_from` that is
    on or before that day.

    Unique: `(tenant_id, product_id, effective_from)`.
    """

    __tablename__ = "savings_product_rates"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "product_id",
            "effective_from",
            name="ux_savings_product_rates_per_day",
        ),
        db.CheckConstraint(
            "annual_rate >= 0",
            name="ck_savings_product_rates_nonneg",
        ),
        db.Index("ix_savings_product_rates_tenant", "tenant_id"),
        db.Index(
            "ix_savings_product_rates_product",
            "tenant_id",
            "product_id",
            "effective_from",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    effective_from = db.Column(db.Date, nullable=False)
    annual_rate = db.Column(
        db.Numeric(5, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    product = db.relationship(
        "SavingsProduct",
        back_populates="rates",
    )

    def __repr__(self) -> str:
        return (
            f"<SavingsProductRate product={self.product_id} "
            f"from={self.effective_from} rate={self.annual_rate}>"
        )


class SavingsAccount(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A member's savings account for one product. RLS: strict.

    Unique: `(tenant_id, account_no)`.
    """

    __tablename__ = "savings_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "account_no",
            name="ux_savings_accounts_tenant_account_no",
        ),
        db.CheckConstraint(
            "status IN ('active', 'closed', 'dormant')",
            name="ck_savings_accounts_status",
        ),
        db.CheckConstraint(
            "balance >= 0",
            name="ck_savings_accounts_balance_nonneg",
        ),
        db.Index("ix_savings_accounts_tenant", "tenant_id"),
        db.Index(
            "ix_savings_accounts_member",
            "tenant_id",
            "member_id",
        ),
        db.Index(
            "ix_savings_accounts_product",
            "tenant_id",
            "product_id",
        ),
        db.Index(
            "ix_savings_accounts_status",
            "tenant_id",
            "status",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id"),
        nullable=False,
    )
    product_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_products.id"),
        nullable=False,
    )
    account_no = db.Column(db.String(20), nullable=False)

    balance = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    interest_accrued_unposted = db.Column(
        db.Numeric(18, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )
    last_accrual_date = db.Column(db.Date, nullable=True)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="active",
    )
    opened_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    member = db.relationship("Member", lazy="joined")
    product = db.relationship("SavingsProduct", lazy="joined")
    transactions = db.relationship(
        "SavingsTransaction",
        back_populates="account",
        cascade="all, delete-orphan",
        order_by="SavingsTransaction.posted_at",
    )

    def __repr__(self) -> str:
        return f"<SavingsAccount {self.account_no} balance={self.balance}>"


class SavingsTransaction(db.Model, TimestampMixin, TenantMixin):
    """A single movement on a savings account. RLS: strict.

    Immutable. A wrong transaction is reversed, not edited, by
    creating a new row and setting
    `reversed_by_transaction_id` and `reversal_reason` on the
    original. Those two columns are write-once.
    """

    __tablename__ = "savings_transactions"
    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('deposit', 'withdrawal', 'interest', " "'fee', 'adjustment')",
            name="ck_savings_transactions_kind",
        ),
        db.CheckConstraint(
            "amount > 0",
            name="ck_savings_transactions_amount_positive",
        ),
        db.CheckConstraint(
            "balance_after >= 0",
            name="ck_savings_transactions_balance_after_nonneg",
        ),
        db.CheckConstraint(
            "(reversed_by_transaction_id IS NULL "
            " AND reversal_reason IS NULL) "
            "OR (reversed_by_transaction_id IS NOT NULL "
            " AND reversal_reason IS NOT NULL)",
            name="ck_savings_transactions_reversal_consistent",
        ),
        db.Index("ix_savings_transactions_tenant", "tenant_id"),
        db.Index(
            "ix_savings_transactions_account_posted",
            "tenant_id",
            "account_id",
            "posted_at",
        ),
        db.Index(
            "ix_savings_transactions_source",
            "tenant_id",
            "source_kind",
            "source_id",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    account_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )

    kind = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Numeric(18, 2), nullable=False)
    balance_after = db.Column(db.Numeric(18, 2), nullable=False)

    posted_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    # ADR-0025 §D8
    approved_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    approval_reason = db.Column(db.String(200), nullable=True)

    source_kind = db.Column(db.String(40), nullable=True)
    source_id = db.Column(db.BigInteger(), nullable=True)

    notes = db.Column(db.Text, nullable=True)

    # Reversal pointers (write-once).
    reversed_by_transaction_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_transactions.id"),
        nullable=True,
    )
    reversal_reason = db.Column(db.Text, nullable=True)

    account = db.relationship(
        "SavingsAccount",
        back_populates="transactions",
    )

    def __repr__(self) -> str:
        return f"<SavingsTransaction {self.kind} {self.amount} " f"acct={self.account_id}>"

    @property
    def is_reversed(self) -> bool:
        return self.reversed_by_transaction_id is not None


# ---------------------------------------------------------------------------
# Savings approval queue (migration 0073_savings_requests)
# ---------------------------------------------------------------------------
class SavingsRequest(db.Model):
    """Member-initiated deposit/withdrawal request pending staff approval.

    Mirrors migration 0073_savings_requests (columns, FKs, CHECKs, indexes).
    The service uses raw SQL; this model exists so db.create_all() builds
    the table in the test DB. Keep column contract identical to migration.
    """

    __tablename__ = "savings_requests"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", name="fk_savings_requests_tenant"),
        nullable=False,
    )
    account_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_accounts.id", name="fk_savings_requests_account"),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", name="fk_savings_requests_member"),
        nullable=False,
    )
    kind = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Numeric(18, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, server_default="pending")
    notes = db.Column(db.Text, nullable=True)
    requested_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )
    decided_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", name="fk_savings_requests_decided_by"),
        nullable=True,
    )
    decided_at = db.Column(db.DateTime(timezone=True), nullable=True)
    decision_notes = db.Column(db.Text, nullable=True)
    resulting_transaction_id = db.Column(
        db.BigInteger,
        db.ForeignKey("savings_transactions.id", name="fk_savings_requests_resulting_txn"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )

    __table_args__ = (
        db.CheckConstraint("kind IN ('deposit','withdrawal')", name="ck_savings_requests_kind"),
        db.CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled')",
            name="ck_savings_requests_status",
        ),
        db.CheckConstraint("amount > 0", name="ck_savings_requests_amount_positive"),
        db.Index("ix_savings_requests_tenant_status", "tenant_id", "status", "requested_at"),
        db.Index("ix_savings_requests_member", "tenant_id", "member_id", "requested_at"),
        db.Index("ix_savings_requests_account", "account_id"),
    )
