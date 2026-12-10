"""HTTP test for root `/` redirecting group-edition users to /group/.

Mirrors login-time redirect in identity.routes.login. Uses the acme
SACCO tenant (edition is a column, RLS is by tenant_id) with a
group_chair user on it — same approach as test_group_full_cycle.py.
"""

from app.extensions import db


def _make_group_user_on_acme(app, tenant, role_name="group_chair"):
    """Add a group_* user to the acme tenant. Returns plain dict."""
    from sqlalchemy import text

    from app.core.tenancy.context import set_tenant
    from app.platform.tenants.models import Tenant
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        assert role is not None, f"role {role_name!r} not seeded"

        u = User.query.filter_by(
            tenant_id=tenant["id"],
            username="group_probe",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="group_probe",
                email="group_probe@acme.ug",
                role_id=role.id,
                active=True,
            )
            db.session.add(u)
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
        u.set_password("strong-password-1")
        db.session.commit()
        return {"id": u.id, "username": u.username, "password": "strong-password-1"}


def test_group_user_root_redirects_to_group_dashboard(app, tenant):
    app.config["WTF_CSRF_ENABLED"] = False
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
    user = _make_group_user_on_acme(app, tenant, "group_chair")

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": user["username"], "password": user["password"]},
        headers={"Host": host},
    )
    assert login.status_code in (
        302,
        303,
    ), f"login failed: {login.status_code} {login.headers.get('Location')!r}"

    resp = client.get("/", headers={"Host": host})
    assert (
        resp.status_code == 302
    ), f"expected 302, got {resp.status_code}. Body: {resp.data[:300]!r}"
    loc = resp.headers.get("Location", "")
    assert "/group/" in loc, f"expected /group/ redirect, got {loc!r}"


def test_sacco_user_root_still_renders_dashboard(app, tenant, seed_user):
    """Regression guard: SACCO path must still render, not redirect."""
    app.config["WTF_CSRF_ENABLED"] = False
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": seed_user["username"], "password": seed_user["password"]},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303)

    resp = client.get("/", headers={"Host": host})
    assert (
        resp.status_code == 200
    ), f"expected 200, got {resp.status_code}. Body: {resp.data[:300]!r}"
