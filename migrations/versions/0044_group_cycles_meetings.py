"""group_cycles_meetings — Phase 6 Part 1.

Revision ID: 0044_group_cycles_meetings
Revises: 0043_bank_gl_codes
Create Date: 2026-10-21

Seven tables for the Group Edition cycle/meeting workflow:
  group_cycles, group_meetings, group_attendance, group_meeting_entries,
  group_fines_catalog, group_fines_applied, group_positions.

Every table is tenant-scoped with strict RLS (ENABLE + FORCE + policy).
See ADR-0047 (D2, D3, D5, OQ-4, OQ-5) and
docs/05_functional_spec_group.md §3 for schema design.

Model file: app/tenants/group/models.py — kept in sync so
db.create_all() (used by the test suite) reproduces every constraint
and partial index this migration creates.

Downgrade is MANUAL REVIEW ONLY. It drops all seven tables in
reverse order. Any group data in them is lost. This is a Phase 6
phase-rollback, not a routine migration reversal. See 0027's
discipline for the pattern.
"""
from alembic import op
import sqlalchemy as sa


revision = "0044_group_cycles_meetings"
down_revision = "0043_bank_gl_codes"
branch_labels = None
depends_on = None


_TABLES = (
    "group_cycles",
    "group_meetings",
    "group_attendance",
    "group_meeting_entries",
    "group_fines_catalog",
    "group_fines_applied",
    "group_positions",
)


