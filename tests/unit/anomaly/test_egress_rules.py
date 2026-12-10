"""Egress rule tests (ADR-0055 D8; 5 rules x positive/negative).

Each rule queries egress_events in the current tenant context. Fixtures
seed synthetic rows via raw UPDATE for created_at control (D12 trap:
TimestampMixin.created_at is not reliably overridable via constructor).
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.anomaly.rules.egress_rules import (
    egress_auth_stripped,
    egress_error_burst,
    egress_host_novelty,
    egress_off_hours,
    egress_volume_spike,
)
from app.core.anomaly.types import AlertContext
from app.core.egress.schema import EgressEvent
from app.core.tenancy.context import set_platform_admin, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant


def _mk(
    app,
    tenant_id,
    *,
    host="api.example.com",
    path="/x",
    status_code=200,
    bytes_sent=100,
    auth_present=True,
    age_seconds=60,
):
    """Create one EgressEvent and force its created_at (D12 trap)."""
    from flask import current_app

    with current_app.app_context():
        set_platform_admin(True)
        try:
            row = EgressEvent(
                tenant_id=tenant_id,
                method="POST",
                host=host,
                path=path,
                status_code=status_code,
                duration_ms=10,
                bytes_sent=bytes_sent,
                bytes_received=100,
                body_sha256="a" * 64,
                auth_present=auth_present,
            )
            db.session.add(row)
            db.session.commit()
            cutoff = datetime.now(UTC) - timedelta(seconds=age_seconds)
            db.session.execute(
                db.text("UPDATE egress_events SET created_at = :c WHERE id = :i"),
                {"c": cutoff, "i": row.id},
            )
            db.session.commit()
            return row.id
        finally:
            set_platform_admin(False)


@pytest.fixture
def ctx(app, seed_user):
    """Yield an AlertContext inside app_context with tenant set."""
    with app.app_context():
        t = Tenant.query.filter_by(slug="acme").first()
        set_tenant(t)
        yield AlertContext(tenant_id=t.id, payload={})


# --- host_novelty ---
def test_host_novelty_positive(ctx, app):
    _mk(app, ctx.tenant_id, host="api.example.com", age_seconds=3600 * 24 * 7)
    _mk(app, ctx.tenant_id, host="api.example.com", age_seconds=60)
    _mk(app, ctx.tenant_id, host="evil.example.com", age_seconds=60)
    draft = egress_host_novelty(ctx)
    assert draft is not None
    assert draft.rule_id == "egress.host_novelty"
    assert draft.severity == "P1"
    assert "evil.example.com" in draft.summary


def test_host_novelty_negative(ctx, app):
    _mk(app, ctx.tenant_id, host="api.example.com", age_seconds=3600 * 24 * 7)
    _mk(app, ctx.tenant_id, host="api.example.com", age_seconds=60)
    assert egress_host_novelty(ctx) is None


# --- volume_spike ---
def test_volume_spike_positive(ctx, app):
    # Historical baseline: 5 buckets, 100 bytes each
    for h_ago in range(5, 10):
        _mk(app, ctx.tenant_id, bytes_sent=100, age_seconds=h_ago * 3600)
    # Current spike: 100x the p95 within last 15 min
    _mk(app, ctx.tenant_id, bytes_sent=100 * 100, age_seconds=60)
    draft = egress_volume_spike(ctx)
    assert draft is not None
    assert draft.rule_id == "egress.volume_spike"
    assert draft.severity == "P1"


def test_volume_spike_negative(ctx, app):
    for h_ago in range(5, 10):
        _mk(app, ctx.tenant_id, bytes_sent=100, age_seconds=h_ago * 3600)
    _mk(app, ctx.tenant_id, bytes_sent=150, age_seconds=60)
    assert egress_volume_spike(ctx) is None


# --- auth_stripped ---
def test_auth_stripped_positive(ctx, app, monkeypatch):
    monkeypatch.setenv("EGRESS_ALLOWED_HOSTS", "api.example.com")
    _mk(app, ctx.tenant_id, host="api.example.com", auth_present=False, age_seconds=60)
    draft = egress_auth_stripped(ctx)
    assert draft is not None
    assert draft.rule_id == "egress.auth_stripped"
    assert draft.severity == "P2"


def test_auth_stripped_negative(ctx, app, monkeypatch):
    monkeypatch.setenv("EGRESS_ALLOWED_HOSTS", "api.example.com")
    _mk(app, ctx.tenant_id, host="api.example.com", auth_present=True, age_seconds=60)
    assert egress_auth_stripped(ctx) is None


# --- error_burst ---
def test_error_burst_positive(ctx, app):
    for _ in range(6):
        _mk(app, ctx.tenant_id, host="api.example.com", status_code=503, age_seconds=60)
    draft = egress_error_burst(ctx)
    assert draft is not None
    assert draft.rule_id == "egress.error_burst"
    assert draft.severity == "P2"


def test_error_burst_negative(ctx, app):
    for _ in range(3):
        _mk(app, ctx.tenant_id, host="api.example.com", status_code=503, age_seconds=60)
    assert egress_error_burst(ctx) is None


# --- off_hours ---
def test_off_hours_positive(ctx, app):
    """Baseline in-hours (EAT 07-20); recent off-hours call triggers."""
    # Baseline: 32 calls during business hours (EAT 08:00 = UTC 05:00)
    for _ in range(32):
        _mk(app, ctx.tenant_id, age_seconds=3600 * 24 * 7)
        # Force created_at to business hours EAT = 08:00 EAT = 05:00 UTC
        # Actually the _mk helper uses 'now - age_seconds', which is
        # whatever hour now is. To force business hours, adjust age.
    # Simpler: rewrite all created_at to EAT 10:00 today - 7d
    today_utc = datetime.now(UTC)
    business_utc = (today_utc - timedelta(days=7)).replace(
        hour=7, minute=0, second=0, microsecond=0
    )  # 07:00 UTC = 10:00 EAT
    db.session.execute(db.text("UPDATE egress_events SET created_at = :c"), {"c": business_utc})
    db.session.commit()

    # Off-hours: EAT 02:00 = UTC 23:00 yesterday (in last 24h from now)
    off_hours_utc = (today_utc - timedelta(hours=8)).replace(
        hour=23, minute=0, second=0, microsecond=0
    )
    _mk(app, ctx.tenant_id, age_seconds=60)
    db.session.execute(
        db.text(
            "UPDATE egress_events SET created_at = :c WHERE id = "
            "(SELECT max(id) FROM egress_events)"
        ),
        {"c": off_hours_utc},
    )
    db.session.commit()

    draft = egress_off_hours(ctx)
    assert draft is not None
    assert draft.rule_id == "egress.off_hours"
    assert draft.severity == "P3"


def test_off_hours_negative(ctx, app):
    """All calls in business hours — no alert."""
    for _ in range(32):
        _mk(app, ctx.tenant_id, age_seconds=3600)
    today_utc = datetime.now(UTC)
    business_utc = (today_utc - timedelta(days=7)).replace(
        hour=7, minute=0, second=0, microsecond=0
    )
    db.session.execute(db.text("UPDATE egress_events SET created_at = :c"), {"c": business_utc})
    db.session.commit()
    assert egress_off_hours(ctx) is None
