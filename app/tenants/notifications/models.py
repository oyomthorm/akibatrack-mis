"""SMS delivery models (ADR-0049, Phase 7.1).

Four tables backing the SMS delivery pipeline:
- SmsOutbox: at-least-once queue of pending messages
- SmsDeliveryLog: per-attempt record, retained 1 year
- NotificationPreference: per-member, per-channel, per-event opt-in
- SmsUsage: monthly aggregate for quota + billing

All strict RLS via migration 0047_sms_delivery. Kept in sync with the
migration so db.create_all() reproduces every constraint (ADR-0045
R1.12). phone_enc_snapshot preserves the recipient's encrypted phone at
enqueue time so deliveries survive member phone changes and member
deletion.
"""

from sqlalchemy import text as _sa_text
from sqlalchemy.dialects.postgresql import JSONB

from ...core.models.base import TenantMixin, TimestampMixin
from ...extensions import db


class SmsOutbox(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "sms_outbox"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_member_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "members.id",
            ondelete="SET NULL",
            name="fk_sms_outbox_recipient_member",
        ),
        nullable=True,
    )
    phone_enc_snapshot = db.Column(db.LargeBinary, nullable=False)
    template_code = db.Column(db.String(60), nullable=False)
    context_json = db.Column(JSONB, nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    scheduled_for = db.Column(
        db.DateTime,
        nullable=False,
        default=None,
        server_default=_sa_text("now()"),
    )
    attempt_count = db.Column(
        db.SmallInteger,
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    last_attempt_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    dedupe_key = db.Column(db.String(120), nullable=True)
    # ADR-0050 section 2.4 / migration 0051. Critical rows bypass the
    # member's opt-out preference at send time. Used today by OTP
    # (login credential), not by any member-rights disclosure.
    critical = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    __table_args__ = (
        db.Index(
            "ux_sms_outbox_dedupe",
            "tenant_id",
            "dedupe_key",
            unique=True,
            postgresql_where=_sa_text("dedupe_key IS NOT NULL"),
        ),
        db.CheckConstraint(
            "status IN ('pending','sending','sent','failed',"
            "'dead_letter','quota_exceeded','skipped_opt_out',"
            "'feature_disabled')",
            name="ck_sms_outbox_status",
        ),
        db.CheckConstraint(
            "attempt_count >= 0",
            name="ck_sms_outbox_attempt_count_non_negative",
        ),
        db.Index("ix_sms_outbox_poller", "tenant_id", "status", "scheduled_for"),
    )


class SmsDeliveryLog(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "sms_delivery_log"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    outbox_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "sms_outbox.id",
            ondelete="CASCADE",
            name="fk_sms_delivery_log_outbox",
        ),
        nullable=False,
        index=True,
    )
    attempt_number = db.Column(db.SmallInteger, nullable=False)
    gateway = db.Column(db.String(30), nullable=False)
    gateway_message_id = db.Column(db.String(120), nullable=True)
    request_body = db.Column(JSONB, nullable=False)
    response_body = db.Column(JSONB, nullable=True)
    http_status = db.Column(db.SmallInteger, nullable=True)
    status = db.Column(db.String(20), nullable=False)
    error_message = db.Column(db.Text, nullable=True)

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('ok','error','timeout','skipped_opt_out')",
            name="ck_sms_delivery_log_status",
        ),
        db.CheckConstraint(
            "attempt_number >= 1",
            name="ck_sms_delivery_log_attempt_positive",
        ),
        db.Index("ix_sms_delivery_log_created_at", "created_at"),
    )


class NotificationPreference(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "notification_preferences"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    member_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "members.id",
            ondelete="CASCADE",
            name="fk_notification_preferences_member",
        ),
        nullable=False,
        index=True,
    )
    channel = db.Column(db.String(20), nullable=False)
    event_code = db.Column(db.String(60), nullable=False)
    opted_in = db.Column(db.Boolean, nullable=False)
    opted_in_at = db.Column(db.DateTime, nullable=True)
    opted_out_at = db.Column(db.DateTime, nullable=True)
    source = db.Column(db.String(30), nullable=True)
    actor_user_id = db.Column(
        db.BigInteger,
        db.ForeignKey(
            "users.id",
            ondelete="SET NULL",
            name="fk_notification_preferences_actor_user",
        ),
        nullable=True,
    )

    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "member_id",
            "channel",
            "event_code",
            name="ux_notification_preferences_member_channel_event",
        ),
        db.CheckConstraint(
            "channel IN ('sms','email','push')",
            name="ck_notification_preferences_channel",
        ),
    )


class SmsUsage(db.Model, TimestampMixin, TenantMixin):
    __tablename__ = "sms_usage"

    id = db.Column(db.BigInteger, primary_key=True)

    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period = db.Column(db.Date, nullable=False)
    sent_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    failed_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    cost_ugx = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=0,
        server_default=_sa_text("0"),
    )
    last_updated = db.Column(
        db.DateTime,
        nullable=False,
        default=None,
        server_default=_sa_text("now()"),
    )

    __table_args__ = (
        db.UniqueConstraint(
            "tenant_id",
            "period",
            name="ux_sms_usage_tenant_period",
        ),
        db.CheckConstraint(
            "sent_count >= 0 AND failed_count >= 0 AND cost_ugx >= 0",
            name="ck_sms_usage_counts_non_negative",
        ),
    )
