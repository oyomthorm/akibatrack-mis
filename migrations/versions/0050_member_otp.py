"""member_otp - Phase 8.1 OTP storage (ADR-0050).

Revision ID: 0050_member_otp
Revises: 0049_rls_pa_branch
Create Date: 2026-10-24

Single new table: `member_otp`. Session-bound one-time passwords for
the member portal, mirroring `PasswordReset` (app/tenants/identity/models.py)
but binding to a `Member` rather than a `User`. RLS: strict.

Born in the post-0049 policy shape (platform-admin branch) rather than
the pre-0049 shape migration 0049 retroactively applied to the Phase
6/7 tables. New tables do not need a retrofit.

Down-migration drops the table; OTPs are ephemeral (TTL in minutes).
"""
from alembic import op
import sqlalchemy as sa


revision = "0050_member_otp"
down_revision = "0049_rls_pa_branch"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def upgrade() -> None:
    op.create_table(
        "member_otp",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column(
            "attempts", sa.Integer(), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_member_otp_tenant_id", "member_otp", ["tenant_id"])
    op.create_index("ix_member_otp_member_id", "member_otp", ["member_id"])
    op.create_index("ix_member_otp_code_hash", "member_otp", ["code_hash"])

    op.execute('ALTER TABLE "member_otp" ENABLE ROW LEVEL SECURITY;')
    op.execute('ALTER TABLE "member_otp" FORCE ROW LEVEL SECURITY;')
    op.execute(
        f'CREATE POLICY tenant_isolation ON "member_otp" '
        f"USING ({_USING}) "
        f"WITH CHECK ({_USING});"
    )


def downgrade() -> None:
    """Drops member_otp. Ephemeral data by design (OTP TTL = minutes)."""
    op.drop_table("member_otp")
