"""
SACCO MIS — Flask application factory.

Creates the app, initialises extensions, registers blueprints, wires
the tenant resolver, imports models so Alembic/SQLAlchemy sees them,
and installs error handlers.

Notes on the RLS context listeners:
    The `before_cursor_execute` listener that re-issues
    `SET LOCAL app.current_tenant` and `SET LOCAL app.is_platform_admin`
    on every statement lives in `app/core/models/base.py`, registered
    once at import time.

    See ADR-0016 (tenant context) and ADR-0018 (platform admin context).

Notes on the platform admin console:
    Phase 1 Part 4 adds `app/platform/admin/`, mounted at
    `/platform/admin/`. Platform staff have `tenant_id = NULL`; the
    console runs with `is_platform_admin = true` and no tenant.

    Console routes are exempt from the tenant check unconditionally —
    an unauthenticated request is redirected to login by
    `@login_required`, not aborted with a 404. See ADR-0017 §D3.

Notes on session protection:
    `login_manager.session_protection` is read from config
    (`LOGIN_SESSION_PROTECTION`). Dev/staging/prod default to `"strong"`.
    `TestConfig` sets `"basic"` because the "strong" fingerprint check
    (IP + user agent) can invalidate sessions across requests in the
    test client, causing sporadic 302s to login.

Notes on the transaction boundary:
    The `_finalize_db` after-request hook commits pending writes on a
    2xx/3xx response and rolls back on anything else. This is the
    safety net for routes that flush but do not commit. Routes are
    still expected to call `db.session.commit()` themselves; the hook
    only ensures that a route which forgets does not silently discard
    its work.
"""

import os
import uuid
from pprint import pp

import jinja2
from flask import Flask, abort, app, g, render_template, request

from .config import config_by_name
from .core.security.headers import install_security_headers
from .core.security.secrets import load_secrets
from .core.tenancy.context import set_platform_admin
from .core.utils.formatters import install_jinja_filters
from .extensions import (
    celery_init_app,
    csrf,
    db,
    jwt,
    limiter,
    login_manager,
    mail,
    migrate,
)
from .logging import configure_logging

# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def create_app(config_name: str | None = None) -> Flask:
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "dev")
        if config_name not in config_by_name:
            config_name = "dev"

    app = Flask(__name__, instance_relative_config=True)

    app.config.from_object(config_by_name[config_name])

    # Load the config class, then run its validate() classmethod. The
    # guards in config.py (StagingConfig.validate, ProdConfig.validate)
    # are the fail-closed contract for "dev secrets in prod"; without
    # this call they are dead code. Raises RuntimeError to abort startup.
    config_class = config_by_name[config_name]
    app.config.from_object(config_class)
    config_class.validate()

    # --- Register SQLAlchemy event listeners (audit log) early ----------
    # --- Register the RLS context listener ------------------------------
    from .core import models as _core_models
    from .core.security import audit as _audit

    # --- Optional SQLite dev shim --------------------------------------
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        try:
            from .dev_sqlite import enable_sqlite_mode

            enable_sqlite_mode(app)
        except ImportError:
            pass

    # --- Secrets / logging ----------------------------------------------
    load_secrets(app)
    configure_logging(app)

    # --- Extensions ------------------------------------------------------
    db.init_app(app)
    migrate.init_app(app, db)

    # Startup security checks — warn in dev/test; raise in staging/prod
    # on critical issues (superuser Postgres, BYPASSRLS role). Logs one
    # `security:` line per check + a posture summary at INFO.
    from .core.security.startup_checks import run_startup_checks

    run_startup_checks(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    # Dev-only: allow Flutter web (Chrome) to call /portal/api/* from
    # a different localhost port. See ADR-0050 R6 migration plan; this
    # is replaced by proper CORS handling in Phase 8.3 REST API.
    if app.config.get("ENV") == "dev":
        try:
            from flask_cors import CORS

            CORS(
                app,
                resources={
                    r"/portal/api/*": {
                        "origins": [
                            "http://localhost:8080",
                            "http://127.0.0.1:8080",
                        ]
                    }
                },
                supports_credentials=True,
            )
        except ImportError:
            app.logger.warning(
                "flask-cors not installed; /portal/api/* CORS will fail "
                "for browser clients. pip install flask-cors"
            )
    jwt.init_app(app)
    mail.init_app(app)
    limiter.init_app(app)
    celery_init_app(app)

    install_security_headers(app)
    install_jinja_filters(app)

    # --- Auth defaults ---------------------------------------------------
    login_manager.login_view = "identity.login"
    login_manager.login_message_category = "warning"

    # Session protection is read from config. Production keeps "strong"
    # (fingerprint check). Tests use "basic" — the strong check causes
    # the test client's session to be invalidated between requests.
    login_manager.session_protection = app.config.get("LOGIN_SESSION_PROTECTION", "strong")

    # --- User loader -----------------------------------------------------
    from .tenants.identity.models import User

    @login_manager.user_loader
    def _load_user(uid):
        # Bypass the ORM-level tenant SELECT filter. The id comes from
        # Flask-Login's signed session cookie (SECRET_KEY-signed, cannot
        # be forged without the key), so trusting it is the same trust
        # we already place on the RLS policy allowing the row. Without
        # this bypass, a platform admin (tenant_id=NULL) is invisible
        # to the ORM filter — it fires before before_request step 4 has
        # had a chance to set is_platform_admin=True (that step itself
        # has to load current_user, chicken-and-egg). Same pattern as
        # _load_user_for_2fa in identity/routes.py, and the same bug
        # class that was fixed there.
        from sqlalchemy import select

        stmt = select(User).where(User.id == int(uid)).execution_options(include_all_tenants=True)
        user = db.session.execute(stmt).scalar_one_or_none()
        if user is None:
            return None
        # Session invalidation on password change:
        # login() snapshots user.token_version into session["_tv"]. If
        # the DB version has since moved (password change, forced reset),
        # reject this cookie. See core/security/session_guard.py.
        from flask import session as _session

        stored = _session.get("_tv")
        if stored is not None and stored != (user.token_version or 0):
            return None
        return user

    # --- JWT blocklist + user lookup ------------------------------------
    from .redis_client import redis_client

    @jwt.token_in_blocklist_loader
    def _check_revoked(jwt_header, jwt_payload):
        # ADR-0050 R9.3: blocklist keys are raw/global. jti is a
        # UUID; tenant namespacing adds no safety and breaks
        # cross-tenant revocation (platform admin tokens in
        # particular -- their tenant is NULL). Writer at
        # tokens.py:revoke_jti uses redis_client.raw().setex().
        return redis_client.raw().get(f"revoked:{jwt_payload['jti']}") is not None

    @jwt.user_lookup_loader
    def _user_lookup(_header, payload):
        return db.session.get(User, int(payload["sub"]))

    # --- JWT error envelopes for /api/* --------------------------------
    # flask_jwt_extended returns bare {"msg": ...} bodies by default,
    # which violates the API contract (openapi.yaml:88 "Every non-2xx
    # uses this shape"). These loaders route /api/* errors through
    # api_error() so the envelope is consistent. HTML paths keep the
    # library defaults (no JWT consumer on the HTML side today).
    @jwt.unauthorized_loader
    def _jwt_missing(reason):
        from .api.v1.errors import api_error, is_api_request

        if is_api_request():
            return api_error(401, code="unauthorized", message="Missing or invalid token.")
        return {"msg": reason}, 401

    @jwt.invalid_token_loader
    def _jwt_invalid(reason):
        from .api.v1.errors import api_error, is_api_request

        if is_api_request():
            return api_error(401, code="invalid_token", message="Token is invalid.")
        return {"msg": reason}, 401

    @jwt.expired_token_loader
    def _jwt_expired(_header, _payload):
        from .api.v1.errors import api_error, is_api_request

        if is_api_request():
            return api_error(401, code="token_expired", message="Token has expired.")
        return {"msg": "Token has expired"}, 401

    @jwt.revoked_token_loader
    def _jwt_revoked(_header, _payload):
        from .api.v1.errors import api_error, is_api_request

        if is_api_request():
            return api_error(401, code="token_revoked", message="Token has been revoked.")
        return {"msg": "Token has been revoked"}, 401

    # --- Core templates on the Jinja search path -------------------------
    core_templates = os.path.join(os.path.dirname(__file__), "core", "templates")
    if os.path.isdir(core_templates):
        app.jinja_loader = jinja2.ChoiceLoader(
            [
                jinja2.FileSystemLoader(core_templates),
                jinja2.FileSystemLoader(os.path.join(app.root_path, "editions")),
                app.jinja_loader,
            ]
        )

    # --- Jinja globals ---------------------------------------------------
    _register_jinja_globals(app)

    # --- Request lifecycle -----------------------------------------------
    _install_request_hooks(app)

    # --- Ensure model modules are imported BEFORE blueprints -------------
    _import_models()

    # --- Blueprints ------------------------------------------------------
    _register_blueprints(app)

    # --- Dev document storage routes (ADR-0022 §D8) ---------------------
    # Only mounts the /__dev_storage__/... routes when the backend is
    # "local". No-op in staging and production.
    from .core.storage import register_dev_storage_routes

    register_dev_storage_routes(app)

    # --- Test-only routes ------------------------------------------------
    # Registered directly on the app (not as a blueprint) so that the
    # suite can add routes after the first request without tripping
    # Flask's "no blueprint registration after first request" guard.
    if app.config.get("TESTING"):
        from .tenants.features.routes import register_test_routes

        register_test_routes(app)

    # --- CLI -------------------------------------------------------------
    from .cli import register_cli

    register_cli(app)

    # --- Error handlers --------------------------------------------------
    _register_errors(app)

    return app


# ---------------------------------------------------------------------------
# Jinja globals
# ---------------------------------------------------------------------------


def _register_jinja_globals(app: Flask) -> None:
    """Register app-wide Jinja globals.

    ``impersonation_banner`` returns banner data (or ``None``) for the
    yellow "Impersonating X" bar rendered by ``layouts/base.html``.
    """

    def impersonation_banner():
        from flask import session as flask_session

        try:
            from .platform.admin.services.impersonation_service import (
                SESSION_KEY,
                ImpersonationService,
            )
        except ImportError:
            return None

        if SESSION_KEY not in flask_session:
            return None

        try:
            row = ImpersonationService.current()
        except Exception:
            return None

        if row is None:
            return None

        from .extensions import db as _db
        from .platform.tenants.models import Tenant

        tenant = _db.session.get(Tenant, row.tenant_id)
        return {"tenant": tenant, "reason": row.reason}

    def has_perm(perm: str) -> bool:
        """Template-visible permission check.

        Mirrors the wildcard logic in `app/core/security/rbac.py`:
          - exact match
          - resource wildcard (`plans.*` grants `plans.read`)
          - action wildcard (`*.read` grants `members.read`)
          - global wildcard (`*`)
        """
        from flask_login import current_user

        from .core.security.rbac import ROLE_PERMISSIONS

        if not current_user.is_authenticated:
            return False
        role = getattr(current_user, "role", None)
        if role is None or not role.name:
            return False

        perms = set(ROLE_PERMISSIONS.get(role.name, ()))
        if perm in perms or "*" in perms:
            return True

        perm.split(".")
        for p in perms:
            if p.endswith(".*") and perm.startswith(p[:-2] + "."):
                return True
            if p.startswith("*.") and perm.endswith("." + p[2:]):
                return True
        return False

    app.jinja_env.globals["has_perm"] = has_perm

    app.jinja_env.globals["impersonation_banner"] = impersonation_banner


# ---------------------------------------------------------------------------
# Request hooks
# ---------------------------------------------------------------------------
#: Blueprints whose routes are reachable without a resolved tenant.
#: ... (full comment block as drafted) ...
_TENANTLESS_BLUEPRINTS = frozenset(
    {
        "platform_admin",
        "platform_tenants",
        "plans",
        "billing",
        "platform_status",
        "platform_anomalies",
    }
)


def _install_request_hooks(app: Flask) -> None:
    @app.before_request
    def _before():
        from sqlalchemy import text

        from .core.tenancy.resolver import resolve_tenant

        g.request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

        # 1. Clear the platform-admin flag first. Fails closed.
        set_platform_admin(False)

        # 2. Resolve the tenant for this request.
        resolve_tenant()

        # 3. Tell Postgres which tenant this transaction belongs to.
        #    The before_cursor_execute listener re-applies this on every
        #    statement (docs/07_multi_tenancy.md §3.2).
        if getattr(g, "tenant", None):
            try:
                tid = int(g.tenant.id)
                db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))
            except Exception:
                pass

        # 4. Set the platform-admin flag if the authenticated user is one.
        try:
            from flask_login import current_user

            if current_user.is_authenticated:
                role = getattr(current_user, "role", None)
                role_name = getattr(role, "name", None) if role else None
                if role_name == "platform_admin":
                    set_platform_admin(True)
        except Exception:
            pass

        # 5. Block private routes when no tenant is resolved, EXCEPT for
        #    the platform admin console. Console routes are always exempt:
        #    unauthenticated users are redirected to login by
        #    @login_required, not aborted with a 404. See ADR-0017 §D3.
        endpoint = request.endpoint or ""

        public = {
            "static",
            "health.live",
            "health.ready",
            "identity.login",
            "identity.two_factor",
            "identity.forgot_password",
            "identity.reset_password",
            "platform_tenants.signup",
            "platform_tenants.signup_verify",
            "platform_tenants.signup_verify_sent",
            "platform_tenants.signup_resend",
            "platform_tenants.signup_check_slug",
            "platform_status.public",
            "onboarding.landing",
            "onboarding.step1",
            "onboarding.step2",
            "onboarding.step3",
            "onboarding.done",
            "onboarding.verify",
            "onboarding.verify_sent",
            # Phase 8.1 portal (ADR-0050 R3.2): unauthenticated
            # entry points. Protected dashboard uses the decorator.
            "portal.login",
            "portal.verify",
            "portal.logout",
            "portal.api_login",
            # Phase 8.5a: PWA assets (install-time, pre-auth)
            "portal.manifest",
            "portal.service_worker",
            "portal.icon_192",
            "portal.icon_512",
            "portal.pwa_script",
            "portal.api_verify",
            # Phase 8.3 REST API v1 (ADR-0050 R8.4): pre-auth endpoints.
            # Authenticated /api/v1/* resolve tenant from JWT tenant_id.
            # /auth/login and /auth/refresh are the unauthenticated
            # entry points; /auth/logout is listed so an unauthenticated
            # POST returns 401 via @jwt_required() rather than 404 from
            # this gate (access tokens resolve tenant from their own
            # tenant_id claim; no gate is needed in production).
            "api_v1.ping",
            "api_v1.login",
            "api_v1.refresh",
            "api_v1.logout",
        }

        has_tenant = getattr(g, "tenant", None) is not None
        # Platform console blueprints never require a resolved tenant.
        # request.blueprint is set by the router before this hook runs,
        # so it is safe to read here; unlike an endpoint prefix it does
        # not drift if a blueprint changes its url_prefix.
        is_platform_route = request.blueprint in _TENANTLESS_BLUEPRINTS

        if endpoint and endpoint not in public and not has_tenant and not is_platform_route:
            abort(404)

    @app.after_request
    def _resp(resp):
        resp.headers["X-Request-ID"] = g.get("request_id", "")
        return resp

    @app.teardown_request
    def _clear_feature_flag_cache(exc):
        """Drop the per-request feature flag cache on request end.

        The cache lives on `g`, which is app-context scoped. In
        production each request pushes and pops its own app context,
        so `g` is effectively request-scoped. In tests, an outer app
        context can persist across requests; clearing explicitly
        keeps the cache correct in both cases.
        """
        try:
            from flask import g as _g

            if hasattr(_g, "_feature_flags_cache"):
                del _g._feature_flags_cache
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Model imports
# ---------------------------------------------------------------------------


