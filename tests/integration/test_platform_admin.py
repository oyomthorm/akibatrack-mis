"""
Integration tests for the platform admin console.

Fixture strategy (see app/conftest.py header for the full rationale):
    - No fixture holds an app context across its yield.
    - `tenant` and `seed_user` return dicts of primitives.
    - Tests open their own app context (via `_platform_admin_context`
      or via `with app.app_context():`) when they need direct ORM
      access.
    - `platform_admin_client` logs in without holding a context.

The autouse `_cleanup_impersonation` fixture runs before and after
every test in this file, ending any active impersonation session.

Note: app/conftest.py also defines `platform_admin_user` and
`platform_admin_client`. The local definitions below shadow them for
tests in this file; both must stay behaviourally identical. When the
two are merged, delete the local pair.
"""

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import text

from app.extensions import db
from app.platform.admin.models import ImpersonationSession
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User

# ===========================================================================
# Fixtures
# ===========================================================================


def _create_platform_admin(username="padmin", password="padmin-pass-1"):
    """Create (or reset) a platform staff account. Returns a dict."""
    role = Role.query.filter_by(name="platform_admin", tenant_id=None).first()
    assert role is not None, (
        "platform_admin role not seeded. Check "
        "RoleService.ensure_system_roles() and SYSTEM_ROLES in "
        "app/core/security/rbac.py."
    )

    user = User.query.filter_by(username=username, tenant_id=None).first()
    if user is None:
        user = User(
            tenant_id=None,
            username=username,
            email=f"{username}@platform.ug",
            role_id=role.id,
            active=True,
        )
    user.active = True
    user.deleted_at = None
    user.failed_logins = 0
    user.locked_until = None
    user.role_id = role.id
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    return {
        "id": user.id,
        "username": user.username,
        "password": password,
    }


@pytest.fixture
def platform_admin_user(app):
    """A platform_admin user, exposed as a plain dict.

    Does NOT hold an app context.
    """
    with app.app_context():
        return _create_platform_admin()


@pytest.fixture
def platform_admin_client(app, platform_admin_user):
    """A persistent test client logged in as a platform admin.

    Does NOT use `with app.test_client()`, and does NOT hold a context.
    The login POST pushes and pops its own context.
    """
    client = app.test_client()
    resp = client.post(
        "/auth/login",
        data={
            "username": platform_admin_user["username"],
            "password": platform_admin_user["password"],
        },
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), (
        f"platform admin login failed: {resp.status_code} " f"{resp.data[:200]!r}"
    )
    yield client


# ===========================================================================
# Context managers
# ===========================================================================


@contextmanager
def _platform_admin_context(app):
    """Open an app context with the platform-admin RLS flag set.

    Used by tests that need to read tenant-scoped data (audit rows,
    subscriptions, tenants) after a platform-admin request has written
    it. Uses raw SQL for `SET LOCAL`, so no dependency on the
    before_cursor_execute listener having fired yet.
    """
    from app.core.tenancy.context import clear_all, set_platform_admin

    with app.app_context():
        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            yield
        finally:
            clear_all()


# ===========================================================================
# Autouse cleanup
# ===========================================================================


# ===========================================================================
# Autouse cleanup
# ===========================================================================


@pytest.fixture(autouse=True)
def _cleanup_impersonation(app):
    """End any active impersonation session before and after each test.

    The single `_end_all_impersonation_sessions` definition lives in
    the Helpers section at the bottom of this file. It catches its own
    exception — the CHECK constraint on `ended_reason` has historically
    been too narrow to accept a test-only value, and cleanup failure
    must not cascade into every subsequent test's setup.
    """
    _end_all_impersonation_sessions(app)
    yield
    _end_all_impersonation_sessions(app)


def _end_all_impersonation_sessions(app) -> None:
    """Mark every active impersonation session as ended.

    Uses explicit `SET LOCAL` on the same connection as the UPDATE.

    The reason value is 'manual', not 'test_cleanup'. The CHECK
    constraint `ck_impersonation_session_end_reason` on
    `impersonation_sessions` does not (as of migration head
    0027_backfill_bank_gl) include 'test_cleanup'. Widening it is a
    Phase 4 follow-up; until then 'manual' is the safe value — it is
    the same value the manual exit route writes, and it is proven
    allowed by the constraint (test_impersonate_exit_ends_session
    asserts it).

    The try/except is defensive: if the constraint tightens again,
    the cleanup must not fail the test that produced the session.
    """
    from app.core.tenancy.context import clear_all, set_platform_admin

    with app.app_context():
        set_platform_admin(True)
        try:
            with db.engine.begin() as conn:
                conn.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
                conn.execute(
                    text("""
                        UPDATE impersonation_sessions
                        SET ended_at = now(),
                            ended_reason = 'manual'
                        WHERE ended_at IS NULL
                    """)
                )
        except Exception:
            pass
        finally:
            clear_all()


# ===========================================================================
# Access control
# ===========================================================================


def test_unauthenticated_redirects_to_login(client):
    resp = client.get("/platform/admin/")
    assert resp.status_code in (302, 303)
    assert "/auth/login" in resp.headers.get("Location", "")


