"""Integration tests for Members CRUD (Phase 2 Part 2).

Covers: list, create, detail, edit, RLS isolation, permission gating,
member numbering, duplicate NIN detection, PII display rules.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User
from app.tenants.members.models import Member


@pytest.fixture(autouse=True)
def _clean_members(app):
    """Wipe the four member tables before and after each test.

    The session-scoped ``app`` fixture rebuilds the schema once per
    session. Without this, rows accumulate across tests in this file,
    and any test that asserts on an absolute count sees the sum of
    everything every prior test created.
    """

    def _wipe():
        from app.core.tenancy.context import (
            clear_all,
            set_platform_admin,
        )

        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            from app.tenants.members.models import (
                Beneficiary,
                Member,
                MemberDocument,
                NextOfKin,
            )

            # Order matters only if FKs had no CASCADE. They do, but
            # deleting children first keeps intent explicit.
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sacco_client(app, tenant, seed_user):
    """A logged-in test client for ``tenant`` as ``seed_user``.

    Returns ``(client, host)``. Uses a single client so the session
    cookie persists across requests (the ``tenant_client`` fixture
    does not — it creates a new client per call).
    """
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), f"login failed: {resp.status_code}"
    return client, host


def _make_branch(app, tenant):
    """Ensure the tenant has at least one active branch; return its id."""
    from app.tenants.organization.models import Branch

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        from app.core.tenancy.context import set_tenant

        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).order_by(Branch.id).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="Headquarters",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        return b.id


def _member_form_data(**overrides):
    data = {
        "first_name": "Jane",
        "middle_name": "",
        "last_name": "Nakato",
        "date_of_birth": "1992-05-14",
        "gender": "female",
        "phone": "0772123456",
        "email": "jane@example.ug",
        "address": "Kampala",
        "nin": "",
        "submit": "Save",
    }
    data.update(overrides)
    return data


def _fetch_members(app, tenant):
    """Return all Member rows for the tenant, as plain dicts."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        from app.core.tenancy.context import set_tenant

        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        rows = Member.query.filter(Member.deleted_at.is_(None)).all()
        return [{"id": m.id, "member_no": m.member_no, "name": m.full_name} for m in rows]


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


def test_list_requires_login(client, tenant, app):
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    resp = client.get("/members/", headers={"Host": host})
    # Unauthenticated: redirect to login (or 404 if tenant resolution
    # aborts first). Either is acceptable; the test asserts we do not
    # see a member list.
    assert resp.status_code in (302, 303, 404)


