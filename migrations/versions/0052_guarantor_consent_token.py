"""guarantor_consent_token - Phase 8.2.3 (ADR-0050 R7 D2).

Revision ID: 0052_guarantor_consent_token
Revises: 0051_sms_outbox_critical
Create Date: 2026-10-25

Single new table: `guarantor_consent_token`. One-time URLs for
guarantor SMS consent, mirroring `PasswordReset`
(app/tenants/identity/models.py) and `member_otp` (migration 0050).
RLS: strict.

One row per issued consent link. `used_at` set on accept or decline;
prior unused tokens for the same guarantor are invalidated on issue
by `GuarantorConsentService.issue_for`.

`guarantor_id` is CASCADE on delete so removing a guarantor drops
its tokens atomically.

Down-migration drops the table; tokens are ephemeral (7-day TTL).
"""
from alembic import op
import sqlalchemy as sa


revision = "0052_guarantor_consent_token"
down_revision = "0051_sms_outbox_critical"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def upgrade() -> None:
    op.create_table(
        "guarantor_consent_token",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "guarantor_id", sa.BigInteger(),
            sa.ForeignKey("loan_guarantors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision", sa.String(16), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "decision IS NULL OR decision IN ('accepted','declined')",
            name="ck_guarantor_consent_token_decision",
        ),
    )
    op.create_index(
        "ix_guarantor_consent_token_tenant_id",
        "guarantor_consent_token", ["tenant_id"],
    )
    op.create_index(
        "ix_guarantor_consent_token_guarantor_id",
        "guarantor_consent_token", ["guarantor_id"],
    )
    op.create_index(
        "ix_guarantor_consent_token_token_hash",
        "guarantor_consent_token", ["token_hash"],
    )

    op.execute('ALTER TABLE "guarantor_consent_token" ENABLE ROW LEVEL SECURITY;')
    op.execute('ALTER TABLE "guarantor_consent_token" FORCE ROW LEVEL SECURITY;')
    op.execute(
        f'CREATE POLICY tenant_isolation ON "guarantor_consent_token" '
        f"USING ({_USING}) "
        f"WITH CHECK ({_USING});"
    )


def downgrade() -> None:
    op.drop_table("guarantor_consent_token")