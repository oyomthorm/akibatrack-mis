"""anomaly_alerts + anomaly_alert_events - Phase 9.2a (ADR-0052).

Revision ID: 0059_anomaly_detection
Revises: 0058_member_pii_nullable
Create Date: 2026-11-03

Three schema changes for the anomaly detection arc:

- anomaly_alerts (ADR-0052 D5): every raised alert. Per-tenant RLS
  (strict) with nullable tenant_id for platform-scope alerts. The
  partial unique index ux_anomaly_alerts_open_dedupe on
  (tenant_id, dedupe_key) WHERE state = 'new' implements deduplication
  (D5): a rule that fires on the same entity within the window produces
  one row instead of N.

- anomaly_alert_events (ADR-0052 D7 + Implementation snapshot):
  workflow audit trail. One row per state transition (created,
  acknowledged, resolved, false_positive) with an optional
  resolution_category.

- users.anomaly_digest_opted_in (ADR-0052 D6 + R3): per-user boolean
  for the daily 07:00 email digest. Default false; opt-in toggle at
  the user profile page. Placed on `users` not `notification_preferences`
  because the latter is member-scoped (R3).

RLS: both tables are strict TENANT_TABLES with
{table}_tenant_isolation policies, matching migrations 0053 and 0057.

Nullability / FK decisions:
- anomaly_alerts.tenant_id NULL for platform-scope alerts (D5).
  Tenant-scoped queries naturally exclude them via the RLS predicate
  (tenant_id = current_setting returns NULL for NULL tenant_id).
- anomaly_alert_events.tenant_id NULL only when the parent alert is
  platform-scope. Service-layer consistency; not DDL-enforced.
- acknowledged_by_user_id / resolved_by_user_id / actor_user_id are
  not FKs: they must survive user deletion as audit artifacts
  (ADR-0051 precedent for member_dsr_requests.requested_by_user_id).

Dedupe caveat (R4, documented not enforced): the partial unique index
relies on PostgreSQL NULLs-are-distinct behavior. Two platform-scope
alerts (tenant_id NULL) with the same dedupe_key would both insert.
Platform-scope alerts are rare (system-category, P1); the current
schema does not dedupe them. If this becomes a problem, add
NULLS NOT DISTINCT on the index (PostgreSQL 15+) or use a sentinel
dedupe_key from the rule engine.

Down-migration drops the two tables in FK-safe order (events first,
then alerts) and drops the users column.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0059_anomaly_detection"
down_revision = "0058_member_pii_nullable"
branch_labels = None
depends_on = None


_USING = (
    "current_setting('app.is_platform_admin', true) = 'true' "
    "OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint"
)


def _apply_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table_name}_tenant_isolation ON {table_name} "
        f"USING ({_USING})"
    )


def upgrade() -> None:
    # -----------------------------------------------------------------
    # anomaly_alerts (D5)
    # -----------------------------------------------------------------
    op.create_table(
        "anomaly_alerts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column("rule_id", sa.String(80), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("severity", sa.String(2), nullable=False),
        sa.Column(
            "triggered_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("dedupe_key", sa.String(120), nullable=False),
        sa.Column(
            "occurrence_count", sa.Integer(), nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "state", sa.String(20), nullable=False,
            server_default=sa.text("'new'"),
        ),
        # Not FKs: actor ids survive user deletion as audit artifacts.
        sa.Column("acknowledged_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=True),
        sa.Column("entity_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "suspicious_activity", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.CheckConstraint(
            "category IN ('transaction','access','data','system')",
            name="ck_anomaly_alerts_category",
        ),
        sa.CheckConstraint(
            "severity IN ('P1','P2','P3')",
            name="ck_anomaly_alerts_severity",
        ),
        sa.CheckConstraint(
            "state IN ('new','acknowledged','resolved','false_positive')",
            name="ck_anomaly_alerts_state",
        ),
    )
    op.create_index(
        "ux_anomaly_alerts_open_dedupe",
        "anomaly_alerts", ["tenant_id", "dedupe_key"],
        unique=True, postgresql_where=sa.text("state = 'new'"),
    )
    op.create_index(
        "ix_anomaly_alerts_tenant_state_triggered",
        "anomaly_alerts", ["tenant_id", "state", "triggered_at"],
    )
    op.create_index(
        "ix_anomaly_alerts_severity",
        "anomaly_alerts", ["severity"],
    )
    op.create_index(
        "ix_anomaly_alerts_sar",
        "anomaly_alerts", ["tenant_id"],
        postgresql_where=sa.text("suspicious_activity = true"),
    )
    _apply_rls("anomaly_alerts")

    # -----------------------------------------------------------------
    # anomaly_alert_events (D7 + Implementation snapshot)
    # -----------------------------------------------------------------
    op.create_table(
        "anomaly_alert_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column(
            "alert_id", sa.BigInteger(),
            sa.ForeignKey("anomaly_alerts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("event_kind", sa.String(20), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "event_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("resolution_category", sa.String(20), nullable=True),
        sa.CheckConstraint(
            "event_kind IN ('created','acknowledged','resolved','false_positive')",
            name="ck_anomaly_alert_events_kind",
        ),
        sa.CheckConstraint(
            "resolution_category IS NULL OR "
            "resolution_category IN ('confirmed','mitigated','escalated')",
            name="ck_anomaly_alert_events_resolution_category",
        ),
    )
    op.create_index(
        "ix_anomaly_alert_events_alert",
        "anomaly_alert_events", ["alert_id", "event_at"],
    )
    op.create_index(
        "ix_anomaly_alert_events_tenant_id",
        "anomaly_alert_events", ["tenant_id"],
    )
    _apply_rls("anomaly_alert_events")

    # -----------------------------------------------------------------
    # users.anomaly_digest_opted_in (D6 + R3)
    # -----------------------------------------------------------------
    op.add_column(
        "users",
        sa.Column(
            "anomaly_digest_opted_in", sa.Boolean(),
            nullable=False, server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "anomaly_digest_opted_in")
    # FK-safe order: events (child) before alerts (parent).
    op.drop_table("anomaly_alert_events")
    op.drop_table("anomaly_alerts")