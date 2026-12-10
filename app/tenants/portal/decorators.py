"""Portal auth decorator (ADR-0050 R1.2).

Checks the current_member ContextVar (NOT Flask-Login's current_user),
redirects to /portal/login when absent. Flask-Login's @login_required
would send staff users to /auth/login - wrong flow.
"""

from functools import wraps

from flask import jsonify, redirect, request, url_for

from .context import get_current_member


def portal_login_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if get_current_member() is None:
            return redirect(url_for("portal.login", next=request.path))
        return f(*args, **kwargs)

    return wrapped


def portal_api_login_required(f):
    """JSON-variant of portal_login_required (ADR-0050 R6).

    Returns a 401 JSON body instead of redirecting. Used by
    /portal/api/* endpoints that the Flutter client calls directly.
    """

    @wraps(f)
    def wrapped(*args, **kwargs):
        if get_current_member() is None:
            return jsonify(
                {
                    "ok": False,
                    "error": "not_authenticated",
                }
            ), 401
        return f(*args, **kwargs)

    return wrapped
