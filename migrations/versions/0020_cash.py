"""Cash sessions and movements

Revision ID: 0020_cash
Revises: 0019_shares
Create Date: 2026-10-15

Creates two tables:

  - cash_sessions    — one teller drawer per day (ADR-0027)
  - cash_movements   — every physical cash in/out through a drawer

Both tenant-scoped, strict RLS (ADR-0002, ADR-0018).

Columns reflect ADR-0027:

  - `cash_sessions.opening_denominations` /
    `closing_denominations` — the physical count, as JSONB keyed by
    denomination face value (§D7).
  - `cash_sessions.variance` — `closing_amount - expected_amount`;
    zero on the happy path (§D1).
  - `cash_sessions.variance_reason` — required when variance != 0
    (§D2). Enforced by CHECK.
  - `cash_sessions.variance_approved_by` /
    `variance_approved_at` — set when the variance exceeded the
    tenant tolerance (§D3). Enforcement of the tolerance threshold
    itself is in the service; the columns record that approval
    happened.
  - `cash_sessions.status` — `open` / `closed` / `force_closed`
    (§D10).

No seed. The two GL accounts the variance posts to (4030 Cash Over,
5050 Cash Short) are already in `DEFAULT_GL_ACCOUNTS` for tenants
provisioned during or after Phase 3 Part 1. The separate backfill
migration `0021_cash_gl_accounts` covers tenants created before that.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "0020_cash"
down_revision = "0019_shares"
branch_labels = None
depends_on = None


# --------------------------------------------------------------------------
# RLS policy template (ADR-0018) — identical to 0018_savings and
# 0019_shares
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

_RLS_TABLES = ("cash_sessions", "cash_movements")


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
    # cash_sessions
    # ------------------------------------------------------------------
    op.create_table(
        "cash_sessions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("teller_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.BigInteger(), nullable=False),

        sa.Column("opened_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("opening_amount", sa.Numeric(18, 2),
                  nullable=False),
        # JSONB: {"20000": 25, "10000": 50, ...}
        sa.Column("opening_denominations",
                  postgresql.JSONB(), nullable=False,
                  server_default="{}"),

        sa.Column("closed_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("closing_amount", sa.Numeric(18, 2),
                  nullable=True),
        sa.Column("closing_denominations",
                  postgresql.JSONB(), nullable=True),
        sa.Column("expected_amount", sa.Numeric(18, 2),
                  nullable=True),
        sa.Column("variance", sa.Numeric(18, 2), nullable=True),
        sa.Column("variance_reason", sa.String(500), nullable=True),
        sa.Column("variance_approved_by", sa.BigInteger(),
                  nullable=True),
        sa.Column("variance_approved_at",
                  sa.DateTime(timezone=True), nullable=True),

        sa.Column("status", sa.String(20), nullable=False,
                  server_default="open"),
        sa.Column("force_close_reason", sa.String(500),
                  nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("deleted_by", sa.BigInteger(), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_cash_sessions_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["teller_id"], ["users.id"],
            name="fk_cash_sessions_teller",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"], ["branches.id"],
            name="fk_cash_sessions_branch",
        ),
        sa.ForeignKeyConstraint(
            ["variance_approved_by"], ["users.id"],
            name="fk_cash_sessions_variance_approved_by",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'closed', 'force_closed')",
            name="ck_cash_sessions_status",
        ),
        sa.CheckConstraint(
            "opening_amount >= 0",
            name="ck_cash_sessions_opening_amount_nonneg",
        ),
        sa.CheckConstraint(
            "closing_amount IS NULL OR closing_amount >= 0",
            name="ck_cash_sessions_closing_amount_nonneg",
        ),
        sa.CheckConstraint(
            "(variance IS NULL) OR (variance_reason IS NOT NULL)",
            name="ck_cash_sessions_variance_reason_present",
        ),
        sa.CheckConstraint(
            "(status = 'open') OR (closed_at IS NOT NULL)",
            name="ck_cash_sessions_closed_at_present",
        ),
        sa.CheckConstraint(
            "(status <> 'force_closed') "
            "OR (force_close_reason IS NOT NULL)",
            name="ck_cash_sessions_force_close_reason",
        ),
    )
    op.create_index(
        "ix_cash_sessions_tenant",
        "cash_sessions", ["tenant_id"],
    )
    op.create_index(
        "ix_cash_sessions_tenant_teller",
        "cash_sessions", ["tenant_id", "teller_id"],
    )
    op.create_index(
        "ix_cash_sessions_tenant_status",
        "cash_sessions", ["tenant_id", "status"],
    )

    # ------------------------------------------------------------------
    # cash_movements
    # ------------------------------------------------------------------
    op.create_table(
        "cash_movements",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),

        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),

        sa.Column("posted_at", sa.DateTime(timezone=True),
                  nullable=False),
        sa.Column("posted_by_user_id", sa.BigInteger(),
                  nullable=True),

        sa.Column("source_kind", sa.String(40), nullable=True),
        sa.Column("source_id", sa.BigInteger(), nullable=True),

        sa.Column("notes", sa.Text(), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_cash_movements_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["cash_sessions.id"],
            name="fk_cash_movements_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["posted_by_user_id"], ["users.id"],
            name="fk_cash_movements_posted_by",
        ),
        sa.CheckConstraint(
            "kind IN ('in', 'out')",
            name="ck_cash_movements_kind",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_cash_movements_amount_positive",
        ),
    )
    op.create_index(
        "ix_cash_movements_tenant",
        "cash_movements", ["tenant_id"],
    )
    op.create_index(
        "ix_cash_movements_session_posted",
        "cash_movements",
        ["tenant_id", "session_id", "posted_at"],
    )
    op.create_index(
        "ix_cash_movements_source",
        "cash_movements",
        ["tenant_id", "source_kind", "source_id"],
    )

    # ------------------------------------------------------------------
    # RLS
    # ------------------------------------------------------------------
    for table in _RLS_TABLES:
        _enable_rls(table)


# --------------------------------------------------------------------------
# Downgrade
# --------------------------------------------------------------------------

def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        _disable_rls(table)

    op.drop_table("cash_movements")
    op.drop_table("cash_sessions")