"""Loan models — Phase 4.

Part 1 delivers the product catalogue. Part 2 adds applications and
guarantors. Part 4 adds loans, schedules, and transactions.
Part 6 adds the interest-accrual columns on `loans` (ADR-0031 §D7)
and the `interest_accrual` transaction kind (ADR-0037 §D11).
Part 7 adds arrears and penalty bookkeeping on `loans`, plus the
`penalty_accrual` transaction kind (ADR-0034, ADR-0037 §D4).

Columns mirror migrations 0029_loan_products, 0031_loan_applications,
0033_loans, 0035_loans_accrual, and 0036_loans_penalty. The
schema-drift test (tests/architecture/test_schema_matches_migrations.py)
verifies column existence on every run.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models.base import TimestampMixin
from app.extensions import db


class LoanProduct(db.Model):
    __tablename__ = "loan_products"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)

    interest_method: Mapped[str] = mapped_column(String(30), nullable=False)
    interest_rate: Mapped[float] = mapped_column(Numeric(18, 6), nullable=False)

    min_amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    max_amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    min_term_months: Mapped[int] = mapped_column(Integer, nullable=False)
    max_term_months: Mapped[int] = mapped_column(Integer, nullable=False)
    max_savings_multiple: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False)

    approval_threshold: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        server_default="500000.00",
    )
    requires_guarantors: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )
    # Phase 4 Part 7 penalty parameters (ADR-0034 §D3, §D4, §D7).
    # `penalty_rate_per_day` is named per migration 0029; the value
    # is a MONTHLY percentage (2.000000 = 2%/month) per ADR-0034 §D4.
    penalty_rate_per_day: Mapped[float | None] = mapped_column(
        Numeric(18, 6),
        nullable=True,
    )
    schedule_frequency: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="monthly",
    )
    grace_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    penalty_cap_percent: Mapped[float | None] = mapped_column(
        Numeric(6, 3),
        nullable=True,
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    rates: Mapped[list["LoanProductRate"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="LoanProductRate.effective_from.desc()",
    )
    fees: Mapped[list["LoanProductFee"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="LoanProductFee.code",
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_loan_products_tenant_code"),
        CheckConstraint(
            "interest_method IN ('flat', 'declining_balance')",
            name="ck_loan_products_interest_method",
        ),
        CheckConstraint(
            "schedule_frequency IN ('daily', 'weekly', 'monthly', 'bullet')",
            name="ck_loan_products_schedule_frequency",
        ),
        CheckConstraint(
            "requires_guarantors >= 0",
            name="ck_loan_products_requires_guarantors",
        ),
        CheckConstraint(
            "min_amount <= max_amount",
            name="ck_loan_products_amount_range",
        ),
        CheckConstraint(
            "min_term_months <= max_term_months",
            name="ck_loan_products_term_range",
        ),
        CheckConstraint(
            "approval_threshold >= 0",
            name="ck_loan_products_approval_threshold_nonneg",
        ),
        Index(
            "ix_loan_products_tenant_active",
            "tenant_id",
            "active",
        ),
    )


class LoanProductRate(db.Model):
    __tablename__ = "loan_product_rates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loan_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    rate: Mapped[float] = mapped_column(Numeric(18, 6), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )

    product: Mapped[LoanProduct] = relationship(back_populates="rates")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "product_id",
            "effective_from",
            name="uq_loan_product_rates_tenant_product_date",
        ),
    )


class LoanProductFee(db.Model):
    __tablename__ = "loan_product_fees"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loan_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    basis: Mapped[str] = mapped_column(String(30), nullable=False)
    rate: Mapped[float] = mapped_column(Numeric(18, 6), nullable=False)
    timing: Mapped[str] = mapped_column(String(30), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    product: Mapped[LoanProduct] = relationship(back_populates="fees")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "product_id",
            "code",
            name="uq_loan_product_fees_tenant_product_code",
        ),
        CheckConstraint(
            "basis IN ('percentage_of_principal', 'fixed', 'per_instalment')",
            name="ck_loan_product_fees_basis",
        ),
        CheckConstraint(
            "timing IN ('upfront', 'at_disbursement', 'accrued')",
            name="ck_loan_product_fees_timing",
        ),
    )


class LoanApplication(db.Model):
    """A member's request to borrow, in its full lifecycle.

    State machine per ADR-0036. Transitions and their permission
    gates per ADR-0032 §D3:

        draft → submitted → under_review → approved → disbursed
                  │              │
                  └──────┬───────┘
                         ↓
                     rejected ──→ draft  (revise per ADR-0032 §D6)

        withdrawn (from submitted or under_review)
                  └──→ draft  (within 30 days, ADR-0032 §D10)

    Part 2 populates the schema, `draft`/`submitted`/`withdrawn`
    transitions, and the guarantor relationship. Part 3 populates
    `under_review`, `approved`, `rejected`, and the reverse
    transitions to `draft`. Part 4 transitions to `disbursed` on
    `loan_service.disburse()`.
    """

    __tablename__ = "loan_applications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    member_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loan_products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    requested_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )
    requested_term_months: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="draft",
    )

    # Snapshot at submit time. See ADR-0032 §D9.
    snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    threshold_at_submission: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2),
        nullable=True,
    )

    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    submitted_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # Part 3 populates these.
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    approved_by: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # ADR-0032 §D5 — both NULL or both non-NULL; see CHECK.
    rejection_code: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )
    rejection_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ADR-0032 §D10 — 30-day reversal window.
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    guarantors: Mapped[list["LoanGuarantor"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="LoanGuarantor.created_at",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','submitted','under_review','approved',"
            "'rejected','withdrawn','disbursed')",
            name="ck_loan_applications_status",
        ),
        CheckConstraint(
            "rejection_code IS NULL OR rejection_code IN ("
            "'insufficient_savings','insufficient_guarantors',"
            "'poor_repayment_history','exceeds_product_limit',"
            "'member_not_eligible','business_not_viable','other')",
            name="ck_loan_applications_rejection_code",
        ),
        CheckConstraint(
            "requested_amount > 0",
            name="ck_loan_applications_amount_positive",
        ),
        CheckConstraint(
            "requested_term_months >= 1",
            name="ck_loan_applications_term_positive",
        ),
        CheckConstraint(
            "(rejection_code IS NULL) = (rejection_reason IS NULL)",
            name="ck_loan_applications_rejection_pair",
        ),
        Index(
            "ix_loan_applications_tenant_status",
            "tenant_id",
            "status",
        ),
        Index(
            "ix_loan_applications_tenant_member",
            "tenant_id",
            "member_id",
        ),
        Index(
            "ix_loan_applications_tenant_submitted",
            "tenant_id",
            "submitted_at",
        ),
    )


class LoanGuarantor(db.Model):
    """A member's pledge against another member's application.

    Per ADR-0032 and the SACCO by-law pattern: guarantors pledge
    their savings as collateral. The pledge is a soft reservation
    — the amount is recorded but not frozen (savings can be
    withdrawn until disbursement, at which point Part 4 checks the
    guarantors' balances again via
    `loan_service._assert_guarantors_cover`).

    Self-guarantee is refused at the service layer, not by a
    database CHECK, because the check compares this row's
    member_id against the parent application's member_id — a join
    a column constraint cannot express.
    """

    __tablename__ = "loan_guarantors"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    application_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loan_applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    member_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("members.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    pledged_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="proposed",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    application: Mapped[LoanApplication] = relationship(
        back_populates="guarantors",
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "application_id",
            "member_id",
            name="uq_loan_guarantors_tenant_app_member",
        ),
        CheckConstraint(
            "status IN ('proposed','accepted','declined')",
            name="ck_loan_guarantors_status",
        ),
        CheckConstraint(
            "pledged_amount > 0",
            name="ck_loan_guarantors_pledge_positive",
        ),
        Index(
            "ix_loan_guarantors_tenant_application",
            "tenant_id",
            "application_id",
        ),
        Index(
            "ix_loan_guarantors_tenant_member",
            "tenant_id",
            "member_id",
        ),
    )


# ---------------------------------------------------------------------------
# Phase 4 Part 4 — loans, loan_schedule, loan_transactions
# ---------------------------------------------------------------------------


class Loan(db.Model):
    """A disbursed or pending-disbursement loan contract.

    State machine per ADR-0036 §D4:

        pending_disbursement → active
        active               ↔ in_arrears     (Part 7, DPD ≥ 1)
        active               ↔ suspended      (Part 8)
        active               → closed         (Part 5)
        active/in_arrears    → written_off    (this module)
        closed               → terminal
        written_off          → terminal

    `application_id` is UNIQUE (tenant_id, application_id) — one loan
    per approved application. The column is nullable because a future
    direct-loan workflow (a manager creating a loan without going
    through an application) may not carry one. Postgres allows
    multiple rows with `application_id = NULL` under a unique
    constraint, so the nullable column and the UNIQUE coexist
    cleanly.

    Part 6 (ADR-0031 §D7) adds the interest daily-accrual bookkeeping:

        last_accrued_date
            Date through which interest has already been accrued.
            NULL means "never accrued"; the service falls back to
            `disbursed_at`.

        interest_accrued_unposted
            Unrounded NUMERIC(18, 6) accumulator of micro-cents.
            Rounded half-up to the cent only at month-end, at which
            point it lands in `balance_interest` and a
            `loan_transactions(kind='interest_accrual')` row is
            written.

    Part 7 (ADR-0034) adds the arrears and penalty bookkeeping:

        days_past_due
            Days since the oldest unpaid installment's due date.
            Recomputed by `aging.recompute_and_apply`; drives the
            `active ↔ in_arrears` status flip.

        penalty_rate_per_day
            Snapshot from the product. Named per migration 0029;
            SEMANTICS: a monthly percentage per ADR-0034 §D4
            (2.000000 = 2%/month).

        penalty_accrued_unposted / penalty_accrued_total
            Daily accumulator and lifetime total (for the cap in
            ADR-0034 §D7). The accumulator rounds into
            `balance_penalty` at month-end.

        last_penalty_date
            Date through which penalty has already been accrued.

        grace_days / penalty_cap_percent
            Snapshot from the product at origination (ADR-0034
            §D3, §D7). Freeze-on-create, same rule as interest.
    """

    __tablename__ = "loans"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    member_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("members.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loan_products.id", ondelete="RESTRICT"),
        nullable=False,
    )
    application_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("loan_applications.id", ondelete="RESTRICT"),
        nullable=True,
    )

    principal: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    interest_method: Mapped[str] = mapped_column(String(30), nullable=False)
    schedule_frequency: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="monthly",
    )
    term_months: Mapped[int] = mapped_column(Integer, nullable=False)

    disbursed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    maturity_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending_disbursement",
    )

    balance_principal: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    balance_interest: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    balance_penalty: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    balance_credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    # --- Phase 4 Part 6: interest accrual, monthly posting (ADR-0031 §D7) ---
    last_accrued_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )
    interest_accrued_unposted: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        nullable=False,
        default=Decimal("0.000000"),
    )

    # --- Phase 4 Part 7: arrears + penalty (ADR-0034) ---
    days_past_due: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    penalty_rate_per_day: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )  # SEMANTICS: monthly percentage, per ADR-0034 §D4
    penalty_accrued_unposted: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, default=Decimal("0.000000")
    )
    penalty_accrued_total: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00")
    )
    last_penalty_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    grace_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )  # Snapshot from product
    penalty_cap_percent: Mapped[float | None] = mapped_column(
        Numeric(6, 3), nullable=True
    )  # Snapshot from product
    # --- end Phase 4 Part 7 ---

    # --- Phase 4 Part 8: loan lifecycle bookkeeping (ADR-0036 §D7, §D11) ---
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_reason_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # --- end Phase 4 Part 8 ---

    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    written_off_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    schedule: Mapped[list["LoanSchedule"]] = relationship(
        "LoanSchedule",
        back_populates="loan",
        cascade="all, delete-orphan",
        order_by="LoanSchedule.installment_no",
    )
    transactions: Mapped[list["LoanTransaction"]] = relationship(
        "LoanTransaction",
        back_populates="loan",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_disbursement','active','in_arrears',"
            "'closed','written_off','suspended')",
            name="ck_loans_status",
        ),
        CheckConstraint("principal > 0", name="ck_loans_principal_positive"),
        CheckConstraint("term_months >= 1", name="ck_loans_term_positive"),
        UniqueConstraint(
            "tenant_id",
            "application_id",
            name="uq_loans_tenant_application",
        ),
        Index("ix_loans_tenant_member", "tenant_id", "member_id"),
        Index("ix_loans_tenant_status", "tenant_id", "status"),
    )


class LoanSchedule(db.Model):
    """One row per installment. Status per row drives arrears reporting.

    `status` transitions:
        pending → partial   (some payment allocated)
        pending → paid      (fully paid by due date)
        pending → overdue   (past due date with outstanding balance)
        partial → paid / overdue
    """

    __tablename__ = "loan_schedule"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    loan_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loans.id", ondelete="CASCADE"),
        nullable=False,
    )
    installment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)

    principal_due: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    interest_due: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    penalty_due: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    principal_paid: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    interest_paid: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    penalty_paid: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    loan: Mapped["Loan"] = relationship("Loan", back_populates="schedule")

    __table_args__ = (
        UniqueConstraint(
            "loan_id",
            "installment_no",
            name="uq_loan_schedule_installment",
        ),
        CheckConstraint(
            "status IN ('pending','partial','paid','overdue')",
            name="ck_loan_schedule_status",
        ),
        Index("ix_loan_schedule_loan_due", "loan_id", "due_date"),
    )


class LoanTransaction(db.Model):
    """One row per money movement. Kinds cover the full Part 4–8 surface.

    `disbursement`     — DR 1100 / CR 1000                (Part 4)
    `repayment`        — allocation per ADR-0033          (Part 5)
    `interest_accrual` — DR 1110 / CR 4000                (Part 6, ADR-0037 §D3)
    `penalty_accrual`  — DR 1110 / CR 4020                (Part 7, ADR-0037 §D4)
    `fee`              — Part 4a at-disbursement or Part 5 accrued
    `writeoff`         — two entries per ADR-0037 §D8     (this module)
    `adjustment`       — manual correction                (future)
    `reversal`         — compensating entry               (future)

    Both `interest_accrual` (Part 6) and `penalty_accrual` (Part 7)
    are pure accruals — no cash moves — but each posts a balanced
    journal entry inline per ADR-0028. A subsequent repayment credits
    the same 1110 for both, so a fully-paid loan nets 1110 to zero in
    the trial balance.
    """

    __tablename__ = "loan_transactions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    loan_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loans.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    allocated_to_principal: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    allocated_to_interest: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    allocated_to_penalty: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    fee_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    posted_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    loan: Mapped["Loan"] = relationship("Loan", back_populates="transactions")

    __table_args__ = (
        CheckConstraint(
            "kind IN ('disbursement','repayment','interest_accrual',"
            "'penalty_accrual','fee','writeoff','adjustment','reversal')",
            name="ck_loan_transactions_kind",
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_loan_transactions_amount_positive",
        ),
        Index("ix_loan_transactions_loan_posted", "loan_id", "posted_at"),
    )


class LoanProvision(db.Model):
    """One row per loan per provision run (ADR-0035 §D12).

    Written by `provision_service.run_provision` on the month-end run
    date, only when the per-loan delta is non-zero (§D12). The GL
    entry is aggregate — one per run, posted with
    `source_kind='loans.provision'` and `source_id` = the first
    `LoanProvision` row created in this run (as a run representative;
    the entry itself aggregates across all rows).

    `bucket` uses the ADR-0035 §D1 labels: '1'..'5' for the five
    aging buckets (Performing / Watch / Substandard / Doubtful /
    Loss). `outstanding_principal` is the base (§D2 — principal only;
    interest and penalty are not provisioned).

    Idempotence (§D12): UNIQUE (tenant_id, run_date, loan_id). A
    re-run on the same `run_date` sees the first run's row as
    `previous_amount`, computes delta = 0, and writes nothing.
    """

    __tablename__ = "loan_provisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    loan_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("loans.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_date: Mapped[date] = mapped_column(Date, nullable=False)
    bucket: Mapped[str] = mapped_column(String(2), nullable=False)
    days_past_due: Mapped[int] = mapped_column(Integer, nullable=False)
    outstanding_principal: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    required_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    previous_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    delta: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )

    __table_args__ = (
        CheckConstraint(
            "bucket IN ('1','2','3','4','5')",
            name="ck_loan_provisions_bucket",
        ),
        CheckConstraint(
            "required_amount >= 0",
            name="ck_loan_provisions_required_nonneg",
        ),
        CheckConstraint(
            "previous_amount >= 0",
            name="ck_loan_provisions_previous_nonneg",
        ),
        CheckConstraint(
            "days_past_due >= 0",
            name="ck_loan_provisions_dpd_nonneg",
        ),
        UniqueConstraint(
            "tenant_id",
            "run_date",
            "loan_id",
            name="uq_loan_provisions_tenant_run_loan",
        ),
        Index(
            "ix_loan_provisions_tenant_run",
            "tenant_id",
            "run_date",
        ),
    )


class LoanCollateral(db.Model):
    """A pledged asset securing a loan application or a disbursed loan.

    Per ADR-0053 D7: shared loans-module service -- closes the SACCO
    Reg 43 (S.I. 51/2020) collateral-register gap; inherited unchanged
    by the moneylender edition.

    Lifecycle:
        (created on application)  ->  is_charged=False
        (attached to loan on disbursement)  ->  is_charged=True
        (released on repayment, OR foreclosed on default)
        released_at is set on release; foreclosed_at + disposal_deadline
        are set on foreclosure. Exactly one of those pairs is set once
        the collateral leaves the "held" state -- enforced at service
        layer.

    A collateral row attaches to either the application (pre-disburse)
    or the loan (post-disburse), never neither:
    ck_loan_collaterals_attached.
    """

    __tablename__ = "loan_collaterals"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    loan_application_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("loan_applications.id", ondelete="RESTRICT"),
        nullable=True,
    )
    loan_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("loans.id", ondelete="RESTRICT"),
        nullable=True,
    )

    collateral_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner_name: Mapped[str] = mapped_column(String(200), nullable=False)
    estimated_value: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2),
        nullable=True,
    )
    valuation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    registration_number: Mapped[str | None] = mapped_column(
        String(80),
        nullable=True,
    )

    is_charged: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    is_insured: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    insurance_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)

    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    released_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    foreclosed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    disposal_deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=datetime.utcnow,
    )

    __table_args__ = (
        CheckConstraint(
            "collateral_kind IN "
            "('title_deed','vehicle','salary_assignment',"
            "'guarantor_deed','other')",
            name="ck_loan_collaterals_kind",
        ),
        CheckConstraint(
            "loan_application_id IS NOT NULL OR loan_id IS NOT NULL",
            name="ck_loan_collaterals_attached",
        ),
        Index(
            "ix_loan_collaterals_tenant_application",
            "tenant_id",
            "loan_application_id",
        ),
        Index(
            "ix_loan_collaterals_tenant_loan",
            "tenant_id",
            "loan_id",
        ),
    )


class GuarantorConsentToken(db.Model, TimestampMixin):
    """One-time SMS consent token for a loan guarantor (ADR-0050 R7).

    Mirrors `PasswordReset` and `MemberOtp`. Plaintext token exists
    only in the SMS link; the SHA-256 hex digest is stored. `used_at`
    set on accept or decline; `decision` records which. Prior unused
    tokens for the same guarantor are invalidated on issue, so only
    one active link per guarantor at a time.

    `guarantor_id` is CASCADE on delete — removing a guarantor drops
    its consent tokens atomically (R7 D7).
    """

    __tablename__ = "guarantor_consent_token"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    guarantor_id = db.Column(
        db.BigInteger,
        db.ForeignKey("loan_guarantors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash = db.Column(db.String(128), nullable=False, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True))
    decision = db.Column(db.String(16))

    __table_args__ = (
        db.CheckConstraint(
            "decision IS NULL OR decision IN ('accepted','declined')",
            name="ck_guarantor_consent_token_decision",
        ),
    )


# ---------------------------------------------------------------------------
# Loan repayment approval queue (migration 0074_loan_repayment_requests)
# ---------------------------------------------------------------------------
class LoanRepaymentRequest(db.Model):
    """Member-initiated loan repayment request pending staff approval.

    Mirrors migration 0074_loan_repayment_requests. The service uses raw
    SQL; this model exists so db.create_all() builds the table in the
    test DB. Keep column contract identical to migration.
    """

    __tablename__ = "loan_repayment_requests"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", name="fk_loan_repayment_requests_tenant"),
        nullable=False,
    )
    loan_id = db.Column(
        db.BigInteger,
        db.ForeignKey("loans.id", name="fk_loan_repayment_requests_loan"),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", name="fk_loan_repayment_requests_member"),
        nullable=False,
    )
    amount = db.Column(db.Numeric(18, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, server_default="pending")
    notes = db.Column(db.Text, nullable=True)
    requested_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )
    decided_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", name="fk_loan_repayment_requests_decided_by"),
        nullable=True,
    )
    decided_at = db.Column(db.DateTime(timezone=True), nullable=True)
    decision_notes = db.Column(db.Text, nullable=True)
    resulting_transaction_id = db.Column(
        db.BigInteger,
        db.ForeignKey("loan_transactions.id", name="fk_loan_repayment_requests_resulting_txn"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=db.text("NOW()")
    )

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled')",
            name="ck_loan_repayment_requests_status",
        ),
        db.CheckConstraint("amount > 0", name="ck_loan_repayment_requests_amount_positive"),
        db.Index("ix_loan_repayment_requests_tenant_status", "tenant_id", "status", "requested_at"),
        db.Index("ix_loan_repayment_requests_member", "tenant_id", "member_id", "requested_at"),
        db.Index("ix_loan_repayment_requests_loan", "loan_id"),
    )
