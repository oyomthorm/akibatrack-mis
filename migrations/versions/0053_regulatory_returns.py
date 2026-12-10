"""regulatory_returns - Phase 9 Part 1a (ADR-0046).

Revision ID: 0053_regulatory_returns
Revises: 0052_guarantor_consent_token
Create Date: 2026-10-31

Four new tables for the UMRA regulatory returns bounded context:
return_definitions, returns, return_submissions, return_field_mappings.

Rulings encoded in this migration (ADR-0046 + amendments 5c65df0, 6c30d29):

- D2 freeze predicate (amended): superseded_by_return_id IS NOT NULL
  OR a non-rejected submission exists. Enforced at service layer, not
  in DDL (documented in code, not checkable at insert).
- D2 supersession: only a draft regenerates in place; all other
  statuses supersede. Self-referential FKs use ON DELETE RESTRICT
  (R4 ruling 2026-10-31) so a filed return's chain cannot be
  silently broken.
- D3 period-close coupling: period_close_id nullable in draft,
  required from ready_for_review onward (CHECK ck_returns_draft_no_close).
  is_stale is a boolean orthogonal to status.
- D4 definitions append-only (amended): shape change requires a new
  row with version + 1 and active = false on the old row.
- D5 seeding gate: no ReturnDefinition rows seeded in this migration.
  Seed script (ops/scripts/seed_return_definitions.py) is fail-closed
  until docs/regulatory/umra-returns-source.md exists.
- D7: return_field_mappings drives CSV/PDF exports; no hardcoded
  field names in adapters.
- Gate #3 (commit 6c30d29): returns + return_submissions are strict
  TENANT_TABLES with {table}_tenant_isolation policies in the
  _apply_rls() shape. return_definitions + return_field_mappings
  follow the roles precedent (migration 0005 pattern): RLS disabled,
  system rows at tenant_id IS NULL, application queries select
  system vs tenant-specific rows per call site.

Naming decisions:

- Policy name is {table}_tenant_isolation, matching _apply_rls() and
  migrations 0002-0042. Migrations 0044-0052 use the bare
  tenant_isolation name; that divergence is documented debt
  (ADR-0049 R2) and is not corrected here.
- Column is period_close_id (FK target accounting_periods.id),
  matching ADR-0046 D3 verbatim. accounting_periods stores close
  state; the column name documents the semantic (must be a closed
  period), not the target table.

Self-supersede CHECKs are NOT emitted. PostgreSQL may evaluate a
CHECK before an IDENTITY column is assigned; supersedes_return_id
<> id would then evaluate to NULL (passes without enforcing).
A CHECK that silently does not enforce is worse than none - service
layer enforces the DAG acyclicity (the caller knows the parent).

Down-migration drops the four tables in FK-safe order.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0053_regulatory_returns"
down_revision = "0052_guarantor_consent_token"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def upgrade() -> None:
    # -----------------------------------------------------------------
    # return_definitions (D4)
    # -----------------------------------------------------------------
    op.create_table(
        "return_definitions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("cadence", sa.String(16), nullable=False),
        sa.Column(
            "applies_to", sa.String(16), nullable=False,
            server_default=sa.text("'sacco'"),
        ),
        sa.Column(
            "active", sa.Boolean(), nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "version", sa.Integer(), nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "cadence IN ('monthly','quarterly','annual')",
            name="ck_return_definitions_cadence",
        ),
        sa.CheckConstraint(
            "applies_to IN ('sacco','vsla','both')",
            name="ck_return_definitions_applies_to",
        ),
        sa.CheckConstraint(
            "version >= 1",
            name="ck_return_definitions_version_positive",
        ),
    )
    op.create_index(
        "ux_return_definitions_tenant_code_version",
        "return_definitions", ["tenant_id", "code", "version"],
        unique=True, postgresql_where=sa.text("tenant_id IS NOT NULL"),
    )
    op.create_index(
        "ux_return_definitions_global_code_version",
        "return_definitions", ["code", "version"],
        unique=True, postgresql_where=sa.text("tenant_id IS NULL"),
    )
    op.create_index(
        "ix_return_definitions_tenant_id",
        "return_definitions", ["tenant_id"],
    )
    op.create_index(
        "ix_return_definitions_code",
        "return_definitions", ["code"],
    )

    # -----------------------------------------------------------------
    # returns (D2, D3, state model)
    # -----------------------------------------------------------------
    op.create_table(
        "returns",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "definition_id", sa.BigInteger(),
            sa.ForeignKey("return_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column(
            "period_close_id", sa.BigInteger(),
            sa.ForeignKey("accounting_periods.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "status", sa.String(20), nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "body", postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "is_stale", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "revision", sa.Integer(), nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "supersedes_return_id", sa.BigInteger(),
            sa.ForeignKey("returns.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column(
            "superseded_by_return_id", sa.BigInteger(),
            sa.ForeignKey("returns.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "generated_by", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "created_by", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "approved_by", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('draft','ready_for_review','approved','submitted','acknowledged')",
            name="ck_returns_status",
        ),
        sa.CheckConstraint(
            "status = 'draft' OR period_close_id IS NOT NULL",
            name="ck_returns_draft_no_close",
        ),
        sa.CheckConstraint(
            "period_end >= period_start",
            name="ck_returns_date_order",
        ),
        sa.CheckConstraint(
            "revision >= 1",
            name="ck_returns_revision_positive",
        ),
    )
    op.create_index(
        "ux_returns_current_revision",
        "returns", ["tenant_id", "definition_id", "period_start", "period_end"],
        unique=True,
        postgresql_where=sa.text("superseded_by_return_id IS NULL"),
    )
    op.create_index("ix_returns_tenant_id", "returns", ["tenant_id"])
    op.create_index(
        "ix_returns_tenant_status", "returns", ["tenant_id", "status"],
    )
    op.create_index(
        "ix_returns_definition_id", "returns", ["definition_id"],
    )
    op.create_index(
        "ix_returns_period_close", "returns", ["period_close_id"],
    )
    op.create_index(
        "ix_returns_supersedes", "returns", ["supersedes_return_id"],
    )
    op.create_index(
        "ix_returns_superseded_by", "returns", ["superseded_by_return_id"],
    )

    # -----------------------------------------------------------------
    # return_submissions (append-only; state model)
    # -----------------------------------------------------------------
    op.create_table(
        "return_submissions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "return_id", sa.BigInteger(),
            sa.ForeignKey("returns.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "submitted_by", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "approved_by", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("acknowledgement_ref", sa.String(120), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision_at_submission", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "submitted_by <> approved_by",
            name="ck_return_submissions_maker_checker",
        ),
        sa.CheckConstraint(
            "revision_at_submission >= 1",
            name="ck_return_submissions_revision_positive",
        ),
        sa.CheckConstraint(
            "acknowledgement_ref IS NULL OR rejection_reason IS NULL",
            name="ck_return_submissions_not_both_ack_reject",
        ),
        sa.CheckConstraint(
            "(acknowledgement_ref IS NULL) = (acknowledged_at IS NULL)",
            name="ck_return_submissions_ack_pair",
        ),
        sa.CheckConstraint(
            "(rejection_reason IS NULL) = (rejected_at IS NULL)",
            name="ck_return_submissions_reject_pair",
        ),
    )
    op.create_index(
        "ix_return_submissions_tenant_id", "return_submissions", ["tenant_id"],
    )
    op.create_index(
        "ix_return_submissions_return_id", "return_submissions", ["return_id"],
    )
    op.create_index(
        "ix_return_submissions_tenant_return",
        "return_submissions", ["tenant_id", "return_id"],
    )

    # -----------------------------------------------------------------
    # return_field_mappings (D7)
    # -----------------------------------------------------------------
    op.create_table(
        "return_field_mappings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column(
            "definition_id", sa.BigInteger(),
            sa.ForeignKey("return_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("field_key", sa.String(200), nullable=False),
        sa.Column("export_label", sa.String(200), nullable=False),
        sa.Column("export_order", sa.Integer(), nullable=False),
        sa.Column(
            "export_format", sa.String(16), nullable=False,
            server_default=sa.text("'both'"),
        ),
        sa.Column(
            "active", sa.Boolean(), nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "export_format IN ('csv','pdf','both')",
            name="ck_return_field_mappings_format",
        ),
        sa.CheckConstraint(
            "export_order >= 0",
            name="ck_return_field_mappings_order_non_negative",
        ),
    )
    op.create_index(
        "ux_return_field_mappings_tenant",
        "return_field_mappings",
        ["tenant_id", "definition_id", "field_key", "export_format"],
        unique=True, postgresql_where=sa.text("tenant_id IS NOT NULL"),
    )
    op.create_index(
        "ux_return_field_mappings_global",
        "return_field_mappings",
        ["definition_id", "field_key", "export_format"],
        unique=True, postgresql_where=sa.text("tenant_id IS NULL"),
    )
    op.create_index(
        "ix_return_field_mappings_tenant_id",
        "return_field_mappings", ["tenant_id"],
    )
    op.create_index(
        "ix_return_field_mappings_definition_id",
        "return_field_mappings", ["definition_id"],
    )

    # -----------------------------------------------------------------
    # RLS: strict on returns + return_submissions
    # -----------------------------------------------------------------
    for table in ("returns", "return_submissions"):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(
            f'CREATE POLICY {table}_tenant_isolation ON "{table}" '
            f"USING ({_USING}) "
            f"WITH CHECK ({_USING});"
        )

    # -----------------------------------------------------------------
    # RLS: catalogue tables follow the roles precedent (0005 pattern)
    # Explicit DISABLE documents intent (no-op on fresh tables where RLS
    # was never enabled; guards against a future partial re-run).
    # -----------------------------------------------------------------
    for table in ("return_definitions", "return_field_mappings"):
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY;')


def downgrade() -> None:
    op.drop_table("return_field_mappings")
    op.drop_table("return_submissions")
    op.drop_table("returns")
    op.drop_table("return_definitions")