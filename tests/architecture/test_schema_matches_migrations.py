"""Fail if the model metadata and the live DB drift.

The test DB is built from ``db.create_all()`` (models). The
application runs against a DB migrated by Alembic. If the two
diverge, tests pass and the app fails (blueprint conventions
section 26).

Two classes of test live here:

1. Column presence, against ``db.engine`` (the model-built test DB).
   Both directions are checked: model to DB and DB to model. Against
   a model-built DB these pass trivially; their keep comes from
   catching a model import bug or a rename that skipped the model.

2. Constraint parity, against ``migrated_engine`` (a scratch DB built
   fresh by ``flask db upgrade``). Model-side CHECK / UNIQUE / FK
   constraints and live-DB ``pg_constraint`` rows are compared. A
   failure means a migration forgot or mis-declared a constraint a
   model declares -- the class of bug that produced migration
   0033->0034 (no CHECKs, wrong FK action, missing UNIQUE), which
   the column tests could not see.

Note on the drift-fixture rework: the previous version of this file
claimed it "earns its keep in CI when pointed at a DB that was built
by ``flask db upgrade``". It did not -- the session-scoped ``app``
fixture runs ``_reset_schema()`` (DROP SCHEMA public CASCADE) before
any test executes, then rebuilds from models. So the DB was
model-built in CI too, and the column tests passed by construction.
The ``migrated_engine`` fixture fixes this by building a scratch DB
from migrations in a subprocess, bypassing the session fixture's
schema reset.

Comparison keys:

  CHECK:   (table, constraint_name)
  UNIQUE:  (table, frozenset_of_columns)
  FK:      (table, sorted_columns, referred_table, ON DELETE action)

FK names are not compared (inline ``ForeignKey`` declarations are
unnamed). FK column order is normalised because Postgres
``conkey`` order (by attnum) can differ from declaration order for
composite FKs; the comparison is by column-set, not column-order.

Known limitations (deliberately out of scope):

  * Unnamed CHECK / UNIQUE constraints are skipped on both sides.
    The codebase uses explicit names on CHECK and UNIQUE (see
    ``loans/models.py`` line 121, ``savings/models.py`` line 52);
    introducing an unnamed constraint would silently exit coverage.
  * CHECK expression text is not compared. Postgres normalises
    ``status IN ('a','b')`` to ``((status)::text = ANY (...))``;
    string-matching against the model expression is a tarpit. The
    0033->0034 incident did not need expression comparison --
    constraint PRESENCE was the failure.
  * Composite FKs (multi-column FK to multi-column target) are
    matched by column-set; column-ordering is not compared.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, inspect, text

from app.extensions import db

_SCRATCH_DB = "sacco_migration_check"

# Postgres pg_constraint.confdeltype -> SQLAlchemy ondelete string
_DELTYPE_TO_NAME = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}


# ---------------------------------------------------------------------------
# Column-presence tests (unchanged; run against the model-built test DB)
# ---------------------------------------------------------------------------


def test_every_model_column_exists_in_the_db(app):
    """Every column the metadata declares is present in the DB."""
    inspector = inspect(db.engine)
    live_tables = set(inspector.get_table_names())
    missing: list[tuple[str, str]] = []

    for table in db.metadata.tables.values():
        if table.name not in live_tables:
            continue
        db_cols = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name not in db_cols:
                missing.append((table.name, col.name))

    assert missing == [], (
        "Columns declared on the model metadata but missing from the " f"live DB: {missing}"
    )


def test_every_db_column_exists_in_the_metadata(app):
    """Every column in the live DB is declared on the metadata."""
    inspector = inspect(db.engine)
    model_tables = {t.name: t for t in db.metadata.tables.values()}
    extra: list[tuple[str, str]] = []

    for table_name in inspector.get_table_names():
        if table_name not in model_tables:
            continue
        model_cols = {c.name for c in model_tables[table_name].columns}
        for col in inspector.get_columns(table_name):
            if col["name"] not in model_cols:
                extra.append((table_name, col["name"]))

    assert extra == [], "Columns present in the live DB but not on any model: " f"{extra}"


# ---------------------------------------------------------------------------
# Constraint-parity fixture (scratch DB built by ``flask db upgrade``)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def migrated_engine(app):
    """Build a scratch DB from migrations; yield its engine.

    Skipped when the DB user lacks CREATE DATABASE (typical on a local
    dev box where ``sacco`` is a non-superuser). CI's Postgres service
    sets ``POSTGRES_USER=sacco``, granting superuser in-container, so
    the fixture runs there.

    ``app`` is a required dependency so model metadata is fully
    populated before the fixture walks ``db.metadata.tables``.
    """
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("TEST_DATABASE_URL not set")

    admin_url = test_url.rsplit("/", 1)[0] + "/postgres"
    scratch_url = test_url.rsplit("/", 1)[0] + f"/{_SCRATCH_DB}"

    # Create scratch DB. ``WITH (FORCE)`` terminates stale connections
    # (PG 13+); without it a previous crashed run's connection keeps
    # the DROP from succeeding.
    try:
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{_SCRATCH_DB}" WITH (FORCE)'))
                conn.execute(text(f'CREATE DATABASE "{_SCRATCH_DB}"'))
        finally:
            admin_engine.dispose()
    except Exception as exc:
        pytest.skip(f"cannot create scratch DB (CREATE DATABASE privilege?): {exc}")

    # Run migrations against the scratch DB in a subprocess so we
    # exercise the same ``flask db upgrade`` path CI uses.
    env = os.environ.copy()
    env["FLASK_APP"] = "wsgi.py"
    env["FLASK_ENV"] = "dev"
    env["DATABASE_URL"] = scratch_url
    env["TEST_DATABASE_URL"] = scratch_url
    env.setdefault("SECRET_KEY", "migration-check")
    env.setdefault("JWT_SECRET_KEY", "migration-check")
    env.setdefault("ENCRYPTION_KEY", "migration-check")

    proc = subprocess.run(
        [sys.executable, "-m", "flask", "db", "upgrade"],
        env=env,
        capture_output=True,
        text=True,
    )

    engine = create_engine(scratch_url)
    try:
        if proc.returncode != 0:
            pytest.fail(
                "flask db upgrade failed on scratch DB:\n"
                f"--- stdout ---\n{proc.stdout}\n"
                f"--- stderr ---\n{proc.stderr}"
            )
        yield engine
    finally:
        engine.dispose()
        # Drop the scratch DB; a failure to drop is not fatal to the
        # test result but leaves a stale DB behind for the next run
        # (which re-drops with FORCE anyway).
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{_SCRATCH_DB}" WITH (FORCE)'))
        finally:
            admin_engine.dispose()


# ---------------------------------------------------------------------------
# Constraint comparison helpers
# ---------------------------------------------------------------------------


def _model_constraints():
    """Return three dicts of constraints from ``db.metadata``.

    CHECK   keyed by (table, name)
    UNIQUE  keyed by (table, frozenset(columns))
    FK      keyed by (table, tuple(sorted_columns), ref_table, ondelete)

    Unnamed CHECK / UNIQUE constraints are skipped (see module
    docstring). Unnamed FKs ARE included because inline
    ``ForeignKey()`` declarations never carry names and skipping them
    would make the FK test vacuous.
    """
    checks: dict = {}
    uniques: dict = {}
    fks: dict = {}
    for table in db.metadata.tables.values():
        for c in table.constraints:
            if isinstance(c, sa.CheckConstraint):
                if not c.name:
                    continue
                checks[(table.name, c.name)] = True
            elif isinstance(c, sa.UniqueConstraint):
                if not c.name:
                    continue
                cols = frozenset(col.name for col in c.columns)
                uniques[(table.name, cols)] = True
            elif isinstance(c, sa.ForeignKeyConstraint):
                cols = tuple(sorted(el.parent.name for el in c.elements))
                refs = {el.column.table.name for el in c.elements}
                if len(refs) != 1:
                    continue  # cross-table composite FK: out of scope
                action = (c.ondelete or "NO ACTION").upper()
                fks[(table.name, cols, refs.pop(), action)] = True
    return checks, uniques, fks


def _live_constraints(engine):
    """Return three dicts of constraints from a migration-built DB."""
    checks: dict = {}
    uniques: dict = {}
    fks: dict = {}
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                    SELECT
                        c.conname,
                        c.contype,
                        t.relname AS table_name,
                        rt.relname AS ref_table,
                        c.confdeltype,
                        ARRAY(
                            SELECT a.attname
                            FROM unnest(c.conkey) WITH ORDINALITY AS u(attnum, ord)
                            JOIN pg_attribute a
                              ON a.attrelid = c.conrelid AND a.attnum = u.attnum
                            ORDER BY u.ord
                        ) AS cols
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    LEFT JOIN pg_class rt ON rt.oid = c.confrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                      AND c.contype IN ('c', 'u', 'f')
                    """
                )
            )
            .mappings()
            .all()
        )
    for r in rows:
        if r["contype"] == "c":
            checks[(r["table_name"], r["conname"])] = True
        elif r["contype"] == "u":
            # psycopg returns ARRAY as a Python list; frozenset for hashing
            uniques[(r["table_name"], frozenset(r["cols"]))] = True
        elif r["contype"] == "f":
            fks[
                (
                    r["table_name"],
                    tuple(sorted(r["cols"])),
                    r["ref_table"],
                    _DELTYPE_TO_NAME[r["confdeltype"]],
                )
            ] = True
    return checks, uniques, fks


