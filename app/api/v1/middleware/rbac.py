"""JWT-aware permission decorator for /api/v1 (Phase 8.3 commit 6).

The existing @require_permission in app/core/security/rbac.py depends on
flask_login.current_user, which is None for JWT-authenticated requests.
This shim reads flask_jwt_extended.current_user instead, then delegates
the wildcard logic to rbac.has_permission (single source of truth).

Usage: must appear BELOW @jwt_required() so the identity is populated:

    @bp.route("/members", methods=["POST"])
    @jwt_required()
    @api_require_permission("members.write")
    def create_member():
        ...

On denial the response uses the standard Error envelope (403).
"""

from functools import wraps

from flask_jwt_extended import current_user

from ....core.security.rbac import has_permission
from ..errors import api_error


def api_require_permission(permission: str):
    """Decorator: 403 unless the JWT caller has `permission`."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not has_permission(current_user, permission):
                return api_error(
                    403,
                    code="forbidden",
                    message=f"Requires permission: {permission}.",
                )
            return view(*args, **kwargs)

        return wrapper

    return decorator
