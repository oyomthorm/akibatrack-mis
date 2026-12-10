"""Moneylender multi-branch + history seeder tests (Phase 13.0.8, s59)."""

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
def seeded_moneylender(app):
    tag = _tag()
    slug = f"ml-hist-{tag}"
    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="Moneylender History Test",
            edition="moneylender",
            admin_email=f"admin@{slug}.test",
            admin_password="strong-password-1",
        )
        tid = tenant.id

    from app.seeds.moneylender import seed_demo_moneylender

    with app.app_context():
        seed_demo_moneylender(
            tenant=slug,
            members=60,
            seed=42,
            history_days=20,
        )
    yield {"id": tid, "slug": slug}


def test_seed_moneylender_multibranch(app, seeded_moneylender):
    """3 branches, ~20 members each, trial balance balances."""
    from app.tenants.members.models import Member
    from app.tenants.organization.models import Branch

    with app.app_context():
        t = db.session.get(Tenant, seeded_moneylender["id"])
        with use_tenant(t):
            branch_codes = sorted(b.code for b in Branch.query.filter_by(tenant_id=t.id).all())
            assert branch_codes == [
                "GULU",
                "HQ",
                "MBARARA",
            ], f"expected 3 branches [GULU, HQ, MBARARA], got {branch_codes}"

            total = Member.query.filter_by(tenant_id=t.id).count()
            assert total >= 55, f"expected ~60 members, got {total}"

            hq = Branch.query.filter_by(tenant_id=t.id, code="HQ").first()
            gulu = Branch.query.filter_by(tenant_id=t.id, code="GULU").first()
            mbarara = Branch.query.filter_by(tenant_id=t.id, code="MBARARA").first()

            in_hq = Member.query.filter_by(
                tenant_id=t.id,
                branch_id=hq.id,
            ).count()
            in_gulu = Member.query.filter_by(
                tenant_id=t.id,
                branch_id=gulu.id,
            ).count()
            in_mbarara = Member.query.filter_by(
                tenant_id=t.id,
                branch_id=mbarara.id,
            ).count()

            assert in_hq >= 15, f"HQ: {in_hq}"
            assert in_gulu >= 15, f"GULU: {in_gulu}"
            assert in_mbarara >= 15, f"MBARARA: {in_mbarara}"


def test_seed_moneylender_history_produces_loans_and_sessions(
    app,
    seeded_moneylender,
):
    """20-day history: loans created, repayments posted, cash sessions closed,
    trial balance balances."""
    from app.tenants.accounting.models import JournalLine
    from app.tenants.cash.models import CashSession
    from app.tenants.loans.models import Loan

    with app.app_context():
        t = db.session.get(Tenant, seeded_moneylender["id"])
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

            loans = Loan.query.filter_by(tenant_id=t.id).count()
            assert loans >= 3, f"expected >= 3 loans, got {loans}"

            closed = CashSession.query.filter_by(
                tenant_id=t.id,
                status="closed",
            ).count()
            assert closed >= 5, f"expected >= 5 closed cash sessions, got {closed}"
