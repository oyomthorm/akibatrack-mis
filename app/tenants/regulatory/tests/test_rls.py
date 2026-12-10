"""RLS tests for regulatory returns (Phase 9 Part 1a).

Verifies tenant-isolation on returns and return_submissions, and the
opposite: catalogue tables (return_definitions, return_field_mappings)
have NO RLS and NO policies - the roles precedent (ADR-0046 gate #3,
decision B in the 2026-10-31 handoff).

Cross-tenant assertions use raw SQL, not ORM queries, so the SQLAlchemy
identity map cannot mask an RLS gap by returning a cached object.

Second tenant (slug='beta') is created lazily via ProvisioningService.
The default `tenant` fixture creates 'acme'.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnSubmission,
)

_T = datetime(2026, 10, 31, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _activate(tenant_obj_or_id):
    """Set tenant context both as a contextvar and as SET LOCAL.

    The before_cursor_execute listener in app/core/models/base.py
    re-issues SET LOCAL from the contextvar before every statement.
    The explicit SET LOCAL is belt-and-suspenders; it makes the current
    transaction's current_setting('app.current_tenant') reflect the
    activation immediately, even if the listener is somehow bypassed.
    """
    from app.core.tenancy.context import set_tenant

    set_tenant(tenant_obj_or_id)
    tid = tenant_obj_or_id.id if hasattr(tenant_obj_or_id, "id") else int(tenant_obj_or_id)
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))


def _ensure_tenant(slug):
    """Create a tenant with `slug` if not present; return the Tenant row."""
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    t = Tenant.query.filter_by(slug=slug).first()
    if t is None:
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=f"{slug.title()} SACCO",
            edition="sacco",
            admin_email=f"admin@{slug}.ug",
            admin_password="strong-password-1",
        )
    return t


def _make_definition(tenant_id, code="RLS_DEF"):
    d = ReturnDefinition(
        tenant_id=tenant_id,
        code=code,
        name=f"Definition {code}",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_return(tenant_id, definition_id):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition_id,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        status="draft",
        body={"x": 1},
        revision=1,
        is_stale=False,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _make_two_users():
    from app.tenants.identity.models import Role, User

    role = Role.query.filter_by(name="manager", tenant_id=None).first()
    users = []
    for i in (1, 2):
        u = User(
            tenant_id=None,
            username=f"rls_user_{i}",
            email=f"rls_user_{i}@test.local",
            role_id=role.id,
            active=True,
        )
        u.set_password("rls-password-1")
        _db.session.add(u)
        _db.session.flush()
        users.append(u)
    return users


def _make_submission(tenant_id, return_id, users):
    s = ReturnSubmission(
        tenant_id=tenant_id,
        return_id=return_id,
        submitted_at=_T,
        submitted_by=users[0].id,
        approved_by=users[1].id,
        revision_at_submission=1,
    )
    _db.session.add(s)
    _db.session.flush()
    return s


def _raw_count(tbl, where):
    return _db.session.execute(text(f'SELECT COUNT(*) FROM "{tbl}" WHERE {where}')).scalar()


# ---------------------------------------------------------------------------
# Returns isolation
# ---------------------------------------------------------------------------


class TestReturnsIsolation:
    def test_owner_sees_own_row(self, db_session, tenant):
        a = _ensure_tenant("acme")
        _activate(a)
        d = _make_definition(a.id)
        r = _make_return(a.id, d.id)
        _db.session.flush()
        n = _raw_count("returns", f"id = {r.id}")
        assert n == 1

    def test_other_tenant_cannot_see(self, db_session, tenant):
        a = _ensure_tenant("acme")
        b = _ensure_tenant("beta")
        assert a.id != b.id

        _activate(a)
        d = _make_definition(a.id)
        r = _make_return(a.id, d.id)
        a_return_id = r.id
        _db.session.flush()

        _activate(b)
        n = _raw_count("returns", f"id = {a_return_id}")
        assert n == 0, f"tenant {b.id} sees tenant {a.id}'s return"

    def test_other_tenant_count_is_zero(self, db_session, tenant):
        a = _ensure_tenant("acme")
        b = _ensure_tenant("beta")

        _activate(a)
        d = _make_definition(a.id)
        _make_return(a.id, d.id)
        _db.session.flush()

        _activate(b)
        n = _raw_count("returns", "1 = 1")
        assert n == 0, "tenant beta sees acme's returns"


# ---------------------------------------------------------------------------
# Submissions isolation
# ---------------------------------------------------------------------------


class TestSubmissionsIsolation:
    def test_owner_sees_own_submission(self, db_session, tenant):
        a = _ensure_tenant("acme")
        _activate(a)
        users = _make_two_users()
        d = _make_definition(a.id, code="RLS_DEF_SUB")
        r = _make_return(a.id, d.id)
        s = _make_submission(a.id, r.id, users)
        _db.session.flush()
        n = _raw_count("return_submissions", f"id = {s.id}")
        assert n == 1

    def test_other_tenant_cannot_see_submission(self, db_session, tenant):
        a = _ensure_tenant("acme")
        b = _ensure_tenant("beta")

        _activate(a)
        users = _make_two_users()
        d = _make_definition(a.id, code="RLS_DEF_SUB2")
        r = _make_return(a.id, d.id)
        s = _make_submission(a.id, r.id, users)
        a_sub_id = s.id
        _db.session.flush()

        _activate(b)
        n = _raw_count("return_submissions", f"id = {a_sub_id}")
        assert n == 0, "tenant beta sees acme's submission"


# ---------------------------------------------------------------------------
# Policy metadata (migration 0053 invariants)
# ---------------------------------------------------------------------------


def _policies_for(tbl):
    return (
        _db.session.execute(
            text(
                "SELECT policyname FROM pg_policies "
                "WHERE schemaname = 'public' AND tablename = :t"
            ),
            {"t": tbl},
        )
        .scalars()
        .all()
    )


def _rls_enabled(tbl):
    return _db.session.execute(
        text("SELECT relrowsecurity FROM pg_class " "WHERE relname = :t AND relkind = 'r'"),
        {"t": tbl},
    ).scalar()


class TestPolicyMetadata:
    def test_tenant_tables_have_isolation_policy(self, db_session):
        for tbl in ("returns", "return_submissions"):
            names = _policies_for(tbl)
            assert (
                f"{tbl}_tenant_isolation" in names
            ), f"{tbl} missing {tbl}_tenant_isolation (got {names})"

    def test_rls_enabled_on_tenant_tables(self, db_session):
        for tbl in ("returns", "return_submissions"):
            assert (
                _rls_enabled(tbl) is True
            ), f"{tbl} relrowsecurity={_rls_enabled(tbl)} (expected True)"

    def test_catalogue_tables_have_no_policies(self, db_session):
        for tbl in ("return_definitions", "return_field_mappings"):
            names = _policies_for(tbl)
            assert names == [], (
                f"{tbl} has unexpected policies: {names} " f"(roles precedent, ADR-0046 gate #3)"
            )

    def test_rls_disabled_on_catalogue_tables(self, db_session):
        for tbl in ("return_definitions", "return_field_mappings"):
            enabled = _rls_enabled(tbl)
            assert enabled is False, (
                f"{tbl} relrowsecurity={enabled} (expected False, roles "
                f"precedent, ADR-0046 gate #3)"
            )
