"""Service-level tests for NextOfKinService and BeneficiaryService.

No HTTP. Uses a small app context and the real database.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import (
    Beneficiary,
    Member,
    MemberDocument,
    NextOfKin,
)
from app.tenants.members.services.beneficiary_service import (
    BeneficiaryError,
    BeneficiaryService,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.members.services.next_of_kin_service import (
    KinError,
    NextOfKinService,
)
from app.tenants.organization.models import Branch


@pytest.fixture(autouse=True)
def _clean(app):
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
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="HQ",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        return {"tenant_id": tenant["id"], "branch_id": b.id}


def _member(tb):
    return MemberService.create(
        tenant_id=tb["tenant_id"],
        actor_id=None,
        data={
            "first_name": "Kin",
            "last_name": "Tester",
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "phone": "0772123456",
            "branch_id": tb["branch_id"],
        },
    )


# ---------------------------------------------------------------------------
# Next of kin
# ---------------------------------------------------------------------------


def test_create_kin(db_session, tb):
    m = _member(tb)
    kin = NextOfKinService.create(
        m,
        {
            "full_name": "Alice Tester",
            "relationship": "Sister",
            "phone": "0772333444",
        },
    )
    assert kin.id is not None
    assert kin.full_name == "Alice Tester"
    rows = NextOfKinService.list_for_member(m)
    assert len(rows) == 1


def test_create_kin_requires_name(db_session, tb):
    m = _member(tb)
    with pytest.raises(KinError) as exc:
        NextOfKinService.create(
            m,
            {
                "full_name": "",
                "relationship": "Sister",
            },
        )
    assert exc.value.code == "missing_full_name"


def test_only_one_primary_kin(db_session, tb):
    m = _member(tb)
    NextOfKinService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Brother",
            "is_primary": True,
        },
    )
    NextOfKinService.create(
        m,
        {
            "full_name": "B",
            "relationship": "Sister",
            "is_primary": True,
        },
    )
    primary = NextOfKinService.primary_for_member(m)
    assert primary.full_name == "B"
    all_kin = NextOfKinService.list_for_member(m)
    assert sum(1 for k in all_kin if k.is_primary) == 1


def test_update_kin(db_session, tb):
    m = _member(tb)
    kin = NextOfKinService.create(
        m,
        {
            "full_name": "Alice",
            "relationship": "Sister",
        },
    )
    NextOfKinService.update(
        m,
        kin,
        {
            "full_name": "Alice Updated",
            "relationship": "Cousin",
        },
    )
    assert kin.full_name == "Alice Updated"
    assert kin.relationship == "Cousin"


def test_delete_kin_is_soft(db_session, tb):
    m = _member(tb)
    kin = NextOfKinService.create(
        m,
        {
            "full_name": "Alice",
            "relationship": "Sister",
        },
    )
    kin_id = kin.id
    NextOfKinService.delete(kin)
    assert NextOfKinService.list_for_member(m) == []
    # The row is still in the table.
    raw = db.session.get(NextOfKin, kin_id)
    assert raw is not None
    assert raw.deleted_at is not None


# ---------------------------------------------------------------------------
# Beneficiaries
# ---------------------------------------------------------------------------


def test_create_beneficiary_100(db_session, tb):
    m = _member(tb)
    b = BeneficiaryService.create(
        m,
        {
            "full_name": "Alice",
            "relationship": "Sister",
            "share_percent": 100,
        },
    )
    assert b.share_percent == Decimal("100.00")
    assert BeneficiaryService.total_shares(m) == Decimal("100.00")


def test_create_beneficiary_over_100_is_refused(db_session, tb):
    m = _member(tb)
    BeneficiaryService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 60,
        },
    )
    with pytest.raises(BeneficiaryError) as exc:
        BeneficiaryService.create(
            m,
            {
                "full_name": "B",
                "relationship": "Bro",
                "share_percent": 50,
            },
        )
    assert exc.value.code == "beneficiary_shares_exceed_100"
    assert len(BeneficiaryService.list_for_member(m)) == 1


def test_create_beneficiary_incremental(db_session, tb):
    m = _member(tb)
    BeneficiaryService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 40,
        },
    )
    BeneficiaryService.create(
        m,
        {
            "full_name": "B",
            "relationship": "Bro",
            "share_percent": 60,
        },
    )
    assert BeneficiaryService.total_shares(m) == Decimal("100.00")


def test_update_beneficiary_share(db_session, tb):
    m = _member(tb)
    b = BeneficiaryService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 50,
        },
    )
    BeneficiaryService.update(
        m,
        b,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 80,
        },
    )
    assert b.share_percent == Decimal("80.00")


def test_update_beneficiary_push_over_100(db_session, tb):
    m = _member(tb)
    BeneficiaryService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 50,
        },
    )
    b = BeneficiaryService.create(
        m,
        {
            "full_name": "B",
            "relationship": "Bro",
            "share_percent": 30,
        },
    )
    with pytest.raises(BeneficiaryError):
        BeneficiaryService.update(
            m,
            b,
            {
                "full_name": "B",
                "relationship": "Bro",
                "share_percent": 80,
            },
        )


def test_delete_beneficiary_is_soft(db_session, tb):
    m = _member(tb)
    b = BeneficiaryService.create(
        m,
        {
            "full_name": "A",
            "relationship": "Sis",
            "share_percent": 100,
        },
    )
    bid = b.id
    BeneficiaryService.delete(b)
    assert BeneficiaryService.list_for_member(m) == []
    raw = db.session.get(Beneficiary, bid)
    assert raw is not None
    assert raw.deleted_at is not None
