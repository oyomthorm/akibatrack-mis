"""sms_outbox.critical column - Phase 8.1 OTP bypass of opt-out.

Revision ID: 0051_sms_outbox_critical
Revises: 0050_member_otp
Create Date: 2026-10-24

Phase 8.1 OTP (ADR-0050 section 2.4) requires delivery to a member
even when that member has opted out of SMS. The existing bypass keys
on the CRITICAL_EVENTS frozenset (sms_service.py:45) which covers
loan_approved / fine_applied / shareout_computed. Adding `member_otp`
to that set would work but pollutes its semantics (those are
member-rights disclosures; OTP is a login credential).

This migration adds a per-row `critical` flag. `SmsService.enqueue()`
gains a keyword-only `critical: bool = False`; `send()` skips the
opt-out check when `row.critical` is true.

Down-migration drops the column. No backfill needed - all pre-0049
rows were non-critical.
"""
from alembic import op
import sqlalchemy as sa


revision = "0051_sms_outbox_critical"
down_revision = "0050_member_otp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sms_outbox",
        sa.Column(
            "critical", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("sms_outbox", "critical")
