# tests/architecture/test_config_guards.py
"""Contract tests for the fail-closed config guards.

Each test sets up "everything else is valid" then asserts that the one
guard under test raises. This mirrors the operator experience: they fix
one problem, run the boot, hit the next guard, fix, repeat.

The order matters. validate() checks by severity: secrets first (forged
sessions are worse than degraded rate limiting), then rate-limit storage,
then host/scheme/cookies/CSRF. So a test for a lower-severity guard must
satisfy all higher-severity guards first.
"""

import pytest

from app.config import ProdConfig

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_valid_secrets(monkeypatch):
    """Set valid SECRET_KEY / JWT_SECRET_KEY / ENCRYPTION_KEY via monkeypatch.

    ``ProdConfig`` inherits these from ``BaseConfig``. ``monkeypatch.setattr``
    on ``ProdConfig`` creates a class-level override; on teardown pytest
    restores the original by re-setting the *inherited* value as an
    explicit attribute on ``ProdConfig``. Functionally identical, but it
    means the override persists as an explicit attribute after the test.
    Values are the same as the defaults, so no downstream test is affected.

    Could use ``monkeypatch.delattr(ProdConfig, name)`` on teardown, but
    pytest's monkeypatch already handles the round-trip correctly for our
    purposes.
    """
    monkeypatch.setattr(ProdConfig, "SECRET_KEY", "x" * 64)
    monkeypatch.setattr(ProdConfig, "JWT_SECRET_KEY", "y" * 64)
    monkeypatch.setattr(ProdConfig, "ENCRYPTION_KEY", "z" * 64)


def _set_valid_network(monkeypatch):
    """Set valid TRUSTED_HOSTS / HTTPS scheme / Secure cookies / CSRF.

    Required for any test that reaches past the rate-limit guard. The
    rate-limit check is at step 3 of validate(); tests for later guards
    (host, scheme, cookies, CSRF) need step 3 to pass.
    """
    monkeypatch.setattr(ProdConfig, "RATELIMIT_STORAGE_URI", "redis://redis:6379/0")
    monkeypatch.setattr(ProdConfig, "TRUSTED_HOSTS", ["sacco.ug", ".sacco.ug"])
    monkeypatch.setattr(ProdConfig, "PREFERRED_URL_SCHEME", "https")
    monkeypatch.setattr(ProdConfig, "SESSION_COOKIE_SECURE", True)
    monkeypatch.setattr(ProdConfig, "WTF_CSRF_ENABLED", True)


# ---------------------------------------------------------------------------
# Guard: dev secrets
# ---------------------------------------------------------------------------


def test_prod_config_rejects_dev_secret(monkeypatch):
    """ProdConfig.validate() must reject a dev-default SECRET_KEY."""
    monkeypatch.setattr(ProdConfig, "SECRET_KEY", "dev-secret-change-me")
    monkeypatch.setattr(ProdConfig, "JWT_SECRET_KEY", "y" * 64)
    monkeypatch.setattr(ProdConfig, "ENCRYPTION_KEY", "z" * 64)

    with pytest.raises(RuntimeError, match="SECRET_KEY still has a dev-default"):
        ProdConfig.validate()


def test_prod_config_rejects_dev_jwt_secret(monkeypatch):
    """ProdConfig.validate() must reject a dev-default JWT_SECRET_KEY."""
    monkeypatch.setattr(ProdConfig, "SECRET_KEY", "x" * 64)
    monkeypatch.setattr(ProdConfig, "JWT_SECRET_KEY", "dev-jwt-change-me")
    monkeypatch.setattr(ProdConfig, "ENCRYPTION_KEY", "z" * 64)

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY still has a dev-default"):
        ProdConfig.validate()


def test_prod_config_rejects_dev_encryption_key(monkeypatch):
    """ProdConfig.validate() must reject a dev-default ENCRYPTION_KEY."""
    monkeypatch.setattr(ProdConfig, "SECRET_KEY", "x" * 64)
    monkeypatch.setattr(ProdConfig, "JWT_SECRET_KEY", "y" * 64)
    monkeypatch.setattr(ProdConfig, "ENCRYPTION_KEY", "dev-enc-key-change-me")

    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY still has a dev-default"):
        ProdConfig.validate()


# ---------------------------------------------------------------------------
# Guard: rate-limit storage
# ---------------------------------------------------------------------------


def test_prod_config_rejects_memory_ratelimit(monkeypatch):
    """ProdConfig.validate() must reject memory:// for rate limiting."""
    _set_valid_secrets(monkeypatch)
    monkeypatch.setattr(ProdConfig, "RATELIMIT_STORAGE_URI", "memory://")

    with pytest.raises(RuntimeError, match="memory://"):
        ProdConfig.validate()


# ---------------------------------------------------------------------------
# Guard: host header / scheme / cookies / CSRF
# ---------------------------------------------------------------------------


def test_prod_config_rejects_missing_trusted_hosts(monkeypatch):
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(ProdConfig, "TRUSTED_HOSTS", None)

    with pytest.raises(RuntimeError, match="TRUSTED_HOSTS"):
        ProdConfig.validate()


def test_prod_config_rejects_non_https_scheme(monkeypatch):
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(ProdConfig, "PREFERRED_URL_SCHEME", "http")

    with pytest.raises(RuntimeError, match="PREFERRED_URL_SCHEME"):
        ProdConfig.validate()


def test_prod_config_rejects_insecure_session_cookie(monkeypatch):
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(ProdConfig, "SESSION_COOKIE_SECURE", False)

    with pytest.raises(RuntimeError, match="SESSION_COOKIE_SECURE"):
        ProdConfig.validate()


def test_prod_config_rejects_disabled_csrf(monkeypatch):
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(ProdConfig, "WTF_CSRF_ENABLED", False)

    with pytest.raises(RuntimeError, match="WTF_CSRF_ENABLED"):
        ProdConfig.validate()


# ---------------------------------------------------------------------------
# Guard: dev database URI in prod
# ---------------------------------------------------------------------------


def test_prod_config_rejects_sacco_dev_database(monkeypatch):
    """ProdConfig.validate() must reject a sacco_dev database URI in prod."""
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(
        ProdConfig,
        "SQLALCHEMY_DATABASE_URI",
        "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev",
    )

    with pytest.raises(RuntimeError, match="sacco_dev"):
        ProdConfig.validate()


# ---------------------------------------------------------------------------
# Positive case: valid config passes
# ---------------------------------------------------------------------------


def test_prod_config_accepts_valid(monkeypatch):
    """The happy path — all guards satisfied, no exception."""
    _set_valid_secrets(monkeypatch)
    _set_valid_network(monkeypatch)
    monkeypatch.setattr(
        ProdConfig,
        "SQLALCHEMY_DATABASE_URI",
        "postgresql+psycopg://sacco:strong@db:5432/sacco_prod",
    )
    monkeypatch.setattr(ProdConfig, "TURNSTILE_SITE_KEY", "")
    monkeypatch.setattr(ProdConfig, "TURNSTILE_SECRET_KEY", "")

    # Turnstile warning is emitted as a Python warning, not an error.
    # Suppress it so the test's own assertion (no exception) is clean.
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

    ProdConfig.validate()  # must not raise
