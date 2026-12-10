"""Unit tests for application_service.

Covers the state machine (ADR-0036) and validations:
- draft creation with every business rule check
- update only in draft
- submit with snapshot freeze (ADR-0032 §D9)
- withdraw and 30-day reversal window (ADR-0032 §D10)
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanProduct
from app.tenants.loans.services import application_service
from app.tenants.loans.services.application_service import ApplicationError
from app.tenants.members.models import Member
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_member_with_savings(tenant, *, savings=Decimal("1000000")):
    """Create a member with an active savings account. Caller must be
    inside `use_tenant`. Returns the member id."""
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
        acct = SavingsAccount(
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
        db.session.add(acct)
    db.session.commit()
    return member.id


def _make_product(tenant, *, code=None, **overrides):
    """Create a loan product. Caller must be inside `use_tenant`."""
    defaults = dict(
        tenant_id=tenant["id"],
        code=code or f"P{uuid4().hex[:6]}",
        name="Test Product",
        interest_method="flat",
        interest_rate=Decimal("2.500000"),
        min_amount=Decimal("10000.00"),
        max_amount=Decimal("5000000.00"),
        min_term_months=1,
        max_term_months=24,
        max_savings_multiple=Decimal("3.00"),
        requires_guarantors=0,
        penalty_rate_per_day=Decimal("0.500000"),
        schedule_frequency="monthly",
        active=True,
    )
    defaults.update(overrides)
    p = LoanProduct(**defaults)
    db.session.add(p)
    db.session.commit()
    return p.id


def _make_user(tenant, app):
    """Create a tenant user for use as an `actor_id`. Returns id."""
    from app.tenants.identity.models import Role, User

    with app.app_context():
        role = Role.query.filter_by(name="manager", tenant_id=None).first()
        u = User(
            tenant_id=tenant["id"],
            username=f"submitter-{uuid4().hex[:6]}",
            email=f"{uuid4().hex[:6]}@acme.ug",
            role_id=role.id,
            active=True,
        )
        u.set_password("test-password-1")
        db.session.add(u)
        db.session.commit()
        return u.id


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_returns_draft(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            application = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
                purpose="Test purpose",
            )
            assert application.id is not None
            assert application.status == "draft"
            assert application.tenant_id == tenant["id"]
            assert application.requested_amount == Decimal("100000.00")


def test_create_rejects_inactive_member(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            m = db.session.get(Member, member_id)
            m.status = "suspended"
            db.session.commit()

            with pytest.raises(ApplicationError) as excinfo:
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("100000.00"),
                    requested_term_months=6,
                )
            assert excinfo.value.code == "member_inactive"


def test_create_rejects_inactive_product(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant, active=False)

            with pytest.raises(ApplicationError, match="not active"):
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("100000.00"),
                    requested_term_months=6,
                )


def test_create_rejects_amount_below_minimum(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant, min_amount=Decimal("50000.00"))

            with pytest.raises(ApplicationError, match="below"):
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("10000.00"),
                    requested_term_months=6,
                )


def test_create_rejects_amount_above_maximum(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant, max_amount=Decimal("500000.00"))

            with pytest.raises(ApplicationError, match="above"):
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("1000000.00"),
                    requested_term_months=6,
                )


def test_create_rejects_term_outside_bounds(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant, max_term_months=12)

            with pytest.raises(ApplicationError, match="above"):
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("100000.00"),
                    requested_term_months=24,
                )


def test_create_rejects_savings_multiple_exceeded(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            # Member has 100,000 in savings; multiple is 3 -> max loan 300k.
            member_id = _make_member_with_savings(tenant, savings=Decimal("100000"))
            product_id = _make_product(tenant, max_savings_multiple=Decimal("3.00"))

            with pytest.raises(ApplicationError) as excinfo:
                application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=Decimal("500000.00"),
                    requested_term_months=6,
                )
            assert excinfo.value.code == "exceeds_savings_multiple"


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


def test_update_draft_succeeds(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.update(
                app_obj,
                requested_amount=Decimal("200000.00"),
                requested_term_months=12,
                purpose="updated purpose",
            )
            assert app_obj.requested_amount == Decimal("200000.00")
            assert app_obj.requested_term_months == 12


def test_update_refused_after_submit(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.submit(app_obj, actor_id=None)

            with pytest.raises(ApplicationError) as excinfo:
                application_service.update(
                    app_obj,
                    requested_amount=Decimal("200000.00"),
                )
            assert excinfo.value.code == "invalid_state_transition"


# ---------------------------------------------------------------------------
# Submit
# ---------------------------------------------------------------------------


def test_submit_sets_snapshot_and_threshold(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(
                tenant,
                code="SNAPTEST",
                interest_rate=Decimal("3.25"),
            )
            submitter_id = _make_user(tenant, app)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.submit(app_obj, actor_id=submitter_id)

            assert app_obj.status == "submitted"
            assert app_obj.submitted_at is not None
            assert app_obj.submitted_by == submitter_id
            assert app_obj.snapshot is not None
            assert app_obj.snapshot["product_code"] == "SNAPTEST"
            assert app_obj.snapshot["interest_rate"] == "3.250000"
            assert "approval_threshold" in app_obj.snapshot
            assert app_obj.threshold_at_submission == Decimal("500000.00")


def test_submit_refuses_missing_guarantors(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant, requires_guarantors=2)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )

            with pytest.raises(ApplicationError, match="guarantors"):
                application_service.submit(app_obj, actor_id=None)


def test_submit_refuses_if_savings_dropped(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(
                tenant,
                savings=Decimal("200000"),
            )
            product_id = _make_product(
                tenant,
                max_savings_multiple=Decimal("3.00"),
            )

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("500000.00"),
                requested_term_months=6,
            )

            # Drop savings below what the application requires.
            from app.tenants.savings.models import SavingsAccount

            for acct in SavingsAccount.query.filter_by(member_id=member_id).all():
                acct.balance = Decimal("50000.00")
            db.session.commit()

            with pytest.raises(ApplicationError) as excinfo:
                application_service.submit(app_obj, actor_id=None)
            assert excinfo.value.code == "exceeds_savings_multiple"


# ---------------------------------------------------------------------------
# Withdraw + reversal
# ---------------------------------------------------------------------------


def test_withdraw_from_submitted(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.submit(app_obj, actor_id=None)
            application_service.withdraw(app_obj, actor_id=None)

            assert app_obj.status == "withdrawn"
            assert app_obj.withdrawn_at is not None


def test_withdraw_refused_from_draft(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )

            with pytest.raises(ApplicationError) as excinfo:
                application_service.withdraw(app_obj, actor_id=None)
            assert excinfo.value.code == "invalid_state_transition"


def test_revise_from_withdrawn_within_window(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.submit(app_obj, actor_id=None)
            application_service.withdraw(app_obj, actor_id=None)

            application_service.revise_from_withdrawn(app_obj, actor_id=None)

            assert app_obj.status == "draft"
            assert app_obj.withdrawn_at is None


def test_revise_from_withdrawn_expired(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            member_id = _make_member_with_savings(tenant)
            product_id = _make_product(tenant)

            app_obj = application_service.create(
                member_id=member_id,
                product_id=product_id,
                requested_amount=Decimal("100000.00"),
                requested_term_months=6,
            )
            application_service.submit(app_obj, actor_id=None)
            application_service.withdraw(app_obj, actor_id=None)

            # Backdate the withdrawal to 31 days ago.
            app_obj.withdrawn_at = datetime.now(UTC) - timedelta(days=31)
            db.session.commit()

            with pytest.raises(ApplicationError) as excinfo:
                application_service.revise_from_withdrawn(
                    app_obj,
                    actor_id=None,
                )
            assert excinfo.value.code == "withdrawal_window_expired"
