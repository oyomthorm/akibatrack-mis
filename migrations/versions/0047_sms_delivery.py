"""sms_delivery — Phase 7 Part 1 (ADR-0049).

Revision ID: 0047_sms_delivery
Revises: 0046_group_shareout_funds
Create Date: 2026-10-22

Four tables for the SMS delivery pipeline:
- sms_outbox: at-least-once queue (event sources write, poller drains)
- sms_delivery_log: per-attempt record, retained 1 year for regulator
- notification_preferences: per-member, per-channel, per-event opt-in
- sms_usage: monthly aggregate for quota + billing

All strict RLS. Model file: app/tenants/notifications/models.py -
kept in sync so db.create_all() reproduces every constraint and
unique index (ADR-0045 R1.12).

Down-migration MANUAL REVIEW ONLY. Drops all four tables; any data
is lost.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0047_sms_delivery"
down_revision = "0046_group_shareout_funds"
branch_labels = None
depends_on = None


_TABLES = (
    "sms_outbox",
    "sms_delivery_log",
    "notification_preferences",
    "sms_usage",
)


def _ts_cols():
    return [
        sa.Column(
            "created_at", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def upgrade() -> None:
    # --- sms_outbox ---
    op.create_table(
        "sms_outbox",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "recipient_member_id", sa.BigInteger(),
            sa.ForeignKey(
                "members.id", ondelete="SET NULL",
                name="fk_sms_outbox_recipient_member",
            ),
            nullable=True,
        ),
        sa.Column("phone_enc_snapshot", sa.LargeBinary(), nullable=False),
        sa.Column("template_code", sa.String(60), nullable=False),
        sa.Column(
            "context_json", postgresql.JSONB(), nullable=False,
        ),
        sa.Column(
            "status", sa.String(20), nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "scheduled_for", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "attempt_count", sa.SmallInteger(), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.String(120), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "status IN ('pending','sending','sent','failed',"
            "'dead_letter','quota_exceeded','skipped_opt_out')",
            name="ck_sms_outbox_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_sms_outbox_attempt_count_non_negative",
        ),
    )
    op.create_index("ix_sms_outbox_tenant_id", "sms_outbox", ["tenant_id"])
    op.create_index(
        "ix_sms_outbox_poller", "sms_outbox",
        ["tenant_id", "status", "scheduled_for"],
    )
    op.create_index(
        "ux_sms_outbox_dedupe", "sms_outbox",
        ["tenant_id", "dedupe_key"], unique=True,
        postgresql_where=sa.text("dedupe_key IS NOT NULL"),
    )

    # --- sms_delivery_log ---
    op.create_table(
        "sms_delivery_log",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "outbox_id", sa.BigInteger(),
            sa.ForeignKey(
                "sms_outbox.id", ondelete="CASCADE",
                name="fk_sms_delivery_log_outbox",
            ),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.SmallInteger(), nullable=False),
        sa.Column("gateway", sa.String(30), nullable=False),
        sa.Column("gateway_message_id", sa.String(120), nullable=True),
        sa.Column(
            "request_body", postgresql.JSONB(), nullable=False,
        ),
        sa.Column(
            "response_body", postgresql.JSONB(), nullable=True,
        ),
        sa.Column("http_status", sa.SmallInteger(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        *_ts_cols(),
        sa.CheckConstraint(
            "status IN ('ok','error','timeout','skipped_opt_out')",
            name="ck_sms_delivery_log_status",
        ),
        sa.CheckConstraint(
            "attempt_number >= 1",
            name="ck_sms_delivery_log_attempt_positive",
        ),
    )
    op.create_index(
        "ix_sms_delivery_log_tenant_id", "sms_delivery_log", ["tenant_id"],
    )
    op.create_index(
        "ix_sms_delivery_log_outbox_id", "sms_delivery_log", ["outbox_id"],
    )
    op.create_index(
        "ix_sms_delivery_log_created_at", "sms_delivery_log", ["created_at"],
    )

    # --- notification_preferences ---
    op.create_table(
        "notification_preferences",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "member_id", sa.BigInteger(),
            sa.ForeignKey(
                "members.id", ondelete="CASCADE",
                name="fk_notification_preferences_member",
            ),
            nullable=False,
        ),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("event_code", sa.String(60), nullable=False),
        sa.Column("opted_in", sa.Boolean(), nullable=False),
        sa.Column("opted_in_at", sa.DateTime(), nullable=True),
        sa.Column("opted_out_at", sa.DateTime(), nullable=True),
        sa.Column("source", sa.String(30), nullable=True),
        sa.Column(
            "actor_user_id", sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name="fk_notification_preferences_actor_user",
            ),
            nullable=True,
        ),
        *_ts_cols(),
        sa.UniqueConstraint(
            "tenant_id", "member_id", "channel", "event_code",
            name="ux_notification_preferences_member_channel_event",
        ),
        sa.CheckConstraint(
            "channel IN ('sms','email','push')",
            name="ck_notification_preferences_channel",
        ),
    )
    op.create_index(
        "ix_notification_preferences_tenant_id",
        "notification_preferences", ["tenant_id"],
    )
    op.create_index(
        "ix_notification_preferences_member_id",
        "notification_preferences", ["member_id"],
    )

    # --- sms_usage ---
    op.create_table(
        "sms_usage",
        sa.Column(
            "id", sa.BigInteger(), sa.Identity(always=False),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column(
            "sent_count", sa.Integer(), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "failed_count", sa.Integer(), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cost_ugx", sa.Numeric(14, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "last_updated", sa.DateTime(), nullable=False,
            server_default=sa.text("now()"),
        ),
        *_ts_cols(),
        sa.UniqueConstraint(
            "tenant_id", "period", name="ux_sms_usage_tenant_period",
        ),
        sa.CheckConstraint(
            "sent_count >= 0 AND failed_count >= 0 AND cost_ugx >= 0",
            name="ck_sms_usage_counts_non_negative",
        ),
    )
    op.create_index("ix_sms_usage_tenant_id", "sms_usage", ["tenant_id"])

    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(
            f'CREATE POLICY tenant_isolation ON "{table}" '
            f"USING (tenant_id = current_setting('app.current_tenant')::bigint) "
            f"WITH CHECK (tenant_id = current_setting('app.current_tenant')::bigint);"
        )


def downgrade() -> None:
    """MANUAL REVIEW REQUIRED. Drops all four tables; any data is lost."""
    for table in reversed(_TABLES):
        op.drop_table(table)