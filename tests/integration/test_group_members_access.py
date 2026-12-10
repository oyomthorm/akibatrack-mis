"""Reproducer: group officers cannot access /members/ (bug report).

Root cause:
- base.html:539 gates the group nav "Members" section on `member.read`
  (singular), which group officers have. The link is visible.
- Clicking goes to /members/, whose route decorator requires
  MEMBERS_READ = "members.read" (plural, app/tenants/members/permissions.py:9).
- Group officers lack the plural form. require_permission aborts 403
  (shown as "not found" to the user).

Fix: add "members.read" to each group officer role in ROLE_PERMISSIONS
alongside "member.read". Additive, not replacing: "member.read" is the
self-service permission (read own record), "members.read" is the staff
permission (read the members list). Routes on the members blueprint use
the plural form; officers need both.

Three tests, one per officer role. Each provisions a fresh group tenant
(uuid slug, no cleanup - 'tenants' is not in the central wipe), creates
one officer user, logs in, and asserts GET /members/ returns 200.
"""

import uuid

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import ProvisioningService


def _provision_group_tenant(app, tag):
    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=f"grp-mem-{tag}",
            name=f"Group Members Test {tag}",
            edition="group",
            admin_email=f"admin-grp-mem-{tag}@test.ug",
            admin_password="strong-password-1",
        )
        return {"id": tenant.id, "slug": tenant.slug}


def _make_officer(app, tenant_id, role_name, tag):
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant_id)
        set_tenant(t)
        try:
            role = Role.query.filter_by(name=role_name, tenant_id=None).first()
            assert role is not None, f"role {role_name!r} not seeded"
            u = User(
                tenant_id=tenant_id,
                username=f"{role_name}_{tag}",
                email=f"{role_name}_{tag}@test.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("strong-password-1")
            db.session.add(u)
            db.session.commit()
            return u.username
        finally:
            clear_tenant()


def _login(app, slug, username):
    app.config["WTF_CSRF_ENABLED"] = False
    host = f"{slug}.{app.config['BASE_DOMAIN']}"
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={"username": username, "password": "strong-password-1"},
        headers={"Host": host},
    )
    assert resp.status_code in (
        302,
        303,
    ), f"login failed: {resp.status_code} {resp.headers.get('Location')!r}"
    return client, host


def _assert_can_access_members(app, role_name):
    tag = uuid.uuid4().hex[:8]
    tenant = _provision_group_tenant(app, tag)
    username = _make_officer(app, tenant["id"], role_name, tag)
    client, host = _login(app, tenant["slug"], username)
    resp = client.get("/members/", headers={"Host": host})
    assert resp.status_code == 200, (
        f"role={role_name!r} GET /members/ returned {resp.status_code}, "
        f"expected 200. Group officer lacks members.read (plural); "
        f"route guard aborts. Body: {resp.data[:400]!r}"
    )


def test_group_chair_can_access_members_list(app):
    _assert_can_access_members(app, "group_chair")


def test_group_secretary_can_access_members_list(app):
    _assert_can_access_members(app, "group_secretary")


def test_group_treasurer_can_access_members_list(app):
    _assert_can_access_members(app, "group_treasurer")
