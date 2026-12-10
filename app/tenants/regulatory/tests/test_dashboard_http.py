"""HTTP tests for the regulatory index page (Part 1e skeleton).

The route guards on `regulatory.read` (see permissions.py) and renders
two tables: available definitions + filed returns.

The permission-decision test asserts at the RBAC layer instead of
spinning up a second HTTP session as a non-privileged role -- the route
itself is one line (`if not has_permission(...): abort(403)`), and
testing the permission predicate directly is both cheaper and clearer.

Test users are created with `tenant_id=None` (platform-scoped) so RLS
permits the INSERT via NULLABLE_TENANT_TABLES -- the same pattern as
test_service.py::_ensure_users. Creating tenant-scoped users requires an
active SET LOCAL app.current_tenant, which is fiddly inside a
permission unit test and not the thing under test.
"""

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from app.core.security.rbac import has_permission
from app.extensions import db as _db
from app.tenants.regulatory.models import Return, ReturnDefinition
from app.tenants.regulatory.service import ReturnService

_T = datetime(2026, 10, 31, 12, 0, 0, tzinfo=UTC)


def _set_tenant(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def _make_system_definition(code="TEST_RET"):
    """System-scoped (tenant_id IS NULL) definition, matching what
    list_definitions() queries for."""
    d = ReturnDefinition(
        tenant_id=None,
        code=code,
        name=f"Test {code}",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_platform_user(role_name, db_session):
    """Platform-scoped (tenant_id=None) user with a system role.

    RLS on `users` allows tenant_id IS NULL via NULLABLE_TENANT_TABLES;
    tenant-scoped inserts would need an active app.current_tenant. This
    mirrors test_service.py::_ensure_users -- the established pattern.
    """
    from app.tenants.identity.models import Role, User

    role = Role.query.filter_by(name=role_name, tenant_id=None).first()
    if role is None:
        pytest.skip(f"no system {role_name!r} role seeded")
    suffix = uuid.uuid4().hex[:8]
    u = User(
        tenant_id=None,
        username=f"perm_{role_name}_{suffix}",
        email=f"perm_{role_name}_{suffix}@test.local",
        role_id=role.id,
        active=True,
    )
    u.set_password("perm-test-password-1")
    db_session.add(u)
    db_session.flush()
    return u


# ------------------------------------------------------------------ http


class TestIndexPage:
    def test_renders_with_data(self, http_client, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_system_definition(code="CAP_ADEQ")
        ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            body={"assets": 1000, "liabilities": 800},
        )
        _db.session.commit()

        resp = http_client.get("/regulatory/")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "Regulatory Returns" in html
        assert "CAP_ADEQ" in html
        assert "draft" in html
        assert "Oct 2026" in html

    def test_empty_state(self, http_client, db_session, tenant):
        _set_tenant(tenant["id"])
        resp = http_client.get("/regulatory/")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "No return definitions configured" in html
        assert "No returns yet" in html


# ---------------------------------------------------------- permission gate


class TestPermissionGate:
    """Regression guard for `regulatory.read` role assignment.

    Manager has it (via _PHASE9_REGULATORY_PERMISSIONS extension);
    teller does not (and has no wildcard granting it).
    """

    def test_manager_has_read(self, db_session):
        u = _make_platform_user("manager", db_session)
        assert has_permission(u, "regulatory.read") is True

    def test_teller_denied(self, db_session):
        u = _make_platform_user("teller", db_session)
        assert has_permission(u, "regulatory.read") is False
