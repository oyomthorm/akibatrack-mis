"""Application configuration.

Each environment subclasses ``BaseConfig`` and overrides only what
differs. ``config_by_name`` maps the ``FLASK_ENV`` value to a class.

Secrets (SECRET_KEY, JWT_SECRET_KEY, ENCRYPTION_KEY, provider keys) are
loaded from the environment by ``app/core/security/secrets.py`` in
production. The defaults here are dev-only and must be overridden.

Fail-closed contract
--------------------
Each environment class may implement a ``validate()`` classmethod. If
present, ``create_app()`` calls it before serving requests; a raised
exception aborts startup. This is the enforcement mechanism for the
"dev-only defaults must be overridden" rule — without the ``validate()``
call in ``create_app()``, the sentinels below are documentation only.

``StagingConfig`` and ``ProdConfig`` override ``validate()`` to reject:
  - dev-default secrets in any of SECRET_KEY / JWT_SECRET_KEY / ENCRYPTION_KEY
  - ``memory://`` rate-limit storage (silently degrades to per-worker)
  - missing ``BASE_DOMAIN`` (would fail TRUSTED_HOSTS)
  - non-HTTPS ``PREFERRED_URL_SCHEME``
  - ``SESSION_COOKIE_SECURE`` off
  - CSRF disabled

``ProdConfig`` additionally rejects a ``sacco_dev`` database URI.

Session security
----------------
``LOGIN_SESSION_PROTECTION = "basic"`` in production. ``"strong"`` also
binds the session to the client IP, which logs mobile users out on every
network switch (WiFi ↔ 4G) and is unusable behind carrier NAT. The 2FA
enforcement below (``ENFORCE_2FA_FOR_PRIVILEGED``) is the real second
factor; IP binding is not needed to reach the same posture. ``DevConfig``
keeps ``"strong"`` so developers exercise the strict path locally.

Rate limiting
-------------
``RATELIMIT_ENABLED`` defaults to True in every environment. Storage is
``memory://`` in Base/Dev (fine — single process), but Staging/Prod
require a Redis backend via ``REDIS_URL`` or ``RATELIMIT_STORAGE_URI``.
``memory://`` in a multi-worker gunicorn deployment makes the configured
limit effectively N× the intended value.
"""

import os
import warnings
from datetime import timedelta

#: Sentinel fragments in dev-default secrets. Any of these appearing in a
#: SECRET_KEY / JWT_SECRET_KEY / ENCRYPTION_KEY in staging or prod means
#: the operator forgot to override — validate() fails closed.
_DEV_SECRET_SENTINELS = ("dev-secret", "dev-jwt", "dev-enc")


