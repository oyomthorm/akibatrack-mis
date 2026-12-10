"""Login flow tests.

The `tenant` fixture returns a dict of primitives. The ORM `Tenant` is
loaded via the small `_tenant_orm()` helper.
"""

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db


def _tenant_orm(tenant_dict):
    """Load the ORM Tenant object for use with `set_tenant()`."""
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


def _ensure_test_user(tenant):
    """Ensure a manager user exists for the tenant. Idempotent."""
    from app.tenants.identity.models import Role, User

    set_tenant(_tenant_orm(tenant))
    db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
    try:
        existing = User.query.filter_by(tenant_id=tenant["id"], username="tester").first()
        if existing:
            return "tester", "strong-password-1"

        role = Role.query.filter_by(name="manager", tenant_id=None).first()
        u = User(
            tenant_id=tenant["id"],
            username="tester",
            email="tester@acme.ug",
            role_id=role.id,
            active=True,
        )
        u.set_password("strong-password-1")
        db.session.add(u)
        db.session.commit()
        return "tester", "strong-password-1"
    finally:
        clear_tenant()


def test_login_page_requires_tenant(client):
    r = client.get("/auth/login")
    assert r.status_code == 200


def test_login_success(tenant_client, tenant):
    username, password = _ensure_test_user(tenant)
    r = tenant_client.post(
        "/auth/login",
        data={
            "username": username,
            "password": password,
        },
        follow_redirects=True,
    )
    assert r.status_code == 200


def test_login_failure(tenant_client, tenant):
    username, _ = _ensure_test_user(tenant)
    r = tenant_client.post(
        "/auth/login",
        data={
            "username": username,
            "password": "wrong",
        },
        follow_redirects=True,
    )
    assert b"Invalid credentials" in r.data
