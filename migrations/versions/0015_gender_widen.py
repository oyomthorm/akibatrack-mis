"""Widen members.gender to VARCHAR(20)

Revision ID: 0015_gender_widen
Revises: 0014_phone_hash_index
Create Date: 2026-10-14

Rationale
---------
``members.gender`` is ``VARCHAR(10)``. The declared value
``"undisclosed"`` is 11 characters, so any row that defaults to it
fails to insert. The column is metadata, not a fixed enumeration;
``VARCHAR(20)`` gives headroom for future values without a rewrite.

Both operations are safe on a populated table.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0015_gender_widen"
down_revision = "0014_phone_hash_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "members",
        "gender",
        existing_type=sa.String(10),
        type_=sa.String(20),
        existing_nullable=False,
    )


def downgrade() -> None:
    # Refuse if any value would not fit in the old width.
    op.execute(
        """
        DO $$
        DECLARE n integer;
        BEGIN
            SELECT COUNT(*) INTO n FROM members
              WHERE LENGTH(gender) > 10;
            IF n > 0 THEN
                RAISE EXCEPTION
                  'cannot downgrade: % members have gender longer '
                  'than 10 characters', n;
            END IF;
        END $$;
        """
    )
    op.alter_column(
        "members",
        "gender",
        existing_type=sa.String(20),
        type_=sa.String(10),
        existing_nullable=False,
    )