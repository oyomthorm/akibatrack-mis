"""90-day integration smoke: all history-capable editions at 90 days.

Covers the 90-day path permanently in CI (s58/s59/s60 only tested 20/30-day
paths). Volume-only assertions -- no multi-branch or hybrid concerns.
"""

import uuid

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import ProvisioningService


def _provision(app, edition):
    slug = f"hist90-{edition[:3]}-{uuid.uuid4().hex[:8]}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"90d {edition}",
            edition=edition,
            admin_email=f"a@{slug}.test",
            admin_password="test-password-1",
        )
        return {"id": t.id, "slug": slug}


def test_sacco_90day_history(app):
    """SACCO 90d: >=200 savings txns, >=60 closed cash sessions, 1 open."""
    from app.tenants.cash.models import CashSession
    from app.tenants.savings.models import SavingsTransaction

    info = _provision(app, "sacco")
    from app.seeds.sacco import seed_demo_sacco

    try:
        with app.app_context():
            seed_demo_sacco(tenant=info["slug"], members=15, reset=False, history_days=90, seed=42)
    except SystemExit as exc:
        pytest.fail(f"sacco 90d seed failed: exit={exc.code}")
    with app.app_context():
        t = db.session.get(Tenant, info["id"])
        with use_tenant(t):
            n = SavingsTransaction.query.filter_by(tenant_id=t.id).count()
            assert n >= 200, f"savings txns={n} expected >=200"
            closed = CashSession.query.filter_by(tenant_id=t.id, status="closed").count()
            assert closed >= 60, f"closed sessions={closed} expected >=60"
            open_n = CashSession.query.filter_by(tenant_id=t.id, status="open").count()
            assert open_n == 1, f"open sessions={open_n} expected 1"


def test_moneylender_90day_history(app):
    """Moneylender 90d: >=10 loans, >=60 closed cash sessions, 3 branches."""
    from app.tenants.cash.models import CashSession
    from app.tenants.loans.models import Loan
    from app.tenants.organization.models import Branch

    info = _provision(app, "moneylender")
    from app.seeds.moneylender import seed_demo_moneylender

    with app.app_context():
        seed_demo_moneylender(tenant=info["slug"], members=60, seed=42, history_days=90)
    with app.app_context():
        t = db.session.get(Tenant, info["id"])
        with use_tenant(t):
            loans = Loan.query.filter_by(tenant_id=t.id).count()
            assert loans >= 10, f"loans={loans} expected >=10"
            closed = CashSession.query.filter_by(tenant_id=t.id, status="closed").count()
            assert closed >= 60, f"closed sessions={closed}"
            branches = Branch.query.filter_by(tenant_id=t.id).count()
            assert branches >= 3, f"branches={branches} expected >=3"


def test_vsla_90day_history(app):
    """VSLA 90d: >=13 closed meetings, cycle backdated."""
    from app.tenants.group.models import GroupCycle, GroupMeeting

    info = _provision(app, "group")
    from app.seeds.vsla import seed_demo_vsla

    try:
        with app.app_context():
            seed_demo_vsla(tenant=info["slug"], members=20, history_days=90, seed=42)
    except SystemExit as exc:
        pytest.fail(f"vsla 90d seed failed: exit={exc.code}")
    with app.app_context():
        t = db.session.get(Tenant, info["id"])
        with use_tenant(t):
            cycle = GroupCycle.query.filter_by(tenant_id=t.id).first()
            assert cycle is not None
            closed = GroupMeeting.query.filter_by(cycle_id=cycle.id, status="closed").count()
            assert closed >= 13, f"closed meetings={closed} expected >=13"


def test_vsla_90day_history_multiple_loan_cohorts(app):
    """[vsla-history-loans-b] s114: history-mode cohort loans past m4.

    Baseline seeder leaves 5 loans at m1-m4 (4 from loop + 1 pending
    post-loop L4). Extended history runs 3-loan cohorts at m5/m8/m11
    disbursement + m6/m9/m12 repayment (term=1). At 90 days (~13 past
    meetings) at least one cohort completes. Assert count > 5 to prove
    cohort mechanism fires without over-specifying the exact past-meeting
    count.
    """
    from app.tenants.group.models import GroupLoan

    info = _provision(app, "group")
    from app.seeds.vsla import seed_demo_vsla

    try:
        with app.app_context():
            seed_demo_vsla(tenant=info["slug"], members=20, history_days=90, seed=42)
    except SystemExit as exc:
        pytest.fail(f"vsla 90d multi-cohort seed failed: exit={exc.code}")

    with app.app_context():
        t = db.session.get(Tenant, info["id"])
        with use_tenant(t):
            total = GroupLoan.query.filter_by(tenant_id=t.id).count()
            closed = GroupLoan.query.filter_by(tenant_id=t.id, status="closed").count()
            assert total > 5, (
                f"total loans={total}, expected > 5 -- history cohort "
                f"mechanism did not fire (baseline 5 + cohorts)"
            )
            assert closed > 1, (
                f"closed loans={closed}, expected > 1 -- no history cohort "
                f"completed its repayment cycle (baseline L1 + expected cohort)"
            )