def test_list_renders_empty(sacco_client):
    client, host = sacco_client
    resp = client.get("/members/", headers={"Host": host})
    assert resp.status_code == 200
    assert b"No members yet" in resp.data


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_member_succeeds(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client

    resp = client.post(
        "/members/new",
        data=_member_form_data(),
        headers={"Host": host},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    rows = _fetch_members(app, tenant)
    assert len(rows) == 1
    assert rows[0]["name"] == "Jane Nakato"


def test_create_assigns_member_number(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client

    client.post(
        "/members/new",
        data=_member_form_data(),
        headers={"Host": host},
        follow_redirects=False,
    )

    rows = _fetch_members(app, tenant)
    assert len(rows) == 1
    assert rows[0]["member_no"].startswith("MBR-")
    assert rows[0]["member_no"].endswith("000001")


def test_second_member_gets_sequential_number(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client

    client.post(
        "/members/new",
        data=_member_form_data(first_name="One", phone="0772111111"),
        headers={"Host": host},
    )
    client.post(
        "/members/new",
        data=_member_form_data(
            first_name="Two",
            phone="0772222222",
        ),
        headers={"Host": host},
    )

    rows = sorted(_fetch_members(app, tenant), key=lambda r: r["member_no"])
    assert len(rows) == 2
    assert rows[0]["member_no"].endswith("000001")
    assert rows[1]["member_no"].endswith("000002")


def test_create_rejects_invalid_nin(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client

    resp = client.post(
        "/members/new",
        data=_member_form_data(nin="XX1234567890AB"),
        headers={"Host": host},
        follow_redirects=False,
    )
    # Validation error → 200 with the form re-rendered.
    assert resp.status_code == 200

    rows = _fetch_members(app, tenant)
    assert len(rows) == 0


def test_create_rejects_duplicate_nin(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client

    nin = "CM1234567890AB"
    client.post(
        "/members/new",
        data=_member_form_data(
            first_name="A",
            phone="0772111111",
            nin=nin,
        ),
        headers={"Host": host},
    )
    resp = client.post(
        "/members/new",
        data=_member_form_data(
            first_name="B",
            phone="0772222222",
            nin=nin,
        ),
        headers={"Host": host},
        follow_redirects=False,
    )
    # Second create fails: 200 (form re-rendered with flash).
    assert resp.status_code == 200
    rows = _fetch_members(app, tenant)
    assert len(rows) == 1


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------


def test_detail_renders_member(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client
    client.post(
        "/members/new",
        data=_member_form_data(),
        headers={"Host": host},
    )

    rows = _fetch_members(app, tenant)
    member_id = rows[0]["id"]

    resp = client.get(
        f"/members/{member_id}",
        headers={"Host": host},
    )
    assert resp.status_code == 200
    assert b"Jane" in resp.data
    assert b"MRB" not in resp.data  # sanity
    assert rows[0]["member_no"].encode() in resp.data


def test_detail_shows_unmasked_pii_for_manager(
    sacco_client,
    app,
    tenant,
):
    """`seed_user` is a manager, which holds `members.pii.read`.
    A full NIN and phone should be visible."""
    _make_branch(app, tenant)
    client, host = sacco_client
    nin = "CM1234567890AB"
    client.post(
        "/members/new",
        data=_member_form_data(nin=nin, phone="0772123456"),
        headers={"Host": host},
    )

    rows = _fetch_members(app, tenant)
    resp = client.get(
        f"/members/{rows[0]['id']}",
        headers={"Host": host},
    )
    assert resp.status_code == 200
    assert nin.encode() in resp.data
    assert b"+256772123456" in resp.data


def test_detail_404_for_unknown_member(sacco_client):
    client, host = sacco_client
    resp = client.get("/members/999999", headers={"Host": host})
    assert resp.status_code == 404


def test_user_has_permission_delegates_to_has_permission(monkeypatch):
    """[103] regression: `_user_has_permission` must not over-match
    `*.read` on multi-segment permissions. The pre-fix helper used
    `endswith(".<action>")`, which granted auditor `members.pii.read`
    because the string ends with ".read". Post-fix it delegates to
    `has_permission`, which splits on the first dot so `*.read`
    applies only to single-segment resources."""
    from app.tenants.members import routes as members_routes

    class _FakeRole:
        def __init__(self, name):
            self.name = name

    class _FakeUser:
        def __init__(self, role_name):
            self.is_authenticated = True
            self.role = _FakeRole(role_name)

    for role_name, expected in [
        ("auditor", False),
        ("teller", False),
        ("loan_officer", False),
        ("manager", True),
        ("tenant_admin", True),
        ("accountant", True),
    ]:
        monkeypatch.setattr(members_routes, "current_user", _FakeUser(role_name))
        assert (
            members_routes._user_has_permission("members.pii.read") is expected
        ), f"{role_name} expected members.pii.read == {expected}"


# ---------------------------------------------------------------------------
# Edit
# ---------------------------------------------------------------------------


def test_edit_updates_fields(sacco_client, app, tenant):
    _make_branch(app, tenant)
    client, host = sacco_client
    client.post(
        "/members/new",
        data=_member_form_data(),
        headers={"Host": host},
    )
    rows = _fetch_members(app, tenant)
    member_id = rows[0]["id"]

    resp = client.post(
        f"/members/{member_id}/edit",
        data=_member_form_data(
            first_name="Janet",
            last_name="Nakato",
            address="Entebbe",
        ),
        headers={"Host": host},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    rows = _fetch_members(app, tenant)
    assert rows[0]["name"] == "Janet Nakato"


# ---------------------------------------------------------------------------
# RLS isolation
# ---------------------------------------------------------------------------


def test_cross_tenant_isolation(app, tenant, seed_user):
    """A member created for one tenant is invisible from another.

    Creates tenant B, inserts a member there, and verifies that a
    query under tenant A's context returns zero rows.
    """
    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        b, _admin = ProvisioningService.create(
            slug="other-sacco",
            name="Other SACCO",
            edition="sacco",
            admin_email="admin@other.ug",
            admin_password="strong-password-1",
        )
        b_id = b.id

        # Insert a member under tenant B.
        t_b = db.session.get(Tenant, b_id)
        set_tenant(t_b)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {b_id}"))
        from app.tenants.members.services.member_service import (
            MemberService,
        )
        from app.tenants.organization.models import Branch

        branch = Branch.query.filter(Branch.active.is_(True)).first()
        if branch is None:
            branch = Branch(
                tenant_id=b_id,
                code="HQ",
                name="HQ",
                active=True,
            )
            db.session.add(branch)
            db.session.flush()

        MemberService.create(
            tenant_id=b_id,
            actor_id=None,
            data={
                "first_name": "Solo",
                "last_name": "Person",
                "phone": "0788888888",
                "date_of_birth": __import__("datetime").date(1990, 1, 1),
                "gender": "male",
                "branch_id": branch.id,
            },
        )
        db.session.commit()

        # Now switch to tenant A and query.
        t_a = db.session.get(Tenant, tenant["id"])
        set_tenant(t_a)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        visible = Member.query.all()
        assert visible == [], "Tenant A must not see Tenant B's members"


# ---------------------------------------------------------------------------
# Numbering helper (unit-ish)
# ---------------------------------------------------------------------------


def test_member_number_format_validates(app):
    from app.tenants.members.services.member_number_service import (
        MemberNumberService,
    )

    with app.app_context():
        assert MemberNumberService.validate("MBR-2026-000001")
        assert MemberNumberService.validate("mbr-2026-000001") is True
        assert MemberNumberService.validate("MBR-2026-00000") is False
        assert MemberNumberService.validate("XYZ-2026-000001") is False
        assert MemberNumberService.validate("") is False
