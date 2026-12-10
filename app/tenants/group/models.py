"""Group Edition models (Phase 6).

Seven tables land in migration 0044:
  group_cycles, group_meetings, group_attendance, group_meeting_entries,
  group_fines_catalog, group_fines_applied, group_positions.

See ADR-0047 for design; docs/05_functional_spec_group.md for schema.
All tables tenant-scoped, strict RLS.

Model-level __table_args__ mirror the migration's constraints and
indexes because the test DB is built from db.create_all() â€” a partial
unique index or CHECK that exists only in a migration does not exist
in the test DB (ADR-0045 R1.12).
"""

from sqlalchemy import text as _sa_text

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class CycleStatus:
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSING = "closing"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    ALL = (DRAFT, ACTIVE, CLOSING, CLOSED, CANCELLED)


class MeetingStatus:
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    ALL = (SCHEDULED, ACTIVE, CLOSED, CANCELLED)


class AttendanceStatus:
    PRESENT = "present"
    LATE = "late"
    ABSENT_WITH_APOLOGY = "absent_with_apology"
    ABSENT_NO_APOLOGY = "absent_no_apology"
    ALL = (PRESENT, LATE, ABSENT_WITH_APOLOGY, ABSENT_NO_APOLOGY)


class PositionKind:
    CHAIR = "chair"
    SECRETARY = "secretary"
    TREASURER = "treasurer"
    ALL = (CHAIR, SECRETARY, TREASURER)


def _status_in(values):
    return "status IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class GroupCycle(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_cycles"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_number = db.Column(db.Integer, nullable=False)
    label = db.Column(db.String(120), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default=CycleStatus.DRAFT,
        server_default=CycleStatus.DRAFT,
    )
    share_price = db.Column(
        db.Numeric(12, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    opening_cash = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    default_interest_rate = db.Column(
        db.Numeric(6, 4), nullable=False, default=0, server_default=_sa_text("0")
    )
    created_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_cycles_created_by_user",
        ),
        nullable=True,
    )

    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "cycle_number",
            name="ux_group_cycles_tenant_cycle_number",
        ),
        db.Index(
            "ux_group_cycles_one_active_per_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=_sa_text("status = 'active'"),
        ),
        db.CheckConstraint(_status_in(CycleStatus.ALL), name="ck_group_cycles_status"),
        db.CheckConstraint("end_date > start_date", name="ck_group_cycles_dates"),
    )


class GroupMeeting(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_meetings"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id = db.Column(
        db.BigInteger,
        db.ForeignKey("group_cycles.id", ondelete="CASCADE", name="fk_group_meetings_cycle"),
        nullable=False,
    )
    meeting_number = db.Column(db.Integer, nullable=False)
    scheduled_at = db.Column(db.DateTime, nullable=False)
    held_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.String(20),
        nullable=False,
        default=MeetingStatus.SCHEDULED,
        server_default=MeetingStatus.SCHEDULED,
    )
    conducted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_meetings_conducted_by_user",
        ),
        nullable=True,
    )
    closed_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_meetings_closed_by_user",
        ),
        nullable=True,
    )
    closed_at = db.Column(db.DateTime, nullable=True)
    cash_opening = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    cash_collections = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    cash_disbursements = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    cash_closing_expected = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    cash_closing_physical = db.Column(db.Numeric(14, 2), nullable=True)
    cash_variance = db.Column(db.Numeric(14, 2), nullable=True)
    minutes_text = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint(
            "cycle_id",
            "meeting_number",
            name="ux_group_meetings_cycle_number",
        ),
        db.CheckConstraint(_status_in(MeetingStatus.ALL), name="ck_group_meetings_status"),
        db.Index("ix_group_meetings_cycle_id", "cycle_id"),
    )


class GroupAttendance(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_attendance"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="CASCADE",
            name="fk_group_attendance_meeting",
        ),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE", name="fk_group_attendance_member"),
        nullable=False,
    )
    status = db.Column(db.String(30), nullable=False)
    signed = db.Column(db.Boolean, nullable=False, default=False, server_default=_sa_text("false"))
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint(
            "meeting_id",
            "member_id",
            name="ux_group_attendance_meeting_member",
        ),
        db.CheckConstraint(_status_in(AttendanceStatus.ALL), name="ck_group_attendance_status"),
        db.Index("ix_group_attendance_meeting_id", "meeting_id"),
    )


