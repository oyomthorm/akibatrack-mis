"""General ledger core — journal_entries and journal_lines

Revision ID: 0017_gl_core
Revises: 0016_branch_columns
Create Date: 2026-10-14

Rationale
---------
Phase 3 introduces the first money movements in the codebase:
savings deposits, withdrawals, share purchases and redemptions,
interest postings, dividends, and cash session variances. Each of
these must produce a balanced journal entry — debits equal
credits — for the SACCO's books to be truthful, and for the
Phase 3 exit criterion "trial balance balances after every test"
to be verifiable.

ADR-0028 places the journal schema in Phase 3 rather than Phase 5
(the roadmap's original placement), because the exit criterion is
unsatisfiable without it. Phase 5 keeps the manual-entry UI, the
financial statements, bank reconciliation, and the partitioning
of journal_lines; the schema itself moves earlier.

Tables created:
  - journal_entries — one row per balanced posting
  - journal_lines   — two or more rows per entry, one per account
                     affected, each a debit or a credit

Both tables are tenant-scoped, strict RLS (ADR-0002, ADR-0018).

Design notes
------------
- Every entry's total_debit equals its total_credit. This is
  enforced at the service layer by ``GLService.post()`` and
  asserted again by a CHECK constraint on the entries table.
  The CHECK is belt-and-braces: it catches a service bug that
  writes a mismatched pair of totals.
- Entries are immutable. A wrong entry is reversed, not edited.
  ``journal_entries.reversed_by_entry_id`` is set once, from NULL
  to the reversal's id. ``journal_entries.reversal_reason`` is
  written at the same time. Both are write-once; the financial
  content of the entry is never modified.
- Both tables are added to ``AUDITED_TABLES`` in a follow-up
  code change (``app/core/security/audit.py``). The migration
  cannot make that change.
- ``gl_accounts`` is not modified. It has held only the catalogue
  (code, name, type, active) since Phase 0 (migration
  `0004_gl_accounts`). Balances are computed from ``journal_lines``.

Follow-ups after this migration
-------------------------------
  - ``app/core/security/audit.py``: add "journal_entries" and
    "journal_lines" to AUDITED_TABLES.
  - ``app/conftest.py``: add both to TENANT_TABLES.
  - ``app/tenants/accounting/models.py``: define the two models.
  - ``app/tenants/accounting/services/gl_service.py``: the
    posting and reversal primitives.

Numbering note
--------------
The original file for this migration was authored as
``0016_gl_core`` while ``0016_branch_columns`` (a Phase 2 fix)
had already claimed that number. The two were siblings in the
revision graph; ``flask db upgrade`` refused to guess a head. The
file was renumbered to ``0017_gl_core`` and chained to
``0016_branch_columns``. No data was affected; the migration had
not been applied before the renumber.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0017_gl_core"
down_revision = "0016_branch_columns"
branch_labels = None
depends_on = None


# --------------------------------------------------------------------------
# RLS policy template (ADR-0018)
# --------------------------------------------------------------------------

_RLS_TEMPLATE = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_tenant_isolation ON {table}
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
  )
  WITH CHECK (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
  );
"""

_RLS_TABLES = ("journal_entries", "journal_lines")


def _enable_rls(table: str) -> None:
    op.execute(_RLS_TEMPLATE.format(table=table))


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


# --------------------------------------------------------------------------
# Upgrade
# --------------------------------------------------------------------------

