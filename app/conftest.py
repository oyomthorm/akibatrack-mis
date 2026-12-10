"""
Shared pytest fixtures for Akibatrack-MIS (Group edition).

Lives under `app/` so fixtures are visible to tests in `app/**/tests/`.
`tests/conftest.py` re-exports them for tests under `tests/`.

NOTE on re-export: `tests/conftest.py` must import fixtures BY NAME,
not via `from app.conftest import *`. Python's star import skips
every name starting with an underscore, which silently disables all
four autouse fixtures below (`_reset_tenancy_context`,
`_reset_rls_session_vars`, `_reset_feature_flags`,
`_wipe_tenant_tables`) for the entire `tests/` directory. That was
the root cause of the multi-hour member-leak debugging session in
Phase 4 Part 2. See docs/23_handoff.md §6.

--------------------------------------------------------------------------
Context management (IMPORTANT — read before adding fixtures)
--------------------------------------------------------------------------
The `app` fixture does NOT hold an app context while yielding.

NO fixture in this file holds an app context across its `yield`.
Fixtures that need the ORM to set up their data do so inside a
short-lived `with app.app_context():` block and then return **plain
data** (dicts of primitives, ints, slugs) to the test.

--------------------------------------------------------------------------
Session cookies (IMPORTANT)
--------------------------------------------------------------------------
For a client fixture that logs in once and is then used across
multiple requests, the session cookie must persist across those
requests. This is the default behaviour of `test_client()`. Do NOT
wrap a client fixture in `with app.test_client() as c:` — that pushes
an app context that is popped when the block exits, which invalidates
the session. Use a bare `app.test_client()`.

--------------------------------------------------------------------------
RLS session variables (IMPORTANT)
--------------------------------------------------------------------------
`SET LOCAL app.is_platform_admin` and `SET LOCAL app.current_tenant`
are transaction-scoped. The `_reset_rls_session_vars` autouse fixture
below issues a `SET LOCAL` reset on the current connection before
every test. The pool-level `checkout` listener in
`app/core/models/base.py` provides a second layer of safety.

See ADR-0002, ADR-0016, ADR-0017, ADR-0018.

--------------------------------------------------------------------------
RLS exceptions (IMPORTANT)
--------------------------------------------------------------------------
`audit_log` is not in `TENANT_TABLES`. Migration
`0024_audit_log_no_rls` dropped RLS on the table, because the hash
chain it carries is a global invariant — every row chains to the
previous row regardless of tenant — and RLS is a per-tenant boundary.
The two were structurally at odds: any cross-tenant read of the chain
required bypassing the policy.

`tenant_domains` is not in `TENANT_TABLES` either. Migration
`0028_tenant_domains_no_rls` disabled RLS, because the domain
resolver reads this table *before any tenant context exists* — the
request that resolves `<slug>.<BASE_DOMAIN>` to a tenant has no
tenant yet, by definition. See ADR-0040.

`audit_log` has no RLS but is still wiped by the central wipe — see
the `_WIPE_ORDER` comment block below for the reasoning.
"""

import os
from contextlib import contextmanager

import pytest
from sqlalchemy import text

from app import create_app
from app.core.tenancy.context import (
    clear_all as _clear_tenancy_context,
    clear_platform_admin,
    clear_tenant,
    set_platform_admin,
    set_tenant,
)
from app.extensions import db as _db

