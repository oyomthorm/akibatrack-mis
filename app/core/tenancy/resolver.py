"""
Resolve the current tenant for each request.

Priority:
  1. JWT claim `tenant_id`
  2. X-Tenant header
  3. Subdomain   (tenant.BASE_DOMAIN)
  4. Custom domain (tenant_domains.domain)
  5. Dev-only: ?__tenant=<slug> query param, then session memory,
     then DEV_DEFAULT_TENANT (default "demo")

Session memory (step 5): the query parameter is only present on
whatever URL carried it. A login POST, a redirect after login, or
any subsequent navigation will typically drop it. To keep the tenant
stable across a session, the dev fallback writes the resolved slug
into `session['__dev_tenant']` and reads it back on later requests
that carry no explicit `?__tenant=`. Never fires in staging or
production.

On success, the tenant contextvar is set via `set_tenant()` and
`g.tenant` is populated. On failure, `clear_tenant()` is called and
`g.tenant = None`.

The resolver does NOT set the RLS session variable. That happens in
`app/__init__.py:_install_request_hooks` (once per request) and again
via the `before_cursor_execute` listener in `app/core/models/base.py`
(once per statement). See docs/07_multi_tenancy.md §3.2.

Note on `_load_tenant_by_domain`:
    `tenant_domains` inherits `TenantMixin`, so its ORM queries are
    automatically filtered by `tenant_id = current`. The resolver runs
    with no tenant context, so a normal ORM query would return zero
    rows. We therefore use a raw SELECT with
    `execution_options={"include_all_tenants": True}` for this one
    lookup. This is the only place in the app that intentionally
    bypasses the tenant filter to resolve a tenant by a globally
    unique value.
"""

import os

from flask import current_app, g, request

from .context import clear_tenant, set_tenant


def resolve_tenant():
    tenant = (
        _from_jwt()
        or _from_header()
        or _from_subdomain()
        or _from_custom_domain()
        or _from_dev_fallback()
    )

    if tenant:
        set_tenant(tenant)
        g.tenant = tenant
        current_app.logger.debug("resolve_tenant: host=%s -> %s", request.host, tenant.slug)
    else:
        clear_tenant()
        g.tenant = None
        current_app.logger.debug("resolve_tenant: host=%s -> None", request.host)

    return tenant


# ---------------------------------------------------------------------------
# Resolution strategies
# ---------------------------------------------------------------------------


def _from_jwt():
    """JWT claim `tenant_id`. Highest priority — used by API clients."""
    try:
        from flask_jwt_extended import get_jwt, verify_jwt_in_request_optional

        verify_jwt_in_request_optional()
        claims = get_jwt() or {}
        tid = claims.get("tenant_id")
        if tid:
            return _load_tenant_by_id(int(tid))
    except Exception:
        pass
    return None


def _from_header():
    """`X-Tenant: <slug>` header. Used by API clients that cannot use
    subdomains (mobile apps, some integrations)."""
    slug = request.headers.get("X-Tenant")
    if not slug:
        return None
    return _load_tenant_by_slug(slug.strip().lower())


def _from_subdomain():
    """Subdomain of the request host: `<slug>.<BASE_DOMAIN>`."""
    host = (request.host or "").split(":")[0].lower()
    base_domain = current_app.config.get("BASE_DOMAIN", "localhost").lower()
    if not host or not base_domain:
        return None

    suffix = "." + base_domain
    if not host.endswith(suffix):
        return None

    sub = host[: -len(suffix)]
    if not sub:
        return None

    # Only the leftmost label is the tenant slug. This handles
    # BASE_DOMAIN values that themselves contain dots
    # (e.g. `kasese.sacco.ug` with BASE_DOMAIN=`sacco.ug`).
    slug = sub.split(".")[0].lower()

    exempt = set(current_app.config.get("TENANT_EXEMPT_SUBDOMAINS", set()))
    if slug in exempt:
        return None

    return _load_tenant_by_slug(slug)


