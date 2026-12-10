"""AnomalyAlert and AnomalyAlertEvent (ADR-0052 D5, D7).

Neither model inherits TimestampMixin: the ADR's schema uses semantic
timestamps (triggered_at, first_seen_at, last_seen_at, event_at) rather
than the generic created/updated pair. Neither inherits SoftDeleteMixin:
alerts are never deleted (D7, D11) -- false positives are a state, not
a delete.
"""

from __future__ import annotations

from sqlalchemy.dialects import postgresql

from ...core.models.base import TenantMixin
from ...extensions import db


class AnomalyAlert(db.Model, TenantMixin):
    """A single alert. RLS: strict (nullable tenant_id for platform-scope)."""

    __tablename__ = "anomaly_alerts"
    __table_args__ = (
        db.CheckConstraint(
            "category IN ('transaction','access','data','system')",
            name="ck_anomaly_alerts_category",
        ),
        db.CheckConstraint(
            "severity IN ('P1','P2','P3')",
            name="ck_anomaly_alerts_severity",
        ),
        db.CheckConstraint(
            "state IN ('new','acknowledged','resolved','false_positive')",
            name="ck_anomaly_alerts_state",
        ),
        db.Index(
            "ux_anomaly_alerts_open_dedupe",
            "tenant_id",
            "dedupe_key",
            unique=True,
            postgresql_where=db.text("state = 'new'"),
        ),
        db.Index(
            "ix_anomaly_alerts_tenant_state_triggered",
            "tenant_id",
            "state",
            "triggered_at",
        ),
        db.Index("ix_anomaly_alerts_severity", "severity"),
        db.Index(
            "ix_anomaly_alerts_sar",
            "tenant_id",
            postgresql_where=db.text("suspicious_activity = true"),
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    rule_id = db.Column(db.String(80), nullable=False)
    category = db.Column(db.String(20), nullable=False)
    severity = db.Column(db.String(2), nullable=False)
    triggered_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    dedupe_key = db.Column(db.String(120), nullable=False)
    occurrence_count = db.Column(
        db.Integer,
        nullable=False,
        server_default=db.text("1"),
    )
    first_seen_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    last_seen_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    state = db.Column(
        db.String(20),
        nullable=False,
        server_default=db.text("'new'"),
    )
    acknowledged_by_user_id = db.Column(db.BigInteger, nullable=True)
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolved_by_user_id = db.Column(db.BigInteger, nullable=True)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolution_reason = db.Column(db.Text, nullable=True)
    summary = db.Column(db.Text, nullable=False)
    detail = db.Column(postgresql.JSONB, nullable=False)
    entity_type = db.Column(db.String(40), nullable=True)
    entity_id = db.Column(db.BigInteger, nullable=True)
    suspicious_activity = db.Column(
        db.Boolean,
        nullable=False,
        server_default=db.text("false"),
    )


class AnomalyAlertEvent(db.Model, TenantMixin):
    """Workflow audit trail for an alert (D7). RLS: strict."""

    __tablename__ = "anomaly_alert_events"
    __table_args__ = (
        db.CheckConstraint(
            "event_kind IN ('created','acknowledged','resolved','false_positive')",
            name="ck_anomaly_alert_events_kind",
        ),
        db.CheckConstraint(
            "resolution_category IS NULL OR "
            "resolution_category IN ('confirmed','mitigated','escalated')",
            name="ck_anomaly_alert_events_resolution_category",
        ),
        db.Index(
            "ix_anomaly_alert_events_alert",
            "alert_id",
            "event_at",
        ),
        db.Index(
            "ix_anomaly_alert_events_tenant_id",
            "tenant_id",
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    alert_id = db.Column(
        db.BigInteger,
        db.ForeignKey("anomaly_alerts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_kind = db.Column(db.String(20), nullable=False)
    actor_user_id = db.Column(db.BigInteger, nullable=True)
    event_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=db.text("now()"),
    )
    note = db.Column(db.Text, nullable=True)
    resolution_category = db.Column(db.String(20), nullable=True)
