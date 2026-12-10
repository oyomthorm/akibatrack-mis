"""sms_outbox status: add feature_disabled — Phase 7 Part 2 follow-up.

Revision ID: 0048_sms_outbox_feature_disabled
Revises: 0047_sms_delivery
Create Date: 2026-10-22

SmsService.enqueue() writes status='feature_disabled' when the
sms_notifications flag is off. That status was missing from the
ck_sms_outbox_status CHECK in migration 0047. This migration drops
and recreates the CHECK with the additional value.

Down-migration restores the previous CHECK. Existing rows with
status='feature_disabled' will violate the restored CHECK, so
downgrade() first rewrites them to status='failed' with
last_error='feature_disabled' (semantically equivalent: not sent,
not retryable).
"""
from alembic import op
import sqlalchemy as sa


revision = "0048_sms_outbox_feature_disabled"
down_revision = "0047_sms_delivery"
branch_labels = None
depends_on = None


_STATUS_NEW = (
    "status IN ('pending','sending','sent','failed',"
    "'dead_letter','quota_exceeded','skipped_opt_out',"
    "'feature_disabled')"
)
_STATUS_OLD = (
    "status IN ('pending','sending','sent','failed',"
    "'dead_letter','quota_exceeded','skipped_opt_out')"
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_sms_outbox_status", "sms_outbox", type_="check",
    )
    op.create_check_constraint(
        "ck_sms_outbox_status", "sms_outbox", _STATUS_NEW,
    )


def downgrade() -> None:
    op.execute(
        "UPDATE sms_outbox SET status = 'failed', "
        "last_error = 'feature_disabled' "
        "WHERE status = 'feature_disabled'"
    )
    op.drop_constraint(
        "ck_sms_outbox_status", "sms_outbox", type_="check",
    )
    op.create_check_constraint(
        "ck_sms_outbox_status", "sms_outbox", _STATUS_OLD,
    )