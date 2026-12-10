"""Service-level lifecycle tests (Phase 2 Part 3).

Exercises ``MemberService.transition`` against a live database,
inside a small app context. No HTTP, no templates. Faster than the
HTTP integration tests and more focused.

The KYC policy and state-machine rules are tested purely in
``tests/unit/test_kyc_service.py`` and
``tests/unit/test_member_state_machine.py``. This file covers
persistence, the KYC gate, and the tenant policy override.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant, TenantConfig
from app.tenants.members.models import (
    Beneficiary,
    Member,
    MemberDocument,
    NextOfKin,
)
from app.tenants.members.services.kyc_service import KycError
from app.tenants.members.services.member_service import (
    MemberError,
    MemberService,
)
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_members(app):
    def _wipe():
        from app.core.tenancy.context import set_platform_admin

        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            db.session.query(MemberDocument).delete()
            db.session.query(Beneficiary).delete()
            db.session.query(NextOfKin).delete()
            db.session.query(Member).delete()
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            clear_all()

    with app.app_context():
        _wipe()
    yield
    with app.app_context():
        _wipe()


@pytest.fixture
def tb(app, tenant):
    """Return ``(tenant_id, branch_id)`` with a live branch."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="Headquarters",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        return {"tenant_id": tenant["id"], "branch_id": b.id}


def _create(tb, **overrides):
    data = {
        "first_name": "Lifecycle",
        "last_name": "Subject",
        "date_of_birth": date(1990, 1, 1),
        "gender": "male",
        "phone": "0772123456",
        "branch_id": tb["branch_id"],
    }
    data.update(overrides)
    return MemberService.create(
        tenant_id=tb["tenant_id"],
        actor_id=None,
        data=data,
    )


def _relax_kyc(tb, **overrides):
    """Set the tenant's KYC policy to the given values."""
    policy = {
        "nin_required": False,
        "photo_required": False,
        "next_of_kin_required": False,
        "beneficiary_required": False,
    }
    policy.update(overrides)

    cfg = db.session.query(TenantConfig).filter(TenantConfig.tenant_id == tb["tenant_id"]).one()
    cfg.settings = {
        **(cfg.settings or {}),
        "kyc_requirements": policy,
    }
    db.session.commit()


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def test_create_defaults_to_draft(db_session, tb):
    m = _create(tb)
    assert m.status == "draft"


def test_draft_to_pending_kyc(db_session, tb):
    m = _create(tb)
    MemberService.transition(m, to_status="pending_kyc")
    assert m.status == "pending_kyc"


# ---------------------------------------------------------------------------
# KYC gate
# ---------------------------------------------------------------------------


def test_default_policy_blocks_activation_without_nin(
    db_session,
    tb,
):
    m = _create(tb)
    MemberService.transition(m, to_status="pending_kyc")
    with pytest.raises(KycError) as exc:
        MemberService.transition(m, to_status="active")
    assert exc.value.code == "kyc_nin_missing"
    assert m.status == "pending_kyc"


def test_relaxed_policy_permits_activation(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    assert m.status == "active"


def test_relaxed_policy_still_gates_nin(db_session, tb):
    _relax_kyc(tb, nin_required=True)
    m = _create(tb)
    with pytest.raises(KycError) as exc:
        MemberService.transition(m, to_status="active")
    assert exc.value.code == "kyc_nin_missing"


# ---------------------------------------------------------------------------
# Reason gate
# ---------------------------------------------------------------------------


def test_suspend_without_reason_is_refused(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    with pytest.raises(MemberError) as exc:
        MemberService.transition(m, to_status="suspended")
    assert exc.value.code == "reason_required"
    assert m.status == "active"


def test_suspend_with_reason_persists(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    MemberService.transition(
        m,
        to_status="suspended",
        reason="KYC review",
    )
    assert m.status == "suspended"
    assert m.status_reason == "KYC review"


def test_reinstate_requires_reason(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    MemberService.transition(
        m,
        to_status="suspended",
        reason="review",
    )
    with pytest.raises(MemberError) as exc:
        MemberService.transition(m, to_status="active")
    assert exc.value.code == "reason_required"


# ---------------------------------------------------------------------------
# Illegal transitions
# ---------------------------------------------------------------------------


def test_draft_to_suspended_is_refused(db_session, tb):
    m = _create(tb)
    with pytest.raises(MemberError) as exc:
        MemberService.transition(m, to_status="suspended")
    assert "transition_not_allowed" in exc.value.code


def test_deceased_with_reason_persists(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    MemberService.transition(
        m,
        to_status="deceased",
        reason="Death certificate filed",
    )
    assert m.status == "deceased"
    assert m.status_reason == "Death certificate filed"


def test_deceased_without_reason_is_refused(db_session, tb):
    _relax_kyc(tb)
    m = _create(tb)
    MemberService.transition(m, to_status="active")
    with pytest.raises(MemberError) as exc:
        MemberService.transition(m, to_status="deceased")
    assert exc.value.code == "reason_required"
