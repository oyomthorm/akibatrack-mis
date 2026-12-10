"""Shares models — Product, Account, Transaction.

Three tables, all tenant-scoped, strict RLS (ADR-0002, ADR-0018).
Introduced in Phase 3 (migration `0019_shares`).

Design decisions encoded here:

  - `ShareProduct.minimum_shares` — the smallest holding a member
    may have in this product while remaining a member in good
    standing (ADR-0026 §D1). Non-negative integer.
  - `ShareProduct.par_value` — the value of one share in UGX.
    Money is NUMERIC(18, 2). A member holding N shares of a product
    has an equity stake of N × par_value.
  - `ShareAccount.shares_held` — integer count. The UGX value is
    computed at display time; the count is what the minimum is
    measured against.
  - `ShareTransaction` — immutable ledger. Corrections are
    reversals, matching `SavingsTransaction`.
  - `ShareTransaction.overridden_by_user_id` / `override_reason` —
    manager override of the below-minimum refusal (ADR-0026 §D5).
    Both columns are set together or not at all.
  - `ShareTransaction.transfer_group_id` — links the two legs of a
    transfer. Both rows carry the same value; neither is a foreign
    key to the other, since either may be reversed independently.
"""

from __future__ import annotations

from ...core.models.base import (
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
)
from ...extensions import db

# Value tuples referenced by CHECK constraints in the migration.
SHARE_TRANSACTION_KINDS = (
    "purchase",
    "redeem",
    "transfer_out",
    "transfer_in",
    "dividend",
    "adjustment",
)


