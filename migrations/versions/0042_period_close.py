"""Accounting periods and fiscal-year locks (ADR-0044).

Revision ID: 0042_period_close
Revises: 0041_journal_adjustment_lines
Create Date: 2026-10-21

Phase 5 Part 4 (ADR-0044). One tenant-scoped table with strict RLS.

Design notes:

  * Periods are created lazily. No row is inserted at provisioning.
    "No row" means "no one has explicitly managed this period", which
    is semantically "open, no lock". A row appears the first time
    someone closes a period. This avoids the awkward question of "what
    periods should exist for a tenant provisioned in 2026 who started
    operating in 2024?" - the answer is "the ones someone has
    explicitly closed".

  * `closing_entry_id` is populated only for `period_type='year'`.
    Month closes do not post a closing entry - the month's P&L rolls
    into the fiscal year via the year close. The CHECK
    `period_type != 'month' OR closing_entry_id IS NULL` enforces this
    at the schema layer, catching a service bug before an orphan
    closing entry appears.

  * `UNIQUE (tenant_id, period_type, start_date)` prevents duplicate
    rows for the same period. `start_date` alone is enough: given a
    fixed `period_type`, `start_date` uniquely identifies the period
    (a month's start is its first day, a year's start is its first
    day).

  * `reopened_at` / `reopened_by_user_id` / `reopen_reason` are the
    audit trail for reopens. The schema does not enforce
    "reopened_at present only while status='open' after a prior
    close" - `period_close_service` clears them on re-close and sets
    them on reopen.

  * FK actions: `tenant_id` uses RESTRICT (matches 0040 and every
    other tenant-scoped table). The user and entry FKs use SET NULL -
    deleting a user must not delete their period-close audit trail,
    and deleting a journal entry (rare, usually reversed) leaves the
    period closed with `closing_entry_id = NULL`, which
    `period_close_service` treats as a data-integrity alarm (same
    pattern as `journal_adjustments.journal_entry_id`).

  * No migration for `tenants.fiscal_year_start_month`. That column
    already lives on `tenant_configs` (added by `0001_initial`). See
    ADR-0044 Revision R1 for the correction from D3's original text.

ADR-0044 VERIFY (superseded by R1, kept for symmetry with 0040):
  - The schema below is a literal transcription of D2. R1 corrects D3
    (column location on tenant_configs, not tenants) and the migration
    number (0042, not 0040). D2 is unchanged.
  - If D2 changes (extra columns, different constraints), adjust the
    create_table call.
  - Permission strings (`period.close.run` / `.reopen`) land in a
    later Part 4 commit (RBAC), not here.
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op


revision: str = "0042_period_close"
down_revision: Union[str, None] = "0041_journal_adjustment_lines"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_NEW_TENANT_TABLES = ("accounting_periods",)


def _rls_policy_sql(table: str) -> str:
    """Strict tenant policy - same shape as 0039/0040, no NULL branch.

    Period rows are never legitimately tenant-less, so the
    `OR tenant_id IS NULL` branch is deliberately omitted.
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
        "accounting_periods",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("period_type", sa.String(10), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("label", sa.String(30), nullable=False),
        sa.Column(
            "status",
            sa.String(10),
            nullable=False,
            server_default="open",
        ),
        sa.Column(
            "closing_entry_id",
            sa.BigInteger(),
            sa.ForeignKey("journal_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "closed_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reopened_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reopen_reason", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
            "period_type IN ('month','year')",
            name="ck_accounting_periods_type",
        ),
        sa.CheckConstraint(
            "status IN ('open','closed')",
            name="ck_accounting_periods_status",
        ),
        sa.CheckConstraint(
            "start_date <= end_date",
            name="ck_accounting_periods_date_order",
        ),
        sa.CheckConstraint(
            "period_type != 'month' OR closing_entry_id IS NULL",
            name="ck_accounting_periods_month_no_entry",
        ),
        sa.CheckConstraint(
            "status != 'closed' OR closed_at IS NOT NULL",
            name="ck_accounting_periods_closed_has_ts",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "period_type",
            "start_date",
            name="uq_accounting_periods_tenant_type_start",
        ),
        sa.Index(
            "ix_accounting_periods_tenant_type",
            "tenant_id",
            "period_type",
            sa.text("start_date DESC"),
        ),
        sa.Index(
            "ix_accounting_periods_tenant_open",
            "tenant_id",
            "status",
            postgresql_where=sa.text("status = 'open'"),
        ),
        sa.Index(
            "ix_accounting_periods_covering",
            "tenant_id",
            "start_date",
            "end_date",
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
