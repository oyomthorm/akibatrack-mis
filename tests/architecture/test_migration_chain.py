"""
tests/architecture/test_migration_chain.py

[58] -- Verify the full alembic migration chain runs end-to-end against
a fresh Postgres database and lands on a single head.

This test directly prevents [57]-class failures (bad revision IDs,
missing migration files, malformed down_revision) and general
[83]-class drift that only manifests when `flask db upgrade` actually
executes against a real database.

pytest's normal fixtures build the schema via create_all() from
models; this test is the only place the actual migration chain runs
in local/CI. See docs/23_handoff.md section 8 for [58] scoping.
"""

import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.slow

VERSIONS_DIR = Path(__file__).resolve().parents[2] / "migrations" / "versions"
ALEMBIC_VERSION_LEN = 32  # alembic_version.version_num VARCHAR(32)


def _drop_database_with_retry(engine, db_name, max_attempts=5, delay_s=1.0):
    """Drop the throwaway DB, tolerating transient open connections.

    Plain DROP DATABASE fails if any connection is still open; WITH (FORCE)
    would work but requires pg_signal_backend, which the sacco user lacks.
    Subprocess-spawned flask commands can leave connections open for a
    brief window after exit, so we retry rather than escalate privilege.

    After max_attempts, logs and returns; the test body already passed,
    a leaked empty DB is housekeeping noise, not a test failure.
    """
    import time

    last_exc = None
    for attempt in range(1, max_attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
            return
        except Exception as exc:
            last_exc = exc
            msg = str(exc).lower()
            if "being accessed by other users" not in msg and "does not exist" not in msg:
                raise
            if attempt < max_attempts:
                time.sleep(delay_s)
    # give up: log, do not fail the test
    import warnings

    warnings.warn(
        f"could not drop throwaway DB {db_name} after {max_attempts} attempts "
        f"(leaked; safe to DROP manually): {last_exc}",
        RuntimeWarning,
        stacklevel=2,
    )


@pytest.fixture(scope="module")
def fresh_db_url():
    """
    Create a throwaway Postgres database, yield its SQLAlchemy URL,
    drop it on teardown. Requires the DB user to have CREATEDB privilege.
    """
    base = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    assert base, "TEST_DATABASE_URL or DATABASE_URL must be set"

    m = re.match(r"^(?P<prefix>.*?)/[^/]+$", base)
    assert m, f"Unparseable database URL: {base}"
    prefix = m.group("prefix")

    db_name = f"sacco_chain_{uuid.uuid4().hex[:12]}"
    server_url = f"{prefix}/postgres"
    full_url = f"{prefix}/{db_name}"

    engine = create_engine(server_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    except Exception as exc:
        engine.dispose()
        pytest.fail(
            f"Could not create throwaway database '{db_name}'. "
            f"The DB user needs CREATEDB privilege. "
            f'Fix: psql -U postgres -c "ALTER USER sacco CREATEDB;". '
            f"Original error: {exc}"
        )

    try:
        yield full_url
    finally:
        try:
            _drop_database_with_retry(engine, db_name)
        finally:
            engine.dispose()


def _run_flask(args, db_url, timeout=120):
    """
    Invoke `python -m flask --app app <args>` against db_url.
    Forces dev config (reads DATABASE_URL) and strips TEST_DATABASE_URL
    so the child cannot accidentally route at sacco_test.
    """
    env = dict(os.environ)
    env["FLASK_ENV"] = "dev"
    env["DATABASE_URL"] = db_url
    env.pop("TEST_DATABASE_URL", None)
    return subprocess.run(
        [sys.executable, "-m", "flask", "--app", "app", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def test_fresh_migration_chain_applies(fresh_db_url):
    """
    [58] promise: fresh DB -> `flask db upgrade` succeeds -> alembic_version
    matches the single head.
    """
    up = _run_flask(["db", "upgrade"], fresh_db_url)
    assert up.returncode == 0, (
        f"`flask db upgrade` failed (exit {up.returncode}).\n"
        f"--- stderr ---\n{up.stderr}\n"
        f"--- stdout ---\n{up.stdout}"
    )

    heads = _run_flask(["db", "heads"], fresh_db_url, timeout=30)
    assert heads.returncode == 0, f"`flask db heads` failed:\n{heads.stderr}"
    # Filter to actual head lines. flask's startup logging goes to stdout
    # too, so raw splitlines() picks up "[INFO] ..." lines whose first
    # token is a date ("2026-11-10"). Real head lines look like:
    #   0068_escrow_retention_utc (head)
    head_pat = re.compile(r"^[a-z0-9_]+\s+\([a-z]+\)")
    head_lines = [
        line.split()[0] for line in heads.stdout.splitlines() if head_pat.match(line.strip())
    ]
    assert len(head_lines) == 1, (
        f"Expected exactly 1 head, got {len(head_lines)}: {head_lines}\n"
        f'Fix: `flask db merge -m "merge heads" heads`.\n'
        f"Full output:\n{heads.stdout}"
    )

    current = _run_flask(["db", "current"], fresh_db_url, timeout=30)
    assert current.returncode == 0, f"`flask db current` failed:\n{current.stderr}"
    assert "(head)" in current.stdout, (
        f"`db current` does not report `(head)` -- alembic_version is not at the tip.\n"
        f"Output:\n{current.stdout}"
    )


def test_revision_ids_within_alembic_version_limit():
    """
    [57] regression guard. alembic_version.version_num is VARCHAR(32).
    A revision ID > 32 chars fails the final UPDATE inside db upgrade --
    AFTER every migration has run -- which produces a confusing state
    (schema migrated, version table stale).
    """
    assert VERSIONS_DIR.exists(), f"missing {VERSIONS_DIR}"
    rev_pat = re.compile(r"^revision\s*=\s*['\"]([^'\"]+)['\"]", re.MULTILINE)

    offenders = []
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        text_ = path.read_text(encoding="utf-8")
        mm = rev_pat.search(text_)
        if mm and len(mm.group(1)) > ALEMBIC_VERSION_LEN:
            offenders.append((path.name, mm.group(1), len(mm.group(1))))

    assert not offenders, (
        f"Revision IDs exceed alembic_version.version_num limit "
        f"({ALEMBIC_VERSION_LEN}):\n"
        + "\n".join(f"  {name}: {rev!r} ({n} chars)" for name, rev, n in offenders)
    )