TENANT_TABLES = [
    "tenant_configs",
    # "tenant_domains" deliberately absent — ADR-0040, migration 0028.
    # The domain resolver reads this table before any tenant context
    # exists; RLS cannot scope it. Write access is enforced at the
    # application layer via platform.domains.manage.
    "tenant_feature_flags",
    "branches",
    "users",
    "user_sessions",
    "password_resets",
    "recovery_codes",
    # "audit_log" deliberately absent — migration 0024_audit_log_no_rls
    # dropped RLS on this table. The hash chain is global, and RLS on
    # `audit_log` hid cross-tenant rows from the chain verifier.
    # Tenant-scoped views filter by `tenant_id` in the query.
    "gl_accounts",
    "subscriptions",
    "invoices",
    "invoice_lines",
    "payments",
    "members",
    "next_of_kin",
    "beneficiaries",
    "member_documents",
    "journal_entries",
    "journal_lines",
    "savings_products",
    "savings_product_rates",
    "savings_accounts",
    "savings_transactions",
    "share_products",
    "share_accounts",
    "share_transactions",
    # Phase 3 Part 7
    "cash_sessions",
    "cash_movements",
    # Phase 4 pre-work (schema only)
    "bank_accounts",
    "dividend_declarations",
    "dividend_allocations",
    # Phase 4 Part 1 — loan products
    "loan_products",
    "loan_product_rates",
    "loan_product_fees",
    # Phase 4 Part 2 — applications and guarantors
    "loan_applications",
    "loan_guarantors",
    # Phase 4 Part 4
    "loan_provisions",
    "savings_requests",
    "loan_repayment_requests",
    "loan_transactions",
    "loan_schedule",
    "loans",
    "loan_collaterals",
    # Phase 5 Part 2 — bank reconciliation (ADR-0042)
    "bank_statement_imports",
    "bank_statement_lines",
    "bank_reconciliations",
    # Phase 5 Part 3 — manual journal adjustments (ADR-0043)
    "journal_adjustments",
    # Phase 5 Part 4 — accounting periods (ADR-0044)
    "accounting_periods",
    # Phase 7 Part 1 - SMS delivery pipeline (ADR-0049). Added 2026-10-22.
    "sms_outbox",
    "sms_delivery_log",
    "notification_preferences",
    "sms_usage",
    # -------------------------------------------------------------------
    # Phase 8 / open item 11: group-edition tables.
    #
    # RLS is enforced in dev/prod via migrations 0044-0046, but these
    # tables were never added to TENANT_TABLES. _apply_rls() iterates
    # TENANT_TABLES, so the test DB (create_all + _apply_rls) had *no*
    # policies on them; group tests passed only because the ORM
    # TenantMixin filter hid the gap.
    # See ADR-0049 R2 and tests/integration/test_rls_group_tables.py.
    # -------------------------------------------------------------------
    "group_cycles",
    "group_meetings",
    "group_attendance",
    "group_meeting_entries",
    "group_fines_catalog",
    "group_fines_applied",
    "group_positions",
    "group_loans",
    "group_loan_repayments",
    "group_shareout_runs",
    "group_shareout_payouts",
    "group_fund_transactions",
    # Phase 8.1 - member portal OTP (ADR-0050 §2.1). Must be in
    # TENANT_TABLES so _apply_rls() creates the same policy migration
    # 0050 applies. See tests/integration/test_rls_member_otp.py.
    "member_otp",
    # Phase 9 Part 1a - regulatory returns (ADR-0046, migration 0053).
    # Strict tenant tables. Catalogue tables (return_definitions,
    # return_field_mappings) follow the roles precedent and are NOT in
    # TENANT_TABLES; RLS is disabled on them by migration 0053 and by
    # _apply_rls() below.
    "returns",
    "return_submissions",
    # Phase 9.2a -- DSR (0057) + anomaly (0059). Missing from TENANT_TABLES
    # meant the test DB (create_all + _apply_rls) silently had NO RLS
    # policies on these tables. Same failure mode as the group-tables
    # incident (ADR-0049 R2). See ADR-0052 R14.
    "member_dsr_requests",
    "member_pii_escrow",
    "anomaly_alerts",
    "anomaly_alert_events",
    # Phase 9.2a -- egress monitoring (ADR-0055, migration 0060).
    # Missing here means the test DB (create_all + _apply_rls) would
    # have no RLS policy on egress_events — silent leak. Same failure
    # mode as group-tables (ADR-0049 R2) and ADR-0052 R14. Third
    # occurrence of this pattern; see handoff §8 traps.
    "egress_events",
    # Phase 10.3a -- governance structure (ADR-0057, migration 0062).
    # Fourth occurrence of the TENANT_TABLES / _WIPE_ORDER pattern
    # (Phase 8 group = 1st, DSR/anomaly = 2nd, egress = 3rd).
    # ADR-0057 Consequences documents this; handoff section 8 trap log
    # records the running count.
    "position_catalogue",
    "body_catalogue",
    "governance_members",
]

#: Tenant-scoped tables whose `tenant_id` may legitimately be NULL.
#: The RLS policy on these allows a null-tenant row through the
#: `OR tenant_id IS NULL` branch. `audit_log` is not listed — it has
#: no policy at all after migration 0024. `tenant_domains` is not
#: listed — it has no policy after migration 0028.
NULLABLE_TENANT_TABLES = {"users", "user_sessions"}

# Invariant: NULLABLE_TENANT_TABLES is a modifier on TENANT_TABLES, not
# an alternative. _apply_rls() only iterates TENANT_TABLES; a table listed
# in NULLABLE_TENANT_TABLES but not TENANT_TABLES gets no RLS policy at
# all. See _apply_rls() below and ADR-0016/0017/0018.
assert NULLABLE_TENANT_TABLES.issubset(set(TENANT_TABLES)), (
    "NULLABLE_TENANT_TABLES must be a subset of TENANT_TABLES. "
    "A table in NULLABLE_TENANT_TABLES but not TENANT_TABLES gets no "
    "RLS policy. See app/conftest.py:_apply_rls()."
)


