"""egress_events - Phase 9.2a (ADR-0055).

Revision ID: 0060_egress_events
Revises: 0059_anomaly_detection
Create Date: 2026-11-04

One schema change for the egress monitoring arc:

- egress_events (ADR-0055 D4, R1 sub-point 3): per-call telemetry for
  outbound HTTP/HTTPS. Strict TENANT_TABLES with
  {table}_tenant_isolation policy, matching migrations 0053, 0057,
  and 0059.

Column types follow R1 sub-point 3 (BIGINT, VARCHAR(64)) rather than
D4's aspirational UUID/CHAR(64) — matches every existing tenant-scoped
model (User.tenant_id BIGINT, User.phone_hash VARCHAR(64), AnomalyAlert
BIGINT). UUID would have been a footgun at every FK join.

tenant_id is NOT NULL (unlike anomaly_alerts's nullable tenant for
platform-scope rows): every egress call has a tenant per D5 — the
wrapper raises EgressContextMissing if none. The unscoped() path uses
SENTINEL_TENANT_ID=0 and is reserved, not exercised; if a future caller
exercises it, the FK to tenants.id will fail loudly before RLS — a
correct failure mode (debt note, not an ADR revision).

Indexes: D4 names three for the query patterns that matter
(tenant+time for purge and per-tenant dashboards, host+time for
novelty rule, time-only for cross-tenant scans).

Not hash-chained (D4). Retention: 90 days via RetentionService
(fourth purge class, D10). No FK to members or users — user_id is a
soft pointer that survives user deletion (R1 sub-point 4 rationale,
matching ADR-0051 member_dsr_requests.requested_by_user_id precedent).

Down-migration drops the table; all indexes drop with it.
"""
from alembic import op
import sqlalchemy as sa


revision = "0060_egress_events"
down_revision = "0059_anomaly_detection"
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
    op.create_table(
        "egress_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "tenant_id", sa.BigInteger(),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False,
        ),
        # Not a FK: survives user deletion as audit artifact (ADR-0051
        # member_dsr_requests.requested_by_user_id precedent).
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("task_id", sa.String(64), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("path", sa.String(512), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("bytes_sent", sa.BigInteger(), nullable=True),
        sa.Column("bytes_received", sa.BigInteger(), nullable=True),
        sa.Column("body_sha256", sa.String(64), nullable=True),
        sa.Column(
            "auth_present", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("error_class", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_egress_events_tenant_created",
        "egress_events", ["tenant_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_egress_events_host_created",
        "egress_events", ["host", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_egress_events_created",
        "egress_events", [sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_egress_events_tenant_user",
        "egress_events", ["tenant_id", "user_id"],
    )
    _apply_rls("egress_events")


def downgrade() -> None:
    op.drop_table("egress_events")