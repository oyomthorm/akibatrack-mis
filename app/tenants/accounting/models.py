"""Accounting models — GLAccount, JournalEntry, JournalLine,
BankAccount, JournalAdjustment.

`GLAccount` is the chart of accounts. It has existed since Phase 0
(migration `0004_gl_accounts`) and holds only the catalogue — code,
name, type, active flag. It has never carried a balance; balances
are computed from `JournalLine`.

`JournalEntry` and `JournalLine` are the general ledger, introduced
in Phase 3 (migration `0017_gl_core`, ADR-0028). An entry is a
balanced set of lines: debits equal credits, one line per account
affected. Entries are immutable; a wrong entry is reversed, not
edited.

`BankAccount` is the SACCO's bank-side account (migration
`0026_bank_accounts`, ADR-0039). Phase 5 Part 2's reconciliation
workflow consumes it.

`JournalAdjustment` is the maker-checker review queue for manual GL
adjustments (Phase 5 Part 3, migration `0040_journal_adjustments`,
ADR-0043).

All five tables are tenant-scoped, strict RLS.
"""

from __future__ import annotations

from decimal import Decimal

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class GLAccount(db.Model, TimestampMixin, TenantMixin):
    """A single account in the chart of accounts. RLS: strict.

    Unique: `(tenant_id, code)`.
    """

    __tablename__ = "gl_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "code",
            name="ux_gl_account_tenant_code",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    code = db.Column(db.String(10), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)

    def __repr__(self):
        return f"<GLAccount {self.code} {self.name}>"


