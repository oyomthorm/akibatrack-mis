"""Service-level tests for member search (Phase 2 Part 7).

No HTTP client. Uses a live DB inside a small app context.
"""

from __future__ import annotations

from datetime import date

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
from app.tenants.members.services.member_service import MemberService
from app.tenants.members.services.search_service import SearchService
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


def _add(tb, first, last, phone, nin=None):
    data = {
        "first_name": first,
        "last_name": last,
        "date_of_birth": date(1990, 1, 1),
        "gender": "male",
        "phone": phone,
        "branch_id": tb["branch_id"],
    }
    if nin:
        data["nin"] = nin
    return MemberService.create(
        tenant_id=tb["tenant_id"],
        actor_id=None,
        data=data,
    )


# ---------------------------------------------------------------------------
# Empty query: plain list, ordered by member_no
# ---------------------------------------------------------------------------


def test_empty_query_returns_all(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")
    _add(tb, "John", "Okello", "0772333444")

    rows, total, field = SearchService.search(q="")
    assert field is None
    assert total == 2
    assert {m.last_name for m in rows} == {"Nakato", "Okello"}


# ---------------------------------------------------------------------------
# Name
# ---------------------------------------------------------------------------


def test_name_substring(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")
    _add(tb, "John", "Okello", "0772333444")

    rows, total, field = SearchService.search(q="naka")
    assert field == "name"
    assert total == 1
    assert rows[0].last_name == "Nakato"


def test_name_word_order_independent(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, _ = SearchService.search(q="nakato jane")
    assert total == 1


def test_name_case_insensitive(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, _ = SearchService.search(q="NAKATO")
    assert total == 1


def test_name_no_match(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, field = SearchService.search(q="zzz")
    assert field == "name"
    assert total == 0


# ---------------------------------------------------------------------------
# NIN
# ---------------------------------------------------------------------------


def test_nin_exact(db_session, tb):
    nin = "CM1234567890AB"
    _add(tb, "Jane", "Nakato", "0772123456", nin=nin)

    rows, total, field = SearchService.search(q=nin)
    assert field == "nin"
    assert total == 1


def test_nin_lowercase_normalizes(db_session, tb):
    nin = "CM1234567890AB"
    _add(tb, "Jane", "Nakato", "0772123456", nin=nin)

    rows, total, field = SearchService.search(q=nin.lower())
    assert field == "nin"
    assert total == 1


def test_nin_no_match(db_session, tb):
    _add(
        tb,
        "Jane",
        "Nakato",
        "0772123456",
        nin="CM1234567890AB",
    )

    rows, total, field = SearchService.search(q="CF9999999999XX")
    assert field == "nin"
    assert total == 0


# ---------------------------------------------------------------------------
# Phone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "form",
    [
        "0772123456",
        "+256772123456",
        "256772123456",
        "772123456",
        "+256 772 123 456",
    ],
)
def test_phone_matches_canonical_forms(db_session, tb, form):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, field = SearchService.search(q=form)
    assert field == "phone", f"{form!r} -> {field!r}"
    assert total == 1, f"{form!r} matched {total} rows"


def test_phone_no_match(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, field = SearchService.search(q="0772999999")
    assert field == "phone"
    assert total == 0


# ---------------------------------------------------------------------------
# Member number
# ---------------------------------------------------------------------------


def test_member_no_prefix(db_session, tb):
    m = _add(tb, "Jane", "Nakato", "0772123456")

    prefix = m.member_no[:9]  # "MBR-2026-"
    rows, total, field = SearchService.search(q=prefix)
    assert field == "member_no"
    assert total == 1


def test_member_no_full(db_session, tb):
    m = _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, field = SearchService.search(q=m.member_no)
    assert field == "member_no"
    assert total == 1


# ---------------------------------------------------------------------------
# Status filter composes with search
# ---------------------------------------------------------------------------


def test_status_filter_alone(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")
    _add(tb, "John", "Okello", "0772333444")

    _, total_all, _ = SearchService.search(q="")
    assert total_all == 2

    _, total_active, _ = SearchService.search(
        q="",
        status="active",
    )
    assert total_active == 0


def test_status_filter_with_name(db_session, tb):
    _add(tb, "Jane", "Nakato", "0772123456")

    rows, total, _ = SearchService.search(
        q="naka",
        status="draft",
    )
    assert total == 1

    rows, total, _ = SearchService.search(
        q="naka",
        status="active",
    )
    assert total == 0


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------


def test_pagination(db_session, tb):
    for i in range(5):
        _add(tb, f"Member{i}", "Test", f"07721000{i:02d}")

    rows, total, _ = SearchService.search(q="", page=1, per_page=2)
    assert total == 5
    assert len(rows) == 2

    rows, total, _ = SearchService.search(q="", page=3, per_page=2)
    assert total == 5
    assert len(rows) == 1

    rows, total, _ = SearchService.search(q="", page=99, per_page=2)
    assert total == 5
    assert len(rows) == 0


# ---------------------------------------------------------------------------
# RLS isolation is preserved
# ---------------------------------------------------------------------------


def test_search_is_tenant_scoped(app, tenant, tb, db_session):
    """Searching must never see another tenant's members."""
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    _add(tb, "Jane", "Nakato", "0772123456")

    with app.app_context():
        other, _admin = ProvisioningService.create(
            slug="other-search",
            name="Other SACCO",
            edition="sacco",
            admin_email="admin@other-search.ug",
            admin_password="strong-password-1",
        )
        other_id = other.id

    # Create a member under the other tenant.
    with app.app_context():
        t = db.session.get(Tenant, other_id)
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=other_id,
                code="HQ",
                name="HQ",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        MemberService.create(
            tenant_id=other_id,
            actor_id=None,
            data={
                "first_name": "Solo",
                "last_name": "Person",
                "date_of_birth": date(1990, 1, 1),
                "gender": "male",
                "phone": "0788888888",
                "branch_id": b.id,
            },
        )

    # Back under the original tenant, search for the other's name.
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        rows, total, _ = SearchService.search(q="person")
        assert total == 0

        rows, total, _ = SearchService.search(q="0788888888")
        assert total == 0
