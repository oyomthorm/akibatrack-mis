"""group_loans — Phase 6 Part 5.

Revision ID: 0045_group_loans
Revises: 0044_group_cycles_meetings
Create Date: 2026-10-21

Two tables for VSLA loans (OQ-1, OQ-2, OQ-3):
- group_loans: bullet-style loans with per-loan rate override
- group_loan_repayments: repayment events splitting interest/principal

Both strict RLS. Model file: app/tenants/group/models.py — kept in
sync so db.create_all() reproduces every constraint and partial index
(ADR-0045 R1.12).

The partial unique index ux_group_loans_one_open_per_member enforces
OQ-2 (one concurrent loan per member) at the DB level.

Downgrade is MANUAL REVIEW ONLY. Drops both tables in reverse order.
"""
from alembic import op
import sqlalchemy as sa


revision = "0045_group_loans"
down_revision = "0044_group_cycles_meetings"
branch_labels = None
depends_on = None


_TABLES = ("group_loans", "group_loan_repayments")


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
        "group_loans",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "cycle_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_cycles.id", ondelete="CASCADE",
                name="fk_group_loans_cycle",
            ),
            nullable=False,
        ),
        sa.Column("principal", sa.Numeric(14, 2), nullable=False),
        sa.Column("interest_rate", sa.Numeric(6, 4), nullable=False),
        sa.Column("interest_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("term_meetings", sa.Integer(), nullable=False),
        sa.Column("purpose_text", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(20), nullable=False,
            server_default="pending",
        ),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column(
            "approved_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_loans_approved_by_user",
            ),
            nullable=True,
        ),
        sa.Column(
            "disbursed_meeting_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id", ondelete="SET NULL",
                name="fk_group_loans_disbursed_meeting",
            ),
            nullable=True,
        ),
        sa.Column("disbursed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "maturity_meeting_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id", ondelete="SET NULL",
                name="fk_group_loans_maturity_meeting",
            ),
            nullable=True,
        ),
        sa.Column("balance_principal", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_interest", sa.Numeric(14, 2), nullable=False),
        sa.Column("written_off_at", sa.DateTime(), nullable=True),
        sa.Column("written_off_reason", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "status IN ('pending','active','closed','written_off')",
            name="ck_group_loans_status",
        ),
        sa.CheckConstraint(
            "principal > 0", name="ck_group_loans_principal_positive"
        ),
        sa.CheckConstraint(
            "interest_amount >= 0", name="ck_group_loans_interest_non_negative"
        ),
        sa.CheckConstraint(
            "term_meetings IN (1, 2, 3)",
            name="ck_group_loans_term_range",
        ),
        sa.CheckConstraint(
            "balance_principal >= 0 AND balance_interest >= 0",
            name="ck_group_loans_balance_non_negative",
        ),
    )
    op.create_index("ix_group_loans_tenant_id", "group_loans", ["tenant_id"])
    op.create_index("ix_group_loans_member_id", "group_loans", ["member_id"])
    op.create_index("ix_group_loans_cycle_id", "group_loans", ["cycle_id"])
    op.create_index(
        "ux_group_loans_one_open_per_member",
        "group_loans",
        ["tenant_id", "member_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending','active')"),
    )

    op.create_table(
        "group_loan_repayments",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "loan_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_loans.id", ondelete="CASCADE",
                name="fk_group_loan_repayments_loan",
            ),
            nullable=False,
        ),
        sa.Column(
            "meeting_id", sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id", ondelete="SET NULL",
                name="fk_group_loan_repayments_meeting",
            ),
            nullable=True,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("interest_paid", sa.Numeric(14, 2), nullable=False),
        sa.Column("principal_paid", sa.Numeric(14, 2), nullable=False),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "posted_by_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_group_loan_repayments_posted_by_user",
            ),
            nullable=True,
        ),
        *_ts_cols(),
        sa.CheckConstraint(
            "amount > 0", name="ck_group_loan_repayments_amount_positive"
        ),
        sa.CheckConstraint(
            "interest_paid >= 0 AND principal_paid >= 0",
            name="ck_group_loan_repayments_split_non_negative",
        ),
        sa.CheckConstraint(
            "interest_paid + principal_paid = amount",
            name="ck_group_loan_repayments_split_matches_amount",
        ),
    )
    op.create_index(
        "ix_group_loan_repayments_tenant_id",
        "group_loan_repayments", ["tenant_id"],
    )
    op.create_index(
        "ix_group_loan_repayments_loan_id",
        "group_loan_repayments", ["loan_id"],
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
    """MANUAL REVIEW REQUIRED. Drops both tables; any loan data is lost."""
    for table in reversed(_TABLES):
        op.drop_table(table)