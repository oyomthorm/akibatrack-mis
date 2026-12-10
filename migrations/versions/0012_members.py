"""Members + KYC

Revision ID: 0012_members
Revises: 0011_recovery_codes
Create Date: 2026-10-14

Creates four tables:
  - members              (ADR-0020, ADR-0021, ADR-0023)
  - next_of_kin          (ADR-0023)
  - beneficiaries        (ADR-0023)
  - member_documents     (ADR-0022)

All four are tenant-scoped, strict RLS (ADR-0002, ADR-0018).

Also:
  - Ensures the pgcrypto and pg_trgm extensions exist (the
    migration is self-sufficient; it does not rely on setup-dev.ps1
    or on the environment having pre-installed them).
  - Reserves the NIRA slot columns on members (ADR-0021 D4).
  - Adds the trigram index on the member full name (ADR-0020 §9).
  - Adds the CHECK constraints for member status (ADR-0023 D1)
    and NIRA verification status (ADR-0021 D4).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0012_members"
down_revision = "0011_recovery_codes"
branch_labels = None
depends_on = None


# --------------------------------------------------------------------------
# RLS policy template (ADR-0018)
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

_RLS_TABLES = ("members", "next_of_kin", "beneficiaries", "member_documents")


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
    # Extensions this migration depends on.
    #
    # pg_trgm  — for the fuzzy name-search index on `members`.
    # pgcrypto — for the blind-index storage used by `nin_enc` and
    #            `phone_enc` (ADR-0006). Already used in earlier
    #            phases; asserted here so the migration is
    #            self-sufficient.
    #
    # Both extensions are marked `trusted` in PostgreSQL 13+, so the
    # `sacco` role (owner of the database) can install them without
    # SUPERUSER. `IF NOT EXISTS` makes this idempotent.
    # ------------------------------------------------------------------
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    # ------------------------------------------------------------------
    # members
    # ------------------------------------------------------------------
    op.create_table(
        "members",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_no", sa.String(15), nullable=False),
        sa.Column("legacy_member_no", sa.String(40), nullable=True),

        sa.Column("first_name", sa.String(60), nullable=False),
        sa.Column("middle_name", sa.String(60), nullable=True),
        sa.Column("last_name", sa.String(60), nullable=False),

        sa.Column("nin_enc", sa.LargeBinary(), nullable=True),
        sa.Column("nin_hash", sa.String(64), nullable=True),

        sa.Column("phone_enc", sa.LargeBinary(), nullable=False),
        sa.Column("phone_hash", sa.String(64), nullable=False),

        sa.Column("email", sa.String(120), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("gender", sa.String(10), nullable=False),
        sa.Column("address", sa.String(200), nullable=True),

        sa.Column("branch_id", sa.BigInteger(),
                  sa.ForeignKey("branches.id"), nullable=False),
        # photo_doc_id / signature_doc_id are added as FKs after
        # member_documents exists, to break the circular dependency.
        sa.Column("photo_doc_id", sa.BigInteger(), nullable=True),
        sa.Column("signature_doc_id", sa.BigInteger(), nullable=True),

        sa.Column("status", sa.String(20), nullable=False,
                  server_default="draft"),
        sa.Column("status_reason", sa.String(200), nullable=True),

        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),

        # NIRA slot (ADR-0021 D4). Nullable in Phase 2; populated
        # by the Phase 8 background verifier.
        sa.Column("nira_verified_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("nira_verified_name", sa.String(200), nullable=True),
        sa.Column("nira_verification_status", sa.String(20), nullable=True),
        sa.Column("nira_verification_reason", sa.String(200), nullable=True),

        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.BigInteger(), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_members_tenant",
        ),

        sa.UniqueConstraint("tenant_id", "member_no",
                            name="uq_members_tenant_member_no"),
        sa.UniqueConstraint("tenant_id", "nin_hash",
                            name="uq_members_tenant_nin_hash"),

        sa.CheckConstraint(
            "status IN ('draft','pending_kyc','active',"
            "'suspended','exited','deceased')",
            name="ck_members_status",
        ),
        sa.CheckConstraint(
            "nira_verification_status IS NULL OR "
            "nira_verification_status IN "
            "('pending','verified','failed','unavailable')",
            name="ck_members_nira_status",
        ),
    )

    op.create_index("ix_members_tenant", "members", ["tenant_id"])
    op.create_index("ix_members_tenant_status", "members",
                    ["tenant_id", "status"])
    op.create_index("ix_members_tenant_name", "members",
                    ["tenant_id", "last_name", "first_name"])

    # Trigram index on the full name (ADR-0020 section 9.2).
    # pg_trgm is guaranteed present by the CREATE EXTENSION above.
    op.execute("""
        CREATE INDEX ix_members_fullname_trgm ON members
        USING gin (
          (lower(coalesce(first_name, '') || ' ' ||
                 coalesce(middle_name, '') || ' ' ||
                 coalesce(last_name, '')))
          gin_trgm_ops
        )
    """)

    # ------------------------------------------------------------------
    # member_documents
    # ------------------------------------------------------------------
    op.create_table(
        "member_documents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("s3_key", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(64), nullable=False),
        sa.Column("uploaded_by", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_member_documents_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["members.id"],
            name="fk_member_documents_member",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"], ["users.id"],
            name="fk_member_documents_uploaded_by",
        ),

        sa.CheckConstraint(
            "kind IN ('nin_card','photo','signature','other')",
            name="ck_member_documents_kind",
        ),
        sa.UniqueConstraint("s3_key", name="uq_member_documents_s3_key"),
    )

    op.create_index("ix_member_documents_tenant", "member_documents",
                    ["tenant_id"])
    op.create_index("ix_member_documents_member", "member_documents",
                    ["tenant_id", "member_id"])
    op.create_index("ix_member_documents_kind", "member_documents",
                    ["tenant_id", "member_id", "kind"])

    # Now add the two circular FKs on members.
    op.create_foreign_key(
        "fk_members_photo_doc",
        "members", "member_documents",
        ["photo_doc_id"], ["id"],
    )
    op.create_foreign_key(
        "fk_members_signature_doc",
        "members", "member_documents",
        ["signature_doc_id"], ["id"],
    )

    # ------------------------------------------------------------------
    # next_of_kin
    # ------------------------------------------------------------------
    op.create_table(
        "next_of_kin",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("relationship", sa.String(40), nullable=False),
        sa.Column("phone_enc", sa.LargeBinary(), nullable=True),
        sa.Column("phone_hash", sa.String(64), nullable=True),
        sa.Column("address", sa.String(200), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_next_of_kin_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["members.id"],
            name="fk_next_of_kin_member",
            ondelete="CASCADE",
        ),
    )

    op.create_index("ix_next_of_kin_tenant", "next_of_kin", ["tenant_id"])
    op.create_index("ix_next_of_kin_member", "next_of_kin",
                    ["tenant_id", "member_id"])

    # ------------------------------------------------------------------
    # beneficiaries
    # ------------------------------------------------------------------
    op.create_table(
        "beneficiaries",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("relationship", sa.String(40), nullable=False),
        sa.Column("phone_enc", sa.LargeBinary(), nullable=True),
        sa.Column("phone_hash", sa.String(64), nullable=True),
        sa.Column("share_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now(),
                  onupdate=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),

        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"],
            name="fk_beneficiaries_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"], ["members.id"],
            name="fk_beneficiaries_member",
            ondelete="CASCADE",
        ),

        sa.CheckConstraint(
            "share_percent > 0 AND share_percent <= 100",
            name="ck_beneficiaries_share_percent",
        ),
    )

    op.create_index("ix_beneficiaries_tenant", "beneficiaries",
                    ["tenant_id"])
    op.create_index("ix_beneficiaries_member", "beneficiaries",
                    ["tenant_id", "member_id"])

    # ------------------------------------------------------------------
    # RLS on all four tables
    # ------------------------------------------------------------------
    for table in _RLS_TABLES:
        _enable_rls(table)


# --------------------------------------------------------------------------
# Downgrade
# --------------------------------------------------------------------------

def downgrade() -> None:
    for table in reversed(_RLS_TABLES):
        _disable_rls(table)

    op.drop_table("beneficiaries")
    op.drop_table("next_of_kin")

    op.drop_constraint("fk_members_photo_doc", "members",
                       type_="foreignkey")
    op.drop_constraint("fk_members_signature_doc", "members",
                       type_="foreignkey")
    op.drop_table("member_documents")

    op.execute("DROP INDEX IF EXISTS ix_members_fullname_trgm")
    op.drop_table("members")