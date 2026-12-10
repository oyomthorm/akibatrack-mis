"""Startup security checks (Phase 4 hardening).

Runs once per process, inside `create_app()`. Two failure modes:

  FAIL (raise) — staging/prod only:
    - Postgres user is superuser (RLS bypassed unconditionally)
    - Postgres user has BYPASSRLS (RLS decorative)

  WARN (log only):
    - DATABASE_URL uses 'sacco:sacco' default
    - REDIS_URL is localhost in staging/prod
    - DEBUG is True in staging/prod
    - pgcrypto extension missing

Every check logs one line prefixed `security:` — grep container logs
to see the posture of a fresh deployment.

The DB-dependent checks push their own app context, so this works
whether create_app() is called from gunicorn (no ambient context) or
from the test fixture (ambient context present — nested is fine).
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.extensions import db

logger = logging.getLogger(__name__)


def run_startup_checks(app) -> None:
    """Run all startup security checks against ``app``."""
    env = app.config.get("ENV", "dev")
    production_like = env in ("staging", "prod")

    try:
        with app.app_context():
            _check_postgres_role(app, production_like)
            _check_pgcrypto(app)
    except Exception:
        if production_like:
            raise
        logger.warning(
            "security: could not run DB startup checks in %s",
            env,
            exc_info=True,
        )

    _check_default_db_credential(app)
    _check_redis_posture(app, production_like)
    _check_debug_flag(app, production_like)
    _log_posture_summary(app)


def _check_postgres_role(app, production_like: bool) -> None:
    """FAIL: superuser or BYPASSRLS in staging/prod. RLS decorative."""
    try:
        row = db.session.execute(
            text("SELECT rolsuper, rolbypassrls " "FROM pg_roles WHERE rolname = current_user")
        ).first()
    except Exception as exc:
        if production_like:
            raise
        logger.warning("security: could not query pg_roles: %s", exc)
        return

    if row is None:
        return

    rolsuper, rolbypassrls = row

    if production_like:
        if rolsuper:
            raise RuntimeError(
                "security: Postgres user is superuser in "
                f"{app.config.get('ENV')}. RLS is bypassed unconditionally "
                "— tenant isolation is decorative. Create a non-superuser "
                "role and reconnect with that credential."
            )
        if rolbypassrls:
            raise RuntimeError(
                "security: Postgres user has BYPASSRLS in "
                f"{app.config.get('ENV')}. RLS is bypassed — tenant "
                "isolation is decorative. Use a role with BYPASSRLS=false."
            )

    logger.info(
        "security: postgres user rolsuper=%s rolbypassrls=%s",
        rolsuper,
        rolbypassrls,
    )


def _check_pgcrypto(app) -> None:
    """WARN: pgcrypto extension missing (crypto.py needs it)."""
    try:
        exists = db.session.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'pgcrypto'")
        ).scalar()
        if not exists:
            logger.warning(
                "security: pgcrypto extension is missing — pgp_sym_encrypt "
                "calls in crypto.py will fail at runtime."
            )
    except Exception:
        pass


def _check_default_db_credential(app) -> None:
    """WARN: 'sacco:sacco' default credential in use."""
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if "sacco:sacco@" in uri:
        logger.warning(
            "security: DATABASE_URL uses the default 'sacco:sacco' "
            "credential. Set a strong, per-deployment credential before "
            "any real deployment."
        )


def _check_redis_posture(app, production_like: bool) -> None:
    """WARN: Redis localhost in production."""
    uri = app.config.get("REDIS_URL", "")
    if production_like and "localhost" in uri:
        logger.warning(
            "security: REDIS_URL points at localhost in %s. Rate limiting, "
            "Celery, and JWT blocklist will not survive across processes.",
            app.config.get("ENV"),
        )


def _check_debug_flag(app, production_like: bool) -> None:
    """WARN: DEBUG=True in production."""
    if production_like and app.config.get("DEBUG"):
        logger.warning(
            "security: DEBUG=True in %s — stack traces will leak in 500s.",
            app.config.get("ENV"),
        )


def _log_posture_summary(app) -> None:
    """One-line summary at INFO for ops dashboards."""
    cfg = app.config
    logger.info(
        "security posture: env=%s https_cookies=%s ratelimit=%s "
        "ratelimit_storage=%s csrf=%s session_protection=%s "
        "trusted_hosts=%s enforce_2fa=%s",
        cfg.get("ENV"),
        cfg.get("SESSION_COOKIE_SECURE", False),
        cfg.get("RATELIMIT_ENABLED", False),
        cfg.get("RATELIMIT_STORAGE_URI"),
        cfg.get("WTF_CSRF_ENABLED", True),
        cfg.get("LOGIN_SESSION_PROTECTION"),
        bool(cfg.get("TRUSTED_HOSTS")),
        cfg.get("ENFORCE_2FA_FOR_PRIVILEGED", False),
    )
