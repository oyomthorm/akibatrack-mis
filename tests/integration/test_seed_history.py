"""Demo SACCO seeder history-mode tests (Phase 13.0.7, s58)."""

import uuid

import pytest
from sqlalchemy import func

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)


def _tag():
    return uuid.uuid4().hex[:8]


@pytest.fixture(scope="function")
def seeded_sacco_history(app):
    tag = _tag()
    slug = f"seed-hist-{tag}"
    email = f"admin@{slug}.test"
    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="History Test SACCO",
            edition="sacco",
            admin_email=email,
            admin_password="strong-password-1",
        )
        tid = tenant.id
    from app.seeds.sacco import seed_demo_sacco

    try:
        with app.app_context():
            seed_demo_sacco(tenant=slug, members=15, reset=False, history_days=20, seed=42)
    except SystemExit as exc:
        pytest.fail(f"seed-demo-sacco --history-days failed: exit={exc.code}")
    yield {"id": tid, "slug": slug}


def test_seed_demo_sacco_history_20days(app, seeded_sacco_history):
    """20 days of history produces balanced journal, >=40 savings txns,
    >=5 closed cash sessions, >=1 open cash session."""
    from app.tenants.accounting.models import JournalLine
    from app.tenants.cash.models import CashSession
    from app.tenants.savings.models import SavingsTransaction

    with app.app_context():
        t = db.session.get(Tenant, seeded_sacco_history["id"])
        with use_tenant(t):
            dr = (
                db.session.query(func.coalesce(func.sum(JournalLine.debit), 0))
                .filter(JournalLine.tenant_id == t.id)
                .scalar()
            )
            cr = (
                db.session.query(func.coalesce(func.sum(JournalLine.credit), 0))
                .filter(JournalLine.tenant_id == t.id)
                .scalar()
            )
            assert dr == cr, f"trial balance: dr={dr} cr={cr}"

            n = db.session.query(SavingsTransaction.id).filter_by(tenant_id=t.id).count()
            assert n >= 40, f"savings txns: {n}"

            closed = (
                db.session.query(CashSession.id).filter_by(tenant_id=t.id, status="closed").count()
            )
            assert closed >= 5, f"closed cash sessions: {closed}"

            open_n = (
                db.session.query(CashSession.id).filter_by(tenant_id=t.id, status="open").count()
            )
            assert open_n >= 1, f"open cash sessions: {open_n}"


def test_seed_sacco_history_idempotent(app, seeded_sacco_history, capsys):
    """Re-invoking seed-demo-sacco --history-days=N must succeed via
    idempotency guard (skip if history already seeded). Prior bug: re-run
    hit ADR-0027 D6 'one open session per teller' on day-1."""
    from app.seeds.sacco import seed_demo_sacco

    slug = seeded_sacco_history["slug"]
    try:
        with app.app_context():
            seed_demo_sacco(tenant=slug, members=15, reset=False, history_days=20, seed=42)
    except SystemExit as exc:
        pytest.fail(f"re-run failed: exit={exc.code}")
    captured = capsys.readouterr()
    assert (
        "savings-history: skipped" in captured.out
    ), f"expected 'savings-history: skipped' in output:\n{captured.out}"