def upgrade() -> None:
    # ------------------------------------------------------------------
    # journal_entries
    #
    # One row per balanced posting. Carries the totals (which equal
    # each other) and a pointer to the source transaction that
    # originated the entry. The source pointer is nullable because
    # manual entries (Phase 5) and year-end closing entries have no
    # source.
    # ------------------------------------------------------------------
    op.create_table(
        "journal_entries",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),

        sa.Column("posting_date", sa.Date(), nullable=False),

        # Source attribution. ``source_kind`` is a dotted string such
        # as "savings.deposit", "shares.redemption",
        # "cash.session.short". ``source_id`` is the id of the row
        # in the corresponding table. Reversals use a source_kind
        # with a ".reversal" suffix and the same source_id.
        sa.Column("source_kind", sa.String(60), nullable=False),
        sa.Column("source_id", sa.BigInteger(), nullable=True),

        # Totals. Always equal to each other (see the CHECK below).
        # Denormalised from the lines for two reasons: the balance
        # assertion is cheap at the entry level, and the trial
        # balance query can sum these instead of joining.
        sa.Column("total_debit", sa.Numeric(18, 2), nullable=False),
        sa.Column("total_credit", sa.Numeric(18, 2), nullable=False),

        # Optional: who created the entry. Useful for the manual-entry
        # UI in Phase 5. System-generated entries pass NULL; the audit
        # log carries the actor regardless.
        sa.Column("created_by_user_id", sa.BigInteger(), nullable=True),

        # Reversal link. NULL until the entry is reversed. Set once;
        # never cleared. The reversal is itself a normal entry with
        # its own row, not a modification of this one.
        sa.Column("reversed_by_entry_id", sa.BigInteger(), nullable=True),

        # The reason for the reversal, written at the same time as
        # ``reversed_by_entry_id``. NULL for entries that have not
        # been reversed. Write-once.
        sa.Column("reversal_reason", sa.Text(), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_journal_entries_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"],
            name="fk_journal_entries_created_by",
        ),
        sa.ForeignKeyConstraint(
            ["reversed_by_entry_id"], ["journal_entries.id"],
            name="fk_journal_entries_reversed_by",
        ),

        # The balance invariant. Enforced at the service layer by
        # GLService.post() as the primary check; the CHECK is a
        # second line of defence against a service bug that writes
        # a mismatched pair of totals.
        sa.CheckConstraint(
            "total_debit = total_credit",
            name="ck_journal_entries_balanced",
        ),
        sa.CheckConstraint(
            "total_debit >= 0 AND total_credit >= 0",
            name="ck_journal_entries_nonneg",
        ),
        sa.CheckConstraint(
            "total_debit > 0",
            name="ck_journal_entries_nonzero",
        ),
        # Consistency: a reversal pointer and its reason travel
        # together. Neither without the other.
        sa.CheckConstraint(
            "(reversed_by_entry_id IS NULL AND reversal_reason IS NULL) "
            "OR (reversed_by_entry_id IS NOT NULL "
            "AND reversal_reason IS NOT NULL)",
            name="ck_journal_entries_reversal_consistent",
        ),
    )

    # Indexes.
    #
    # (tenant_id, posting_date) — trial balance filtered by date.
    # (tenant_id, source_kind, source_id) — look up the entry for a
    #   given money movement; used by the "journal coverage" test
    #   and by reversals.
    op.create_index(
        "ix_journal_entries_tenant_posting_date",
        "journal_entries",
        ["tenant_id", "posting_date"],
    )
    op.create_index(
        "ix_journal_entries_tenant_source",
        "journal_entries",
        ["tenant_id", "source_kind", "source_id"],
    )
    op.create_index(
        "ix_journal_entries_tenant",
        "journal_entries",
        ["tenant_id"],
    )

    # ------------------------------------------------------------------
    # journal_lines
    #
    # One row per account affected by an entry. Every line is either
    # a debit or a credit, never both, and never zero. The sum of
    # debits equals the sum of credits across the lines of one entry
    # (enforced at the service layer; the entry-level CHECK above is
    # the assertion for the entry's stored totals).
    # ------------------------------------------------------------------
    op.create_table(
        "journal_lines",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("entry_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),

        sa.Column("debit", sa.Numeric(18, 2), nullable=False,
                  server_default="0"),
        sa.Column("credit", sa.Numeric(18, 2), nullable=False,
                  server_default="0"),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_journal_lines_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"], ["journal_entries.id"],
            name="fk_journal_lines_entry",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["gl_accounts.id"],
            name="fk_journal_lines_account",
        ),

        # Non-negative. A line cannot be a negative debit or a
        # negative credit; a correction is a reversal line.
        sa.CheckConstraint(
            "debit >= 0 AND credit >= 0",
            name="ck_journal_lines_nonneg",
        ),
        # Exactly one side of the line is non-zero.
        sa.CheckConstraint(
            "debit = 0 OR credit = 0",
            name="ck_journal_lines_exclusive",
        ),
        # A line cannot be zero on both sides. A zero-value line has
        # no meaning; the service refuses to create one.
        sa.CheckConstraint(
            "debit + credit > 0",
            name="ck_journal_lines_nonzero",
        ),
    )

    # Indexes.
    #
    # (tenant_id, account_id) — trial balance aggregated by account.
    # (tenant_id, entry_id) — read all lines for an entry.
    op.create_index(
        "ix_journal_lines_tenant_account",
        "journal_lines",
        ["tenant_id", "account_id"],
    )
    op.create_index(
        "ix_journal_lines_tenant_entry",
        "journal_lines",
        ["tenant_id", "entry_id"],
    )
    op.create_index(
        "ix_journal_lines_tenant",
        "journal_lines",
        ["tenant_id"],
    )

    # ------------------------------------------------------------------
    # RLS on both tables
    # ------------------------------------------------------------------
    for table in _RLS_TABLES:
        _enable_rls(table)


# --------------------------------------------------------------------------
# Downgrade
# --------------------------------------------------------------------------

def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        _disable_rls(table)

    # journal_lines references journal_entries, so it goes first.
    op.drop_table("journal_lines")
    op.drop_table("journal_entries")