def _ts_cols():
    return [
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def upgrade() -> None:
    # --- 1. group_cycles
    op.create_table(
        "group_cycles",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cycle_number", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default="draft",
        ),
        sa.Column(
            "share_price",
            sa.Numeric(12, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "opening_cash",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "default_interest_rate",
            sa.Numeric(6, 4),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_group_cycles_created_by_user",
            ),
            nullable=True,
        ),
        *_ts_cols(),
        sa.UniqueConstraint(
            "tenant_id", "cycle_number",
            name="ux_group_cycles_tenant_cycle_number",
        ),
        sa.CheckConstraint(
            "status IN ('draft','active','closing','closed','cancelled')",
            name="ck_group_cycles_status",
        ),
        sa.CheckConstraint(
            "end_date > start_date", name="ck_group_cycles_dates"
        ),
    )
    op.create_index("ix_group_cycles_tenant_id", "group_cycles", ["tenant_id"])
    op.create_index(
        "ux_group_cycles_one_active_per_tenant",
        "group_cycles",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    # --- 2. group_meetings
    op.create_table(
        "group_meetings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "cycle_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_cycles.id",
                ondelete="CASCADE",
                name="fk_group_meetings_cycle",
            ),
            nullable=False,
        ),
        sa.Column("meeting_number", sa.Integer(), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(), nullable=False),
        sa.Column("held_at", sa.DateTime(), nullable=True),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default="scheduled",
        ),
        sa.Column(
            "conducted_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_group_meetings_conducted_by_user",
            ),
            nullable=True,
        ),
        sa.Column(
            "closed_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_group_meetings_closed_by_user",
            ),
            nullable=True,
        ),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column(
            "cash_opening",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cash_collections",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cash_disbursements",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cash_closing_expected",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("cash_closing_physical", sa.Numeric(14, 2), nullable=True),
        sa.Column("cash_variance", sa.Numeric(14, 2), nullable=True),
        sa.Column("minutes_text", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint(
            "cycle_id", "meeting_number",
            name="ux_group_meetings_cycle_number",
        ),
        sa.CheckConstraint(
            "status IN ('scheduled','active','closed','cancelled')",
            name="ck_group_meetings_status",
        ),
    )
    op.create_index("ix_group_meetings_tenant_id", "group_meetings", ["tenant_id"])
    op.create_index("ix_group_meetings_cycle_id", "group_meetings", ["cycle_id"])

    # --- 3. group_attendance
    op.create_table(
        "group_attendance",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "meeting_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id",
                ondelete="CASCADE",
                name="fk_group_attendance_meeting",
            ),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "members.id",
                ondelete="CASCADE",
                name="fk_group_attendance_member",
            ),
            nullable=False,
        ),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column(
            "signed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint(
            "meeting_id", "member_id",
            name="ux_group_attendance_meeting_member",
        ),
        sa.CheckConstraint(
            "status IN ('present','late','absent_with_apology',"
            "'absent_no_apology')",
            name="ck_group_attendance_status",
        ),
    )
    op.create_index("ix_group_attendance_tenant_id", "group_attendance", ["tenant_id"])
    op.create_index("ix_group_attendance_meeting_id", "group_attendance", ["meeting_id"])

    # --- 4. group_meeting_entries
    op.create_table(
        "group_meeting_entries",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "meeting_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id",
                ondelete="CASCADE",
                name="fk_group_meeting_entries_meeting",
            ),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "members.id",
                ondelete="CASCADE",
                name="fk_group_meeting_entries_member",
            ),
            nullable=False,
        ),
        sa.Column(
            "savings_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "loan_repayment_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "fine_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "social_contribution",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "welfare_contribution",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "loan_taken_amount",
            sa.Numeric(14, 2),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "posted_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_group_meeting_entries_posted_by_user",
            ),
            nullable=True,
        ),
        *_ts_cols(),
        sa.UniqueConstraint(
            "meeting_id", "member_id",
            name="ux_group_meeting_entries_meeting_member",
        ),
        sa.CheckConstraint(
            "savings_amount >= 0 AND loan_repayment_amount >= 0 "
            "AND fine_amount >= 0 AND social_contribution >= 0 "
            "AND welfare_contribution >= 0 AND loan_taken_amount >= 0",
            name="ck_group_meeting_entries_non_negative",
        ),
    )
    op.create_index(
        "ix_group_meeting_entries_tenant_id",
        "group_meeting_entries",
        ["tenant_id"],
    )
    op.create_index(
        "ix_group_meeting_entries_meeting_id",
        "group_meeting_entries",
        ["meeting_id"],
    )

    # --- 5. group_fines_catalog
    op.create_table(
        "group_fines_catalog",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason_type", sa.String(30), nullable=False),
        sa.Column(
            "active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        *_ts_cols(),
        sa.UniqueConstraint(
            "tenant_id", "code",
            name="ux_group_fines_catalog_tenant_code",
        ),
        sa.CheckConstraint(
            "amount >= 0",
            name="ck_group_fines_catalog_amount_non_negative",
        ),
    )
    op.create_index(
        "ix_group_fines_catalog_tenant_id", "group_fines_catalog", ["tenant_id"]
    )

    # --- 6. group_fines_applied
    op.create_table(
        "group_fines_applied",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "meeting_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_meetings.id",
                ondelete="CASCADE",
                name="fk_group_fines_applied_meeting",
            ),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "members.id",
                ondelete="CASCADE",
                name="fk_group_fines_applied_member",
            ),
            nullable=False,
        ),
        sa.Column(
            "catalog_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_fines_catalog.id",
                ondelete="RESTRICT",
                name="fk_group_fines_applied_catalog",
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "waived",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "waived_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name="fk_group_fines_applied_waived_by_user",
            ),
            nullable=True,
        ),
        sa.Column("waiver_reason", sa.Text(), nullable=True),
        sa.Column("settled_at", sa.DateTime(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "amount >= 0",
            name="ck_group_fines_applied_amount_non_negative",
        ),
        sa.CheckConstraint(
            "NOT waived OR (waived_by_user_id IS NOT NULL)",
            name="ck_group_fines_applied_waiver_requires_officer",
        ),
    )
    op.create_index(
        "ix_group_fines_applied_tenant_id", "group_fines_applied", ["tenant_id"]
    )
    op.create_index(
        "ix_group_fines_applied_meeting_id", "group_fines_applied", ["meeting_id"]
    )

    # --- 7. group_positions
    op.create_table(
        "group_positions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "cycle_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "group_cycles.id",
                ondelete="CASCADE",
                name="fk_group_positions_cycle",
            ),
            nullable=False,
        ),
        sa.Column("position", sa.String(20), nullable=False),
        sa.Column(
            "member_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "members.id",
                ondelete="CASCADE",
                name="fk_group_positions_member",
            ),
            nullable=False,
        ),
        sa.Column("since_date", sa.Date(), nullable=False),
        sa.Column("until_date", sa.Date(), nullable=True),
        *_ts_cols(),
        sa.UniqueConstraint(
            "cycle_id", "position",
            name="ux_group_positions_cycle_position",
        ),
        sa.CheckConstraint(
            "position IN ('chair','secretary','treasurer')",
            name="ck_group_positions_position",
        ),
    )
    op.create_index("ix_group_positions_tenant_id", "group_positions", ["tenant_id"])
    op.create_index("ix_group_positions_cycle_id", "group_positions", ["cycle_id"])

    # --- RLS boilerplate (per docs/phase4_complete.md §17)
    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(
            f'CREATE POLICY tenant_isolation ON "{table}" '
            f"USING (tenant_id = current_setting('app.current_tenant')::bigint) "
            f"WITH CHECK (tenant_id = current_setting('app.current_tenant')::bigint);"
        )


def downgrade() -> None:
    """MANUAL REVIEW REQUIRED before running.

    Drops all seven group tables in reverse order. Any group data is
    lost. This is a Phase 6 phase-rollback, not a routine migration
    reversal. If you are running this outside a deliberate Phase 6
    teardown, stop and reconsider.
    """
    for table in reversed(_TABLES):
        op.drop_table(table)