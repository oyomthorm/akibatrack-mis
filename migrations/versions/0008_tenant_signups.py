"""Add tenant_signups staging table.

Platform-scoped table for tracking public signup attempts. No RLS
(there is no tenant yet — the table exists before the tenant exists).

Field names match `app/tenants/onboarding/models.py::TenantSignup` and
the pre-existing SignupService (organization_name, token_hash,
admin_password_hash, tenant_id).

Revision ID: 0008_tenant_signups
Revises: 0007_billing
Create Date: 2026-10-13
"""
from alembic import op
import sqlalchemy as sa


revision = "0008_tenant_signups"
down_revision = "0007_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tenant_signups",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("organization_name", sa.String(120), nullable=False),
        sa.Column("slug", sa.String(40), nullable=False),
        sa.Column("edition", sa.String(20), nullable=False, server_default="sacco"),
        sa.Column("plan_code", sa.String(20), nullable=False, server_default="free"),
        sa.Column("admin_full_name", sa.String(120), nullable=False),
        sa.Column("admin_email", sa.String(120), nullable=False),
        sa.Column("admin_phone", sa.String(20)),
        sa.Column("admin_password_hash", sa.String(255), nullable=False),
        sa.Column("legal_name", sa.String(200)),
        sa.Column("umra_license_no", sa.String(60)),
        sa.Column("tin", sa.String(20)),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("token_hash", sa.String(128), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("ip_address", sa.String(45)),
        sa.Column("user_agent", sa.String(255)),
        sa.Column(
            "tenant_id",
            sa.BigInteger,
            sa.ForeignKey("tenants.id"),
            nullable=True,
        ),
        sa.Column("provisioned_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','verified','provisioned','expired','cancelled')",
            name="ck_tenant_signups_status",
        ),
    )



def downgrade():

    op.drop_table("tenant_signups")