class GroupMeetingEntry(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_meeting_entries"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="CASCADE",
            name="fk_group_meeting_entries_meeting",
        ),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "members.id",
            ondelete="CASCADE",
            name="fk_group_meeting_entries_member",
        ),
        nullable=False,
    )
    savings_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    loan_repayment_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    fine_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    social_contribution = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    welfare_contribution = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    loan_taken_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=0, server_default=_sa_text("0")
    )
    notes = db.Column(db.Text, nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_meeting_entries_posted_by_user",
        ),
        nullable=True,
    )

    __table_args__ = (
        db.UniqueConstraint(
            "meeting_id",
            "member_id",
            name="ux_group_meeting_entries_meeting_member",
        ),
        db.CheckConstraint(
            "savings_amount >= 0 AND loan_repayment_amount >= 0 "
            "AND fine_amount >= 0 AND social_contribution >= 0 "
            "AND welfare_contribution >= 0 AND loan_taken_amount >= 0",
            name="ck_group_meeting_entries_non_negative",
        ),
        db.Index("ix_group_meeting_entries_meeting_id", "meeting_id"),
    )


class GroupFineCatalog(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_fines_catalog"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    reason_type = db.Column(db.String(30), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True, server_default=_sa_text("true"))

    __table_args__ = (
        db.UniqueConstraint("tenant_id", "code", name="ux_group_fines_catalog_tenant_code"),
        db.CheckConstraint("amount >= 0", name="ck_group_fines_catalog_amount_non_negative"),
    )


class GroupFineApplied(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_fines_applied"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="CASCADE",
            name="fk_group_fines_applied_meeting",
        ),
        nullable=False,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "members.id",
            ondelete="CASCADE",
            name="fk_group_fines_applied_member",
        ),
        nullable=False,
    )
    catalog_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_fines_catalog.id",
            ondelete="RESTRICT",
            name="fk_group_fines_applied_catalog",
        ),
        nullable=False,
    )
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    waived = db.Column(db.Boolean, nullable=False, default=False, server_default=_sa_text("false"))
    waived_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_fines_applied_waived_by_user",
        ),
        nullable=True,
    )
    waiver_reason = db.Column(db.Text, nullable=True)
    settled_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint("amount >= 0", name="ck_group_fines_applied_amount_non_negative"),
        db.CheckConstraint(
            "NOT waived OR (waived_by_user_id IS NOT NULL)",
            name="ck_group_fines_applied_waiver_requires_officer",
        ),
        db.Index("ix_group_fines_applied_meeting_id", "meeting_id"),
    )


class GroupPosition(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_positions"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_cycles.id",
            ondelete="CASCADE",
            name="fk_group_positions_cycle",
        ),
        nullable=False,
    )
    position = db.Column(db.String(20), nullable=False)
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE", name="fk_group_positions_member"),
        nullable=False,
    )
    since_date = db.Column(db.Date, nullable=False)
    until_date = db.Column(db.Date, nullable=True)

    __table_args__ = (
        db.UniqueConstraint("cycle_id", "position", name="ux_group_positions_cycle_position"),
        db.CheckConstraint(
            "position IN ('chair','secretary','treasurer')",
            name="ck_group_positions_position",
        ),
        db.Index("ix_group_positions_cycle_id", "cycle_id"),
    )


class GroupLoan(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_loans"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_cycles.id",
            ondelete="CASCADE",
            name="fk_group_loans_cycle",
        ),
        nullable=False,
        index=True,
    )
    principal = db.Column(db.Numeric(14, 2), nullable=False)
    interest_rate = db.Column(db.Numeric(6, 4), nullable=False)
    interest_amount = db.Column(db.Numeric(14, 2), nullable=False)
    term_meetings = db.Column(db.Integer, nullable=False)
    purpose_text = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_loans_approved_by_user",
        ),
        nullable=True,
    )
    disbursed_meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="SET NULL",
            name="fk_group_loans_disbursed_meeting",
        ),
        nullable=True,
    )
    disbursed_at = db.Column(db.DateTime, nullable=True)
    maturity_meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="SET NULL",
            name="fk_group_loans_maturity_meeting",
        ),
        nullable=True,
    )
    balance_principal = db.Column(db.Numeric(14, 2), nullable=False)
    balance_interest = db.Column(db.Numeric(14, 2), nullable=False)
    written_off_at = db.Column(db.DateTime, nullable=True)
    written_off_reason = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('pending','active','closed','written_off')",
            name="ck_group_loans_status",
        ),
        db.CheckConstraint("principal > 0", name="ck_group_loans_principal_positive"),
        db.CheckConstraint("interest_amount >= 0", name="ck_group_loans_interest_non_negative"),
        db.CheckConstraint(
            "term_meetings IN (1, 2, 3)",
            name="ck_group_loans_term_range",
        ),
        db.CheckConstraint(
            "balance_principal >= 0 AND balance_interest >= 0",
            name="ck_group_loans_balance_non_negative",
        ),
        # OQ-2: one concurrent loan per member (pending or active)
        db.Index(
            "ux_group_loans_one_open_per_member",
            "tenant_id",
            "member_id",
            unique=True,
            postgresql_where=_sa_text("status IN ('pending','active')"),
        ),
    )


