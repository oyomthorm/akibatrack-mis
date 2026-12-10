"""Manual journal adjustments — maker-checker review queue (ADR-0043).

Revision ID: 0040_journal_adjustments
Revises: 0039_bank_reconciliation
Create Date: 2026-10-20

Phase 5 Part 3 (ADR-0043). One tenant-scoped table with strict RLS.

Design notes:

  * The adjustment's *lines* live in `journal_lines`, linked via the
    FK to `journal_entries` once the adjustment is `posted`. The table
    below is the review-queue metadata row, not a second copy of the
    debit/credit data. That's why `total_debit` / `total_credit` are
    on the row: the review screen shows "DR 50,000 / CR 50,000"
    without joining lines; and the balancing check constraint catches
    a preparer who submits an unbalanced adjustment before anything
    hits the GL.

  * `reason` is separate from `description` and `NOT NULL` because
    the audit trail question is "why was this adjustment made?", and
    "description" answers "what does it record?" — the two are rarely
    the same sentence. A preparer who omits the reason gets a
    constraint violation on insert, not a silently-reasonable journal
    entry.

  * `reference` is UNIQUE per tenant. SACCOs number their manual
    adjustments ("ADJ-2026-03-001") so a reviewer can cross-reference
    the paper trail. Duplicates are a data-entry error, not a legit
    case.

  * Statuses follow the maker-checker pattern of ADR-0025 (Phase 3
    transactions approval): `draft` -> `pending_approval` -> `posted`,
    or `pending_approval` -> `rejected`, or `posted` -> `voided`
    (reversal). Each status transition is enforced in
    `adjustment_service`, not the schema; the CHECK is a values
    allowlist only.

  * FKs to `users` and `journal_entries` use `ON DELETE SET NULL`, not
    CASCADE. Deleting a user must not delete their adjustments — the
    row reverts to `prepared_by_user_id = NULL` (visible in audit).
    Deleting a journal entry (rare — usually reversible) leaves the
    adjustment as `posted` with `journal_entry_id = NULL`, which
    `adjustment_service` treats as a data-integrity alarm.

ADR-0043 VERIFY (flagged for docs sweep):
  - The column set below is a proposal derived from the maker-checker
    pattern. If ADR-0043 §Decision differs (extra columns, different
    status values, an approval-limit column), adjust the create_table
    call. The RLS shape and FK actions are stock and match 0039.
  - The permission split (`journal.adjustment.prepare` /
    `.approve` / `.read`) is proposed in Part 3 Commit 3, not here.
    This migration only introduces the table.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op


revision: str = "0040_journal_adjustments"
down_revision: Union[str, None] = "0039_bank_reconciliation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_NEW_TENANT_TABLES = ("journal_adjustments",)


def _rls_policy_sql(table: str) -> str:
    """Strict tenant policy — same shape as 0039, no NULL escape hatch.

    Adjustment rows are never legitimately tenant-less, so the
    `OR tenant_id IS NULL` branch is deliberately omitted. Same
    rationale as the three bank tables (ADR-0042 §D3).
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
        "journal_adjustments",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reference", sa.String(60), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("period_year", sa.SmallInteger(), nullable=False),
        sa.Column("period_month", sa.SmallInteger(), nullable=False),
        sa.Column("total_debit", sa.Numeric(18, 2), nullable=False),
        sa.Column("total_credit", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default="draft",
        ),
        sa.Column(
            "prepared_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "prepared_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "approved_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "approved_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "journal_entry_id",
            sa.BigInteger(),
            sa.ForeignKey("journal_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('draft','pending_approval','posted','rejected','voided')",
            name="ck_journal_adjustments_status",
        ),
        sa.CheckConstraint(
            "period_month BETWEEN 1 AND 12",
            name="ck_journal_adjustments_period_month",
        ),
        sa.CheckConstraint(
            "period_year BETWEEN 2000 AND 2100",
            name="ck_journal_adjustments_period_year",
        ),
        sa.CheckConstraint(
            "total_debit = total_credit",
            name="ck_journal_adjustments_balanced",
        ),
        sa.CheckConstraint(
            "total_debit >= 0 AND total_credit >= 0",
            name="ck_journal_adjustments_amounts_nonneg",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "reference",
            name="uq_journal_adjustments_tenant_reference",
        ),
        sa.Index(
            "ix_journal_adjustments_tenant_status",
            "tenant_id",
            "status",
        ),
        sa.Index(
            "ix_journal_adjustments_tenant_period",
            "tenant_id",
            "period_year",
            "period_month",
        ),
    )

    for table in _NEW_TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(_rls_policy_sql(table))


def downgrade() -> None:
    for table in reversed(_NEW_TENANT_TABLES):
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}";')
        op.drop_table(table)