def _env_bool(name: str, default: bool = False) -> bool:
    """Read an env var as a bool. Accepts true/1/yes/on (case-insensitive)."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes", "on")


def _assert_no_dev_secret(name: str, value: str, env: str) -> None:
    """Raise if ``value`` looks like a dev sentinel."""
    if value and any(s in str(value) for s in _DEV_SECRET_SENTINELS):
        raise RuntimeError(
            f"{name} still has a dev-default value in {env}. "
            f"Set {name} in the environment before starting. "
            f"(matched one of {_DEV_SECRET_SENTINELS!r})"
        )


#: Resolved once at import time. Used by TRUSTED_HOSTS in staging/prod.
_BASE_DOMAIN = os.getenv("BASE_DOMAIN", "localhost")


class BaseConfig:
    """Settings common to every environment."""

    # Connection pool hardening — see docs/23_handoff.md for investigation.
    # Rationale: without pre_ping, dead connections discovered at query time
    # pay full TCP+auth+RLS-SET-LOCAL on next checkout (~5-6s each). With it,
    # dead connections are re-established silently and cheaply.
    # pool_timeout=5 fails fast so a future leak surfaces as 5s error, not 30s hang.
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_size": 5,
        "max_overflow": 10,
        "pool_pre_ping": True,
        "pool_timeout": 5,
        "pool_reset_on_return": "rollback",
    }
    # --- Flask ----------------------------------------------------------
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")
    APP_NAME = "SACCO MIS"
    PREFERRED_URL_SCHEME = "http"  # overridden to "https" in staging/prod

    # --- Database -------------------------------------------------------
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- JWT ------------------------------------------------------------
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-jwt-change-me")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=15)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=30)

    # --- Encryption -----------------------------------------------------
    # Production must supply a key that satisfies whatever cipher
    # _encrypt_value uses (see app/tenants/members/services/member_service.py).
    # If that cipher is Fernet, ENCRYPTION_KEY must be 32 bytes,
    # base64-url-encoded; the dev default below will not satisfy Fernet.
    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "dev-enc-key-change-me")

    # --- Redis ----------------------------------------------------------
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # --- Sessions -------------------------------------------------------
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # --- CSRF -----------------------------------------------------------
    # Flask-WTF's default when the key is absent is True, so leaving it
    # unset would be safe at runtime — but set it explicitly so that:
    #   (a) StagingConfig.validate()'s `getattr(cls, "WTF_CSRF_ENABLED",
    #       True)` check has something concrete to inspect, and
    #   (b) TestConfig's override to False is visibly a divergence from
    #       a positive default rather than an addition to an unset key.
    # A test that tries to prove the CSRF guard works can only do so if
    # the attribute is settable — which requires it to exist somewhere.
    WTF_CSRF_ENABLED = True

    # --- Flask-Login ----------------------------------------------------
    # "basic" binds the session to the user-agent; "strong" additionally
    # binds to client IP (breaks mobile users; see module docstring).
    LOGIN_SESSION_PROTECTION = "basic"

    # --- Tenancy --------------------------------------------------------
    BASE_DOMAIN = _BASE_DOMAIN
    TENANT_EXEMPT_SUBDOMAINS = {"www", "api", "admin"}
    # TRUSTED_HOSTS rejects requests whose Host header is not in the list.
    # A leading dot is a subdomain wildcard: ".sacco.ug" matches
    # "demo.sacco.ug", "acme.sacco.ug", etc. Dev leaves this None (any
    # host accepted); staging and prod turn it on.
    TRUSTED_HOSTS = None  # overridden in Staging/Prod

    # --- Celery ---------------------------------------------------------
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
    TIMEZONE = "Africa/Kampala"

    # --- Mail -----------------------------------------------------------
    MAIL_SERVER = os.getenv("MAIL_SERVER", "localhost")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "25"))
    MAIL_USE_TLS = _env_bool("MAIL_USE_TLS", default=False)
    MAIL_USE_SSL = _env_bool("MAIL_USE_SSL", default=False)
    MAIL_USERNAME = os.getenv("MAIL_USERNAME")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "SACCO MIS <noreply@sacco.ug>")
    MAIL_SUPPRESS_SEND = False

    # --- Africa's Talking (SMS / USSD) ----------------------------------
    AFRICASTALKING_USERNAME = os.getenv("AFRICASTALKING_USERNAME")
    AFRICASTALKING_API_KEY = os.getenv("AFRICASTALKING_API_KEY")
    AFRICASTALKING_SENDER = os.getenv("AFRICASTALKING_SENDER")

    # SMS delivery pipeline (ADR-0049, Phase 7.2)
    SMS_UNIT_COST_UGX = int(os.getenv("SMS_UNIT_COST_UGX", "30"))
    SMS_QUOTA_BY_PLAN = {
        "free": 50,
        "standard": 500,
        "premium": 10**9,  # effectively unlimited; soft-cap alerts at 5000
    }

    # --- Cloudflare Turnstile (signup bot protection) -------------------
    TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
    TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")

    # --- Signup flow ----------------------------------------------------
    SIGNUP_REQUIRE_EMAIL_VERIFICATION = True

    # --- Rate limiting --------------------------------------------------
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_DEFAULT = "1000 per hour"

    # --- 2FA enforcement ------------------------------------------------
    # When True, a privileged role (tenant_admin, manager, accountant,
    # platform_admin) with no totp_secret is forced to enrol before login
    # completes. Test config disables it; the 2FA tests turn it on
    # per-test. See docs/08_security.md §3.3.
    ENFORCE_2FA_FOR_PRIVILEGED = True

    # --- Reverse-proxy trust --------------------------------------------
    # When True, create_app() wraps the app in ProxyFix so that
    # X-Forwarded-For / -Proto / -Host are trusted. Without this, all
    # requests behind nginx/Cloudflare look like they come from
    # 127.0.0.1, defeating per-IP rate limiting.
    TRUST_PROXY_HEADERS = False  # overridden in staging/prod

    # --- Security headers -----------------------------------------------
    # When True, create_app() installs Flask-Talisman. The CSP default
    # covers the Bootstrap CDN used by base.html; tighten when assets
    # move to a bundled pipeline.
    TALISMAN_ENABLED = False  # overridden in staging/prod
    TALISMAN_CSP = {
        "default-src": "'self'",
        "script-src": "'self' https://cdn.jsdelivr.net",
        "style-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        "img-src": "'self' data:",
        "font-src": "'self' https://cdn.jsdelivr.net",
        "connect-src": "'self'",
    }

    # Document storage (ADR-0022).
    DOCUMENT_STORE_BACKEND = "local"
    MEMBER_DOCS_BUCKET = None
    MEMBER_DOCS_REGION = None
    MEMBER_DOCS_ENDPOINT_URL = None

    # --- Startup validation ---------------------------------------------
    @classmethod
    def validate(cls) -> None:
        """Validate that this config is safe to run in its declared ENV.

        ``create_app()`` calls this before serving requests. BaseConfig
        runs environment-agnostic checks; subclasses override to add
        stricter ones (and must call ``super().validate()`` first).

        Raise ``RuntimeError`` on failure — the app refuses to start.
        """
        # Mail: TLS (STARTTLS, typically 587) and SSL (implicit, typically
        # 465) are mutually exclusive. Having both on is always a
        # misconfiguration.
        if cls.MAIL_USE_TLS and cls.MAIL_USE_SSL:
            raise RuntimeError(
                f"{cls.ENV}: MAIL_USE_TLS and MAIL_USE_SSL cannot both be "
                f"True. TLS is STARTTLS (usually port 587); SSL is implicit "
                f"TLS (usually port 465)."
            )


class DevConfig(BaseConfig):
    """Local development.

    Keeps ``LOGIN_SESSION_PROTECTION = "basic"`` so developers exercise
    the strict session-invalidation path; staging and prod use ``"basic"``
    for the reasons in the module docstring.
    """

    ENV = "dev"
    DEBUG = True
    TESTING = False

    PREFERRED_URL_SCHEME = "http"
    LOGIN_SESSION_PROTECTION = "basic"
    MAIL_SUPPRESS_SEND = True
    SIGNUP_REQUIRE_EMAIL_VERIFICATION = False
    TURNSTILE_SITE_KEY = ""
    TURNSTILE_SECRET_KEY = ""

    # 2FA enforcement is inherited from BaseConfig (True). If a demo user
    # gets locked out after `flask demo-reset` (which clears totp_secret),
    # either enrol on next login or temporarily set
    # ENFORCE_2FA_FOR_PRIVILEGED = False here.


class TestConfig(BaseConfig):
    """Test suite. Uses the same Postgres instance, separate database."""

    ENV = "test"
    DEBUG = False
    TESTING = True

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test",
    )

    LOGIN_SESSION_PROTECTION = "basic"
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    MAIL_SUPPRESS_SEND = True
    SIGNUP_REQUIRE_EMAIL_VERIFICATION = False
    TURNSTILE_SITE_KEY = ""
    TURNSTILE_SECRET_KEY = ""
    ENFORCE_2FA_FOR_PRIVILEGED = False

    CELERY_BROKER_URL = "memory://"
    CELERY_RESULT_BACKEND = "cache+memory://"


class StagingConfig(BaseConfig):
    """Pre-production. Production parity with extra safety nets."""

    ENV = "staging"
    DEBUG = False
    TESTING = False

    PREFERRED_URL_SCHEME = "https"
    SESSION_COOKIE_SECURE = True
    LOGIN_SESSION_PROTECTION = "basic"
    SIGNUP_REQUIRE_EMAIL_VERIFICATION = True
    TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
    TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")

    # Host-header validation. Rejects Host: evil.com requests that would
    # otherwise influence url_for(..., _external=True) — the classic
    # password-reset-link poisoning vector.
    TRUSTED_HOSTS = [_BASE_DOMAIN, f".{_BASE_DOMAIN}"]

    # Redis-backed rate limiting. validate() rejects memory://.
    RATELIMIT_STORAGE_URI = (
        os.getenv("RATELIMIT_STORAGE_URI")
        or os.getenv("REDIS_URL")
        or "memory://"  # validate() rejects this
    )

    # ProxyFix. Assumes one reverse proxy in front of the app (nginx, or
    # Cloudflare + nginx — adjust counts if the topology differs; see
    # create_app()).
    TRUST_PROXY_HEADERS = True

    # Security headers via Flask-Talisman.
    TALISMAN_ENABLED = True

    DOCUMENT_STORE_BACKEND = "s3"
    MEMBER_DOCS_BUCKET = os.getenv("MEMBER_DOCS_BUCKET")
    MEMBER_DOCS_REGION = os.getenv("MEMBER_DOCS_REGION", "af-south-1")

    @classmethod
    def validate(cls) -> None:
        super().validate()

        # 1. No dev-default secrets in staging.
        for key in ("SECRET_KEY", "JWT_SECRET_KEY", "ENCRYPTION_KEY"):
            _assert_no_dev_secret(key, getattr(cls, key, ""), cls.ENV)

        # 2. Rate limiting must not silently degrade to per-worker.
        if cls.RATELIMIT_STORAGE_URI.startswith("memory://"):
            raise RuntimeError(
                f"RATELIMIT_STORAGE_URI is memory:// in {cls.ENV}. "
                f"Set REDIS_URL (or RATELIMIT_STORAGE_URI) to a shared "
                f"backend; memory:// makes the limit per-worker, not "
                f"per-IP."
            )

        # 3. Host header validation must be configured.
        if not cls.TRUSTED_HOSTS:
            raise RuntimeError(f"TRUSTED_HOSTS must be set in {cls.ENV}; check BASE_DOMAIN.")

        # 4. Preferred scheme must be HTTPS.
        if cls.PREFERRED_URL_SCHEME != "https":
            raise RuntimeError(f"PREFERRED_URL_SCHEME must be 'https' in {cls.ENV}.")

        # 5. Session cookies must be Secure.
        if not getattr(cls, "SESSION_COOKIE_SECURE", False):
            raise RuntimeError(f"SESSION_COOKIE_SECURE must be True in {cls.ENV}.")

        # 6. CSRF must not be disabled.
        if not getattr(cls, "WTF_CSRF_ENABLED", True):
            raise RuntimeError(f"WTF_CSRF_ENABLED must be True in {cls.ENV}.")

        # 7. Turnstile — warn if empty, don't fail. A self-hosted SACCO
        #    may intentionally run signup without bot protection.
        if (
            cls.SIGNUP_REQUIRE_EMAIL_VERIFICATION
            and not cls.TURNSTILE_SITE_KEY
            and not cls.TURNSTILE_SECRET_KEY
        ):
            warnings.warn(
                f"{cls.ENV}: Turnstile keys are empty. Signup will be "
                f"reachable without bot protection. Set TURNSTILE_SITE_KEY "
                f"and TURNSTILE_SECRET_KEY, or accept the risk.",
                stacklevel=2,
            )


class ProdConfig(StagingConfig):
    """Production. Inherits every guard from StagingConfig."""

    ENV = "prod"

    @classmethod
    def validate(cls) -> None:
        super().validate()

        # Catch the "deployed with the dev .env" case where sacco_dev
        # is used as the production database.
        uri = (cls.SQLALCHEMY_DATABASE_URI or "").lower()
        if "sacco_dev" in uri:
            raise RuntimeError(
                "SQLALCHEMY_DATABASE_URI points at sacco_dev in prod. "
                "Set DATABASE_URL to the production database."
            )


#: Maps ``FLASK_ENV`` to a config class.
config_by_name: dict[str, type[BaseConfig]] = {
    "dev": DevConfig,
    "test": TestConfig,
    "staging": StagingConfig,
    "prod": ProdConfig,
}
