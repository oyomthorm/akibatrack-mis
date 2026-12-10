"""Allow member_documents.uploaded_by to be NULL

Revision ID: 0013_member_documents_uploaded_by_nullable
Revises: 0012_members
Create Date: 2026-10-14

Rationale
---------
``uploaded_by`` references ``users.id`` with ``nullable=False``.
That is correct for the interactive upload path (a logged-in staff
member is always the uploader) but wrong for two other paths:

  - System-generated documents. Bulk import, NIRA verification
    artefacts, and (Phase 5) statement PDFs are produced without a
    human actor.
  - Tests and seeds. Direct service calls with ``actor_id=None``
    have no user to record.

Relaxing the column to NULL makes the state honest: "no user was
recorded as the uploader". The FK still enforces referential
integrity when a value is present.

Both ``ALTER COLUMN ... DROP NOT NULL`` and its inverse are safe on
a populated table; no data rewrite occurs.
"""

from __future__ import annotations

from alembic import op


revision = "0013_uploaded_by_nullable"
down_revision = "0012_members"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "member_documents",
        "uploaded_by",
        existing_type=None,
        nullable=True,
    )


def downgrade() -> None:
    # Refuse if any NULL rows would block the NOT NULL constraint.
    # A downgrade that silently deletes data would be worse than a
    # loud failure.
    op.execute(
        """
        DO $$
        DECLARE n integer;
        BEGIN
            SELECT COUNT(*) INTO n FROM member_documents
              WHERE uploaded_by IS NULL;
            IF n > 0 THEN
                RAISE EXCEPTION
                  'cannot downgrade: % member_documents rows have '
                  'uploaded_by IS NULL', n;
            END IF;
        END $$;
        """
    )
    op.alter_column(
        "member_documents",
        "uploaded_by",
        existing_type=None,
        nullable=False,
    )