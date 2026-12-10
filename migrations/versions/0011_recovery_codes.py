"""Recovery codes for 2FA.

Revision ID: 0011_recovery_codes
Revises: 0010_platform_admin
Create Date: 2026-10-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_recovery_codes"
down_revision = "0010_platform_admin"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recovery_codes",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger,
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_recovery_codes_tenant_id", "recovery_codes", ["tenant_id"]
    )
    op.create_index(
        "ix_recovery_codes_user_id", "recovery_codes", ["user_id"]
    )
    op.create_index(
        "ix_recovery_codes_code_hash", "recovery_codes", ["code_hash"]
    )
    op.create_index(
        "ix_recovery_codes_user_active",
        "recovery_codes",
        ["user_id", "used_at"],
    )

    # RLS: same shape as every tenant-scoped table.
    op.execute("ALTER TABLE recovery_codes ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE recovery_codes FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY recovery_codes_tenant_isolation ON recovery_codes
        USING (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        )
        WITH CHECK (
            current_setting('app.is_platform_admin', true) = 'true'
            OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        );
        """
    )
    print("=== 0011_recovery_codes.upgrade() FINISHED ===", flush=True)


def downgrade():
    print("=== 0011_recovery_codes.downgrade() ENTERED ===", flush=True)
    op.execute(
        "DROP POLICY IF EXISTS recovery_codes_tenant_isolation ON recovery_codes;"
    )
    op.drop_table("recovery_codes")
    print("=== 0011_recovery_codes.downgrade() FINISHED ===", flush=True)