class ShareProduct(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A share product. RLS: strict.

    Unique: `(tenant_id, code)`.
    """

    __tablename__ = "share_products"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "code",
            name="ux_share_products_tenant_code",
        ),
        db.CheckConstraint(
            "par_value > 0",
            name="ck_share_products_par_value_positive",
        ),
        db.CheckConstraint(
            "minimum_shares >= 0",
            name="ck_share_products_minimum_shares_nonneg",
        ),
        db.Index("ix_share_products_tenant", "tenant_id"),
        db.Index(
            "ix_share_products_tenant_active",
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
    par_value = db.Column(db.Numeric(18, 2), nullable=False)
    minimum_shares = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )
    active = db.Column(db.Boolean, nullable=False, default=True)

    def __repr__(self) -> str:
        return f"<ShareProduct {self.code} par={self.par_value} " f"min={self.minimum_shares}>"


class ShareAccount(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    """A member's holding of one share product. RLS: strict.

    Unique: `(tenant_id, member_id, product_id)`. A member has at
    most one account per product. A SACCO offering ordinary shares
    and founder shares gives the member two accounts; the minimum
    in ADR-0026 §D1 applies to each independently.
    """

    __tablename__ = "share_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "member_id",
            "product_id",
            name="ux_share_accounts_tenant_member_product",
        ),
        db.CheckConstraint(
            "shares_held >= 0",
            name="ck_share_accounts_shares_held_nonneg",
        ),
        db.Index("ix_share_accounts_tenant", "tenant_id"),
        db.Index(
            "ix_share_accounts_member",
            "tenant_id",
            "member_id",
        ),
        db.Index(
            "ix_share_accounts_product",
            "tenant_id",
            "product_id",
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
        db.ForeignKey("share_products.id"),
        nullable=False,
    )
    shares_held = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )
    opened_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )

    member = db.relationship("Member", lazy="joined")
    product = db.relationship("ShareProduct", lazy="joined")
    transactions = db.relationship(
        "ShareTransaction",
        back_populates="account",
        cascade="all, delete-orphan",
        order_by="ShareTransaction.posted_at",
    )

    def __repr__(self) -> str:
        return (
            f"<ShareAccount member={self.member_id} "
            f"product={self.product_id} shares={self.shares_held}>"
        )


class ShareTransaction(db.Model, TimestampMixin, TenantMixin):
    """A single movement on a share account. RLS: strict.

    Immutable. A wrong row is reversed, not edited — same convention
    as `SavingsTransaction`. The two override columns are write-once
    and always populated together.
    """

    __tablename__ = "share_transactions"
    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('purchase', 'redeem', 'transfer_out', "
            "'transfer_in', 'dividend', 'adjustment')",
            name="ck_share_transactions_kind",
        ),
        db.CheckConstraint(
            "shares > 0",
            name="ck_share_transactions_shares_positive",
        ),
        db.CheckConstraint(
            "amount >= 0",
            name="ck_share_transactions_amount_nonneg",
        ),
        db.CheckConstraint(
            "(overridden_by_user_id IS NULL "
            " AND override_reason IS NULL) "
            "OR (overridden_by_user_id IS NOT NULL "
            " AND override_reason IS NOT NULL)",
            name="ck_share_transactions_override_consistent",
        ),
        db.Index("ix_share_transactions_tenant", "tenant_id"),
        db.Index(
            "ix_share_transactions_account_posted",
            "tenant_id",
            "account_id",
            "posted_at",
        ),
        db.Index(
            "ix_share_transactions_source",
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
        db.ForeignKey("share_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )

    kind = db.Column(db.String(20), nullable=False)
    shares = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(18, 2), nullable=False)

    posted_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    # ADR-0026 §D5 — manager override of the below-minimum refusal.
    overridden_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    override_reason = db.Column(db.String(200), nullable=True)

    # Links the two legs of one transfer. Null for non-transfer rows.
    transfer_group_id = db.Column(db.BigInteger, nullable=True)

    source_kind = db.Column(db.String(40), nullable=True)
    source_id = db.Column(db.BigInteger, nullable=True)

    notes = db.Column(db.Text, nullable=True)

    account = db.relationship(
        "ShareAccount",
        back_populates="transactions",
    )

    def __repr__(self) -> str:
        return f"<ShareTransaction {self.kind} {self.shares} " f"acct={self.account_id}>"


# ---------------------------------------------------------------------------
# Dividends (ADR-0029, Phase 3 Part 6a)
# ---------------------------------------------------------------------------

DIVIDEND_STATUSES = ("allocated", "paid", "reversed")


class DividendDeclaration(db.Model, TimestampMixin, TenantMixin):
    """A board's dividend resolution. RLS: strict.

    Written once by ``dividend_service.declare_and_allocate()``. Not
    edited afterwards; corrections are reversals (ADR-0029 §D8).

    The three dates are declared_on (board resolution), ex_date
    (record date on which holdings are measured), and paid_on (cash
    disbursement, Part 6b). ``total_shares`` and ``rate_per_share``
    are informational snapshots: the authoritative amounts are the
    rows in ``dividend_allocations``.
    """

    __tablename__ = "dividend_declarations"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('allocated', 'paid', 'reversed')",
            name="ck_dividend_declarations_status",
        ),
        db.CheckConstraint(
            "total_amount > 0",
            name="ck_dividend_declarations_total_positive",
        ),
        db.CheckConstraint(
            "total_shares > 0",
            name="ck_dividend_declarations_total_shares_positive",
        ),
        db.CheckConstraint(
            "ex_date >= declared_on",
            name="ck_dividend_declarations_dates",
        ),
        db.CheckConstraint(
            "paid_on IS NULL OR paid_on >= ex_date",
            name="ck_dividend_declarations_paid_on",
        ),
        db.Index("ix_dividend_declarations_tenant", "tenant_id"),
        db.Index(
            "ix_dividend_declarations_tenant_ex",
            "tenant_id",
            "ex_date",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    declared_on = db.Column(db.Date, nullable=False)
    ex_date = db.Column(db.Date, nullable=False)
    paid_on = db.Column(db.Date, nullable=True)
    total_amount = db.Column(db.Numeric(18, 2), nullable=False)
    total_shares = db.Column(db.Integer, nullable=False)
    rate_per_share = db.Column(db.Numeric(18, 6), nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="allocated",
    )
    declared_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )
    notes = db.Column(db.Text, nullable=True)

    allocations = db.relationship(
        "DividendAllocation",
        back_populates="declaration",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<DividendDeclaration {self.id} " f"ex={self.ex_date} total={self.total_amount}>"


class DividendAllocation(db.Model, TimestampMixin, TenantMixin):
    """One member's entitlement under one declaration. RLS: strict.

    Written by the same call that writes the declaration. ``amount``
    is the resolved UGX value after the largest-remainder split
    (ADR-0029 §D4); ``shares_at_ex_date`` is the basis it was
    computed from, kept so an auditor can recompute without
    replaying the ledger.
    """

    __tablename__ = "dividend_allocations"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "declaration_id",
            "share_account_id",
            name=("ux_dividend_allocations_tenant_declaration_account"),
        ),
        db.CheckConstraint(
            "shares_at_ex_date >= 0",
            name="ck_dividend_allocations_shares_nonneg",
        ),
        db.CheckConstraint(
            "amount >= 0",
            name="ck_dividend_allocations_amount_nonneg",
        ),
        db.Index("ix_dividend_allocations_tenant", "tenant_id"),
        db.Index(
            "ix_dividend_allocations_declaration",
            "tenant_id",
            "declaration_id",
        ),
        db.Index(
            "ix_dividend_allocations_member",
            "tenant_id",
            "member_id",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    declaration_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "dividend_declarations.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    share_account_id = db.Column(
        db.BigInteger,
        db.ForeignKey("share_accounts.id"),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id"),
        nullable=False,
    )
    shares_at_ex_date = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(18, 2), nullable=False)
    paid_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )

    declaration = db.relationship(
        "DividendDeclaration",
        back_populates="allocations",
    )
    account = db.relationship("ShareAccount", lazy="joined")
    member = db.relationship("Member", lazy="joined")

    def __repr__(self) -> str:
        return (
            f"<DividendAllocation decl={self.declaration_id} "
            f"member={self.member_id} amount={self.amount}>"
        )