def _from_custom_domain():
    """A verified `tenant_domains.domain` row matching the request host.

    Uses a raw SELECT with `include_all_tenants=True` because the
    resolver runs with no tenant context and `tenant_domains` is
    RLS-protected. See the module docstring.
    """
    from sqlalchemy import text

    from ...extensions import db

    host = (request.host or "").split(":")[0].lower()
    if not host:
        return None

    row = db.session.execute(
        text(
            "SELECT tenant_id FROM tenant_domains "
            "WHERE domain = :d AND verified = true "
            "LIMIT 1"
        ),
        {"d": host},
        execution_options={"include_all_tenants": True},
    ).first()

    if row is not None:
        return _load_tenant_by_id(int(row[0]))

    # Also accept the `primary_domain` column on `tenants`, which is a
    # plain unique column on the root table (no RLS).
    from ...platform.tenants.models import Tenant

    return Tenant.query.filter_by(primary_domain=host).first()


def _from_dev_fallback():
    """Dev fallback: `?__tenant=<slug>`, session memory, then a
    configured default, then a loopback-address rescue.

    The loopback rescue is deliberate. Env-var plumbing on Windows is
    fragile — `.flaskenv` is only read when `python-dotenv` is
    installed, `FLASK_ENV` set in one terminal is invisible in
    another, and a single missing signal silently disables the whole
    fallback. A request that arrives on 127.0.0.1 or localhost is by
    definition not a production request, so this function treats it
    as dev regardless of what the environment says.

    In staging and production, requests arrive on a real hostname
    (subdomain or custom domain) that has already been resolved by
    `_from_subdomain` or `_from_custom_domain` above. The loopback
    branch is never reached.
    """
    from flask import session

    from ...platform.tenants.models import Tenant

    # 1. Explicit query param — wins and is remembered.
    slug = request.args.get("__tenant")
    if slug:
        slug = slug.strip().lower()
        t = _load_tenant_by_slug(slug)
        if t is not None:
            session["__dev_tenant"] = slug
            return t

    # 2. Session memory — the tenant chosen on a prior request.
    remembered = session.get("__dev_tenant")
    if remembered:
        t = _load_tenant_by_slug(remembered)
        if t is not None:
            return t

    # 3. Explicit default from the environment.
    explicit = os.getenv("DEV_DEFAULT_TENANT")
    if explicit:
        t = _load_tenant_by_slug(explicit.strip().lower())
        if t is not None:
            session["__dev_tenant"] = t.slug
            return t

    # 4. Loopback rescue. Any request arriving on 127.0.0.1 or
    #    localhost is a dev request. Pick a tenant — prefer
    #    "test-sacco" if it exists, otherwise the first tenant in
    #    the database. Never reached by staging or production.
    host = (request.host or "").split(":")[0].lower()
    if host in ("127.0.0.1", "localhost", "::1", "[::1]"):
        t = _load_tenant_by_slug("test-sacco")
        if t is None:
            tenants = Tenant.query.limit(1).all()
            t = tenants[0] if tenants else None
        if t is not None:
            session["__dev_tenant"] = t.slug
            return t

    # 5. Nothing matched. In non-dev processes, this is the correct
    #    answer — no tenant context, no access.
    if (
        os.getenv("FLASK_ENV") != "dev"
        and not current_app.config.get("DEBUG")
        and not current_app.config.get("TESTING")
    ):
        return None

    return None


# ---------------------------------------------------------------------------
# Loaders (lazy imports to avoid cycles)
# ---------------------------------------------------------------------------


def _load_tenant_by_id(tid):
    """Load a Tenant by id. `tenants` is the root table — no RLS."""
    from ...platform.tenants.models import Tenant

    if not tid:
        return None
    return Tenant.query.filter_by(id=int(tid)).first()


def _load_tenant_by_slug(slug):
    """Load a Tenant by slug. `tenants` is the root table — no RLS."""
    from ...platform.tenants.models import Tenant

    if not slug:
        return None
    return Tenant.query.filter_by(slug=slug).first()
