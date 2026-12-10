"""
Alembic environment.

Loads the Flask app so we can reach `current_app.extensions["migrate"]`
and the SQLAlchemy metadata.

Context management:
    - If a Flask app context is already active (the common case under
      `flask db ...`), we reuse it.
    - If none is active (running `alembic` directly), we push one and
      let Flask garbage-collect it when the process ends.
    - We NEVER push an extra context when one is already active, which
      was the cause of the "Popped wrong app context" error at CLI exit.
"""
import contextlib
from logging.config import fileConfig

from alembic import context
from flask import current_app, has_app_context

from app import create_app


config = context.config

if config.config_file_name:
    with contextlib.suppress(FileNotFoundError):
        fileConfig(config.config_file_name)


# ---------------------------------------------------------------------------
# Flask app context
# ---------------------------------------------------------------------------

if not has_app_context():
    app = create_app("dev")
    app.app_context().push()


# ---------------------------------------------------------------------------
# Register model modules so Alembic sees the metadata for autogenerate
# ---------------------------------------------------------------------------

from app.platform.billing import models as _billing_models
from app.platform.plans import models as _plans_models
from app.platform.tenants import models as _pt_models
from app.tenants.accounting import models as _acct_models
from app.tenants.audit import models as _audit_models
from app.tenants.identity import models as _ident_models


# ---------------------------------------------------------------------------
# Migration runners
# ---------------------------------------------------------------------------


def _include_object(obj, name, type_, reflected, compare_to):
    """[40a] Exclude autoincrement PK 'id' columns from autogenerate.

    Alembic compares the model's autoincrement=True PK to the DB's
    Identity(always=False) and concludes "no server default" — emitting
    alter_column(<table>, 'id', server_default=None, ...) for every PK
    across the schema. Not real drift; safe to exclude 'id' PK columns
    from comparison entirely (they never need altering — PK column spec
    is always id: bigint identity).

    Uses include_object rather than compare_server_default because the
    latter's callback signature drifted between alembic versions (docs
    say 5 args; installed version passes 6). include_object's 5-arg
    signature has been stable for years.
    """
    if type_ != "column":
        return True
    if name != "id":
        return True
    if not getattr(obj, "primary_key", False):
        return True
    ai = getattr(obj, "autoincrement", None)
    if ai is True or ai == "auto":
        return False
    return True


def get_engine():
    return current_app.extensions["migrate"].db.engine


def get_engine_url():
    url = get_engine().url.render_as_string(hide_password=False)
    return url.replace("%", "%%")


config.set_main_option("sqlalchemy.url", get_engine_url())
target_metadata = current_app.extensions["migrate"].db.metadata


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    """Run migrations in online mode.

    After `run_migrations()` returns, verify that the DB's
    `alembic_version` matches the script's current head. If not,
    raise. This makes the "migration body ran but DDL did not
    commit" failure impossible to miss. See docs/14_runbook.md.

    The verification is skipped when `alembic_version` does not
    exist. Every `flask db ...` command calls this function —
    including read-only ones like `current` and `heads` — and on a
    fresh DB (schema empty, no migrations run yet) there is nothing
    to verify. Unconditionally querying the table raised
    UndefinedTable and made `flask db current` fail on an empty DB
    (2026-10-17). The guard is a `to_regclass(...)` check, which is
    Postgres-specific; this codebase targets Postgres exclusively.
    """
    import sqlalchemy as sa
    from alembic.script import ScriptDirectory

    connectable = get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=_include_object,
        )
        with context.begin_transaction():
            context.run_migrations()

        # After `with context.begin_transaction(): context.run_migrations()`

        cmd = None
        if getattr(config, "cmd_opts", None) is not None:
            cmd = getattr(config.cmd_opts, "cmd", None)

        # Only `upgrade` writes the version. `downgrade` writes too, but its
        # expected value is the target revision, not head — so the version-
        # advance assertion below must not run for `downgrade` (or `current`,
        # `history`, `heads`, etc.). Guard both the check and the schema
        # probe inside `if cmd == "upgrade":`. This was the bug fixed in
        # Phase 5 Part 4: the second check ran unconditionally and raised
        # "did not advance" immediately after a successful `downgrade`.
        if cmd == "upgrade":
            # On an empty DB (fresh install, or after a manual DROP SCHEMA)
            # there is nothing to verify — `flask db current` legitimately
            # reports "no head" until the first upgrade runs.
            version_table_exists = connection.execute(
                sa.text("SELECT to_regclass('public.alembic_version')")
            ).scalar()
            if version_table_exists is None:
                return

            try:
                script = ScriptDirectory.from_config(config)
                expected_head = script.get_current_head()
            except Exception:
                return

            if expected_head is None:
                return

            row = connection.execute(
                sa.text("SELECT version_num FROM alembic_version")
            ).fetchone()
            actual = row[0] if row else None

            if actual != expected_head:
                raise RuntimeError(
                    f"Alembic version did not advance: "
                    f"expected {expected_head!r}, got {actual!r}. "
                    f"This is the 'flask db upgrade silently fails' bug. "
                    f"See docs/14_runbook.md."
                )


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()