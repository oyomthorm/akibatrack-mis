"""loan_collaterals - Phase 10.1 (ADR-0053 D7).

Revision ID: 0061_loan_collaterals
Revises: 0060_egress_events
Create Date: 2026-11-05

One new table: loan_collaterals. Shared loans-module service --
closes SACCO Reg 43 (S.I. 51/2020) gap; inherited by moneylender
per ADR-0053 D7.

Schema shape per ADR-0053 D7, with two deviations from the ADR's
example snippet, following module convention:

  - Model will use SQLAlchemy 2.0 style (Mapped[int] = mapped_column)
    like every other model in app/tenants/loans/models.py -- not the
    db.Column() style shown in the ADR example.
  - Service will be module-level functions like guarantor_service.py --
    not the classmethods shown in the ADR example.

Neither deviation changes the intent; both match codebase precedent.
Recorded as debt item at 10.1 close.

Columns:
  - loan_application_id and loan_id both nullable; CHECK requires at
    least one populated. A collateral row attaches to the application
    (pre-disbursement) or the loan (post-disbursement), never neither.
  - collateral_kind CHECK constrains to five kinds (see ADR-0053 D7).
  - released_at / released_by_user_id / foreclosed_at / disposal_deadline
    track the lifecycle (charge -> release OR foreclosure -> disposal).
    All nullable: a live collateral has none of these set.
  - released_by_user_id is a soft pointer (no FK) -- survives user
    deletion as audit artifact, matching ADR-0051 precedent.

RLS: loan_collaterals_tenant_isolation policy, matching migrations
0053, 0057, 0059, 0060. FORCE ROW LEVEL SECURITY applied.

Down-migration drops the table; indexes + policy drop with it.
"""
from alembic import op
import sqlalchemy as sa


revision = "0061_loan_collaterals"
down_revision = "0060_egress_events"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def _apply_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table_name}_tenant_isolation ON {table_name} "
        f"USING ({_USING})"
    )

def upgrade() -> None:
    op.create_table(
        "loan_collaterals",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "loan_application_id", sa.BigInteger(),
            sa.ForeignKey("loan_applications.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "loan_id", sa.BigInteger(),
            sa.ForeignKey("loans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("collateral_kind", sa.String(30), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("owner_name", sa.String(200), nullable=False),
        sa.Column("estimated_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("valuation_date", sa.Date(), nullable=True),
        sa.Column("registration_number", sa.String(80), nullable=True),        sa.Column(
            "is_charged", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_insured", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("insurance_expiry", sa.Date(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("foreclosed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disposal_deadline", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "collateral_kind IN "
            "('title_deed','vehicle','salary_assignment','guarantor_deed','other')",
            name="ck_loan_collaterals_kind",
        ),
        sa.CheckConstraint(
            "loan_application_id IS NOT NULL OR loan_id IS NOT NULL",
            name="ck_loan_collaterals_attached",
        ),
    )

    op.create_index(
        "ix_loan_collaterals_tenant_application",
        "loan_collaterals", ["tenant_id", "loan_application_id"],
    )
    op.create_index(
        "ix_loan_collaterals_tenant_loan",
        "loan_collaterals", ["tenant_id", "loan_id"],
    )
    _apply_rls("loan_collaterals")


def downgrade() -> None:
    op.drop_table("loan_collaterals")