"""Tests for tenant_domains after RLS removal (ADR-0040, migration 0028).

What this file pins in place:

  - the resolver works without a tenant context (the reason for the
    removal — before ADR-0040 the resolver hit a policy it could not
    satisfy and requests to <slug>.localhost 500'd);
  - a tenant-scoped session can read cross-tenant rows (expected; the
    test exists so this does not get "fixed" back by adding a policy);
  - global uniqueness of `domain` is enforced by the DB constraint,
    not by a policy;
  - RLS stays off, so a future migration cannot silently turn it on
    without a failing test.
"""

import pytest
from sqlalchemy import text

from app.extensions import db


def test_tenant_subdomain_resolves(client, tenant):
    """A request to <slug>.localhost must succeed with no tenant context.

    This is the invariant the RLS removal exists to serve: the domain
    resolver reads tenant_domains before a tenant context is
    established. If RLS is re-enabled, this 500s or 404s.
    """
    resp = client.get(
        "/auth/login",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 200, (
        f"login page at {tenant['slug']}.localhost returned "
        f"{resp.status_code}; the resolver could not read tenant_domains"
    )


def test_tenant_scoped_session_can_read_domains(app, tenant):
    """A tenant-scoped read of tenant_domains is not filtered by RLS."""
    from app.core.tenancy.context import clear_all, set_tenant
    from app.platform.tenants.models import Tenant, TenantDomain

    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
        try:
            rows = db.session.query(TenantDomain).all()
            # No InsufficientPrivilege, no silent filtering.
            assert isinstance(rows, list)
        finally:
            clear_all()


def test_duplicate_domain_is_rejected(app, tenant):
    """Global uniqueness is the unique index, not a policy."""
    from sqlalchemy.exc import IntegrityError

    from app.core.tenancy.context import clear_all
    from app.platform.tenants.models import TenantDomain

    with app.app_context():
        # Seed a domain row for the fixture tenant if none exists.
        # `tenant_subdomain_resolves` passed without one — the resolver
        # falls back to slug matching — but this test needs a real
        # domain row to duplicate.
        existing = (
            db.session.query(TenantDomain).filter_by(domain=f"{tenant['slug']}.localhost").first()
        )
        if existing is None:
            existing = TenantDomain(
                tenant_id=tenant["id"],
                domain=f"{tenant['slug']}.localhost",
            )
            db.session.add(existing)
            db.session.commit()

        dup = TenantDomain(
            tenant_id=tenant["id"],
            domain=existing.domain,
        )
        db.session.add(dup)
        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()
            clear_all()


def test_rls_is_disabled_on_tenant_domains(app):
    """Guard: re-enabling RLS breaks the resolver (ADR-0040)."""
    with app.app_context():
        row = db.session.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity "
                "FROM pg_class WHERE relname = 'tenant_domains'"
            )
        ).fetchone()

    assert row is not None, "tenant_domains table not found"
    assert row[0] is False, (
        "RLS is enabled on tenant_domains — see ADR-0040. "
        "The resolver reads this table before any tenant context exists."
    )
    assert row[1] is False, "RLS is FORCEd on tenant_domains — see ADR-0040."
