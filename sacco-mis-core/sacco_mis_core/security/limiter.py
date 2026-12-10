"""Rate-limit key function (Phase C extraction, s141).

key_func is called by Flask-Limiter inside an active request context.
The limiter singleton itself stays in app.extensions and is resolved
lazily by the monorepo shim's __getattr__ (the extensions -> limiter ->
extensions cycle story still applies). Only key_func travels.

The tenancy dependency resolves from sacco_mis_core.tenancy.context
(extracted s136) -- this is what lets the package stand alone under
git filter-repo.
"""

from flask_limiter.util import get_remote_address

from sacco_mis_core.tenancy.context import get_tenant_id


def key_func():
    """Rate-limit key: per-tenant + per-IP when a tenant is known."""
    try:
        tid = get_tenant_id()
        ip = get_remote_address()
        return f"t:{tid}:ip:{ip}" if tid else f"ip:{ip}"
    except Exception:
        return get_remote_address()


__all__ = ["key_func"]
