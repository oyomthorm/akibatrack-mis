"""
Signup wizard integration tests.

Runs against the test Postgres. Uses a unique slug per test to avoid
cross-test collisions in the (platform-scoped) tenant_signups table.

Because `TestConfig.SIGNUP_REQUIRE_EMAIL_VERIFICATION = False`, the
wizard provisions tenants immediately — no `TenantSignup` row is
created in this mode. The test tolerates both provisioning paths
(immediate and verified).
"""

import uuid

from app.platform.tenants.models import Tenant
from app.tenants.identity.models import User
from app.tenants.onboarding.models import TenantSignup


def _slug(prefix="signup"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_landing_renders(client):
    r = client.get("/signup/")
    assert r.status_code == 200
    assert b"Create your" in r.data


def test_step1_get(client):
    r = client.get("/signup/start")
    assert r.status_code == 200
    assert b"Tell us about your SACCO" in r.data


def test_step1_post_advances(client, app):
    slug = _slug("s1")
    r = client.post(
        "/signup/start",
        data={
            "name": "Test SACCO",
            "slug": slug,
            "edition": "sacco",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302
    assert "/signup/admin" in r.headers["Location"]


def test_step1_rejects_bad_slug(client):
    r = client.post(
        "/signup/start",
        data={
            "name": "Test SACCO",
            "slug": "NO CAPS",
            "edition": "sacco",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    body = r.data.lower()
    assert b"lowercase" in body or b"3-40" in body or b"hyphens" in body


def test_step2_requires_step1(client):
    r = client.get("/signup/admin", follow_redirects=True)
    # Redirected back to step 1 by the wizard guard
    assert b"Tell us about your SACCO" in r.data


def test_full_wizard_provisions_tenant(client, app):
    slug = _slug("full")
    email = f"admin@{slug}.ug"
    password = "StrongPass123!"

    # ---- Step 1: organisation ----
    r = client.post(
        "/signup/start",
        data={
            "name": "Full Flow SACCO",
            "slug": slug,
            "edition": "sacco",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, "step 1 should redirect to /signup/admin"

    # ---- Step 2: admin ----
    r = client.post(
        "/signup/admin",
        data={
            "admin_full_name": "Jane Admin",
            "admin_email": email,
            "password": password,
            "password_confirm": password,
            "accept_terms": "y",
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, "step 2 should redirect to /signup/confirm"
    assert "/signup/confirm" in r.headers["Location"]

    # ---- Step 3: review + create ----
    r = client.post(
        "/signup/confirm",
        data={
            "plan_code": "free",
            "password": password,
        },
        follow_redirects=False,
    )
    assert r.status_code == 302, "step 3 should redirect to /signup/done or /signup/verify-sent"
    assert "/signup/done" in r.headers["Location"] or "/signup/verify-sent" in r.headers["Location"]

    # ---- Verify the tenant was provisioned ----
    with app.app_context():
        tenant = Tenant.query.filter_by(slug=slug).first()
        assert tenant is not None, "tenant was not provisioned"
        assert tenant.name == "Full Flow SACCO"
        assert tenant.status == "trial"

        admin = User.query.filter_by(tenant_id=tenant.id, username="admin").first()
        assert admin is not None, "admin user was not created"
        assert admin.email == email

        # In the verified path, a TenantSignup row exists and is
        # marked provisioned. In the immediate path (dev/test), no
        # row is created. Both are correct — only assert on the row
        # if it exists.
        signup = TenantSignup.query.filter_by(slug=slug, admin_email=email).first()
        if signup is not None:
            assert signup.status == "provisioned"
            assert signup.tenant_id == tenant.id