# ---------------------------------------------------------------------------
# Marker registration
# ---------------------------------------------------------------------------


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "no_db: skip the central tenant-table wipe for this test",
    )


# ---------------------------------------------------------------------------
# Tenancy contextvar hygiene
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_tenancy_context():
    _clear_tenancy_context()
    yield
    _clear_tenancy_context()


# ---------------------------------------------------------------------------
# RLS session variable hygiene
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_rls_session_vars(app):
    with app.app_context():
        try:
            _db.session.execute(text("SELECT 1"))
            _db.session.execute(text("SET LOCAL app.is_platform_admin = 'false'"))
            _db.session.execute(text("SET LOCAL app.current_tenant = ''"))
            _db.session.commit()
        except Exception:
            _db.session.rollback()
    yield


# ---------------------------------------------------------------------------
# Feature flag hygiene
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_feature_flags(app):
    """Clear every tenant's feature flags before and after each test."""
    from app.core.tenancy.context import (
        clear_all as _clear_ctx,
        set_platform_admin as _set_pa,
    )

    def _wipe():
        _set_pa(True)  # contextvar — the listener reads this
        try:
            _db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            from app.tenants.features.models import TenantFeatureFlag

            _db.session.query(TenantFeatureFlag).delete()
            _db.session.commit()
        except BaseException:
            pass
        finally:
            _clear_ctx()

        # Clear the request-scoped flag cache if present.
        try:
            from flask import g

            if hasattr(g, "_feature_flags_cache"):
                del g._feature_flags_cache
        except BaseException:
            pass

    with app.app_context():
        _wipe()
    yield
    # Post-yield _wipe removed (P0-3): pre-yield _wipe on next test
    # handles cleanup. Halves DB work per test.


# ---------------------------------------------------------------------------
# Schema and RLS
# ---------------------------------------------------------------------------


