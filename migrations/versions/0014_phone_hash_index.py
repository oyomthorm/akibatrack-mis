"""Add index on (tenant_id, phone_hash)

Revision ID: 0014_phone_hash_index
Revises: 0013_uploaded_by_nullable
Create Date: 2026-10-14

Rationale
---------
Phase 2 Part 7 adds phone search via the blind index
(``members.phone_hash``). The column is queried with an exact match
on a per-tenant hash; a B-tree index on ``(tenant_id, phone_hash)``
makes that lookup O(log n).

``nin_hash`` already has an index, via the unique constraint
``uq_members_tenant_nin_hash``. This migration brings ``phone_hash``
to parity.

Both operations are safe on a populated table.
"""

from __future__ import annotations

from alembic import op


revision = "0014_phone_hash_index"
down_revision = "0013_uploaded_by_nullable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_members_tenant_phone_hash",
        "members",
        ["tenant_id", "phone_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_members_tenant_phone_hash",
        table_name="members",
    )