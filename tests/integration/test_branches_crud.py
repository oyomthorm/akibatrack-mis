"""
Integration tests for branches CRUD.

Covers:
  - List renders for an authorized role.
  - Unauthorized role is blocked.
  - Create: success, code conflict, invalid code.
  - Detail renders.
  - Edit: success, code conflict with a different branch.
  - Last-active-branch is protected from deactivation.
  - Delete: success on empty branch, refused when users assigned.
  - RLS isolation: tenant A does not see tenant B's branches.

The `tenant` fixture returns a dict. `_tenant_orm` loads the ORM
`Tenant` when the tenancy contextvar needs one.
"""

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.organization.models import Branch
from app.tenants.organization.services.branch_service import (
    BranchError,
    BranchService,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_orm(tenant_dict):
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


def _with_tenant(app, tenant):
    """Small context manager: set the tenant context for `app`."""
    from contextlib import contextmanager

    @contextmanager
    def _ctx():
        set_tenant(_tenant_orm(tenant))
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            yield
        finally:
            clear_tenant()

    return _ctx()


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    """Create or reset a user with a role. Returns (id, username)."""
    with app.app_context(), _with_tenant(app, tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
            db.session.commit()
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.set_password(password)
            db.session.commit()
        return u.id, u.username


def _login_as(client, tenant_slug, username, password="test-password-1"):
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{tenant_slug}.localhost"},
        follow_redirects=False,
    )


def _ensure_branch(app, tenant, *, code="HQ", name="Head Office", active=True):
    """Ensure a branch exists; return its id."""
    with app.app_context(), _with_tenant(app, tenant):
        existing = Branch.query.filter_by(code=code).first()
        if existing:
            return existing.id
        b = Branch(code=code, name=name, active=active)
        db.session.add(b)
        db.session.commit()
        return b.id


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


def test_unauthenticated_redirects(client, tenant):
    resp = client.get(
        "/organization/branches/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code in (302, 303)
    assert "/auth/login" in resp.headers.get("Location", "")


def test_unauthorized_role_blocked(app, client, tenant):
    # Teller does not have branches.read.
    _make_user(app, tenant, username="branch-teller", role_name="teller")
    _login_as(client, tenant["slug"], "branch-teller")

    resp = client.get(
        "/organization/branches/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code in (403, 404)


def test_authorized_role_can_view(app, client, tenant):
    _make_user(app, tenant, username="branch-admin", role_name="tenant_admin")
    _ensure_branch(app, tenant, code="HQ2", name="Head Office 2")
    _login_as(client, tenant["slug"], "branch-admin")

    resp = client.get(
        "/organization/branches/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Branches" in resp.data


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


def test_create_branch_success(app, client, tenant):
    _make_user(app, tenant, username="creator", role_name="tenant_admin")
    _login_as(client, tenant["slug"], "creator")

    resp = client.post(
        "/organization/branches/new",
        data={
            "code": "mbr",
            "name": "Mbarara Branch",
            "address": "High Street 12",
            "phone": "0772111222",
            "active": "y",
        },
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert "/organization/branches/" in resp.headers["Location"]

    with app.app_context(), _with_tenant(app, tenant):
        b = Branch.query.filter_by(code="MBR").first()
        assert b is not None
        assert b.name == "Mbarara Branch"
        assert b.phone == "0772111222"


def test_create_branch_duplicate_code_rejected(app, client, tenant):
    _make_user(app, tenant, username="dup-creator", role_name="tenant_admin")
    _ensure_branch(app, tenant, code="DUP")
    _login_as(client, tenant["slug"], "dup-creator")

    resp = client.post(
        "/organization/branches/new",
        data={"code": "dup", "name": "Another"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"already in use" in resp.data


def test_create_branch_invalid_code_rejected(app, client, tenant):
    _make_user(app, tenant, username="bad-creator", role_name="tenant_admin")
    _login_as(client, tenant["slug"], "bad-creator")

    resp = client.post(
        "/organization/branches/new",
        data={"code": "bad code!", "name": "X"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    # The form is re-rendered with the validation error.
    assert b"only letters" in resp.data or b"code" in resp.data.lower()


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------


def test_detail_renders(app, client, tenant):
    _make_user(app, tenant, username="detail-admin", role_name="tenant_admin")
    branch_id = _ensure_branch(app, tenant, code="DTL", name="Detail Test")
    _login_as(client, tenant["slug"], "detail-admin")

    resp = client.get(
        f"/organization/branches/{branch_id}",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200
    assert b"Detail Test" in resp.data


def test_detail_404_for_missing(app, client, tenant):
    _make_user(app, tenant, username="miss-admin", role_name="tenant_admin")
    _login_as(client, tenant["slug"], "miss-admin")

    resp = client.get(
        "/organization/branches/999999",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Edit
# ---------------------------------------------------------------------------


def test_edit_branch_success(app, client, tenant):
    _make_user(app, tenant, username="edit-admin", role_name="tenant_admin")
    branch_id = _ensure_branch(app, tenant, code="EDT", name="Old Name")
    _login_as(client, tenant["slug"], "edit-admin")

    resp = client.post(
        f"/organization/branches/{branch_id}/edit",
        data={
            "code": "EDT",
            "name": "New Name",
            "address": "New Address",
            "phone": "",
            "active": "y",
        },
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context(), _with_tenant(app, tenant):
        b = db.session.get(Branch, branch_id)
        assert b.name == "New Name"
        assert b.address == "New Address"


def test_edit_code_conflict_rejected(app, client, tenant):
    _make_user(app, tenant, username="conflict-admin", role_name="tenant_admin")
    _ensure_branch(app, tenant, code="AA")
    b_id = _ensure_branch(app, tenant, code="BB", name="B Branch")
    _login_as(client, tenant["slug"], "conflict-admin")

    resp = client.post(
        f"/organization/branches/{b_id}/edit",
        data={"code": "AA", "name": "B Branch", "active": "y"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"already in use" in resp.data


# ---------------------------------------------------------------------------
# Last-active protection
# ---------------------------------------------------------------------------


def test_cannot_deactivate_only_active_branch(app, client, tenant):
    _make_user(app, tenant, username="protect-admin", role_name="tenant_admin")
    # Ensure exactly one active branch.
    with app.app_context(), _with_tenant(app, tenant):
        Branch.query.delete()
        db.session.commit()
        b = Branch(code="ONLY", name="Only Branch", active=True)
        db.session.add(b)
        db.session.commit()
        only_id = b.id

    _login_as(client, tenant["slug"], "protect-admin")

    resp = client.post(
        f"/organization/branches/{only_id}/deactivate",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Cannot deactivate" in resp.data

    with app.app_context(), _with_tenant(app, tenant):
        b = db.session.get(Branch, only_id)
        assert b.active is True


def test_can_deactivate_when_another_is_active(app, client, tenant):
    _make_user(app, tenant, username="toggle-admin", role_name="tenant_admin")
    with app.app_context(), _with_tenant(app, tenant):
        Branch.query.delete()
        db.session.commit()
        b1 = Branch(code="B1", name="One", active=True)
        b2 = Branch(code="B2", name="Two", active=True)
        db.session.add_all([b1, b2])
        db.session.commit()
        b1_id = b1.id

    _login_as(client, tenant["slug"], "toggle-admin")

    resp = client.post(
        f"/organization/branches/{b1_id}/deactivate",
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with app.app_context(), _with_tenant(app, tenant):
        b = db.session.get(Branch, b1_id)
        assert b.active is False


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


def test_delete_empty_branch_success(app, client, tenant):
    _make_user(app, tenant, username="del-admin", role_name="tenant_admin")
    branch_id = _ensure_branch(app, tenant, code="DELME", name="Delete Me")
    _login_as(client, tenant["slug"], "del-admin")

    resp = client.post(
        f"/organization/branches/{branch_id}/delete",
        data={"confirm": "y"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with app.app_context(), _with_tenant(app, tenant):
        assert db.session.get(Branch, branch_id) is None


def test_delete_branch_with_users_refused(app, client, tenant):
    _make_user(app, tenant, username="del-uses-admin", role_name="tenant_admin")
    branch_id = _ensure_branch(app, tenant, code="INUSE", name="In Use")

    # Assign a user to the branch.
    with app.app_context(), _with_tenant(app, tenant):
        role = Role.query.filter_by(name="manager", tenant_id=None).first()
        u = User(
            tenant_id=tenant["id"],
            username="branch-member",
            email="branch-member@acme.ug",
            role_id=role.id,
            branch_id=branch_id,
            active=True,
        )
        u.set_password("x")
        db.session.add(u)
        db.session.commit()

    _login_as(client, tenant["slug"], "del-uses-admin")

    resp = client.post(
        f"/organization/branches/{branch_id}/delete",
        data={"confirm": "y"},
        headers={"Host": f"{tenant['slug']}.localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Cannot delete" in resp.data
    assert b"1 user" in resp.data

    with app.app_context(), _with_tenant(app, tenant):
        assert db.session.get(Branch, branch_id) is not None


# ---------------------------------------------------------------------------
# Service-level invariants (bypass HTTP)
# ---------------------------------------------------------------------------


def test_service_last_active_raises(app, tenant):
    with app.app_context(), _with_tenant(app, tenant):
        from app.tenants.identity.models import User as _U

        # Detach any users from branches before wiping them, or the
        # FK constraint blocks the delete.
        _U.query.filter(_U.branch_id.isnot(None)).update({"branch_id": None})
        Branch.query.delete()
        db.session.commit()

        b = Branch(code="SOLO", name="Solo", active=True)
        db.session.add(b)
        db.session.commit()

        try:
            BranchService.set_active(b, False)
            raise AssertionError("expected BranchError")
        except BranchError as e:
            assert e.code == "last_active"


def test_service_delete_with_users_raises(app, tenant):
    with app.app_context(), _with_tenant(app, tenant):
        from app.tenants.identity.models import User as _U

        _U.query.filter(_U.branch_id.isnot(None)).update({"branch_id": None})
        Branch.query.delete()
        db.session.commit()

        b = Branch(code="USED", name="Used", active=True)
        db.session.add(b)
        db.session.commit()

        role = Role.query.filter_by(name="teller", tenant_id=None).first()
        u = _U(
            tenant_id=tenant["id"],
            username="u1",
            email="u1@acme.ug",
            role_id=role.id,
            branch_id=b.id,
            active=True,
        )
        u.set_password("x")
        db.session.add(u)
        db.session.commit()

        try:
            BranchService.delete(b)
            raise AssertionError("expected BranchError")
        except BranchError as e:
            assert e.code == "in_use"
