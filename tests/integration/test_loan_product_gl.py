"""Verify the loan-related GL accounts.

Four tests, split between a pure constant check and DB-backed checks:

  - `DEFAULT_GL_ACCOUNTS` has 26 entries (the provisioning constant is
    the source of truth for what a fresh tenant receives).
  - It includes the three Phase 4 loan codes.
  - A tenant's GL chart contains every default as a subset.

The count test is deliberately a constant test, not a per-tenant test.
`acme` is a session-scoped fixture reused across the whole suite, and
`gl_accounts` is a persistent catalogue (not in `_WIPE_ORDER`), so any
test that inserts an extra GL account leaves it behind and makes a
per-tenant "exactly 26" assertion flake. The invariant that holds
regardless is: the constant has 26 entries, and each tenant contains
every one of them (as a subset, not as equality).

The three loan codes were added in Phase 4 Part 1 alongside migration
`0029_loan_products`. The backfill migration
`0030_backfill_loan_gl` exists only for tenants that predate the
provisioning constant — a newly provisioned tenant does not need it.

The `type` column mixes case (older entries are lowercase, the three
Phase 4 entries are uppercase). Tests do not assert on case.
"""

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import GLAccount

# ---------------------------------------------------------------------------
# Constants — pure, no DB, no fixtures
# ---------------------------------------------------------------------------


def test_default_gl_accounts_has_26_entries():
    """Phase 4 Part 1 grew the chart from 23 to 26 entries.

    Pure constant test. Cannot be perturbed by another test inserting
    a GL account into a shared tenant fixture.
    """
    assert len(DEFAULT_GL_ACCOUNTS) == 26, (
        f"DEFAULT_GL_ACCOUNTS has {len(DEFAULT_GL_ACCOUNTS)} entries; "
        f"expected 26. If a Phase 5 migration adds a GL code, update "
        f"this test and docs/phase3_state.md §2.4."
    )


def test_default_gl_accounts_includes_loan_codes():
    """The three Phase 4 loan codes are in the provisioning constant.

    A fresh tenant gets these from `ProvisioningService.create()`; if
    they ever drop out of `DEFAULT_GL_ACCOUNTS`, every new tenant is
    missing them until the backfill migration runs. That is a silent
    failure mode the test catches.
    """
    codes = {c[0] for c in DEFAULT_GL_ACCOUNTS}
    missing = {"1090", "2050", "5060"} - codes
    assert not missing, f"loan GL codes missing from defaults: {missing}"


# ---------------------------------------------------------------------------
# DB-backed — subset checks against the acme fixture
# ---------------------------------------------------------------------------


def _gl_ctx(app, tenant):
    """Enter app context, set tenant + RLS GUC. Use as a context manager."""
    from contextlib import contextmanager

    @contextmanager
    def _inner():
        with app.app_context():
            t = db.session.get(Tenant, tenant["id"])
            set_tenant(t)
            try:
                db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
                yield
            finally:
                clear_tenant()

    return _inner()


def test_loan_gl_accounts_exist(app, tenant):
    """The three loan codes are present in the acme chart.

    Subset semantics — acme may have additional GL accounts from
    other tests, which is fine. The invariant is that these three are
    there.
    """
    with _gl_ctx(app, tenant):
        codes = {"1090", "2050", "5060"}
        rows = db.session.query(GLAccount).filter(GLAccount.code.in_(codes)).all()
        found = {r.code for r in rows}
        assert found == codes, f"missing loan GL accounts: {codes - found}"


def test_tenant_gl_chart_contains_all_defaults(app, tenant):
    """Every DEFAULT_GL_ACCOUNTS code is present on the tenant.

    Subset, not equality — this is the whole point of decoupling the
    count test from the tenant. Other tests may add GL accounts to
    acme; as long as every default is present, a fresh-provisioned
    tenant's expectation is met.
    """
    expected = {c[0] for c in DEFAULT_GL_ACCOUNTS}
    with _gl_ctx(app, tenant):
        found = {
            r.code for r in db.session.query(GLAccount).filter(GLAccount.code.in_(expected)).all()
        }
    missing = expected - found
    assert not missing, f"tenant is missing GL accounts from DEFAULT_GL_ACCOUNTS: " f"{missing}"


def test_loan_gl_accounts_have_names(app, tenant):
    """The three accounts are display-facing; the trial-balance view
    and the charts of accounts need human-readable names."""
    expected = {
        "1090": "Allowance for Loan Losses",
        "2050": "Member Loan Credits",
        "5060": "Loan Recoveries",
    }
    with _gl_ctx(app, tenant):
        for code, name in expected.items():
            row = db.session.query(GLAccount).filter_by(code=code).first()
            assert row is not None, f"GL account {code} not found"
            assert row.name == name, (
                f"GL account {code} has name {row.name!r}; " f"expected {name!r}"
            )