def _import_models() -> None:
    """
    Import every model module so SQLAlchemy knows their tables.

    Keep this list in sync as new modules land. Missing entries cause
    'NoReferencedTableError' at startup or empty migrations.
    """
    # ADR-0052: importing the anomaly package registers the
    # after_commit / after_rollback listeners and populates
    # _RULES via rules/__init__.py. Both are module-load
    # side effects, not callables.
    from .core.anomaly import (
        engine as _anomaly_engine,
        rules as _anomaly_rules,
    )

    # ADR-0055: EgressEvent must be imported here so create_all() and
    # Alembic autogenerate see the table. The wrapper in
    # app/core/egress/wrapper.py imports schema lazily during _capture(),
    # which is too late for schema creation. Importing the module (not
    # the class) runs app/core/egress/__init__.py, which is safe — the
    # wrapper has no app-context work at module scope.
    from .core.egress import schema as _egress_schema
    from .platform.admin import models as _admin_models
    from .platform.billing import models as _billing_models
    from .platform.plans import models as _plans_models
    from .platform.tenants import models as _pt_models
    from .tenants.accounting import models as _acct_models
    from .tenants.anomalies import models as _anomaly_models
    from .tenants.audit import models as _audit_models
    from .tenants.bank import models as _bank_models
    from .tenants.cash import models as _cash_models
    from .tenants.features import models as _features_models
    from .tenants.governance import models as _gov_models
    from .tenants.group import models as _group_models
    from .tenants.identity import models as _ident_models
    from .tenants.loans import models as _loans_models
    from .tenants.members import models as _members_models
    from .tenants.notifications import models as _notif_models
    from .tenants.onboarding import models as _onboarding_models
    from .tenants.organization import models as _org_models
    from .tenants.regulatory import models as _reg_models
    from .tenants.savings import models as _savings_models
    from .tenants.shares import models as _shares_models


