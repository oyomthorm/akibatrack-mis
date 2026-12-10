"""DSR endpoints + PII escrow - Phase 9.2a (ADR-0051).

Revision ID: 0057_dsr_and_escrow
Revises: 0056_return_defn_filing_window
Create Date: 2026-11-03

Two new tables for the Data Subject Rights bounded context:

- member_dsr_requests (ADR-0051 D2): the compliance artifact. Every
  export or erase action lands here, with actor, timestamp, reason,
  outcome. Indexable on (tenant_id, requested_at, request_kind) so
  "what DSR activity happened in Q3?" answers in one SELECT without
  walking the hash-chained audit log.

- member_pii_escrow (ADR-0051 D5): the PII that was removed from the
  member row on erasure, encrypted with the per-tenant key (ADR-0006
  pgcrypto pattern). original_member_id is deliberately NOT a FK -
  the escrow must survive any future hard-delete of the member row.
  retain_until records the S.I. 51/2020 Reg 33(1) 10-year floor per
  row so a future retention job can purge past-window rows.

Rulings encoded in this migration:

- D2: member_dsr_requests is added to AUDITED_TABLES in
  app/core/security/audit.py (code change, not DDL). The hash-chained
  audit listener captures every insert via SQLAlchemy events, so no
  service code path can bypass the audit.
- D5: pii_blob is BYTEA holding the crypto.encrypt_sql output (same
  shape as members.nin_enc / phone_enc per ADR-0006).
- D5: ck_member_pii_escrow_retention_floor enforces the 10-year
  Reg 33(1) minimum at INSERT. A row that would be purged early is a
  schema violation, not a service-layer bug - the check fires on the
  first bad write rather than in a future purge job.
- D8: NO members-table columns are altered here. The erasure UPDATE is
  a service-layer operation (DsrService.erase) that replaces PII with
  placeholders and NULLs. No NOT NULL relaxation is needed: first_name
  and last_name receive string placeholders ('Former', 'Member').

RLS: both tables are strict TENANT_TABLES with {table}_tenant_isolation
policies, matching migration 0053 (ADR-0049 R2 supersedes the
0044-0052 bare-name divergence). The policy predicate is the standard
_USING string: platform_admin bypass OR tenant match.

Down-migration drops member_dsr_requests first (it holds the escrow_id
FK), then member_pii_escrow.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0057_dsr_and_escrow"
down_revision = "0056_return_defn_filing_window"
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
    # -----------------------------------------------------------------
    # member_pii_escrow (D5) - created first so member_dsr_requests
    # can hold the escrow_id FK on the same transaction.
    # -----------------------------------------------------------------
    op.create_table(
        "member_pii_escrow",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        # Deliberately not a FK: the escrow must outlive any future
        # hard-delete of the member row (D5 rationale).
        sa.Column("original_member_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "sealed_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("retain_until", sa.Date(), nullable=False),
        sa.Column("pii_blob", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "access_log", postgresql.JSONB(astext_type=sa.Text()),
            nullable=False, server_default=sa.text("'[]'::jsonb"),
        ),
        sa.CheckConstraint(
            "retain_until >= (sealed_at + INTERVAL '10 years')::date",
            name="ck_member_pii_escrow_retention_floor",
        ),
    )
    op.create_index(
        "ix_member_pii_escrow_tenant_id",
        "member_pii_escrow", ["tenant_id"],
    )
    op.create_index(
        "ix_member_pii_escrow_original_member_id",
        "member_pii_escrow", ["original_member_id"],
    )
    # Composite for the future purge job (retain_until < today(), per tenant).
    op.create_index(
        "ix_member_pii_escrow_tenant_retain_until",
        "member_pii_escrow", ["tenant_id", "retain_until"],
    )
    _apply_rls("member_pii_escrow")

    # -----------------------------------------------------------------
    # member_dsr_requests (D2)
    # -----------------------------------------------------------------
    op.create_table(
        "member_dsr_requests",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("request_kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        # Deliberately not a FK to users: the actor id must survive
        # user deletion as an audit artifact (D11). Auto-trigger leaves
        # this NULL.
        sa.Column("requested_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "escrow_id", sa.BigInteger(),
            sa.ForeignKey("member_pii_escrow.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "request_kind IN ('export','erase')",
            name="ck_member_dsr_requests_kind",
        ),
        sa.CheckConstraint(
            "status IN ('pending','completed','rejected')",
            name="ck_member_dsr_requests_status",
        ),
    )
    # The compliance query: "DSR activity for tenant X in Q3".
    op.create_index(
        "ix_member_dsr_requests_tenant_requested",
        "member_dsr_requests", ["tenant_id", "requested_at", "request_kind"],
    )
    # The auto-cron probe: "does this member have a completed erase?" (D11).
    op.create_index(
        "ix_member_dsr_requests_member",
        "member_dsr_requests", ["member_id"],
    )
    _apply_rls("member_dsr_requests")


def downgrade() -> None:
    op.drop_table("member_dsr_requests")
    op.drop_table("member_pii_escrow")