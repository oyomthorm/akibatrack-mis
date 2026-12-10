"""loan_applications, loan_guarantors

Phase 4 Part 2. Two new tables, both strictly tenant-scoped with RLS.

loan_applications:
  - status enum: draft, submitted, under_review, approved, rejected,
    withdrawn, disbursed (ADR-0032 §D3, ADR-0036).
  - snapshot JSONB freezes product terms at submit time.
  - threshold_at_submission: ADR-0032 §D9 — the tier decision
    (small vs large) uses this snapshot, not the live product, so a
    threshold change does not retroactively reclassify an in-flight
    application.
  - rejection_code / rejection_reason: ADR-0032 §D5. Both NULL or
    both non-NULL — enforced by a CHECK. The code is a fixed set
    that a SACCO reports on; the reason is the loan officer's note.
  - withdrawn_at: ADR-0032 §D10. Supports the 30-day reversal
    window without relying on updated_at (which any edit bumps).
  - reviewed_* / approved_*: reserved. Part 2 does not populate
    them; Part 3 does. Columns exist so Part 3 is a code-only
    change.

loan_guarantors:
  - status enum: proposed, accepted, declined.
  - One row per (tenant, application, member) — unique constraint.
    Self-guarantee is refused by the service layer, not by a CHECK,
    because the check requires a cross-row comparison
    (application.member_id vs guarantor.member_id) that is a join,
    not a column constraint.

Not in this migration (reserved for later parts, not added now to
avoid "column with no reader" debt):
  - disbursed_at TIMESTAMPTZ   (0032_loans, Part 4)
  - loan_id BIGINT FK NULL     (0032_loans, Part 4)

Column shape follows ADR-0032. The `snapshot` payload includes the
product's `approval_threshold` alongside its terms, so
`threshold_at_submission` is not the only record of what tier the
application was submitted under.

Revision ID: 0031_loan_applications
Revises: 0030_backfill_loan_gl
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0031_loan_applications"
down_revision = "0030_backfill_loan_gl"
branch_labels = None
depends_on = None


_TABLES = ("loan_applications", "loan_guarantors")

_RLS_POLICY = """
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

_STATUSES = (
    "draft", "submitted", "under_review", "approved",
    "rejected", "withdrawn", "disbursed",
)

_REJECTION_CODES = (
    "insufficient_savings",
    "insufficient_guarantors",
    "poor_repayment_history",
    "exceeds_product_limit",
    "member_not_eligible",
    "business_not_viable",
    "other",
)

_GUARANTOR_STATUSES = ("proposed", "accepted", "declined")


def upgrade():
    # -- loan_applications --------------------------------------------------
    op.create_table(
        "loan_applications",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger,
            sa.ForeignKey("members.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "product_id", sa.BigInteger,
            sa.ForeignKey("loan_products.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("requested_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("requested_term_months", sa.Integer, nullable=False),
        sa.Column("purpose", sa.Text, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("snapshot", postgresql.JSONB, nullable=True),
        sa.Column("threshold_at_submission", sa.Numeric(18, 2), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "submitted_by", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
        ),
        # -- Part 3 populates these --
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reviewed_by", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column("review_notes", sa.Text, nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "approved_by", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
        ),
        # -- ADR-0032 §D5 --
        sa.Column("rejection_code", sa.String(40), nullable=True),
        sa.Column("rejection_reason", sa.Text, nullable=True),
        # -- ADR-0032 §D10 --
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in _STATUSES) + ")",
            name="ck_loan_applications_status",
        ),
        sa.CheckConstraint(
            "rejection_code IS NULL OR rejection_code IN ("
            + ", ".join(f"'{c}'" for c in _REJECTION_CODES) + ")",
            name="ck_loan_applications_rejection_code",
        ),
        sa.CheckConstraint(
            "requested_amount > 0",
            name="ck_loan_applications_amount_positive",
        ),
        sa.CheckConstraint(
            "requested_term_months >= 1",
            name="ck_loan_applications_term_positive",
        ),
        sa.CheckConstraint(
            "(rejection_code IS NULL) = (rejection_reason IS NULL)",
            name="ck_loan_applications_rejection_pair",
        ),
    )
    op.create_index(
        "ix_loan_applications_tenant_status",
        "loan_applications", ["tenant_id", "status"],
    )
    op.create_index(
        "ix_loan_applications_tenant_member",
        "loan_applications", ["tenant_id", "member_id"],
    )
    op.create_index(
        "ix_loan_applications_tenant_submitted",
        "loan_applications", ["tenant_id", "submitted_at"],
    )

    # -- loan_guarantors ---------------------------------------------------
    op.create_table(
        "loan_guarantors",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger,
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "application_id", sa.BigInteger,
            sa.ForeignKey("loan_applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger,
            sa.ForeignKey("members.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("pledged_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(20),
                  nullable=False, server_default="proposed"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in _GUARANTOR_STATUSES) + ")",
            name="ck_loan_guarantors_status",
        ),
        sa.CheckConstraint(
            "pledged_amount > 0",
            name="ck_loan_guarantors_pledge_positive",
        ),
        sa.UniqueConstraint(
            "tenant_id", "application_id", "member_id",
            name="uq_loan_guarantors_tenant_app_member",
        ),
    )
    op.create_index(
        "ix_loan_guarantors_tenant_application",
        "loan_guarantors", ["tenant_id", "application_id"],
    )
    op.create_index(
        "ix_loan_guarantors_tenant_member",
        "loan_guarantors", ["tenant_id", "member_id"],
    )

    # -- RLS ---------------------------------------------------------------
    for t in _TABLES:
        op.execute(_RLS_POLICY.format(table=t))


def downgrade():
    op.drop_index(
        "ix_loan_guarantors_tenant_member", table_name="loan_guarantors",
    )
    op.drop_index(
        "ix_loan_guarantors_tenant_application", table_name="loan_guarantors",
    )
    op.drop_table("loan_guarantors")
    op.drop_index(
        "ix_loan_applications_tenant_submitted",
        table_name="loan_applications",
    )
    op.drop_index(
        "ix_loan_applications_tenant_member", table_name="loan_applications",
    )
    op.drop_index(
        "ix_loan_applications_tenant_status", table_name="loan_applications",
    )
    op.drop_table("loan_applications")