def _reset_schema():
    # The reset drops the entire public schema. If TEST_DATABASE_URL is
    # unset, create_app("test") falls back to DATABASE_URL — sacco_dev —
    # and this wipes the developer's database. It happened on
    # 2026-10-17 and cost a full rebuild. The guard turns a silent data
    # loss into a loud failure.
    _db_name = _db.engine.url.database or ""
    if not _db_name.endswith("_test"):
        raise RuntimeError(
            f"Refusing to reset schema on database {_db_name!r}. "
            f"TEST_DATABASE_URL must point at a *_test database; if "
            f"unset, create_app('test') falls back to DATABASE_URL. "
            f"See docs/phase3_state.md §5."
        )
    with _db.engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE;"))
        conn.execute(text("CREATE SCHEMA public;"))
        conn.execute(text("GRANT ALL ON SCHEMA public TO sacco;"))
        conn.execute(text("ALTER SCHEMA public OWNER TO sacco;"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto;"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))


def _apply_rls():
    if "postgres" not in _db.engine.url.drivername:
        return

    with _db.engine.begin() as conn:
        for t in TENANT_TABLES:
            conn.execute(text(f'ALTER TABLE "{t}" ENABLE ROW LEVEL SECURITY;'))
            conn.execute(text(f'ALTER TABLE "{t}" FORCE ROW LEVEL SECURITY;'))

            nullable = " OR tenant_id IS NULL" if t in NULLABLE_TENANT_TABLES else ""

            conn.execute(
                text(f"""
                DROP POLICY IF EXISTS {t}_tenant_isolation ON "{t}";
                CREATE POLICY {t}_tenant_isolation ON "{t}"
                USING (
                    current_setting('app.is_platform_admin', true) = 'true'
                    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
                    {nullable}
                )
                WITH CHECK (
                    current_setting('app.is_platform_admin', true) = 'true'
                    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
                    {nullable}
                );
                """)
            )

        # Tables that are NOT tenant-scoped but still live in the tenant
        # schema: roles (system + tenant overrides) and the regulatory
        # catalogue (return_definitions, return_field_mappings). RLS is
        # disabled on these by their migrations; the loop below mirrors
        # that in the test DB. Runs AFTER the TENANT_TABLES loop so a
        # future accidental addition to TENANT_TABLES is caught here
        # rather than silently enabling RLS on the catalogue.
        for t in ("roles", "return_definitions", "return_field_mappings"):
            conn.execute(
                text(f"""
                    DO $$
                    DECLARE pol text;
                    BEGIN
                        SELECT policyname INTO pol FROM pg_policies
                        WHERE schemaname='public' AND tablename='{t}' LIMIT 1;
                        IF pol IS NOT NULL THEN
                            EXECUTE 'DROP POLICY ' || quote_ident(pol) || ' ON "{t}"';
                        END IF;
                    END $$;
                """)
            )
            conn.execute(text(f'ALTER TABLE "{t}" DISABLE ROW LEVEL SECURITY;'))


def _seed_baseline():
    from app.platform.plans.services.plan_service import PlanService
    from app.tenants.identity.services.role_service import RoleService

    RoleService.ensure_system_roles()
    PlanService.seed_defaults()


# ---------------------------------------------------------------------------
# Session-scoped app
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def app():
    os.environ.setdefault("FLASK_ENV", "test")
    app = create_app("test")

    with app.app_context():
        _db.session.remove()
        _db.engine.dispose()

        _reset_schema()
        _db.create_all()
        _apply_rls()
        _seed_baseline()
        _db.session.remove()

    yield app

    try:
        with app.app_context():
            _db.session.remove()
            _db.engine.dispose()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Test-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(app):
    """A bare test client.

    The client's cookie jar persists for the test's duration, so a
    login POST followed by a request carries the session cookie.
    Do not wrap this in `with app.test_client() as c:`.
    """
    return app.test_client()


@pytest.fixture()
def db_session(app):
    with app.app_context():
        yield _db.session


@pytest.fixture()
def tenant(app):
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with app.app_context():
        t = Tenant.query.filter_by(slug="acme").first()
        if t is None:
            t, _admin = ProvisioningService.create(
                slug="acme",
                name="Acme SACCO",
                edition="sacco",
                admin_email="admin@acme.ug",
                admin_password="strong-password-1",
            )
        else:
            t.status = "active"
            t.legal_name = None
            t.umra_license_no = None
            t.tin = None
            _db.session.commit()

        return {"id": t.id, "slug": t.slug, "name": t.name}


@pytest.fixture()
def tenant_client(app, tenant):
    base_domain = app.config.get("BASE_DOMAIN", "localhost")
    host = f"{tenant['slug']}.{base_domain}"

    class TenantClient:
        def __init__(self, app, host):
            self._app = app
            self._host = host

        def _client(self):
            return self._app.test_client()

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._host
            return self._client().get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._host
            return self._client().post(*a, **kw)

    return TenantClient(app, host)


@pytest.fixture()
def seed_user(app, tenant):
    from app.tenants.identity.models import Role, User

    with app.app_context():
        t = _db.session.get(
            __import__("app.platform.tenants.models", fromlist=["Tenant"]).Tenant,
            tenant["id"],
        )
        set_tenant(t)
        _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))

        role = Role.query.filter_by(name="manager", tenant_id=None).first()

        u = User.query.filter_by(tenant_id=tenant["id"], username="tester").first()

        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="tester",
                email="tester@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("strong-password-1")
            _db.session.add(u)
            _db.session.commit()
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.last_login_at = None
            u.last_login_ip = None
            u.set_password("strong-password-1")
            _db.session.commit()

        return {
            "id": u.id,
            "username": u.username,
            "password": "strong-password-1",
        }


@pytest.fixture()
def http_client(app, tenant, seed_user):
    """A logged-in test client bound to the tenant Host header.

    Follows the login-POST idiom established in the shares HTTP
    tests. Session injection via `session_transaction()` does not
    work — the cookie is scoped to `localhost`, not to
    `<slug>.<BASE_DOMAIN>` (state doc §4.6).
    """
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    app.config["WTF_CSRF_ENABLED"] = False
    raw_client = app.test_client()
    login = raw_client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(raw_client, host)


# ---------------------------------------------------------------------------
# Platform admin fixtures (shared)
# ---------------------------------------------------------------------------
#
# These exist so test files that cannot see the local fixtures in
# tests/integration/test_platform_admin.py (e.g.
# tests/integration/test_platform_ui_smoke.py) get the same shape.
# test_platform_admin.py defines its own fixtures with the same names;
# pytest resolves local first, so that file is unaffected.
#
# The two definitions MUST stay behaviourally identical — same
# username, password, and role. When they drift, one suite tests a
# different account from the other.


@pytest.fixture()
def platform_admin_user(app):
    """A platform_admin user, exposed as a plain dict.

    Does NOT hold an app context. Get-or-create — a leftover `padmin`
    from another test module is reset rather than duplicated.
    """
    from app.tenants.identity.models import Role, User

    with app.app_context():
        role = Role.query.filter_by(name="platform_admin", tenant_id=None).first()
        assert role is not None, (
            "platform_admin role not seeded. Check "
            "RoleService.ensure_system_roles() and SYSTEM_ROLES in "
            "app/core/security/rbac.py."
        )

        user = User.query.filter_by(username="padmin", tenant_id=None).first()
        if user is None:
            user = User(
                tenant_id=None,
                username="padmin",
                email="padmin@platform.ug",
                role_id=role.id,
                active=True,
            )
        user.active = True
        user.deleted_at = None
        user.failed_logins = 0
        user.locked_until = None
        user.role_id = role.id
        user.set_password("padmin-pass-1")
        _db.session.add(user)
        _db.session.commit()

        return {
            "id": user.id,
            "username": user.username,
            "password": "padmin-pass-1",
        }