class GroupLoanRepayment(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_loan_repayments"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    loan_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_loans.id",
            ondelete="CASCADE",
            name="fk_group_loan_repayments_loan",
        ),
        nullable=False,
        index=True,
    )
    meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="SET NULL",
            name="fk_group_loan_repayments_meeting",
        ),
        nullable=True,
    )
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    interest_paid = db.Column(db.Numeric(14, 2), nullable=False)
    principal_paid = db.Column(db.Numeric(14, 2), nullable=False)
    posted_at = db.Column(db.DateTime, nullable=True)
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_loan_repayments_posted_by_user",
        ),
        nullable=True,
    )

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_group_loan_repayments_amount_positive"),
        db.CheckConstraint(
            "interest_paid >= 0 AND principal_paid >= 0",
            name="ck_group_loan_repayments_split_non_negative",
        ),
        db.CheckConstraint(
            "interest_paid + principal_paid = amount",
            name="ck_group_loan_repayments_split_matches_amount",
        ),
    )


class GroupShareoutRun(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_shareout_runs"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_cycles.id",
            ondelete="CASCADE",
            name="fk_group_shareout_runs_cycle",
        ),
        nullable=False,
    )
    status = db.Column(
        db.String(20),
        nullable=False,
        default="draft",
        server_default="draft",
    )
    total_pool = db.Column(db.Numeric(14, 2), nullable=False)
    interest_pool = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    social_fund_rollforward = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    welfare_fund_rollforward = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_shareout_runs_approved_by_user",
        ),
        nullable=True,
    )
    distributed_at = db.Column(db.DateTime, nullable=True)
    distributed_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_shareout_runs_distributed_by_user",
        ),
        nullable=True,
    )
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.UniqueConstraint(
            "cycle_id",
            name="ux_group_shareout_runs_cycle",
        ),
        db.CheckConstraint(
            "status IN ('draft','reviewed','approved','distributed','closed')",
            name="ck_group_shareout_runs_status",
        ),
        db.CheckConstraint(
            "total_pool >= 0",
            name="ck_group_shareout_runs_pool_non_negative",
        ),
    )


class GroupShareoutPayout(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_shareout_payouts"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    shareout_run_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_shareout_runs.id",
            ondelete="CASCADE",
            name="fk_group_shareout_payouts_run",
        ),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="CASCADE"),
        nullable=False,
    )
    shares_held = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    payout_amount = db.Column(db.Numeric(14, 2), nullable=False)
    outstanding_loan_offset = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    net_payout = db.Column(db.Numeric(14, 2), nullable=False)
    paid_at = db.Column(db.DateTime, nullable=True)
    paid_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_shareout_payouts_paid_by_user",
        ),
        nullable=True,
    )
    signature_ref = db.Column(db.String(120), nullable=True)

    __table_args__ = (
        db.UniqueConstraint(
            "shareout_run_id",
            "member_id",
            name="ux_group_shareout_payouts_run_member",
        ),
    )


class GroupFundTransaction(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "group_fund_transactions"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_cycles.id",
            ondelete="SET NULL",
            name="fk_group_fund_transactions_cycle",
        ),
        nullable=True,
        index=True,
    )
    meeting_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "group_meetings.id",
            ondelete="SET NULL",
            name="fk_group_fund_transactions_meeting",
        ),
        nullable=True,
    )
    fund = db.Column(db.String(20), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey("members.id", ondelete="SET NULL"),
        nullable=True,
    )
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    reason = db.Column(db.Text, nullable=True)
    posted_at = db.Column(db.DateTime, nullable=True)
    posted_by_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_group_fund_transactions_posted_by_user",
        ),
        nullable=True,
    )

    __table_args__ = (
        db.CheckConstraint(
            "fund IN ('social','welfare')",
            name="ck_group_fund_transactions_fund",
        ),
        db.CheckConstraint(
            "kind IN ('contribution','disbursement','refund','rollforward')",
            name="ck_group_fund_transactions_kind",
        ),
        db.CheckConstraint(
            "amount >= 0",
            name="ck_group_fund_transactions_amount_non_negative",
        ),
    )
