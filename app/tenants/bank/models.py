"""Bank reconciliation models — statement imports, lines, sessions.

Phase 5 Part 2 (ADR-0042). Mirror migration `0039_bank_reconciliation`
exactly; `tests/architecture/test_schema_matches_migrations.py`
verifies column existence on every run.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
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
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class BankStatementImport(db.Model):
    """One uploaded CSV per row.

    `file_sha256` + (tenant, bank_account) is the dedup key — re-
    uploading the same statement is caught before any line is written.
    `column_mapping` records the header→column detection that the
    generic CSV importer resolved (ADR-0042 §D2), so a failed import
    can be re-inspected without re-uploading.

    `opening_balance` / `closing_balance` are nullable because not
    every bank CSV prints them. When present, the importer validates
    that the sum of `(credit - debit)` across the lines reconstructs
    `closing - opening`.
    """

    __tablename__ = "bank_statement_imports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bank_account_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    imported_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=text("now()"),
    )
    statement_period_start: Mapped[date] = mapped_column(Date, nullable=False)
    statement_period_end: Mapped[date] = mapped_column(Date, nullable=False)
    opening_balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    closing_balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    column_mapping: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','imported','failed','reconciled')",
            name="ck_bank_statement_imports_status",
        ),
        CheckConstraint(
            "statement_period_end >= statement_period_start",
            name="ck_bank_statement_imports_period_order",
        ),
        CheckConstraint(
            "file_size_bytes >= 0",
            name="ck_bank_statement_imports_size_nonneg",
        ),
        CheckConstraint(
            "line_count >= 0",
            name="ck_bank_statement_imports_line_count_nonneg",
        ),
        UniqueConstraint(
            "tenant_id",
            "bank_account_id",
            "file_sha256",
            name="uq_bank_statement_imports_dedup",
        ),
        Index(
            "ix_bank_statement_imports_tenant_account",
            "tenant_id",
            "bank_account_id",
            "statement_period_start",
        ),
    )


class BankStatementLine(db.Model):
    """One CSV row.

    `balance_after` is nullable — the continuity check (previous
    balance + credit - debit == balance_after) runs only when present.
    `matched_journal_entry_id` is a transaction-level match; a single
    bank line corresponds to one journal entry, not one journal line.
    """

    __tablename__ = "bank_statement_lines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    import_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("bank_statement_imports.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    debit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    credit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )
    balance_after: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    match_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="unmatched",
        server_default="unmatched",
    )
    matched_journal_entry_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("journal_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    matched_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "match_status IN ('unmatched','auto_matched','manual_matched'," "'excluded','voided')",
            name="ck_bank_statement_lines_match_status",
        ),
        CheckConstraint(
            "debit >= 0 AND credit >= 0",
            name="ck_bank_statement_lines_amounts_nonneg",
        ),
        CheckConstraint(
            "NOT (debit > 0 AND credit > 0)",
            name="ck_bank_statement_lines_one_side",
        ),
        CheckConstraint(
            "line_number >= 1",
            name="ck_bank_statement_lines_line_number_positive",
        ),
        UniqueConstraint(
            "import_id",
            "line_number",
            name="uq_bank_statement_lines_import_line",
        ),
        Index(
            "ix_bank_statement_lines_tenant_date",
            "tenant_id",
            "transaction_date",
        ),
        Index(
            "ix_bank_statement_lines_match_status",
            "tenant_id",
            "match_status",
        ),
        Index(
            "ix_bank_statement_lines_matched_je",
            "matched_journal_entry_id",
            postgresql_where=text("matched_journal_entry_id IS NOT NULL"),
        ),
    )


class BankReconciliation(db.Model):
    """One reconciliation session.

    The GL snapshot (`gl_closing_balance`) is frozen at write time.
    Later journal reversals or adjustments do not retroactively change
    what the reconciliation recorded — the difference column is the
    audit-trail proof that the books matched at that moment.
    """

    __tablename__ = "bank_reconciliations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bank_account_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    statement_period_start: Mapped[date] = mapped_column(Date, nullable=False)
    statement_period_end: Mapped[date] = mapped_column(Date, nullable=False)
    statement_closing_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    gl_closing_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    difference: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="in_progress",
        server_default="in_progress",
    )
    matched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    unmatched_statement_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    unmatched_gl_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reconciled_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=text("now()"),
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress','completed','voided')",
            name="ck_bank_reconciliations_status",
        ),
        CheckConstraint(
            "statement_period_end >= statement_period_start",
            name="ck_bank_reconciliations_period_order",
        ),
        CheckConstraint(
            "matched_count >= 0 AND unmatched_statement_count >= 0 " "AND unmatched_gl_count >= 0",
            name="ck_bank_reconciliations_counts_nonneg",
        ),
        Index(
            "ix_bank_reconciliations_tenant_account_period",
            "tenant_id",
            "bank_account_id",
            "statement_period_end",
        ),
    )
