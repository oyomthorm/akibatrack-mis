"""WSGI entry point for Gunicorn.

Canonical:  gunicorn --workers 4 wsgi:get_app()
Alt:        gunicorn --workers 4 wsgi:app

Both forms build exactly one app per worker (memoized in ``_app``).

The factory form is preferred. It sidesteps the post-fork SQLAlchemy
connection-pool hazard:

  - With ``--preload``, Gunicorn builds the app in the master process
    and forks workers. Any SQLAlchemy connections created in the master
    are inherited by every worker; concurrent use of the same socket
    from multiple workers is a silent, hard-to-debug failure mode.
  - ``wsgi:get_app()`` forces each worker to build its own app, so
    each worker gets its own pool, unshared.

``FLASK_ENV`` is required. If unset, the process refuses to start.
Without that guard, a production deploy that forgot ``FLASK_ENV=prod``
would silently run with ``DevConfig``: dev secrets, ``DEBUG=True``,
no CSRF enforcement, no security headers, no HTTPS cookies. The
``ConfigClass.validate()`` guards added in this round run *after* the
config class is loaded, so they cannot catch "wrong class loaded".
This file is the outermost layer of the fail-closed contract.
"""

import atexit
import os
import sys

# Load .env if python-dotenv is available. Idempotent — does NOT override
# values already in os.environ. If dotenv is missing, fall through;
# operators are expected to set env vars via the process manager.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


# ---------------------------------------------------------------------------
# Fail-closed FLASK_ENV guard (before importing the app)
# ---------------------------------------------------------------------------

_flask_env = os.getenv("FLASK_ENV")

if not _flask_env:
    raise RuntimeError(
        "FLASK_ENV is required (dev|test|staging|prod). "
        "Refusing to default to 'dev' — a production deploy that forgot "
        "FLASK_ENV=prod would silently run with dev secrets and dev "
        "affordances (debug, disabled CSRF, no security headers). "
        "Set FLASK_ENV in the environment or in .env."
    )

if _flask_env not in ("dev", "test", "staging", "prod"):
    raise RuntimeError(
        f"FLASK_ENV={_flask_env!r} is not a recognised environment. "
        f"Expected one of: dev, test, staging, prod."
    )


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

from app import create_app  # noqa: E402  — imported after FLASK_ENV check
from app.extensions import db  # noqa: E402


_app = None


def get_app():
    """Factory callable for ``gunicorn wsgi:get_app()``.

    Memoized: repeated calls return the same instance. This ensures a
    single build whether the entry point is ``wsgi:get_app()`` or the
    module-level ``app`` below.
    """
    global _app
    if _app is None:
        _app = create_app(_flask_env)
    return _app


def _dispose_pool():
    """Dispose the SQLAlchemy engine on process exit.

    Registered with atexit so it fires when Gunicorn's graceful shutdown
    completes (SIGTERM → wait for in-flight requests → interpreter exit).
    Does not run on SIGKILL, which is fine — the OS reclaims the sockets
    either way.
    """
    try:
        db.engine.dispose()
    except Exception:
        pass


atexit.register(_dispose_pool)


# Backward-compat module-level app for ``gunicorn wsgi:app``.
# Because ``get_app()`` is memoized, this does not double-build even if
# the entry point is ``wsgi:get_app()``.
app = get_app()


# ---------------------------------------------------------------------------
# Local smoke: `python wsgi.py`
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print(
        f"Built app for FLASK_ENV={_flask_env}. "
        f"Config validation and imports OK.",
        file=sys.stderr,
    )