class JournalEntry(db.Model, TimestampMixin, TenantMixin):
    """A balanced journal entry (ADR-0028). RLS: strict.

    One row per posting. Carries two or more `JournalLine` rows,
    one per account affected. `total_debit` equals `total_credit`.

    Immutable. A wrong entry is not edited; it is reversed by
    creating a new entry with debits and credits swapped, and this
    row's `reversed_by_entry_id` and `reversal_reason` are set
    once. Both are write-once; the financial content of the entry
    is never modified.

    Relationships:
      - `lines` — the entry's JournalLine rows, in insertion order.
        Loaded eagerly with `selectin` so a query returning many
        entries does not produce a cartesian explosion.
      - `reversed_by` — the reversal entry, if this one has been
        reversed. Lazy-loaded; not used by the trial balance.
    """

    __tablename__ = "journal_entries"
    __table_args__ = (
        db.CheckConstraint(
            "total_debit = total_credit",
            name="ck_journal_entries_balanced",
        ),
        db.CheckConstraint(
            "total_debit >= 0 AND total_credit >= 0",
            name="ck_journal_entries_nonneg",
        ),
        db.CheckConstraint(
            "total_debit > 0",
            name="ck_journal_entries_nonzero",
        ),
        db.CheckConstraint(
            "(reversed_by_entry_id IS NULL AND reversal_reason IS NULL) "
            "OR (reversed_by_entry_id IS NOT NULL "
            "AND reversal_reason IS NOT NULL)",
            name="ck_journal_entries_reversal_consistent",
        ),
        db.Index(
            "ix_journal_entries_tenant_posting_date",
            "tenant_id",
            "posting_date",
        ),
        db.Index(
            "ix_journal_entries_tenant_source",
            "tenant_id",
            "source_kind",
            "source_id",
        ),
        db.Index("ix_journal_entries_tenant", "tenant_id"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )

    posting_date = db.Column(db.Date, nullable=False)

    # Source attribution. `source_kind` is a dotted string such as
    # "savings.deposit" or "shares.redemption"; reversals use a
    # ".reversal" suffix. `source_id` is the id of the originating
    # row (a savings_transaction, a share_transaction, a
    # cash_session, etc.). Both are nullable for future manual
    # entries (Phase 5) and year-end closing entries.
    source_kind = db.Column(db.String(60), nullable=False)
    source_id = db.Column(db.BigInteger, nullable=True)

    total_debit = db.Column(db.Numeric(18, 2), nullable=False)
    total_credit = db.Column(db.Numeric(18, 2), nullable=False)

    created_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    reversed_by_entry_id = db.Column(
        db.BigInteger,
        db.ForeignKey("journal_entries.id"),
        nullable=True,
    )

    # The reason for the reversal. Written at the same time as
    # `reversed_by_entry_id`. NULL until then.
    reversal_reason = db.Column(db.Text, nullable=True)

    lines = db.relationship(
        "JournalLine",
        back_populates="entry",
        cascade="all, delete-orphan",
        order_by="JournalLine.id",
        lazy="selectin",
    )

    reversed_by = db.relationship(
        "JournalEntry",
        remote_side="JournalEntry.id",
        foreign_keys=[reversed_by_entry_id],
        uselist=False,
        lazy="select",
    )

    def __repr__(self) -> str:
        return (
            f"<JournalEntry #{self.id} {self.source_kind} "
            f"debit={self.total_debit} lines={len(self.lines)}>"
        )

    @property
    def is_reversed(self) -> bool:
        return self.reversed_by_entry_id is not None


class JournalLine(db.Model, TimestampMixin, TenantMixin):
    """One line of a journal entry (ADR-0028). RLS: strict.

    Each line affects exactly one GL account with either a debit or
    a credit, never both, never zero. The sum of debits across all
    lines of an entry equals the sum of credits — enforced at the
    service layer by `GLService.post()` and by the entry-level
    CHECK constraint.
    """

    __tablename__ = "journal_lines"
    __table_args__ = (
        db.CheckConstraint(
            "debit >= 0 AND credit >= 0",
            name="ck_journal_lines_nonneg",
        ),
        db.CheckConstraint(
            "debit = 0 OR credit = 0",
            name="ck_journal_lines_exclusive",
        ),
        db.CheckConstraint(
            "debit + credit > 0",
            name="ck_journal_lines_nonzero",
        ),
        db.Index(
            "ix_journal_lines_tenant_account",
            "tenant_id",
            "account_id",
        ),
        db.Index(
            "ix_journal_lines_tenant_entry",
            "tenant_id",
            "entry_id",
        ),
        db.Index("ix_journal_lines_tenant", "tenant_id"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    entry_id = db.Column(
        db.BigInteger,
        db.ForeignKey("journal_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_id = db.Column(
        db.BigInteger,
        db.ForeignKey("gl_accounts.id"),
        nullable=False,
    )

    debit = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )
    credit = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    entry = db.relationship("JournalEntry", back_populates="lines")
    account = db.relationship("GLAccount", lazy="joined")

    def __repr__(self) -> str:
        side = "debit" if self.debit else "credit"
        amount = self.debit or self.credit
        return f"<JournalLine #{self.id} {side}={amount}>"


class BankAccount(db.Model, TimestampMixin, TenantMixin):
    """A SACCO's account at a bank.

    `gl_account_id` links this row to the GL account the bank
    balance posts to. `current_balance` is a cache; the
    authoritative source is the sum of `journal_lines` on the
    linked GL account. Reconciliation verifies the two agree.

    `account_type = 'momo'` treats a mobile money wallet as a
    virtual bank account. MoMo flows reconcile like bank accounts,
    not like a separate subsystem (ADR-0039 §D3).

    Used by Phase 5 Part 2's reconciliation workflow.
    """

    __tablename__ = "bank_accounts"
    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "bank_name",
            "account_number",
            name="ux_bank_accounts_tenant_bank_number",
        ),
        db.CheckConstraint(
            "account_type IN " "('current', 'savings', 'fixed_deposit', 'loan', 'momo')",
            name="ck_bank_accounts_type",
        ),
        db.CheckConstraint(
            "opening_balance >= 0",
            name="ck_bank_accounts_opening_nonneg",
        ),
        # ADR-0045 D3 / R1.12 - one active account per GL code per
        # tenant. Mirrors migration 0043_bank_gl_codes; test schema
        # comes from db.create_all(), so this declaration is the
        # one enforcing the constraint in the test suite.
        db.Index(
            "ux_bank_accounts_tenant_gl_active",
            "tenant_id",
            "gl_account_id",
            unique=True,
            postgresql_where=db.text("active = TRUE"),
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id"),
        nullable=False,
        index=True,
    )
    bank_name = db.Column(db.String(120), nullable=False)
    branch_name = db.Column(db.String(120))
    account_name = db.Column(db.String(200), nullable=False)
    account_number = db.Column(db.String(40), nullable=False)
    account_type = db.Column(db.String(20), nullable=False)
    currency = db.Column(
        db.String(3),
        nullable=False,
        server_default="UGX",
    )
    gl_account_id = db.Column(
        db.BigInteger,
        db.ForeignKey("gl_accounts.id"),
        nullable=False,
        index=True,
    )
    opening_balance = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        server_default="0",
    )
    opening_balance_date = db.Column(db.Date)
    current_balance = db.Column(
        db.Numeric(18, 2),
        nullable=False,
        server_default="0",
    )
    current_balance_date = db.Column(db.Date)
    active = db.Column(
        db.Boolean,
        nullable=False,
        server_default="true",
    )
    notes = db.Column(db.Text)

    def __repr__(self):
        return f"<BankAccount {self.bank_name} {self.account_number}>"


class AccountingPeriod(db.Model, TimestampMixin, TenantMixin):
    """A closed (or once-closed) accounting period — month or year (ADR-0044).

    RLS: strict.

    Rows are created lazily: a period exists only once someone has
    explicitly closed it. "No row" means "no one has managed this
    period", which is semantically "open, no lock". The lock check
    (`PeriodCloseService.is_locked(date)`) is therefore a query for a
    covering row with status='closed', not a query for a row with
    status='open' — a date with no covering row is open by default.

    `closing_entry_id` is populated only for `period_type='year'`.
    Month closes lock the period but do not post a closing entry — the
    month's P&L rolls into the fiscal year via the year close. The
    CHECK constraint `period_type != 'month' OR closing_entry_id IS
    NULL` catches a service bug before an orphan closing entry appears.

    `reopened_at` / `reopened_by_user_id` / `reopen_reason` are the
    audit trail for reopens. The schema does not enforce "reopened_at
    present only while status='open' after a prior close" —
    `PeriodCloseService` clears them on re-close and sets them on
    reopen. Recording both directions lets the audit row show "closed
    at T1, reopened at T2, re-closed at T3" without a second table.
    """

    __tablename__ = "accounting_periods"
    __table_args__ = (
        db.CheckConstraint(
            "period_type IN ('month','year')",
            name="ck_accounting_periods_type",
        ),
        db.CheckConstraint(
            "status IN ('open','closed')",
            name="ck_accounting_periods_status",
        ),
        db.CheckConstraint(
            "start_date <= end_date",
            name="ck_accounting_periods_date_order",
        ),
        db.CheckConstraint(
            "period_type != 'month' OR closing_entry_id IS NULL",
            name="ck_accounting_periods_month_no_entry",
        ),
        db.CheckConstraint(
            "status != 'closed' OR closed_at IS NOT NULL",
            name="ck_accounting_periods_closed_has_ts",
        ),
        db.UniqueConstraint(
            "tenant_id",
            "period_type",
            "start_date",
            name="uq_accounting_periods_tenant_type_start",
        ),
        db.Index(
            "ix_accounting_periods_tenant_type",
            "tenant_id",
            "period_type",
            db.text("start_date DESC"),
        ),
        db.Index(
            "ix_accounting_periods_tenant_open",
            "tenant_id",
            "status",
            postgresql_where=db.text("status = 'open'"),
        ),
        db.Index(
            "ix_accounting_periods_covering",
            "tenant_id",
            "start_date",
            "end_date",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    period_type = db.Column(db.String(10), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    label = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="open")
    closing_entry_id = db.Column(
        db.BigInteger,
        db.ForeignKey("journal_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # ADR-0058 D4: distinct second-actor approval of critical-path
    # close (month or year). closed_by_user_id is the initiator;
    # this column is the sign-off. Nullable for historical rows
    # (pre-10.3b); new closes require both at the service layer.
    # Not an FK: the approver id must survive user deletion as an
    # audit artifact (ADR-0051 D11 precedent).
    approved_by_user_id = db.Column(db.BigInteger, nullable=True)
    reopened_at = db.Column(db.DateTime(timezone=True), nullable=True)
    reopened_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reopen_reason = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    # Relationship to the closing entry, optional. Does not cascade
    # anything; the FK is SET NULL so a deleted entry leaves the period
    # closed with a null pointer (treated as a data-integrity alarm by
    # the service).
    closing_entry = db.relationship(
        "JournalEntry",
        foreign_keys=[closing_entry_id],
        lazy="joined",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<AccountingPeriod {self.period_type} "
            f"{self.start_date}..{self.end_date} {self.status}>"
        )
