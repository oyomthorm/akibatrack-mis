"""Bank reconciliation: statement imports, lines, reconciliation sessions.

Revision ID: 0039_bank_reconciliation
Revises: 0038_fix_gl_account_types
Create Date: 2026-10-19

Phase 5 Part 2 (ADR-0042). Three tenant-scoped tables with strict
RLS — no NULL-tenant escape hatch (unlike `users` / `user_sessions`),
because no row of these tables is ever legitimately tenant-less.

  bank_statement_imports    one per uploaded CSV. `file_sha256` +
                            (tenant, bank_account) is the dedup key.
                            `opening_balance` / `closing_balance`
                            carry the statement's own numbers so the
                            importer can reject a file whose lines
                            don't reconstruct the closing balance
                            (ADR-0042 §D2 balance continuity).

  bank_statement_lines      one per CSV row. `balance_after` is the
                            bank's running balance — nullable, because
                            not every bank CSV prints it; the importer
                            checks continuity only when present.
                            `matched_journal_entry_id` FK points at
                            `journal_entries.id` (transaction level,
                            not line level).

  bank_reconciliations      one per reconciliation session. GL snapshot
                            columns freeze what the GL said at the
                            moment of reconciliation; later journal
                            reversals do not retroactively change the
                            audit trail.

`bank_statement_lines.matched_journal_entry_id` is `ON DELETE SET NULL`,
not CASCADE — deleting a journal entry must not delete the bank line
that was matched to it; the line reverts to unmatched and is visible
in the next reconciliation's unmatched count.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op


revision: str = "0039_bank_reconciliation"
down_revision: Union[str, None] = "0038_fix_gl_account_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


#: Creation order for upgrade(); reversed for downgrade(). Keep both
#: loops driving off the same tuple so the two cannot drift.
_NEW_TENANT_TABLES = (
    "bank_statement_imports",
    "bank_statement_lines",
    "bank_reconciliations",
)


def _rls_policy_sql(table: str) -> str:
    """Strict tenant policy — same shape as the other tenant tables
    in app/conftest._apply_rls, with no `OR tenant_id IS NULL` branch.
    """
    return f"""
        CREATE POLICY {table}_tenant_isolation ON "{table}"
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
    """


def upgrade() -> None:
    op.create_table(
        "bank_statement_imports",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "bank_account_id",
            sa.BigInteger(),
            sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "imported_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("statement_period_start", sa.Date(), nullable=False),
        sa.Column("statement_period_end", sa.Date(), nullable=False),
        sa.Column("opening_balance", sa.Numeric(18, 2), nullable=True),
        sa.Column("closing_balance", sa.Numeric(18, 2), nullable=True),
        sa.Column("line_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "column_mapping",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "status", sa.String(20), nullable=False, server_default="pending"
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending','imported','failed','reconciled')",
            name="ck_bank_statement_imports_status",
        ),
        sa.CheckConstraint(
            "statement_period_end >= statement_period_start",
            name="ck_bank_statement_imports_period_order",
        ),
        sa.CheckConstraint(
            "file_size_bytes >= 0",
            name="ck_bank_statement_imports_size_nonneg",
        ),
        sa.CheckConstraint(
            "line_count >= 0",
            name="ck_bank_statement_imports_line_count_nonneg",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "bank_account_id",
            "file_sha256",
            name="uq_bank_statement_imports_dedup",
        ),
        sa.Index(
            "ix_bank_statement_imports_tenant_account",
            "tenant_id",
            "bank_account_id",
            "statement_period_start",
        ),
    )

    op.create_table(
        "bank_statement_lines",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "import_id",
            sa.BigInteger(),
            sa.ForeignKey("bank_statement_imports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("reference", sa.String(255), nullable=True),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column(
            "debit", sa.Numeric(18, 2), nullable=False, server_default="0"
        ),
        sa.Column(
            "credit", sa.Numeric(18, 2), nullable=False, server_default="0"
        ),
        sa.Column("balance_after", sa.Numeric(18, 2), nullable=True),
        sa.Column(
            "match_status",
            sa.String(20),
            nullable=False,
            server_default="unmatched",
        ),
        sa.Column(
            "matched_journal_entry_id",
            sa.BigInteger(),
            sa.ForeignKey("journal_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "matched_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "match_status IN ('unmatched','auto_matched','manual_matched',"
            "'excluded','voided')",
            name="ck_bank_statement_lines_match_status",
        ),
        sa.CheckConstraint(
            "debit >= 0 AND credit >= 0",
            name="ck_bank_statement_lines_amounts_nonneg",
        ),
        sa.CheckConstraint(
            "NOT (debit > 0 AND credit > 0)",
            name="ck_bank_statement_lines_one_side",
        ),
        sa.CheckConstraint(
            "line_number >= 1",
            name="ck_bank_statement_lines_line_number_positive",
        ),
        sa.UniqueConstraint(
            "import_id",
            "line_number",
            name="uq_bank_statement_lines_import_line",
        ),
        sa.Index(
            "ix_bank_statement_lines_tenant_date",
            "tenant_id",
            "transaction_date",
        ),
        sa.Index(
            "ix_bank_statement_lines_match_status",
            "tenant_id",
            "match_status",
        ),
        sa.Index(
            "ix_bank_statement_lines_matched_je",
            "matched_journal_entry_id",
            postgresql_where=sa.text("matched_journal_entry_id IS NOT NULL"),
        ),
    )

    op.create_table(
        "bank_reconciliations",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "bank_account_id",
            sa.BigInteger(),
            sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("statement_period_start", sa.Date(), nullable=False),
        sa.Column("statement_period_end", sa.Date(), nullable=False),
        sa.Column(
            "statement_closing_balance", sa.Numeric(18, 2), nullable=False
        ),
        sa.Column("gl_closing_balance", sa.Numeric(18, 2), nullable=False),
        sa.Column("difference", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column(
            "matched_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "unmatched_statement_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "unmatched_gl_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "reconciled_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('in_progress','completed','voided')",
            name="ck_bank_reconciliations_status",
        ),
        sa.CheckConstraint(
            "statement_period_end >= statement_period_start",
            name="ck_bank_reconciliations_period_order",
        ),
        sa.CheckConstraint(
            "matched_count >= 0 AND unmatched_statement_count >= 0 "
            "AND unmatched_gl_count >= 0",
            name="ck_bank_reconciliations_counts_nonneg",
        ),
        sa.Index(
            "ix_bank_reconciliations_tenant_account_period",
            "tenant_id",
            "bank_account_id",
            "statement_period_end",
        ),
    )

    # RLS — strict tenant isolation, no NULL-tenant branch.
    for table in _NEW_TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(_rls_policy_sql(table))


def downgrade() -> None:
    for table in reversed(_NEW_TENANT_TABLES):
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}";')
        op.drop_table(table)