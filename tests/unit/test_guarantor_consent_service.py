"""Unit tests for GuarantorConsentService (ADR-0050 R7)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanProduct
from app.tenants.loans.services import (
    application_service,
    guarantor_service,
)
from app.tenants.loans.services.guarantor_consent_service import (
    ConsentError,
    GuarantorConsentService,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct

# ---------------------------------------------------------------------------
# Local helpers - mirror tests/unit/test_guarantor_service.py
# ---------------------------------------------------------------------------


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


def _make_proposed_guarantor(tenant):
    application = _make_application(tenant)
    gid = _make_member(tenant, savings=Decimal("500000"))
    return guarantor_service.add(
        application,
        member_id=gid,
        pledged_amount=Decimal("100000.00"),
        actor_id=None,
    )


# ---------------------------------------------------------------------------
# issue_for
# ---------------------------------------------------------------------------


def test_issue_for_returns_plaintext_and_row(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, row = GuarantorConsentService.issue_for(g)
            assert isinstance(plaintext, str)
            assert len(plaintext) >= 43
            assert row.id is not None
            assert row.used_at is None
            assert row.token_hash == GuarantorConsentService.hash_token(plaintext)


def test_issue_for_invalidates_prior_unused(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            pt1, row1 = GuarantorConsentService.issue_for(g)
            pt2, row2 = GuarantorConsentService.issue_for(g)
            db.session.refresh(row1)
            assert row1.used_at is not None
            assert row2.used_at is None
            assert GuarantorConsentService.validate(pt1, tenant["id"]).outcome == "used"
            assert GuarantorConsentService.validate(pt2, tenant["id"]).outcome == "fresh"


def test_issue_for_refuses_non_proposed(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            g.status = "accepted"
            with pytest.raises(ConsentError) as exc:
                GuarantorConsentService.issue_for(g)
            assert exc.value.code == "not_proposed"


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------


def test_validate_not_found(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            assert GuarantorConsentService.validate("nope", tenant["id"]).outcome == "not_found"


def test_validate_expired(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, row = GuarantorConsentService.issue_for(g)
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db.session.commit()
            assert GuarantorConsentService.validate(plaintext, tenant["id"]).outcome == "expired"


def test_validate_used(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, _ = GuarantorConsentService.issue_for(g)
            GuarantorConsentService.record_decision(plaintext, "accepted", tenant["id"])
            assert GuarantorConsentService.validate(plaintext, tenant["id"]).outcome == "used"


# ---------------------------------------------------------------------------
# record_decision
# ---------------------------------------------------------------------------


def test_record_decision_accept(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, row = GuarantorConsentService.issue_for(g)
            result = GuarantorConsentService.record_decision(
                plaintext,
                "accepted",
                tenant["id"],
            )
            assert result.outcome == "fresh"
            assert result.guarantor.status == "accepted"
            db.session.refresh(row)
            assert row.used_at is not None
            assert row.decision == "accepted"


def test_record_decision_decline(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, row = GuarantorConsentService.issue_for(g)
            result = GuarantorConsentService.record_decision(
                plaintext,
                "declined",
                tenant["id"],
            )
            assert result.outcome == "fresh"
            assert result.guarantor.status == "declined"
            db.session.refresh(row)
            assert row.decision == "declined"


def test_record_decision_repeat_same_action(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, _ = GuarantorConsentService.issue_for(g)
            GuarantorConsentService.record_decision(plaintext, "accepted", tenant["id"])
            result = GuarantorConsentService.record_decision(
                plaintext,
                "accepted",
                tenant["id"],
            )
            assert result.outcome == "repeat"


def test_record_decision_conflict_opposing_action(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, _ = GuarantorConsentService.issue_for(g)
            GuarantorConsentService.record_decision(plaintext, "accepted", tenant["id"])
            result = GuarantorConsentService.record_decision(
                plaintext,
                "declined",
                tenant["id"],
            )
            assert result.outcome == "conflict"


def test_record_decision_expired(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, row = GuarantorConsentService.issue_for(g)
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            db.session.commit()
            result = GuarantorConsentService.record_decision(
                plaintext,
                "accepted",
                tenant["id"],
            )
            assert result.outcome == "expired"


def test_record_decision_invalid_decision(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            g = _make_proposed_guarantor(tenant)
            plaintext, _ = GuarantorConsentService.issue_for(g)
            with pytest.raises(ConsentError) as exc:
                GuarantorConsentService.record_decision(plaintext, "maybe", tenant["id"])
            assert exc.value.code == "invalid_decision"
