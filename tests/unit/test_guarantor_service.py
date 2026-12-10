"""Unit tests for guarantor_service."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanProduct
from app.tenants.loans.services import application_service, guarantor_service
from app.tenants.loans.services.guarantor_service import GuarantorError
from app.tenants.members.models import Member
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct


def _make_member(tenant, *, savings=Decimal("1000000")):
    branch = Branch.query.filter_by(tenant_id=tenant["id"]).first()
    if branch is None:
        branch = Branch(
            tenant_id=tenant["id"],
            code="MAIN",
            name="Main",
            active=True,
        )
        db.session.add(branch)
        db.session.flush()

    member = MemberService.create(
        tenant_id=tenant["id"],
        actor_id=None,
        data={
            "first_name": "Test",
            "last_name": uuid4().hex[:6],
            "phone": f"0770{uuid4().hex[:7]}",
            "date_of_birth": date(1990, 1, 1),
            "branch_id": branch.id,
            "status": "active",
        },
    )

    if savings > 0:
        sp = SavingsProduct.query.filter_by(tenant_id=tenant["id"]).first()
        if sp is None:
            sp = SavingsProduct(
                tenant_id=tenant["id"],
                code="ORDTEST",
                name="Ordinary",
                interest_method="average_daily_balance",
                interest_rate=Decimal("3.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(sp)
            db.session.flush()
        db.session.add(
            SavingsAccount(
                tenant_id=tenant["id"],
                member_id=member.id,
                product_id=sp.id,
                account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                balance=savings,
                interest_accrued_unposted=Decimal("0.00"),
                last_accrual_date=date.today(),
                status="active",
                opened_at=datetime.now(UTC),
            )
        )
    db.session.commit()
    return member.id


def _make_product(tenant, **overrides):
    defaults = dict(
        tenant_id=tenant["id"],
        code=f"P{uuid4().hex[:6]}",
        name="Test Product",
        interest_method="flat",
        interest_rate=Decimal("2.500000"),
        min_amount=Decimal("10000.00"),
        max_amount=Decimal("5000000.00"),
        min_term_months=1,
        max_term_months=24,
        max_savings_multiple=Decimal("3.00"),
        requires_guarantors=2,
        penalty_rate_per_day=Decimal("0.500000"),
        schedule_frequency="monthly",
        active=True,
    )
    defaults.update(overrides)
    p = LoanProduct(**defaults)
    db.session.add(p)
    db.session.commit()
    return p.id


def _make_application(tenant):
    applicant_id = _make_member(tenant, savings=Decimal("2000000"))
    product_id = _make_product(tenant)
    return application_service.create(
        member_id=applicant_id,
        product_id=product_id,
        requested_amount=Decimal("300000.00"),
        requested_term_months=6,
    )


# ---------------------------------------------------------------------------
# Add
# ---------------------------------------------------------------------------


def test_add_guarantor_succeeds(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            guarantor_id = _make_member(tenant, savings=Decimal("500000"))

            g = guarantor_service.add(
                application,
                member_id=guarantor_id,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )
            assert g.id is not None
            assert g.status == "proposed"
            assert g.application_id == application.id


def test_add_refuses_self_guarantee(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)

            with pytest.raises(GuarantorError, match="own loan"):
                guarantor_service.add(
                    application,
                    member_id=application.member_id,
                    pledged_amount=Decimal("100000.00"),
                    actor_id=None,
                )


def test_add_refuses_duplicate(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            guarantor_id = _make_member(tenant, savings=Decimal("500000"))

            guarantor_service.add(
                application,
                member_id=guarantor_id,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )

            with pytest.raises(GuarantorError, match="already a guarantor"):
                guarantor_service.add(
                    application,
                    member_id=guarantor_id,
                    pledged_amount=Decimal("100000.00"),
                    actor_id=None,
                )


def test_add_refuses_insufficient_savings(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            guarantor_id = _make_member(tenant, savings=Decimal("50000"))

            with pytest.raises(GuarantorError) as excinfo:
                guarantor_service.add(
                    application,
                    member_id=guarantor_id,
                    pledged_amount=Decimal("100000.00"),
                    actor_id=None,
                )
            assert excinfo.value.code == "insufficient_guarantor_savings"


def test_add_refuses_non_positive_pledge(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            guarantor_id = _make_member(tenant, savings=Decimal("500000"))

            with pytest.raises(GuarantorError) as excinfo:
                guarantor_service.add(
                    application,
                    member_id=guarantor_id,
                    pledged_amount=Decimal("0.00"),
                    actor_id=None,
                )
            assert excinfo.value.code == "pledge_not_positive"


def test_add_refused_after_submit(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            g1 = _make_member(tenant, savings=Decimal("500000"))
            g2 = _make_member(tenant, savings=Decimal("500000"))
            g3 = _make_member(tenant, savings=Decimal("500000"))

            for gid in (g1, g2):
                g = guarantor_service.add(
                    application,
                    member_id=gid,
                    pledged_amount=Decimal("100000.00"),
                    actor_id=None,
                )
                guarantor_service.accept(g, actor_id=None)

            application_service.submit(application, actor_id=None)

            with pytest.raises(GuarantorError, match="draft state"):
                guarantor_service.add(
                    application,
                    member_id=g3,
                    pledged_amount=Decimal("100000.00"),
                    actor_id=None,
                )


# ---------------------------------------------------------------------------
# Remove
# ---------------------------------------------------------------------------


def test_remove_proposed_guarantor(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            gid = _make_member(tenant, savings=Decimal("500000"))

            g = guarantor_service.add(
                application,
                member_id=gid,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )
            guarantor_service.remove(application, guarantor_id=g.id)

            assert guarantor_service.get(g.id) is None


def test_remove_refuses_accepted(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            gid = _make_member(tenant, savings=Decimal("500000"))

            g = guarantor_service.add(
                application,
                member_id=gid,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )
            guarantor_service.accept(g, actor_id=None)

            with pytest.raises(GuarantorError, match="accepted"):
                guarantor_service.remove(application, guarantor_id=g.id)


# ---------------------------------------------------------------------------
# Accept / decline
# ---------------------------------------------------------------------------


def test_accept_transitions(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            gid = _make_member(tenant, savings=Decimal("500000"))

            g = guarantor_service.add(
                application,
                member_id=gid,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )
            guarantor_service.accept(g, actor_id=None)
            assert g.status == "accepted"


def test_accept_refuses_after_decline(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            application = _make_application(tenant)
            gid = _make_member(tenant, savings=Decimal("500000"))

            g = guarantor_service.add(
                application,
                member_id=gid,
                pledged_amount=Decimal("100000.00"),
                actor_id=None,
            )
            guarantor_service.decline(g, actor_id=None)

            with pytest.raises(GuarantorError, match="proposed"):
                guarantor_service.accept(g, actor_id=None)
