"""
Invariant tests for the RLS + tenancy plumbing.

Each test asserts a property that MUST hold for multi-tenancy to be
safe. If one of these fails, something fundamental about tenancy is
broken — fix it before writing feature code.

These are NOT behaviour tests. Behaviour tests exercise user flows
(login, deposit, etc.) and live elsewhere. These are invariant tests:
they exercise the plumbing itself.

The `tenant` fixture returns a dict of primitives. The contextvar
holds an ORM `Tenant` instance, so each test loads it via the small
`_tenant_orm()` helper below.

See docs/07_multi_tenancy.md §3.2 for the design these tests protect.
"""

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_all,
    clear_platform_admin,
    clear_tenant,
    get_tenant_id,
    is_platform_admin,
    set_platform_admin,
    set_tenant,
)
from app.extensions import db


def _tenant_orm(tenant_dict):
    """Load the ORM Tenant object for use with `set_tenant()`.

    Caller must already be inside an app context.
    """
    from app.platform.tenants.models import Tenant as _T

    return db.session.get(_T, tenant_dict["id"])


# ---------------------------------------------------------------------------
# Contextvar survives multiple transactions
# ---------------------------------------------------------------------------


def test_contextvar_survives_commit(app, tenant):
    """The tenant contextvar must persist across commits in one request.

    SQLAlchemy commits do NOT touch contextvars. This test guards against
    a future refactor that clears the contextvar on commit.
    """
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        assert get_tenant_id() == tenant["id"]

        db.session.commit()
        assert get_tenant_id() == tenant["id"], (
            "contextvar lost after commit — SQLAlchemy commit should not " "clear contextvars"
        )

        db.session.execute(text("SELECT 1"))
        assert get_tenant_id() == tenant["id"]


def test_contextvar_survives_multiple_commits(app, tenant):
    """The contextvar must persist across an arbitrary number of commits."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        for i in range(5):
            db.session.commit()
            assert get_tenant_id() == tenant["id"], f"contextvar lost after commit #{i + 1}"


# ---------------------------------------------------------------------------
# SET LOCAL is re-applied after every commit
# ---------------------------------------------------------------------------


def test_set_local_applied_on_first_transaction(app, tenant):
    """The RLS session variable is set on the first ORM operation."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        db.session.execute(text("SELECT 1"))

        value = db.session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert value == str(tenant["id"]), (
            f"app.current_tenant not set: got {value!r}, " f"expected {tenant['id']!r}"
        )


def test_set_local_reapplied_after_commit(app, tenant):
    """`SET LOCAL` must be re-issued for the transaction following a commit."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        db.session.execute(text("SELECT 1"))  # first transaction
        db.session.commit()

        # Next ORM operation opens a fresh transaction. The listener must
        # re-apply SET LOCAL before the operation runs.
        value = db.session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert value == str(tenant["id"]), (
            f"SET LOCAL not re-applied after commit: got {value!r}, "
            f"expected {tenant['id']!r}. The before_cursor_execute "
            f"listener is likely not firing — see "
            f"docs/07_multi_tenancy.md §3.2."
        )


def test_set_local_reapplied_after_rollback(app, tenant):
    """`SET LOCAL` must also be re-issued after a rollback."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        db.session.execute(text("SELECT 1"))
        db.session.rollback()

        value = db.session.execute(
            text("SELECT current_setting('app.current_tenant', true)")
        ).scalar()
        assert value == str(tenant["id"]), f"SET LOCAL not re-applied after rollback: got {value!r}"


