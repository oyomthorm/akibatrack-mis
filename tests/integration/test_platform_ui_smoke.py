"""Platform console smoke tests.

Two guards unit and integration tests cannot provide on their own:

1. A route missing @require_permission returns 200 to a tenant admin.
   The tenant-admin 403 sweep catches it.
2. A route that flushes without committing looks like success — the
   POST redirects 302, the follow-up GET 404s. The POST sweep catches
   it (initially empty; populate as routes are exercised).

Fixtures `platform_admin_client` and `platform_admin_user` live in
app/conftest.py so this file can share them with
test_platform_admin.py.

The GET list is deliberately limited to routes with no setup
requirement. Detail routes (/platform/admin/tenants/<id>,
/platform/plans/<id>, etc.) need a real target; they are covered in
test_platform_admin.py and by future POST-sweep tests here.
"""

import pytest

# GET routes reachable with no per-route setup.
# Platform admin → 200. Tenant admin → 403. Anonymous → 302 to login.
PLATFORM_GET_ROUTES = [
    "/platform/admin/",
    "/platform/admin/tenants/",
    "/platform/admin/users/",
    "/platform/admin/users/new",
    "/platform/billing/",
    "/platform/plans/",
    "/platform/plans/new",
    "/platform/tenants/",
    "/platform/tenants/new",
]


@pytest.mark.parametrize("path", PLATFORM_GET_ROUTES)
def test_platform_admin_gets_200(platform_admin_client, path):
    resp = platform_admin_client.get(path, headers={"Host": "localhost"})
    assert resp.status_code == 200, f"{path} returned {resp.status_code} for platform admin"


@pytest.mark.parametrize("path", PLATFORM_GET_ROUTES)
def test_tenant_admin_gets_403(http_client, path):
    """A route missing @require_permission returns 200 here."""
    resp = http_client.get(path)
    assert resp.status_code == 403, (
        f"{path} returned {resp.status_code} for tenant admin — "
        f"a route missing its permission decorator returns 200, "
        f"a route redirecting to login would suggest the guard is in "
        f"the wrong place."
    )


@pytest.mark.parametrize("path", PLATFORM_GET_ROUTES)
def test_anonymous_redirects_to_login(client, path):
    resp = client.get(path, headers={"Host": "localhost"})
    assert resp.status_code in (302, 303), f"{path} returned {resp.status_code} for anonymous user"
    location = resp.headers.get("Location", "")
    assert "/auth/login" in location, f"{path} redirected to {location!r}, not the login page"


# POST routes require per-route form fields. Add entries as they are
# exercised. Empty is intentional: the GET sweep already catches the
# missing-decorator class, which is the higher-frequency bug.
PLATFORM_POST_ROUTES: list[tuple[str, dict, str]] = [
    # (
    #     "/platform/admin/users/new",
    #     {"full_name": "Test", "username": "u-...",
    #      "email": "u@x", "password": "…", "password_confirm": "…",
    #      "active": "y"},
    #     "/platform/admin/users/",
    # ),
]


@pytest.mark.parametrize("path,form,follow", PLATFORM_POST_ROUTES)
def test_platform_post_commits(platform_admin_client, path, form, follow):
    resp = platform_admin_client.post(
        path,
        data=form,
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]
    page = platform_admin_client.get(follow, headers={"Host": "localhost"})
    assert page.status_code == 200
