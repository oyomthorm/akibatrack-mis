"""group_shareout_funds — Phase 6 Part 7.

Revision ID: 0046_group_shareout_funds
Revises: 0045_group_loans
Create Date: 2026-10-21

Three tables for VSLA share-out and fund mechanics (ADR-0047 D6):
- group_shareout_runs: per-cycle share-out with total_pool, interest_pool,
  social/welfare rollforward
- group_shareout_payouts: per-member pro-rata payout + loan offset
- group_fund_transactions: social/welfare fund movements

All strict RLS. Model file: app/tenants/group/models.py — kept in
sync so db.create_all() reproduces every constraint and unique index
(ADR-0045 R1.12).

Down-migration MANUAL REVIEW ONLY. Drops all three tables.
"""
from alembic import op
import sqlalchemy as sa


revision = "0046_group_shareout_funds"
down_revision = "0045_group_loans"
branch_labels = None
depends_on = None


_TABLES = (
    "group_shareout_runs",
    "group_shareout_payouts",
    "group_fund_transactions",
)


def _ts_cols():
    return [
        sa.Column(
            "created_at", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "group_shareout_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "cycle_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_cycles.id", ondelete="CASCADE",
                name="fk_group_shareout_runs_cycle",
            ),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(20), nullable=False,
            server_default="draft",
        ),
        sa.Column("total_pool", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "interest_pool", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "social_fund_rollforward", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "welfare_fund_rollforward", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column(
            "approved_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_shareout_runs_approved_by_user",
            ),
            nullable=True,
        ),
        sa.Column("distributed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "distributed_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_shareout_runs_distributed_by_user",
            ),
            nullable=True,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint(
            "cycle_id", name="ux_group_shareout_runs_cycle",
        ),
        sa.CheckConstraint(
            "status IN ('draft','reviewed','approved','distributed','closed')",
            name="ck_group_shareout_runs_status",
        ),
        sa.CheckConstraint(
            "total_pool >= 0",
            name="ck_group_shareout_runs_pool_non_negative",
        ),
    )
    op.create_index(
        "ix_group_shareout_runs_tenant_id", "group_shareout_runs", ["tenant_id"],
    )

    op.create_table(
        "group_shareout_payouts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "shareout_run_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_shareout_runs.id", ondelete="CASCADE",
                name="fk_group_shareout_payouts_run",
            ),
            nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "shares_held", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("payout_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "outstanding_loan_offset", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("net_payout", sa.Numeric(14, 2), nullable=False),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column(
            "paid_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_shareout_payouts_paid_by_user",
            ),
            nullable=True,
        ),
        sa.Column("signature_ref", sa.String(120), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint(
            "shareout_run_id", "member_id",
            name="ux_group_shareout_payouts_run_member",
        ),
    )
    op.create_index(
        "ix_group_shareout_payouts_tenant_id",
        "group_shareout_payouts", ["tenant_id"],
    )
    op.create_index(
        "ix_group_shareout_payouts_run_id",
        "group_shareout_payouts", ["shareout_run_id"],
    )

    op.create_table(
        "group_fund_transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "cycle_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_cycles.id", ondelete="SET NULL",
                name="fk_group_fund_transactions_cycle",
            ),
            nullable=True,
        ),
        sa.Column(
            "meeting_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id", ondelete="SET NULL",
                name="fk_group_fund_transactions_meeting",
            ),
            nullable=True,
        ),
        sa.Column("fund", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "posted_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_fund_transactions_posted_by_user",
            ),
            nullable=True,
        ),
        *_ts_cols(),
        sa.CheckConstraint(
            "fund IN ('social','welfare')",
            name="ck_group_fund_transactions_fund",
        ),
        sa.CheckConstraint(
            "kind IN ('contribution','disbursement','refund','rollforward')",
            name="ck_group_fund_transactions_kind",
        ),
        sa.CheckConstraint(
            "amount >= 0",
            name="ck_group_fund_transactions_amount_non_negative",
        ),
    )
    op.create_index(
        "ix_group_fund_transactions_tenant_id",
        "group_fund_transactions", ["tenant_id"],
    )
    op.create_index(
        "ix_group_fund_transactions_cycle_id",
        "group_fund_transactions", ["cycle_id"],
    )

    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(
            f'CREATE POLICY tenant_isolation ON "{table}" '
            f"USING (tenant_id = current_setting('app.current_tenant')::bigint) "
            f"WITH CHECK (tenant_id = current_setting('app.current_tenant')::bigint);"
        )


def downgrade() -> None:
    """MANUAL REVIEW REQUIRED. Drops all three tables; any data is lost."""
    for table in reversed(_TABLES):
        op.drop_table(table)