@pytest.fixture()
def platform_admin_client(app, platform_admin_user):
    """A test client logged in as platform_admin (Host: localhost).

    Returns a bare client. The session cookie is scoped to
    `localhost`; every request the test issues must carry
    headers={"Host": "localhost"}. The same reason that `http_client`
    must carry the tenant Host header.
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
    return client


@pytest.fixture()
def make_platform_user(app):
    """Factory: create a platform user with a given system role.

    Usage::

        def test_x(make_platform_user):
            user = make_platform_user("platform_support")
            # user == {"id": ..., "username": ..., "password": ..., "role": ...}

    ``role_name`` must be one of the system roles seeded by
    ``RoleService.ensure_system_roles()`` (see SYSTEM_ROLES in
    app/core/security/rbac.py). An unknown name fails loudly.

    Usernames are ``p_<role_name>`` -- deliberately distinct from
    ``platform_admin_user``'s ``padmin`` so a test that uses both
    fixtures ends up with two distinct platform users, not a
    collision on a unique username.

    Additive to ``platform_admin_user`` / ``platform_admin_client``;
    does not change their behaviour. Get-or-create: a leftover row
    from another test is reset rather than duplicated. Does NOT hold
    an app context.
    """
    from app.tenants.identity.models import Role, User

    def _make(role_name):
        with app.app_context():
            role = Role.query.filter_by(name=role_name, tenant_id=None).first()
            assert role is not None, (
                f"{role_name!r} is not a seeded platform role. "
                f"Check RoleService.ensure_system_roles() and "
                f"SYSTEM_ROLES in app/core/security/rbac.py."
            )

            username = f"p_{role_name}"
            email = f"{role_name}@platform.ug"
            password = f"{role_name}-pass-1"

            user = User.query.filter_by(username=username, tenant_id=None).first()
            if user is None:
                user = User(
                    tenant_id=None,
                    username=username,
                    email=email,
                    role_id=role.id,
                    active=True,
                )
            user.active = True
            user.deleted_at = None
            user.failed_logins = 0
            user.locked_until = None
            user.role_id = role.id
            user.set_password(password)
            _db.session.add(user)
            _db.session.commit()

            return {
                "id": user.id,
                "username": username,
                "password": password,
                "role": role_name,
            }

    return _make


# ---------------------------------------------------------------------------
# Context managers
# ---------------------------------------------------------------------------


@contextmanager
def use_tenant(tenant):
    from sqlalchemy import event as _ev, text as _t

    from app.platform.tenants.models import Tenant as _T

    if isinstance(tenant, dict):
        tid = int(tenant["id"])
        obj = _db.session.get(_T, tid)
        if obj is None:
            raise ValueError(f"Tenant id {tid} not found in the current session")
    else:
        obj = tenant
        tid = int(obj.id)

    set_tenant(obj)
    _db.session.execute(_t(f"SET LOCAL app.current_tenant = {tid}"))

    def _apply(session, transaction, connection):
        connection.execute(_t(f"SET LOCAL app.current_tenant = {tid}"))

    _ev.listen(_db.session, "after_begin", _apply)
    try:
        yield tenant
    finally:
        _ev.remove(_db.session, "after_begin", _apply)
        clear_tenant()


@contextmanager
def use_platform_admin():
    set_platform_admin(True)
    try:
        _db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
        yield
    finally:
        set_platform_admin(False)


# ---------------------------------------------------------------------------
# Central wipe (Part 10)
# ---------------------------------------------------------------------------
#
# One wipe for the whole suite. Replaces every per-file cleanup
# fixture. Delete order is child-before-parent so FK RESTRICT / CHECK
# constraints are satisfied as each row is removed.
#
# Tables deliberately NOT wiped and why:
#
#   branches        — owned by ProvisioningService; seeded once per
#                     session. Deleting trips an FK from
#                     users.branch_id.
#   users           — owned by `seed_user` (the `tester` row) and by
#                     HTTP test fixtures. Deleting trips an FK from
#                     audit_log.actor_user_id once any test has
#                     logged in.
#   user_sessions   — created by login POSTs inside HTTP fixtures.
#   tenant_domains  — has no RLS after migration 0028 (ADR-0040).
#
# `audit_log` IS in the wipe list (first), for three reasons:
#
#   1. It has FK references from nothing else in the wipe list.
#   2. A test that plants a fabricated row (tests/integration/
#      test_audit_viewer.py plants prev_hash="0"*64, row_hash="f"*64)
#      must not leave a poison segment that a later real write could
#      chain from.
#   3. The chain-verification test in
#      tests/security/test_audit_hash_chain.py reads its own segment
#      only (per Phase 3 post-close hardening), so cross-test
#      accumulation is not needed for it to pass.
#
# Wipe mechanism — DELETE, not TRUNCATE:
#
#   The wipe runs as `DELETE FROM "<table>"` on every table in
#   `_WIPE_ORDER`, wrapped in `with _db.engine.begin()`. The
#   `before_cursor_execute` listener in app/core/models/base.py
#   re-issues `SET LOCAL app.is_platform_admin = 'true'` from the
#   contextvar before every statement, so RLS permits the DELETE.
#
#   (Historically this block used TRUNCATE, which bypasses RLS
#   entirely. That was replaced by DELETE-with-listener so the same
#   RLS pipeline is exercised here as in production. The dependency
#   on `set_platform_admin(True)` below is essential: without it, the
#   listener re-stamps `SET LOCAL 'false'` before each DELETE and the
#   RLS policy filters every row out — the wipe "succeeds" without
#   deleting anything.)
#
# Tests that install a stub over `db.session` (the health liveness
# test, for example) mark themselves `@pytest.mark.no_db`; the
# fixture skips the wipe for those tests. See `pytest_configure`.

_WIPE_ORDER = (
    "audit_log",
    # Phase 9.1 - identity recovery codes (2026-10-31). FKs users with
    # nullable tenant_id (platform admins). No FK to any other table
    # in this list, so position is arbitrary; placed early for clarity.
    "recovery_codes",
    # Phase 8.1 - member portal OTP (ADR-0050 §2.1). FKs members;
    # must be wiped before `members` (already true since members is
    # later in the list).
    "member_otp",
    # Phase 7 - SMS delivery pipeline (ADR-0049). Added 2026-10-22.
    # Ordering: sms_delivery_log FKs sms_outbox (log first);
    # sms_outbox + notification_preferences FK members/users
    # (both before those); sms_usage FKs tenants only.
    "sms_delivery_log",
    "sms_outbox",
    "notification_preferences",
    "sms_usage",
    # Phase 4 — loans. Guarantors reference applications and members;
    # applications reference products and members. Transactions,
    # provisions, and schedules cascade from `loans`, but are deleted
    # explicitly (a) so this list is self-documenting and (b) so the
    # order survives a future FK-action change from CASCADE to
    # RESTRICT without surprise.
    # loan_repayment_requests.resulting_transaction_id FKs
    # loan_transactions.id (migration 0074). Must be wiped
    # BEFORE loan_transactions or the DELETE raises
    # ForeignKeyViolation on fk_loan_repayment_requests_resulting_txn.
    "loan_repayment_requests",
    "loan_transactions",
    "loan_provisions",
    "savings_requests",
    "loan_schedule",
    "loan_collaterals",
    # Phase 10.3a -- governance (ADR-0057). No FK to any other table in
    # this list; ordering is for readability only.
    "governance_members",
    "position_catalogue",
    "body_catalogue",
    "loans",
    "loan_guarantors",
    "loan_applications",
    "loan_product_fees",
    "loan_product_rates",
    "loan_products",
    "dividend_allocations",
    "dividend_declarations",
    "cash_movements",
    "cash_sessions",
    "share_transactions",
    "share_accounts",
    "share_products",
    "savings_transactions",
    "savings_accounts",
    "savings_product_rates",
    "savings_products",
    "savings_products",
    # Phase 5 Part 2 — bank reconciliation. Lines cascade from imports
    # in the migration, but are deleted explicitly so the list stays
    # self-documenting (same rationale as loan_transactions above).
    "bank_statement_lines",
    "bank_statement_imports",
    "bank_reconciliations",
    "bank_accounts",
    # Phase 5 Part 3 — before journal_entries (FK to it).
    "journal_adjustments",
    # Phase 9 Part 1a - regulatory returns (ADR-0046, migration 0053).
    # returns FKs accounting_periods (RESTRICT), so must be wiped before
    # accounting_periods. Chain: return_submissions -> returns ->
    # return_field_mappings -> return_definitions. Self-FK chain-break
    # for returns is in _PRE_DELETE_SQL below.
    "return_submissions",
    "returns",
    "return_field_mappings",
    "return_definitions",
    # Phase 5 Part 4 - accounting_periods has FKs to journal_entries and
    # users, both SET NULL. returns FKs accounting_periods (migration
    # 0053, RESTRICT), so returns must be wiped before this line.
    "accounting_periods",
    "journal_lines",
    "journal_entries",
    "member_documents",
    "beneficiaries",
    "next_of_kin",
    # Phase 9.2a -- DSR (ADR-0051, migrations 0057/0058). member_dsr_requests
    # FKs members (RESTRICT) and member_pii_escrow (SET NULL); member_pii_escrow
    # FKs tenants (RESTRICT). Both must be wiped before members, otherwise
    # the first erase test leaves rows behind and every subsequent test's
    # setup fails with ForeignKeyViolation on members.
    "member_dsr_requests",
    "member_pii_escrow",
    # Phase 9.2a -- anomaly detection (ADR-0052, migration 0059).
    # anomaly_alert_events FKs anomaly_alerts; anomaly_alerts FKs
    # tenants only (entity_id is a soft pointer, no FK to members).
    # Order events-before-alerts is the invariant; position relative
    # to members is arbitrary but grouped here for phase cohesion.
    "anomaly_alert_events",
    "anomaly_alerts",
    # Phase 9.2a -- egress monitoring (ADR-0055, migration 0060).
    # Egress events are tenant-scoped and per-call; must be wiped
    # before any user/tenant delete. No FK to members or users (user_id
    # is a soft pointer per R1), so position relative to members is
    # arbitrary but grouped here with the phase-9.2a block for cohesion.
    "egress_events",
    "members",
)


# Per-table SQL to run immediately before the DELETE in _wipe_tenant_tables.
# Only returns needs it: supersedes_return_id and superseded_by_return_id
# are self-FKs with ON DELETE RESTRICT (R4 ruling, migration 0053), so a
# bare DELETE FROM "returns" would fail on any supersession chain. Break
# the chain first. The wipe is the one place allowed to violate invariants
# the production path enforces.
_PRE_DELETE_SQL = {
    "returns": (
        'UPDATE "returns" SET supersedes_return_id = NULL, '
        "superseded_by_return_id = NULL WHERE tenant_id IS NOT NULL"
    ),
}


@pytest.fixture(autouse=True)
def _wipe_tenant_tables(app, request):
    if request.node.get_closest_marker("no_db"):
        yield
        return

    def _wipe():
        _clear_tenancy_context()
        try:
            _db.session.rollback()
        except RuntimeError as exc:
            if "DB should not be touched" in str(exc):
                return
            raise

        # Release every connection so nothing else can hold a lock the
        # wipe would have to wait for. `session.remove()` closes the
        # scoped session (rolling back any pending transaction);
        # `engine.dispose()` flushes the pool. Both are called at
        # fixture setup (before the test body) and teardown (after the
        # test body), so nothing is using these connections at this
        # moment.
        _db.session.remove()
        _db.engine.dispose()

        # Set the platform-admin contextvar so the
        # `before_cursor_execute` listener in
        # app/core/models/base.py issues `SET LOCAL
        # app.is_platform_admin = 'true'` before EVERY statement the
        # wipe runs. Without this, the listener reads the (False)
        # contextvar and re-stamps `SET LOCAL 'false'` before each
        # DELETE — filtering every row out of the policy, so the
        # wipe "succeeds" without deleting anything.
        #
        # The `finally` clears the flag even on failure, so a broken
        # wipe cannot leak platform-admin context into the test body.
        set_platform_admin(True)
        try:
            with _db.engine.begin() as conn:
                # Defence in depth: if a leaked psycopg connection from
                # an earlier test (see the ~900 ResourceWarnings in the
                # suite output) holds a row lock on any table in
                # _WIPE_ORDER, the DELETE below would block indefinitely
                # — that is exactly the 7h41m hang of 2026-10-19. Fail
                # in 30s with a `lock_not_available` traceback that
                # names the table, instead of blocking forever. The
                # statement_timeout is a second backstop for the case
                # where the lock is acquired but the DELETE itself is
                # pathologically slow.
                conn.execute(text("SET LOCAL lock_timeout = '30s'"))
                conn.execute(text("SET LOCAL statement_timeout = '60s'"))
                for t in _WIPE_ORDER:
                    pre = _PRE_DELETE_SQL.get(t)
                    if pre:
                        conn.execute(text(pre))
                    conn.execute(text(f'DELETE FROM "{t}"'))
        finally:
            _clear_tenancy_context()

    with app.app_context():
        _wipe()
    yield
    with app.app_context():
        _wipe()


# ---------------------------------------------------------------------------
# Loans — shared fixture for tests that need a disbursed loan
# ---------------------------------------------------------------------------
#
# Used by tests/integration/test_loan_repayments.py (Part 5) and
# tests/integration/test_ui_smoke.py (Part 5 composed-page guard).
# Any future test that needs an active loan with a schedule can
# depend on this fixture rather than duplicating the eight-step
# chain (member → savings → product → application → submit →
# approve → loan → disburse).
#
# Lazy imports inside the fixture keep the module-level import
# graph clean; conftest imports happen before blueprint registration
# in some test paths, and importing loans services at module scope
# can trigger the blueprint import before Flask is ready.


@pytest.fixture()
def make_disbursed_loan(app, seed_user, tenant):
    """Create, approve, create-loan, disburse. Returns loan_id.

    Keyword args:
      principal      requested amount (default 100,000.00 -- small tier)
      term_months    repayment term in months (default 6)

    Refactored in s88 ([112]) to use direct service calls instead of
    the internal HTTP chain. The old HTTP-based version left Flask-Login
    state in the test client session cookie, which contaminated any
    subsequent request in the same test -- returning 403 for otherwise-
    authorized writes. See [112] for the s68/s69/s72 investigation.

    On success returns the loan_id; the loan is in active status with
    a schedule of term_months installments and no outstanding interest
    (Part 6 accrual not yet implemented).
    """
    from datetime import UTC, date, datetime, timedelta
    from decimal import Decimal
    from uuid import uuid4

    from app.tenants.identity.models import User
    from app.tenants.loans.models import LoanProduct
    from app.tenants.loans.services import application_service, loan_service
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    def _make(*, principal="100000.00", term_months=6):
        with app.app_context():
            with use_tenant(tenant):
                branch = Branch.query.filter_by(
                    tenant_id=tenant["id"],
                ).first()
                if branch is None:
                    branch = Branch(
                        tenant_id=tenant["id"],
                        code="MAIN",
                        name="Main",
                        active=True,
                    )
                    _db.session.add(branch)
                    _db.session.flush()
                member = MemberService.create(
                    tenant_id=tenant["id"],
                    actor_id=None,
                    data={
                        "first_name": "Repay",
                        "last_name": uuid4().hex[:6],
                        "phone": f"0770{uuid4().hex[:7]}",
                        "date_of_birth": date(1990, 1, 1),
                        "branch_id": branch.id,
                        "status": "active",
                    },
                )
                sp = SavingsProduct.query.filter_by(
                    tenant_id=tenant["id"],
                ).first()
                if sp is None:
                    sp = SavingsProduct(
                        tenant_id=tenant["id"],
                        code="ORD",
                        name="Ordinary",
                        interest_method="average_daily_balance",
                        interest_rate=Decimal("3.00"),
                        minimum_balance=Decimal("0.00"),
                        monthly_fee=Decimal("0.00"),
                        active=True,
                    )
                    _db.session.add(sp)
                    _db.session.flush()
                _db.session.add(
                    SavingsAccount(
                        tenant_id=tenant["id"],
                        member_id=member.id,
                        product_id=sp.id,
                        account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                        balance=Decimal("2000000.00"),
                        interest_accrued_unposted=Decimal("0.00"),
                        last_accrual_date=date.today(),
                        status="active",
                        opened_at=datetime.now(UTC),
                    )
                )
                lp = LoanProduct(
                    tenant_id=tenant["id"],
                    code=f"R{uuid4().hex[:4]}",
                    name="Repayment Test",
                    interest_method="flat",
                    interest_rate=Decimal("2.500000"),
                    min_amount=Decimal("10000.00"),
                    max_amount=Decimal("5000000.00"),
                    min_term_months=1,
                    max_term_months=24,
                    max_savings_multiple=Decimal("5.00"),
                    requires_guarantors=0,
                    penalty_rate_per_day=Decimal("0.500000"),
                    schedule_frequency="monthly",
                    approval_threshold=Decimal("500000.00"),
                    active=True,
                )
                _db.session.add(lp)
                _db.session.commit()
                member_id, product_id = member.id, lp.id

                approver = _db.session.get(User, seed_user["id"])

                application = application_service.create(
                    member_id=member_id,
                    product_id=product_id,
                    requested_amount=principal,
                    requested_term_months=term_months,
                    purpose="Repayment test",
                )
                application_service.submit(application, actor_id=None)
                application_service.approve(application, actor=approver)
                loan = loan_service.create_from_application(
                    application,
                    actor_id=approver.id,
                )

                d1 = date.today()
                d2 = d1 + timedelta(days=30)
                loan_service.disburse(
                    loan,
                    disbursement_date=d1,
                    first_due_date=d2,
                    actor_id=approver.id,
                )
                _db.session.commit()
                return loan.id

    return _make
