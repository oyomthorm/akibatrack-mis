"""Relax the variance-reason check on cash_sessions

Revision ID: 0022_cash_variance_check
Revises: 0021_cash_gl_accounts
Create Date: 2026-10-15

The check added in `0020_cash` required `variance_reason` whenever
`variance` was non-NULL — including the happy path where `variance`
is exactly zero. ADR-0027 §D2 says the reason is required only when
the variance is non-zero. This migration relaxes the constraint to
match.

The happy path — close with `variance = 0` and no reason — now
satisfies the check.
"""

from __future__ import annotations

from alembic import op


revision = "0022_cash_variance_check"
down_revision = "0021_cash_gl_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE cash_sessions "
        "DROP CONSTRAINT ck_cash_sessions_variance_reason_present"
    )
    op.execute(
        "ALTER TABLE cash_sessions "
        "ADD CONSTRAINT ck_cash_sessions_variance_reason_present "
        "CHECK ((variance IS NULL) OR (variance = 0) "
        "OR (variance_reason IS NOT NULL))"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE cash_sessions "
        "DROP CONSTRAINT ck_cash_sessions_variance_reason_present"
    )
    op.execute(
        "ALTER TABLE cash_sessions "
        "ADD CONSTRAINT ck_cash_sessions_variance_reason_present "
        "CHECK ((variance IS NULL) OR (variance_reason IS NOT NULL))"
    )