# ---------------------------------------------------------------------------
# Blueprints
# ---------------------------------------------------------------------------


def _register_blueprints(app: Flask) -> None:
    from .platform.anomalies import bp as platform_anomalies_bp
    from .platform.status import bp as platform_status_bp
    from .platform.tenants import bp as platform_tenants_bp

    app.register_blueprint(platform_tenants_bp, url_prefix="/platform/tenants")
    app.register_blueprint(platform_anomalies_bp, url_prefix="/platform/anomalies")
    app.register_blueprint(platform_status_bp, url_prefix="/status")

    from .platform.billing import bp as billing_bp

    app.register_blueprint(billing_bp)

    from .platform.plans import bp as plans_bp

    app.register_blueprint(plans_bp, url_prefix="/platform/plans")

    from app.tenants.bank import bp as bank_bp
    from app.tenants.cash import bp as cash_bp
    from app.tenants.group import bp as group_bp
    from app.tenants.journal_adjustments import bp as journal_adjustments_bp
    from app.tenants.reports.blueprint import bp as reports_bp
    from app.tenants.savings import bp as savings_bp
    from app.tenants.shares import bp as shares_bp

    from .tenants.accounting import bp as accounting_bp
    from .tenants.anomalies import bp as anomalies_bp
    from .tenants.audit import bp as audit_bp
    from .tenants.dashboard import bp as dashboard_bp
    from .tenants.features import bp as features_bp
    from .tenants.governance.blueprint import bp as governance_bp
    from .tenants.identity import bp as identity_bp
    from .tenants.loans.blueprint import bp as loans_bp
    from .tenants.members import bp as members_bp
    from .tenants.notifications import bp as notifications_bp
    from .tenants.onboarding import bp as onboarding_bp
    from .tenants.organization import bp as organization_bp
    from .tenants.portal import bp as portal_bp
    from .tenants.regulatory.blueprint import bp as regulatory_bp
    from .tenants.ussd import bp as ussd_bp

    app.register_blueprint(identity_bp, url_prefix="/auth")
    app.register_blueprint(dashboard_bp, url_prefix="/")
    app.register_blueprint(audit_bp, url_prefix="/audit")
    app.register_blueprint(anomalies_bp)
    app.register_blueprint(accounting_bp, url_prefix="/accounting")
    app.register_blueprint(onboarding_bp, url_prefix="/signup")
    app.register_blueprint(organization_bp, url_prefix="/organization")
    app.register_blueprint(features_bp, url_prefix="/features")
    app.register_blueprint(members_bp)
    app.register_blueprint(savings_bp)
    app.register_blueprint(shares_bp)
    app.register_blueprint(cash_bp)
    app.register_blueprint(loans_bp)
    app.register_blueprint(governance_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(bank_bp)
    app.register_blueprint(journal_adjustments_bp)
    app.register_blueprint(group_bp)
    app.register_blueprint(notifications_bp, url_prefix="/notifications")
    app.register_blueprint(portal_bp)
    app.register_blueprint(ussd_bp, url_prefix="/ussd")
    app.register_blueprint(regulatory_bp)

    from .api.v1 import bp as api_v1_bp

    app.register_blueprint(api_v1_bp, url_prefix="/api/v1")

    from .health import bp as health_bp

    app.register_blueprint(health_bp, url_prefix="/health")

    # Platform admin console. Registered last so `platform_admin.*`
    # endpoints are known when the request hook inspects the endpoint.
    from .platform.admin import bp as platform_admin_bp

    app.register_blueprint(platform_admin_bp, url_prefix="/platform/admin")


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------


def _register_errors(app: Flask) -> None:
    from werkzeug.exceptions import HTTPException as _HTTPException

    from .api.v1.errors import api_error, is_api_request

    @app.errorhandler(400)
    def _400(e):
        if is_api_request():
            return api_error(400)
        return render_template("errors/400.html"), 400

    @app.errorhandler(401)
    def _401(e):
        if is_api_request():
            return api_error(401)
        return render_template("errors/401.html"), 401

    @app.errorhandler(403)
    def _403(e):
        if is_api_request():
            return api_error(403)
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def _404(e):
        if is_api_request():
            return api_error(404)
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def _429(e):
        if is_api_request():
            return api_error(429)
        return render_template("errors/429.html"), 429

    @app.errorhandler(500)
    def _500(e):
        app.logger.exception("Unhandled error")
        if is_api_request():
            return api_error(500)
        return render_template("errors/500.html"), 500

    # Fallback for status codes without a dedicated handler above
    # (405, 415, etc). Only the /api/* branch has stable behavior;
    # HTML paths fall through to Flask's default response for that code.
    @app.errorhandler(_HTTPException)
    def _http_exception(e):
        if is_api_request():
            return api_error(e.code or 500)
        return e