def test_set_local_reapplied_repeatedly(app, tenant):
    """The listener re-applies SET LOCAL on every fresh transaction."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        for i in range(5):
            db.session.execute(text("SELECT 1"))
            value = db.session.execute(
                text("SELECT current_setting('app.current_tenant', true)")
            ).scalar()
            assert value == str(
                tenant["id"]
            ), f"iteration {i}: SET LOCAL not applied: got {value!r}"
            db.session.commit()


# ---------------------------------------------------------------------------
# RLS actually filters, before AND after commits
# ---------------------------------------------------------------------------


def test_rls_filters_on_first_transaction(app, tenant, seed_user):
    """Under a tenant context, only that tenant's rows are visible."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        db.session.execute(text("SELECT 1"))

        n = db.session.execute(text("SELECT COUNT(*) FROM users")).scalar()
        assert n >= 1, "expected to see the tenant's user(s), got 0"


def test_rls_filters_after_commit(app, tenant, seed_user):
    """Under a tenant context, RLS still filters after a commit."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        db.session.execute(text("SELECT 1"))
        db.session.commit()

        # Fresh transaction. If SET LOCAL wasn't re-applied, this
        # returns 0.
        n = db.session.execute(text("SELECT COUNT(*) FROM users")).scalar()
        assert n >= 1, (
            f"RLS blocked the tenant's own rows after a commit: got {n}. "
            f"The tenant context was lost — see "
            f"docs/07_multi_tenancy.md §3.2."
        )


def test_rls_blocks_other_tenant_rows(app):
    """Under tenant A's context, tenant B's rows are invisible."""
    from tests.factories.tenant import make_tenant

    with app.app_context():
        a = make_tenant(slug="rls-inv-a")
        b = make_tenant(slug="rls-inv-b")

        # Insert a user under b
        from tests.factories.user import make_user

        make_user(b, username="alice-b")

        set_tenant(a)
        db.session.execute(text("SELECT 1"))

        # Tenant A must not see alice-b
        found = db.session.execute(
            text("SELECT COUNT(*) FROM users WHERE tenant_id = :t"),
            {"t": b.id},
        ).scalar()
        assert found == 0, f"RLS leak: tenant A can see {found} rows belonging to tenant B"


# ---------------------------------------------------------------------------
# Platform admin flag survives commits
# ---------------------------------------------------------------------------


def test_platform_admin_flag_applied(app):
    """The platform-admin flag is set on the first ORM operation."""
    with app.app_context():
        set_platform_admin(True)
        db.session.execute(text("SELECT 1"))

        value = db.session.execute(
            text("SELECT current_setting('app.is_platform_admin', true)")
        ).scalar()
        assert value == "true", f"expected 'true', got {value!r}"


def test_platform_admin_flag_reapplied_after_commit(app):
    """The platform-admin flag survives a commit."""
    with app.app_context():
        set_platform_admin(True)
        db.session.execute(text("SELECT 1"))
        db.session.commit()

        value = db.session.execute(
            text("SELECT current_setting('app.is_platform_admin', true)")
        ).scalar()
        assert value == "true", f"platform-admin flag lost after commit: got {value!r}"


def test_platform_admin_flag_defaults_to_false(app):
    """Without the flag, `app.is_platform_admin` is `'false'`, not unset."""
    with app.app_context():
        clear_platform_admin()
        db.session.execute(text("SELECT 1"))

        value = db.session.execute(
            text("SELECT current_setting('app.is_platform_admin', true)")
        ).scalar()
        assert value == "false", f"expected 'false' (deterministic default), got {value!r}"


def test_platform_admin_flag_cleared_on_request_end(app):
    """After the flag is set and then cleared, the RLS layer sees `false`."""
    with app.app_context():
        set_platform_admin(True)
        db.session.execute(text("SELECT 1"))
        db.session.commit()

        set_platform_admin(False)
        db.session.commit()

        value = db.session.execute(
            text("SELECT current_setting('app.is_platform_admin', true)")
        ).scalar()
        assert value == "false", f"expected 'false' after clearing, got {value!r}"


# ---------------------------------------------------------------------------
# Contextvar isolation between contexts
# ---------------------------------------------------------------------------


def test_clear_all_resets_both_contextvars(app, tenant):
    """`clear_all()` resets both the tenant and the platform-admin flag."""
    with app.app_context():
        set_tenant(_tenant_orm(tenant))
        set_platform_admin(True)

        clear_all()

        assert get_tenant_id() is None
        assert is_platform_admin() is False


def test_contextvar_starts_clean_on_fresh_app_context(app, tenant):
    """A fresh app context has no tenant and no platform-admin flag.

    The conftest autouse fixture guarantees this. This test documents
    the invariant so a future change to conftest doesn't silently
    break it.
    """
    with app.app_context():
        assert get_tenant_id() is None, (
            "contextvar leaked into a fresh app context — check the "
            "autouse fixture in app/conftest.py"
        )
        assert is_platform_admin() is False


# ---------------------------------------------------------------------------
# Strict-RLS invariant — shared helper for Phases 5 Part 2 and Part 3
# ---------------------------------------------------------------------------
#
# Two parametrized tests below assert the same contract on different
# table sets. The helper keeps them in lockstep: a change to the
# assertion (e.g. adding a new shape requirement) applies to both.
#
# The contract: RLS is enabled + forced, exactly one policy named
# `{table}_tenant_isolation`, the policy references both
# `app.is_platform_admin` and `app.current_tenant`, and there is NO
# `OR tenant_id IS NULL` escape hatch. Phase 5 Part 2 and Part 3
# tables are strict — every row belongs to exactly one tenant.


def _assert_strict_rls(table: str) -> None:
    """Assert the strict-RLS contract on `table`. Caller must be inside
    an app context with a live db.session.
    """
    flags = db.session.execute(
        text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = :t AND relnamespace = 'public'::regnamespace"
        ),
        {"t": table},
    ).one()
    rls_enabled, rls_forced = flags
    assert rls_enabled is True, f"{table} RLS not enabled"
    assert rls_forced is True, f"{table} RLS not forced"

    policies = db.session.execute(
        text(
            "SELECT policyname, qual, with_check FROM pg_policies "
            "WHERE schemaname = 'public' AND tablename = :t"
        ),
        {"t": table},
    ).all()
    assert len(policies) == 1, (
        f"{table} expected exactly one policy, found {len(policies)}: "
        f"{[p[0] for p in policies]}"
    )
    name, qual, with_check = policies[0]
    assert name == f"{table}_tenant_isolation"
    assert qual is not None, f"{table} policy has no USING clause"
    assert with_check is not None, f"{table} policy has no WITH CHECK clause"
    assert "is_platform_admin" in qual
    assert "current_tenant" in qual
    assert "is_platform_admin" in with_check
    assert "current_tenant" in with_check

    # The escape-hatch guard — the one assertion that would fail if
    # someone copy-pasted the users/user_sessions policy shape by
    # mistake.
    assert "tenant_id IS NULL" not in qual, (
        f"{table} has a NULL-tenant escape hatch. "
        f"Phase 5 tables are strict: every row belongs to exactly one tenant."
    )
    assert "tenant_id IS NULL" not in with_check


@pytest.mark.parametrize(
    "table",
    [
        "bank_statement_imports",
        "bank_statement_lines",
        "bank_reconciliations",
    ],
)
def test_bank_tables_have_strict_rls(app, table):
    """Phase 5 Part 2 — strict tenant isolation on the three bank tables.

    Unlike `users` / `user_sessions`, no row of these tables is ever
    legitimately tenant-less. See ADR-0042 §D3.
    """
    with app.app_context():
        _assert_strict_rls(table)


@pytest.mark.parametrize("table", ["journal_adjustments"])
def test_journal_adjustment_table_has_strict_rls(app, table):
    """Phase 5 Part 3 — strict tenant isolation on `journal_adjustments`.

    Same contract as the Phase 5 Part 2 tables. See ADR-0043.
    """
    with app.app_context():
        _assert_strict_rls(table)
