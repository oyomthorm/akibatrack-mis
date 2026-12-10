"""
Re-export fixtures defined in app/conftest.py.

`app/conftest.py` holds the authoritative fixture definitions so that
tests under `app/**/tests/` can see them. This file ensures tests under
`tests/` see the same fixtures.

IMPORTANT — why this is an explicit import list and not `import *`:

    `from module import *` skips every name starting with an
    underscore (unless the source module defines `__all__`, which
    `app/conftest.py` deliberately does not). Four central autouse
    fixtures are underscore-prefixed:

        _reset_tenancy_context
        _reset_rls_session_vars
        _reset_feature_flags
        _wipe_tenant_tables

    A star import silently drops them, and tests under `tests/` run
    with **no central wipe at all**. Tests under `app/**/tests/` are
    unaffected — they inherit from `app/conftest.py` directly.

    That asymmetry was the root cause of the multi-hour member-leak
    debugging session in Phase 4 Part 2. The central wipe was never
    running for tests under `tests/`; every SQL-layer attempt to fix
    the wipe targeted a function that pytest never called.

    When a new autouse fixture is added to `app/conftest.py`, add it
    to this list by name.
"""

from app.conftest import (
    NULLABLE_TENANT_TABLES,
    # --- Constants ---
    TENANT_TABLES,
    _reset_feature_flags,
    _reset_rls_session_vars,
    # --- Autouse fixtures (must be listed by name) ---
    _reset_tenancy_context,
    _wipe_tenant_tables,
    # --- Public fixtures ---
    app,
    client,
    db_session,
    http_client,
    make_disbursed_loan,  # ← new
    make_platform_user,
    platform_admin_client,
    platform_admin_user,
    # --- Pytest hook ---
    pytest_configure,
    seed_user,
    tenant,
    tenant_client,
    use_platform_admin,
    use_tenant,
)


# Auto-mark integration tests (added by patch_cleanup_and_tiering.py)
def pytest_collection_modifyitems(config, items):
    import pytest

    for item in items:
        nodeid = item.nodeid
        if nodeid.startswith("tests/integration/") or nodeid.startswith("tests/architecture/"):
            item.add_marker(pytest.mark.integration)
