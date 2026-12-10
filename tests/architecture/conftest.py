"""Conftest for tests/architecture/.

Session-scoped autouse fixture loads the repo-root .env into os.environ
before any architecture test runs. This matters because the fixtures in
test_migration_chain.py and test_schema_matches_migrations.py read
TEST_DATABASE_URL / DATABASE_URL directly from os.environ at
fixture-execution time, while create_app() (the only caller of
load_dotenv() in the app) fires only inside integration tests. Without
this conftest, a shell that has not pre-exported those variables sees
the architecture tests skip or error on a full-suite run.

Filing: s89 [115].
"""

from pathlib import Path

import pytest
from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parent.parent.parent / ".env"


@pytest.fixture(scope="session", autouse=True)
def _load_dotenv_for_architecture_tests() -> None:
    """Load repo-root .env into os.environ if present (non-overriding)."""
    if _ENV_PATH.is_file():
        load_dotenv(_ENV_PATH, override=False)
