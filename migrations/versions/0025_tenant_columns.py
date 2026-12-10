"""Add country_code, entity_type, parent_tenant_id to tenants.

Reserved columns for ADR-0038. No code reads them. They exist so
that a future union/hierarchy feature (v1.5) and a future
multi-country deployment (v2) do not require a migration on
`tenants` with active tenants.

See `docs/adr/0038-tenant-hierarchy-and-multicountry.md` and
`docs/29_phase4_scope_amendments.md` §5.1.

Every column has a default and a server_default, so existing rows
are populated by Postgres without a data migration.

Revision ID: 0025_tenant_columns
Revises: 0024_audit_log_no_rls
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0025_tenant_columns"
down_revision = "0024_audit_log_no_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "country_code", sa.String(2),
            nullable=False, server_default="UG",
        ),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "entity_type", sa.String(20),
            nullable=False, server_default="sacco",
        ),
    )
    op.add_column(
        "tenants",
        sa.Column(
            "parent_tenant_id", sa.BigInteger(),
            sa.ForeignKey(
                "tenants.id",
                ondelete="SET NULL",
                name="fk_tenants_parent_tenant",
            ),
            nullable=True,
        ),
    )

    op.create_check_constraint(
        "ck_tenants_entity_type",
        "tenants",
        "entity_type IN ('sacco', 'group', 'union', 'platform')",
    )

    op.create_index(
        "ix_tenants_country_code", "tenants", ["country_code"],
    )
    op.create_index(
        "ix_tenants_parent_tenant_id", "tenants", ["parent_tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_tenants_parent_tenant_id", "tenants")
    op.drop_index("ix_tenants_country_code", "tenants")
    op.drop_constraint("ck_tenants_entity_type", "tenants")
    op.drop_column("tenants", "parent_tenant_id")
    op.drop_column("tenants", "entity_type")
    op.drop_column("tenants", "country_code")