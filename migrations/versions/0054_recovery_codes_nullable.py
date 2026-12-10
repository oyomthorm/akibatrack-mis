"""recovery_codes.tenant_id nullable for platform admins.

Revision ID: 0054_recovery_codes_nullable
Revises: 0053_regulatory_returns
Create Date: 2026-10-31

Platform admins have users.tenant_id = NULL (migration 0010). Their
2FA recovery codes are user-scoped, not tenant-scoped, and so carry
tenant_id = NULL as well. Migration 0011 declared recovery_codes
.tenant_id NOT NULL, which is impossible for a platform admin to
satisfy - the platform-admin 2FA enrollment flow fails with
InsufficientPrivilege (RLS) followed by NotNullViolation (schema).

This migration drops the NOT NULL constraint so the schema supports
both user classes:
  - tenant user          -> recovery_codes.tenant_id = <tenant>
  - platform admin user  -> recovery_codes.tenant_id = NULL

The RLS policy recovery_codes_tenant_isolation is UNCHANGED. It
already admits platform admins via
    current_setting('app.is_platform_admin', true) = 'true'
and tenant users via
    tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
The bug was that is_platform_admin was not set during the 2FA-enroll
flow (login_user fires after RecoveryCodeService.generate). That is
fixed in RecoveryCodeService.generate().

Deliberately NOT adding OR tenant_id IS NULL to the policy - that
would let any tenant read any platform admin's recovery code hashes.
is_platform_admin='true' is the correct gate.
"""

import sqlalchemy as sa
from alembic import op


revision = "0054_recovery_codes_nullable"
down_revision = "0053_regulatory_returns"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "recovery_codes",
        "tenant_id",
        existing_type=sa.BigInteger(),
        nullable=True,
    )


def downgrade():
    # Refuse to silently delete auth credentials. If platform-admin
    # recovery codes exist, the operator must back them up or delete
    # them explicitly before downgrading.
    count = op.get_bind().execute(
        sa.text(
            "SELECT COUNT(*) FROM recovery_codes WHERE tenant_id IS NULL"
        )
    ).scalar()
    if count:
        raise RuntimeError(
            f"Cannot downgrade 0054: {count} recovery_codes row(s) have "
            f"tenant_id = NULL (platform-admin recovery codes). Back them "
            f"up or delete them explicitly before downgrading."
        )
    op.alter_column(
        "recovery_codes",
        "tenant_id",
        existing_type=sa.BigInteger(),
        nullable=False,
    )