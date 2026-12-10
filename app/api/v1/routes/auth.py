"""POST /api/v1/auth/login, /refresh, /logout (Phase 8.3, ADR-0050).

Login reuses AuthService.authenticate -- no credential logic duplicated.

Privileged roles (rbac.PRIVILEGED_ROLES) are rejected with 422
"2fa_required": the browser is the only 2FA path today. The API cannot
complete the TOTP challenge here, and issuing tokens for a privileged
user would silently bypass the second factor. Platform admins therefore
have no API login path -- they use the web console.

Refresh reads tenant_id from the token claim and loads the user with
include_all_tenants=True. resolve_tenant()'s _from_jwt() calls
verify_jwt_in_request_optional() with the default (refresh=False), so
refresh requests never resolve a tenant via the resolver; RLS would
otherwise hide the user row. Trust is anchored on the JWT signature,
the rt:{jti} marker, and the ver claim.

Logout is in the public-set so an unauthenticated POST reaches the view
and returns 401 via @jwt_required() rather than 404 from the tenant
gate. tokens.py issues one jti shared by the access and refresh pair;
logout revokes both (rt:{jti} deleted, revoked:{jti} set for the
access-token middleware commit 5 will add).
"""

from flask import g, jsonify, request
from flask_jwt_extended import get_jwt, jwt_required
from sqlalchemy import select

from ....core.security import tokens as token_lib
from ....core.security.rbac import PRIVILEGED_ROLES
from ....extensions import db, limiter
from ....redis_client import redis_client
from ....tenants.identity.models import User
from ....tenants.identity.services.auth_service import AuthService
from ..blueprint import bp
from ..errors import api_error


@bp.route("/auth/login", methods=["POST"])
@limiter.limit("10/minute")
def login():
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if not username or not password:
        return api_error(
            400,
            code="missing_credentials",
            message="username and password are required.",
        )

    tenant = getattr(g, "tenant", None)
    if tenant is None:
        return api_error(
            400,
            code="tenant_required",
            message="Tenant context required (X-Tenant header or subdomain).",
        )

    user, status, cached = AuthService.authenticate(
        username=username,
        password=password,
        tenant_id=tenant.id,
        ip=request.remote_addr or "",
    )

    if status == "locked":
        return api_error(
            429,
            code="account_locked",
            message="Account temporarily locked. Try again later.",
        )
    if status != "ok":
        return api_error(
            401,
            code="invalid_credentials",
            message="Invalid credentials.",
        )

    user_id, role_name, _totp_secret = cached

    if role_name in PRIVILEGED_ROLES:
        # Password was verified; 2FA cannot be completed in this endpoint.
        # Browser is the only 2FA path today.
        return api_error(
            422,
            code="2fa_required",
            message="This role must use 2FA. Use the web console to log in.",
        )

    # auth_service commits before returning; SQLAlchemy may have expired
    # attributes on the instance. Re-fetch under the current tenant
    # context so issue_tokens sees live role/token_version.
    user = db.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        return api_error(
            401,
            code="invalid_credentials",
            message="Invalid credentials.",
        )

    tokens = token_lib.issue_tokens(user, tenant)
    return jsonify(
        {
            "access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"],
            "expires_in": tokens["expires_in"],
            "user": {
                "id": user.id,
                "username": user.username,
                "role": role_name,
                "tenant_id": tenant.id,
            },
        }
    ), 200


@bp.route("/auth/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    claims = get_jwt()
    jti = claims.get("jti")
    sub = claims.get("sub")
    tenant_id = claims.get("tenant_id")
    ver = claims.get("ver")

    if not jti or not sub:
        return api_error(
            401,
            code="invalid_token",
            message="Malformed token.",
        )

    raw = redis_client.raw()
    if not raw.exists(f"rt:{jti}"):
        return api_error(
            401,
            code="refresh_revoked",
            message="Refresh token has been revoked.",
        )
    if raw.exists(f"revoked:{jti}"):
        return api_error(
            401,
            code="refresh_revoked",
            message="Refresh token has been revoked.",
        )

    try:
        uid = int(sub)
    except (TypeError, ValueError):
        return api_error(
            401,
            code="invalid_token",
            message="Malformed token.",
        )

    # Bypass RLS: no tenant was resolved from this refresh token
    # (_from_jwt only accepts access tokens). Trust the JWT signature.
    user = db.session.execute(
        select(User).where(User.id == uid).execution_options(include_all_tenants=True)
    ).scalar_one_or_none()
    if user is None:
        return api_error(
            401,
            code="invalid_token",
            message="User no longer exists.",
        )
    if (user.token_version or 0) != (ver or 0):
        # token_version was bumped (password change, revoke_all).
        return api_error(
            401,
            code="invalid_token",
            message="Token version mismatch.",
        )

    tenant = None
    if tenant_id is not None:
        from ....platform.tenants.models import Tenant

        tenant = db.session.get(Tenant, int(tenant_id))
        if tenant is None:
            return api_error(
                401,
                code="invalid_token",
                message="Tenant no longer exists.",
            )

    # Rotate: kill the old pair, issue a new one.
    raw.delete(f"rt:{jti}")
    token_lib.revoke_jti(jti, ttl_seconds=900)

    tokens = token_lib.issue_tokens(user, tenant)
    return jsonify(
        {
            "access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"],
            "expires_in": tokens["expires_in"],
        }
    ), 200


@bp.route("/auth/logout", methods=["POST"])
@jwt_required()
def logout():
    jti = get_jwt().get("jti")
    if jti:
        raw = redis_client.raw()
        raw.delete(f"rt:{jti}")
        token_lib.revoke_jti(jti, ttl_seconds=900)
    return "", 204
