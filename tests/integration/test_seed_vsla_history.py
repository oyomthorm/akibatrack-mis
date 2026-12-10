"""VSLA --history-days seeder tests (Phase 13.0.8b, s60)."""

import datetime as dt
import uuid

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)


def _tag():
    return uuid.uuid4().hex[:8]


@pytest.fixture(scope="function")
def seeded_vsla_history(app):
    tag = _tag()
    slug = f"vsla-hist-{tag}"
    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="VSLA History Test",
            edition="group",
            admin_email=f"admin@{slug}.test",
            admin_password="strong-password-1",
        )
        tid = tenant.id

    from app.seeds.vsla import seed_demo_vsla

    try:
        with app.app_context():
            seed_demo_vsla(tenant=slug, members=20, history_days=30, seed=42)
    except SystemExit as exc:
        pytest.fail(f"seed-demo-vsla --history-days failed: exit={exc.code}")
    yield {"id": tid, "slug": slug}


def test_seed_vsla_history_30days(app, seeded_vsla_history):
    """30-day history: cycle backdated, meetings closed, held_at set, variance 0."""
    from app.tenants.group.models import (
        GroupCycle,
        GroupLoan,
        GroupMeeting,
    )

    today = dt.date.today()
    with app.app_context():
        t = db.session.get(Tenant, seeded_vsla_history["id"])
        with use_tenant(t):
            cycle = GroupCycle.query.filter_by(tenant_id=t.id).first()
            assert cycle is not None, "cycle not created"

            expected_start = today - dt.timedelta(days=30)
            delta = abs((cycle.start_date - expected_start).days)
            assert delta <= 1, f"cycle.start_date={cycle.start_date} expected ~{expected_start}"

            meetings = (
                GroupMeeting.query.filter_by(cycle_id=cycle.id)
                .order_by(GroupMeeting.meeting_number)
                .all()
            )
            assert len(meetings) >= 4, f"meetings={len(meetings)}"

            closed = [m for m in meetings if m.status == "closed"]
            assert len(closed) >= 3, f"closed meetings={len(closed)}"

            for m in closed:
                assert (
                    m.held_at is not None
                ), f"meeting #{m.meeting_number} closed but held_at is None"
                assert (
                    m.cash_variance == 0
                ), f"meeting #{m.meeting_number} variance={m.cash_variance}"

            loans = GroupLoan.query.filter_by(tenant_id=t.id).count()
            assert loans >= 1, f"expected >= 1 loan, got {loans}"


def test_reseed_different_history_days_warns(app, seeded_vsla_history, capsys):
    """[vsla-history-reseed] s115: re-seed with different --history-days
    on an existing cycle emits WARN. Cycle start_date is frozen at creation;
    --history-days has no effect on an existing cycle's lifecycle. The
    fixture seeds at 30; this test re-seeds at 90 and expects the warning."""
    from app.seeds.vsla import seed_demo_vsla

    _flush_capsys = capsys.readouterr()

    slug = seeded_vsla_history["slug"]
    try:
        with app.app_context():
            seed_demo_vsla(tenant=slug, members=20, history_days=90, seed=42)
    except SystemExit as exc:
        pytest.fail(f"re-seed with history_days=90 failed: exit={exc.code}")

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "WARN" in combined, (
        "expected backdating warning for mismatched --history-days, " "got: " + combined
    )
    assert "--history-days=90" in combined, "expected requested depth in warning, got: " + combined
