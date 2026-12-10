"""governance_entity_columns - Phase 10.3a follow-up (ADR-0057 D2).

Revision ID: 0063_governance_entity_columns
Revises: 0062_governance_structure
Create Date: 2026-11-06

ADR-0057 D2 spec'd a universal tuple
(entity_type, entity_id, body_code, position_code, person_user_id,
term_start, term_end) intended for SACCO, Group, and (deferred)
Moneylender entities. D12's inline SQL simplified the tuple to
tenant_id only -- a defensible v1 reading, since only SACCO uses the
primitive in 10.3a.

Decision at 10.3a Session 1: honor D2's intent. Add entity_type and
entity_id now, so Phase 11's eventual group migration (per D13's
"separate migration handles it") is data-only, not schema-plus-data.

v1 semantics:
  entity_type = 'SACCO'        (only active value; GROUP and
                                MONEYLENDER reserved for future)
  entity_id   = tenant_id      (SACCO: one entity per tenant)

No FK on entity_id. The column is polymorphic: SACCO -> tenants.id,
future GROUP -> group_cycles.id, future MONEYLENDER -> tenants.id.
Polymorphic FK is not expressible in Postgres. Application-layer
validation in governance_service.validate_appointment() will assert
entity_type='SACCO' and entity_id=tenant_id for v1 writes.

The unique index ix_governance_members_active_unique added by 0062
(R1 C4 shape: tenant_id, body_code, person_user_id WHERE status='ACTIVE')
remains correct for v1 (one entity per tenant). Phase 11 group
migration will need to extend it to include entity_type and entity_id.
Recorded as debt at 10.3a close.

Backfill: existing rows get entity_type='SACCO' (via server_default)
and entity_id=tenant_id (via UPDATE). Backfill is a no-op on the
empty test DB, matters for dev/demo DBs with in-flight rows.

Down-migration drops the check constraint and both columns.
"""
from alembic import op
import sqlalchemy as sa


revision = "0063_governance_entity_columns"
down_revision = "0062_governance_structure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add entity_type with server default (backfills existing rows).
    op.add_column(
        "governance_members",
        sa.Column(
            "entity_type", sa.String(20), nullable=False,
            server_default=sa.text("'SACCO'"),
        ),
    )
    # 2. Add entity_id nullable, backfill from tenant_id, then NOT NULL.
    op.add_column(
        "governance_members",
        sa.Column("entity_id", sa.BigInteger(), nullable=True),
    )
    op.execute(
        "UPDATE governance_members SET entity_id = tenant_id "
        "WHERE entity_id IS NULL"
    )
    op.alter_column(
        "governance_members", "entity_id",
        existing_type=sa.BigInteger(), nullable=False,
    )
    # 3. Constrain entity_type to D2's trio (SACCO now; GROUP and
    #    MONEYLENDER reserved). Follows the codebase pattern of
    #    check constraints on enum-like string columns
    #    (ck_governance_members_status, ck_governance_members_appointment_source).
    op.create_check_constraint(
        "ck_governance_members_entity_type",
        "governance_members",
        "entity_type IN ('SACCO','GROUP','MONEYLENDER')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_governance_members_entity_type",
        "governance_members", type_="check",
    )
    op.drop_column("governance_members", "entity_id")
    op.drop_column("governance_members", "entity_type")