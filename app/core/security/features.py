"""
Feature-flag route decorator.

`@require_feature("api_access")` aborts 404 when the flag is not
enabled for the current tenant.

404 is used, not 403, because a feature that isn't enabled is not
"forbidden" — it does not exist for this tenant. This matches the
industry pattern for paid features (Stripe, GitHub, etc.) and avoids
leaking the existence of a capability the tenant cannot use.

The check runs after `@login_required` and any `@require_permission`.
Order matters: authentication, then authorization, then feature
availability.
"""

from functools import wraps

from flask import abort

from ...tenants.features.services.feature_service import FeatureService


def require_feature(flag: str):
    """Decorator: abort 404 unless `flag` is enabled for the tenant.

    Usage:

        @bp.route("/api/keys")
        @login_required
        @require_permission("apikeys.read")
        @require_feature("api_access")
        def list_keys():
            ...
    """

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not FeatureService.is_enabled(flag):
                abort(404)
            return view(*args, **kwargs)

        return wrapper

    return decorator
