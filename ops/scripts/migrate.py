"""
Migration runner — works around the `flask db upgrade` silent failure.

Usage:

    python ops/scripts/migrate.py                # upgrade to head
    python ops/scripts/migrate.py 0010_platform_admin
    python ops/scripts/migrate.py downgrade 0010_platform_admin

Background:
    Flask-Migrate's CLI wrapper (with_appcontext) interacts with
    `migrations/env.py`'s `get_engine()` in a way that can cause the
    migration body to run but the DDL transaction to be rolled back
    without an error. Running the Alembic Python API directly avoids
    the wrapper and commits correctly.

    This is the "known good" path. Once the underlying interaction is
    fixed, this script becomes redundant but harmless.
"""
import os
import sys

# Ensure the repo root is importable.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from alembic import command
from alembic.config import Config


def main():
    args = sys.argv[1:]
    mode = "upgrade"
    if args and args[0] == "downgrade":
        mode = "downgrade"
        args = args[1:]

    target = args[0] if args else "head"

    cfg = Config("alembic.ini")

    if mode == "upgrade":
        print(f"[migrate] upgrade -> {target}")
        command.upgrade(cfg, target)
    else:
        print(f"[migrate] downgrade -> {target}")
        command.downgrade(cfg, target)

    print("[migrate] done")


if __name__ == "__main__":
    main()