# ---------------------------------------------------------------------------
# Constraint-parity tests
# ---------------------------------------------------------------------------


def test_migrated_engine_runs_migrations(migrated_engine):
    """Meta-test: the fixture actually built a migrated schema.

    Guards against a silent no-op where the fixture yields an empty
    scratch DB -- which would make every constraint test below pass
    vacuously.
    """
    tables = set(inspect(migrated_engine).get_table_names())
    assert "alembic_version" in tables, (
        "alembic_version missing from scratch DB -- flask db upgrade "
        "did not run or failed silently"
    )
    assert "users" in tables, "users table missing from scratch DB -- migration set incomplete"


def test_every_model_check_constraint_exists_in_migrated_db(migrated_engine):
    model_checks, _, _ = _model_constraints()
    live_checks, _, _ = _live_constraints(migrated_engine)
    missing = sorted(set(model_checks) - set(live_checks))
    assert missing == [], (
        "CHECK constraints declared on models but missing from the migrated DB "
        f"({len(missing)} of {len(model_checks)}):\n" + "\n".join(f"  {t}: {n}" for t, n in missing)
    )


def test_every_model_unique_constraint_exists_in_migrated_db(migrated_engine):
    _, model_u, _ = _model_constraints()
    _, live_u, _ = _live_constraints(migrated_engine)
    missing = sorted([(t, tuple(sorted(cols))) for t, cols in (set(model_u) - set(live_u))])
    assert missing == [], (
        "UNIQUE constraints declared on models but missing from the migrated DB "
        f"({len(missing)} of {len(model_u)}):\n"
        + "\n".join(f"  {t}: ({', '.join(cols)})" for t, cols in missing)
    )


def test_every_model_fk_exists_in_migrated_db_with_matching_action(migrated_engine):
    _, _, model_fk = _model_constraints()
    _, _, live_fk = _live_constraints(migrated_engine)
    missing = sorted(set(model_fk) - set(live_fk))
    assert missing == [], (
        "FK constraints declared on models but missing or mis-actioned in the migrated DB "
        f"({len(missing)} of {len(model_fk)}):\n"
        + "\n".join(f"  {t}({', '.join(c)}) -> {ref} ON DELETE {a}" for t, c, ref, a in missing)
    )