def test_tenant_admin_cannot_access_console(app, tenant, seed_user):
    username = seed_user["username"]
    tenant_slug = tenant["slug"]

    client = app.test_client()
    client.post(
        "/auth/login",
        data={"username": username, "password": "strong-password-1"},
        headers={"Host": f"{tenant_slug}.localhost"},
        follow_redirects=False,
    )
    resp = client.get(
        "/platform/admin/",
        headers={"Host": f"{tenant_slug}.localhost"},
    )
    assert resp.status_code in (403, 404)


def test_platform_admin_can_view_overview(platform_admin_client):
    resp = platform_admin_client.get("/platform/admin/", headers={"Host": "localhost"})
    assert resp.status_code == 200
    assert b"Platform overview" in resp.data


# ===========================================================================
# Tenants
# ===========================================================================


def test_tenant_list_renders(app, platform_admin_client, tenant):
    slug = tenant["slug"]
    resp = platform_admin_client.get(
        "/platform/admin/tenants/",
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert slug.encode() in resp.data


def test_tenant_list_filters_by_status(platform_admin_client, tenant):
    resp = platform_admin_client.get(
        "/platform/admin/tenants/?status=active",
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200


def test_tenant_detail_renders(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]
    name = tenant["name"]
    resp = platform_admin_client.get(
        f"/platform/admin/tenants/{tenant_id}",
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert name.encode() in resp.data


def test_suspend_tenant_changes_status_and_audits(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]

    resp = platform_admin_client.post(
        f"/platform/admin/tenants/{tenant_id}/suspend",
        data={"reason": "Non-payment of subscription fees"},
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with _platform_admin_context(app):
        t = db.session.get(Tenant, tenant_id)
        assert t.status == "suspended"

        n = db.session.execute(
            text(
                "SELECT COUNT(*) FROM audit_log "
                "WHERE entity = 'tenants' AND entity_id = :id "
                "AND action = 'update'"
            ),
            {"id": tenant_id},
        ).scalar()
        assert n >= 1, "suspend should write an audit row"


def test_suspend_requires_reason(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]

    resp = platform_admin_client.post(
        f"/platform/admin/tenants/{tenant_id}/suspend",
        data={"reason": ""},
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200


def test_exit_tenant_changes_status(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]

    resp = platform_admin_client.post(
        f"/platform/admin/tenants/{tenant_id}/exit",
        data={"reason": "Merged into another SACCO", "confirm": "y"},
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with _platform_admin_context(app):
        t = db.session.get(Tenant, tenant_id)
        assert t.status == "exited"


def test_exit_requires_confirmation(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]

    resp = platform_admin_client.post(
        f"/platform/admin/tenants/{tenant_id}/exit",
        data={"reason": "Test", "confirm": ""},
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200


# ===========================================================================
# Plan change
# ===========================================================================


def test_change_plan_updates_subscription(app, platform_admin_client, tenant):
    from app.platform.plans.models import Subscription
    from app.platform.plans.services.plan_service import PlanService

    tenant_id = tenant["id"]

    with _platform_admin_context(app):
        target = PlanService.get_by_code("standard")
        if target is None:
            pytest.skip("standard plan not seeded")

    resp = platform_admin_client.post(
        f"/platform/admin/tenants/{tenant_id}/plan",
        data={"plan_code": "standard", "note": "Upgrade"},
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with _platform_admin_context(app):
        sub = (
            db.session.query(Subscription)
            .filter_by(tenant_id=tenant_id)
            .order_by(Subscription.started_at.desc())
            .first()
        )
        assert sub is not None
        assert sub.plan.code == "standard"


# ===========================================================================
# Impersonation
# ===========================================================================


def test_impersonate_requires_consent(app, platform_admin_client, tenant):
    tenant_id = tenant["id"]
    _grant_consent(app, tenant_id, enabled=False)

    resp = platform_admin_client.get(
        f"/platform/admin/impersonate/{tenant_id}",
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Support access not enabled" in resp.data


def test_impersonate_with_consent_succeeds(app, platform_admin_client, tenant, platform_admin_user):
    tenant_id = tenant["id"]
    admin_id = platform_admin_user["id"]

    _grant_consent(app, tenant_id, enabled=True)

    resp = platform_admin_client.post(
        f"/platform/admin/impersonate/{tenant_id}",
        data={
            "reason": "Investigating a member complaint",
            "confirm_consent": "y",
        },
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with _platform_admin_context(app):
        row = (
            db.session.query(ImpersonationSession)
            .filter_by(
                platform_admin_id=admin_id,
                tenant_id=tenant_id,
            )
            .order_by(ImpersonationSession.id.desc())
            .first()
        )
        assert row is not None
        assert row.ended_at is None, "session should be active"


def test_impersonate_writes_impersonation_session(
    app, platform_admin_client, tenant, platform_admin_user
):
    tenant_id = tenant["id"]
    admin_id = platform_admin_user["id"]

    _grant_consent(app, tenant_id, enabled=True)

    # Capture the set of active session ids BEFORE the request.
    with _platform_admin_context(app):
        before_ids = {
            r[0]
            for r in db.session.query(ImpersonationSession.id)
            .filter_by(
                platform_admin_id=admin_id,
                tenant_id=tenant_id,
                ended_at=None,
            )
            .all()
        }

    platform_admin_client.post(
        f"/platform/admin/impersonate/{tenant_id}",
        data={"reason": "Support ticket #12345", "confirm_consent": "y"},
        headers={"Host": "localhost"},
        follow_redirects=False,
    )

    # The request must have added exactly ONE new active session.
    with _platform_admin_context(app):
        after_ids = {
            r[0]
            for r in db.session.query(ImpersonationSession.id)
            .filter_by(
                platform_admin_id=admin_id,
                tenant_id=tenant_id,
                ended_at=None,
            )
            .all()
        }
    new_ids = after_ids - before_ids
    assert len(new_ids) == 1, (
        f"expected exactly one new active session, "
        f"got {len(new_ids)}; before={before_ids}, after={after_ids}"
    )


def test_impersonate_exit_ends_session(app, platform_admin_client, tenant, platform_admin_user):
    tenant_id = tenant["id"]
    admin_id = platform_admin_user["id"]

    _grant_consent(app, tenant_id, enabled=True)

    platform_admin_client.post(
        f"/platform/admin/impersonate/{tenant_id}",
        data={"reason": "Support", "confirm_consent": "y"},
        headers={"Host": "localhost"},
        follow_redirects=False,
    )

    resp = platform_admin_client.post(
        "/platform/admin/impersonate/exit",
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with _platform_admin_context(app):
        row = (
            db.session.query(ImpersonationSession)
            .filter_by(
                platform_admin_id=admin_id,
                tenant_id=tenant_id,
            )
            .order_by(ImpersonationSession.id.desc())
            .first()
        )
        assert row is not None
        assert row.ended_at is not None
        assert row.ended_reason == "manual"


# ===========================================================================
# Platform staff
# ===========================================================================


def test_platform_staff_list_renders(platform_admin_client, platform_admin_user):
    username = platform_admin_user["username"]
    resp = platform_admin_client.get(
        "/platform/admin/users/",
        headers={"Host": "localhost"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert username.encode() in resp.data


def test_create_platform_staff(app, platform_admin_client):
    unique = uuid.uuid4().hex[:6]
    username = f"newstaff-{unique}"

    resp = platform_admin_client.post(
        "/platform/admin/users/new",
        data={
            "full_name": "New Staff",
            "username": username,
            "email": f"{username}@platform.ug",
            "password": "strong-pass-1",
            "password_confirm": "strong-pass-1",
            "active": "y",
        },
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with _platform_admin_context(app):
        u = User.query.filter_by(username=username, tenant_id=None).first()
        assert u is not None
        assert u.role.name == "platform_admin"


def test_cannot_deactivate_last_platform_admin(app, platform_admin_client, platform_admin_user):
    admin_id = platform_admin_user["id"]

    with _platform_admin_context(app):
        from app.platform.admin.services import platform_user_service as svc

        others = [u for u in svc.list_staff(active_only=True) if u.id != admin_id]
        for u in others:
            u.active = False
        db.session.commit()

    resp = platform_admin_client.post(
        f"/platform/admin/users/{admin_id}/deactivate",
        headers={"Host": "localhost"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)

    with _platform_admin_context(app):
        u = db.session.get(User, admin_id)
        assert u.active is True, "should not have deactivated the last admin"


# ===========================================================================
# Helpers
# ===========================================================================


def _grant_consent(app, tenant_id: int, *, enabled: bool) -> None:
    """Set `support_access_enabled` on a tenant's config.

    Uses explicit `SET LOCAL` on the same connection as the INSERT.
    Do NOT rely on the `before_cursor_execute` listener here — it has
    been observed not to fire reliably on `db.engine.begin()`
    connections in the test environment. The explicit form is
    guaranteed: Postgres sets the session variable on this connection,
    in this transaction, immediately before the INSERT.
    """
    from app.core.tenancy.context import clear_all, set_platform_admin

    with app.app_context():
        set_platform_admin(True)
        try:
            with db.engine.begin() as conn:
                # Explicit — same connection, same transaction.
                conn.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
                conn.execute(text("SET LOCAL app.current_tenant = ''"))
                conn.execute(
                    text("""
                        INSERT INTO tenant_configs
                            (tenant_id, currency, timezone,
                             fiscal_year_start_month, default_interest_rate,
                             settings, created_at, updated_at)
                        VALUES
                            (:tid, 'UGX', 'Africa/Kampala', 1, 15,
                             CAST(:s AS json), now(), now())
                        ON CONFLICT (tenant_id) DO UPDATE
                            SET settings = CAST(:s AS json),
                                updated_at = now()
                    """),
                    {
                        "tid": tenant_id,
                        "s": '{"support_access_enabled": ' + ("true" if enabled else "false") + "}",
                    },
                )
        finally:
            clear_all()
