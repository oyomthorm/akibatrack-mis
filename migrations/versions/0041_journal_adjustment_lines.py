"""Add `journal_adjustments.lines` JSONB column.

Revision ID: 0041_journal_adjustment_lines
Revises: 0040_journal_adjustments
Create Date: 2026-10-20

Phase 5 Part 3 (ADR-0043). The preparer stages DR/CR lines before
the maker-checker approval posts them; without a `lines` column the
review queue has no line data until the entry is posted, and the
approver cannot review what they are approving.

Line format (JSONB array of dicts):

    [
      {"code": "1010", "debit": "500.00", "credit": "0.00"},
      {"code": "4000", "debit": "0.00", "credit": "500.00"}
    ]

Codes are the preparer-facing GL account identifiers — GLService.post
resolves them to account ids at approve time. `debit` / `credit` are
decimal strings to avoid float drift in JSONB round-trips.

No index: the column is read-only during approve() — every query that
would filter on line content is aggregate, and Phase 5 Part 3 does not
need line-level search. Add an index in a later ADR if a reporting
query needs it.

Downgrade drops the column; any pending_approval adjustments that
have not been posted lose their line staging (they revert to needing
re-entry). This is the expected loss on rollback of an in-progress
approval queue.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op


revision: str = "0041_journal_adjustment_lines"
down_revision: Union[str, None] = "0040_journal_adjustments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "journal_adjustments",
        sa.Column(
            "lines",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("journal_adjustments", "lines")