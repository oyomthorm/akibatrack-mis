"""Role smoke tests — what each staff role can and cannot reach.

One parametrized matrix asserting the HTTP status for a (role, path)
pair. Catches two classes of bug:

  1. A @require_permission decorator that was removed, misspelled, or
     never added. The route opens to every authenticated user of the
     tenant; a role that should get 403 gets 200. The test fails
     loudly with the status code in the message.

  2. A change to the role map in rbac.py that was not reflected in
     the routes. E.g. granting a permission to a new role widens
     access unintentionally, or removing one narrows it.

The matrix is deliberately representative, not exhaustive. The
high-value boundaries are:

  * teller — can transact savings and shares, sees cash, but must
    not see the trial balance or the audit log.
  * accountant — can read everywhere, cannot transact anywhere.
  * auditor — same, plus audit.verify; broadest read access.
  * loan_officer — narrow scope: members and savings read only.
  * manager — broad, but shares.dividend.declare is admin-only.
  * tenant_admin — the baseline; reaches everything.

Every path in the matrix is a GET-rendering page. POST-only routes
(the close, activate, deactivate actions) are not tested here; they
are covered by the module integration tests.

A few rows assert 404 rather than 200. That is the positive
assertion for a role that has the required permission on a route
that looks up a resource: application 999999 does not exist, the
view runs, and `abort(404)` fires. If the @require_permission
decorator were missing, the same role would get 404 on a route it
should not have reached — but a different role without the
permission would also get 404 instead of 403, and that is the row
that fails. The 404 is meaningful because it says "the request
reached the body of the view".
"""

from __future__ import annotations

import pytest

from app.core.tenancy.context import tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


def _hosted(app, tenant, username, password):
    """A test client bound to the tenant Host header and logged in.

    Uses the login-POST idiom (docs/phase3_state.md §4.6): session
    injection via session_transaction() sets the cookie for
    localhost, not for <slug>.<BASE_DOMAIN>, so it never reaches the
    server.
    """
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    # CSRF is off for the smoke tests; the login POST is the only one
    # they perform.
    app.config["WTF_CSRF_ENABLED"] = False

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"login failed for {username}: {login.status_code} " f"{login.headers.get('Location')!r}"
    )

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            kw.setdefault("follow_redirects", True)
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(client, host)


def _ensure_user(tenant_model, username, role_name, password):
    """Get-or-create a tenant user with the given system role."""
    with tenant_context(tenant_model):
        existing = User.query.filter_by(
            tenant_id=tenant_model.id,
            username=username,
        ).first()
        if existing is not None:
            existing.set_password(password)
            existing.active = True
            existing.deleted_at = None
            db.session.commit()
            db.session.expunge(existing)
            return existing

        role = Role.query.filter_by(
            name=role_name,
            tenant_id=None,
        ).first()
        if role is None:
            role = Role(name=role_name, tenant_id=None)
            db.session.add(role)
            db.session.flush()

        u = User(
            tenant_id=tenant_model.id,
            username=username,
            email=f"{username}@example.test",
            role_id=role.id,
            active=True,
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        db.session.expunge(u)
    return u


@pytest.fixture
def client_for(app, tenant, tenant_model):
    """Return a logged-in client for a role, caching per username."""
    cache: dict[str, object] = {}

    def _get(role_name: str, username: str):
        if username in cache:
            return cache[username]
        _ensure_user(tenant_model, username, role_name, "pw-12345678")
        c = _hosted(app, tenant, username, "pw-12345678")
        cache[username] = c
        return c

    return _get


# ---------------------------------------------------------------------------
# The matrix
# ---------------------------------------------------------------------------

#: (role, username, path, expected_status)
#:
#: Each line is a claim about what a role can or cannot reach. When
#: a role map changes, one of these lines will fail — that is the
#: point. The four high-value boundaries are:
#:
#:   teller != accounting.read, audit.read, shares.dividend.read
#:   accountant = reads everywhere, writes nowhere
#:   auditor = same as accountant, plus audit.verify
#:   manager != shares.dividend.declare (admin-only)
MATRIX: list[tuple[str, str, str, int]] = [
    # -- tenant_admin: baseline, reaches every page -----------------
    ("tenant_admin", "smoke_admin", "/savings/products", 200),
    ("tenant_admin", "smoke_admin", "/savings/products/new", 200),
    ("tenant_admin", "smoke_admin", "/savings/accounts/new", 200),
    ("tenant_admin", "smoke_admin", "/shares/products", 200),
    ("tenant_admin", "smoke_admin", "/shares/products/new", 200),
    ("tenant_admin", "smoke_admin", "/shares/dividends", 200),
    ("tenant_admin", "smoke_admin", "/shares/dividends/new", 200),
    ("tenant_admin", "smoke_admin", "/cash/sessions", 200),
    ("tenant_admin", "smoke_admin", "/accounting/trial-balance", 200),
    ("tenant_admin", "smoke_admin", "/audit/", 200),
    # -- manager: broad, but declare is admin-only ------------------
    ("manager", "smoke_manager", "/savings/products", 200),
    ("manager", "smoke_manager", "/savings/products/new", 200),
    ("manager", "smoke_manager", "/savings/accounts/new", 200),
    ("manager", "smoke_manager", "/shares/products", 200),
    ("manager", "smoke_manager", "/shares/products/new", 200),
    ("manager", "smoke_manager", "/shares/dividends", 200),
    ("manager", "smoke_manager", "/shares/dividends/new", 403),  # admin-only
    ("manager", "smoke_manager", "/cash/sessions", 200),
    ("manager", "smoke_manager", "/accounting/trial-balance", 200),
    ("manager", "smoke_manager", "/audit/", 200),
    # -- teller: transacts savings and shares, sees cash; no GL, no audit
    ("teller", "smoke_teller", "/savings/products", 200),
    ("teller", "smoke_teller", "/savings/accounts/new", 200),
    ("teller", "smoke_teller", "/savings/products/new", 403),
    ("teller", "smoke_teller", "/shares/products", 200),
    ("teller", "smoke_teller", "/shares/products/new", 403),
    ("teller", "smoke_teller", "/shares/dividends", 403),  # no shares.dividend.read
    ("teller", "smoke_teller", "/cash/sessions", 200),
    ("teller", "smoke_teller", "/accounting/trial-balance", 403),
    ("teller", "smoke_teller", "/audit/", 403),
    # -- accountant: read everywhere, write nowhere -----------------
    ("accountant", "smoke_acct", "/savings/products", 200),
    ("accountant", "smoke_acct", "/savings/accounts/new", 403),  # no savings.transact
    ("accountant", "smoke_acct", "/shares/products", 200),
    ("accountant", "smoke_acct", "/shares/dividends", 200),
    ("accountant", "smoke_acct", "/shares/dividends/new", 403),
    ("accountant", "smoke_acct", "/cash/sessions", 200),
    ("accountant", "smoke_acct", "/accounting/trial-balance", 200),
    ("accountant", "smoke_acct", "/audit/", 200),
    # -- auditor: *.read grants everything; no writes ----------------
    ("auditor", "smoke_auditor", "/savings/products", 200),
    ("auditor", "smoke_auditor", "/savings/accounts/new", 403),
    ("auditor", "smoke_auditor", "/shares/products", 200),
    ("auditor", "smoke_auditor", "/shares/dividends", 200),
    ("auditor", "smoke_auditor", "/shares/dividends/new", 403),
    ("auditor", "smoke_auditor", "/cash/sessions", 200),
    ("auditor", "smoke_auditor", "/accounting/trial-balance", 200),
    ("auditor", "smoke_auditor", "/audit/", 200),
    # [102] regression: auditor inherits report.view + report.export
    # via the fixed _PHASE5_REPORTS_PERMISSIONS applying loop.
    ("auditor", "smoke_auditor", "/reports/", 200),
    ("auditor", "smoke_auditor", "/reports/income-statement", 200),
    ("auditor", "smoke_auditor", "/reports/balance-sheet", 200),
    ("auditor", "smoke_auditor", "/reports/cash-flow", 200),
    ("auditor", "smoke_auditor", "/reports/income-statement?format=csv", 200),
    # -- loan_officer: narrow scope ----------------------------------
    ("loan_officer", "smoke_lo", "/members", 200),
    ("loan_officer", "smoke_lo", "/savings/products", 200),
    ("loan_officer", "smoke_lo", "/savings/accounts/new", 403),
    ("loan_officer", "smoke_lo", "/shares/products", 403),  # no shares.read
    ("loan_officer", "smoke_lo", "/cash/sessions", 403),  # no cash.read
    ("loan_officer", "smoke_lo", "/accounting/trial-balance", 403),
    ("loan_officer", "smoke_lo", "/audit/", 403),
    # -- Phase 4 Part 1 — loans product catalogue -------------------
    # Usernames reuse the ones above so `client_for` reuses the
    # already-logged-in client per role. A new username would be a
    # fresh `_ensure_user` + login POST per row, which is slow and
    # defeats the per-user session cache.
    ("tenant_admin", "smoke_admin", "/loans/products/", 200),
    ("tenant_admin", "smoke_admin", "/loans/products/new", 200),
    ("manager", "smoke_manager", "/loans/products/", 200),
    ("manager", "smoke_manager", "/loans/products/new", 200),
    ("accountant", "smoke_acct", "/loans/products/", 200),
    ("accountant", "smoke_acct", "/loans/products/new", 403),  # no loans.product.manage
    ("loan_officer", "smoke_lo", "/loans/products/", 200),
    ("loan_officer", "smoke_lo", "/loans/products/new", 403),
    ("auditor", "smoke_auditor", "/loans/products/", 200),
    ("auditor", "smoke_auditor", "/loans/products/new", 403),
    ("teller", "smoke_teller", "/loans/products/", 403),  # no loans.read
    # -- Phase 4 Part 2 — loan applications -------------------------
    ("tenant_admin", "smoke_admin", "/loans/applications/", 200),
    ("tenant_admin", "smoke_admin", "/loans/applications/new", 200),
    ("manager", "smoke_manager", "/loans/applications/", 200),
    ("manager", "smoke_manager", "/loans/applications/new", 200),
    ("loan_officer", "smoke_lo", "/loans/applications/", 200),
    ("loan_officer", "smoke_lo", "/loans/applications/new", 200),
    ("accountant", "smoke_acct", "/loans/applications/", 200),
    ("accountant", "smoke_acct", "/loans/applications/new", 403),  # no loans.apply
    # -- Phase 4 Part 3 — approval pages ----------------------------
    # GET /review and GET /reject 403 for a role without the
    # permission and 404 for a role with it (application 999999
    # does not exist). The 404 is the positive assertion: the
    # request reached the body of the view, so the decorator let
    # it through.
    #
    # /approve and /revise-rejected are POST-only and therefore not
    # in this GET matrix; they are covered by test_loan_approval.py.
    ("teller", "smoke_teller", "/loans/applications/999999/review", 403),
    ("accountant", "smoke_acct", "/loans/applications/999999/review", 403),
    ("loan_officer", "smoke_lo", "/loans/applications/999999/review", 404),
    ("teller", "smoke_teller", "/loans/applications/999999/reject", 403),
    ("accountant", "smoke_acct", "/loans/applications/999999/reject", 403),
    ("loan_officer", "smoke_lo", "/loans/applications/999999/reject", 404),
    # -- Phase 4 Part 5 — repayment route --------------------------
    # teller / loan_officer / manager hold `loans.repay` → 404
    #   (permission passes, loan 999999 missing).
    # accountant / auditor do not hold `loans.repay` → 403.
    ("teller", "smoke_teller", "/loans/accounts/999999/repay", 404),
    ("loan_officer", "smoke_lo", "/loans/accounts/999999/repay", 404),
    ("manager", "smoke_manager", "/loans/accounts/999999/repay", 404),
    ("accountant", "smoke_acct", "/loans/accounts/999999/repay", 403),
    ("auditor", "smoke_auditor", "/loans/accounts/999999/repay", 403),
    # -- Phase 5 Part 2 — bank reconciliation ----------------------
    # ADR-0042 §D11 interim: `bank.reconcile` gates the whole
    # module (index, upload form, detail, matching, finalise).
    # Until Part 5 splits `bank.accounts.manage` off, this one
    # permission also gates bank-account CRUD.
    #
    # Expected statuses encode the contract, not the current
    # state of rbac.py. If any of these fail:
    #   - tenant_admin / manager / accountant → 200
    #   - auditor / teller / loan_officer   → 403
    # Then either add/remove `bank.reconcile` on the role in
    # app/core/security/rbac.py, or update the expected status if
    # the contract is different (e.g. accountant should not match).
    #
    # `/bank/imports/999999` is the detail view: 404 when the
    # permission passes (import doesn't exist), 403 when it
    # doesn't. Same positive-assertion pattern as the loan review
    # routes above.
    ("tenant_admin", "smoke_admin", "/bank/", 200),
    ("tenant_admin", "smoke_admin", "/bank/import", 200),
    ("tenant_admin", "smoke_admin", "/bank/imports/999999", 404),
    ("manager", "smoke_manager", "/bank/", 200),
    ("manager", "smoke_manager", "/bank/imports/999999", 404),
    ("accountant", "smoke_acct", "/bank/", 200),
    ("accountant", "smoke_acct", "/bank/imports/999999", 404),
    ("auditor", "smoke_auditor", "/bank/", 403),
    ("teller", "smoke_teller", "/bank/", 403),
    ("loan_officer", "smoke_lo", "/bank/", 403),
    # -- Phase 5 Part 3 — journal adjustments ----------------------
    # ADR-0043 maker-checker. `journal.adjustment.read` gates the
    # index and detail pages; `.prepare` gates /new; `.approve` gates
    # the submit/approve/reject/void POSTs. The matrix checks the
    # read-accessible index at each role — accountant/auditor see the
    # list, teller/loan_officer cannot.
    ("tenant_admin", "smoke_admin", "/accounting/journal-adjustments", 200),
    ("manager", "smoke_manager", "/accounting/journal-adjustments", 200),
    ("accountant", "smoke_acct", "/accounting/journal-adjustments", 200),
    ("auditor", "smoke_auditor", "/accounting/journal-adjustments", 200),
    ("teller", "smoke_teller", "/accounting/journal-adjustments", 403),
    ("loan_officer", "smoke_lo", "/accounting/journal-adjustments", 403),
    # -- Phase 10.3a — governance (ADR-0057) ---------------------
    # auditor reaches via *.read wildcard; manager + accountant via
    # explicit grants; tenant_admin via full permission set.
    # teller + loan_officer have no governance scope by role design.
    ("tenant_admin", "smoke_admin", "/governance/", 200),
    ("manager", "smoke_manager", "/governance/", 200),
    ("accountant", "smoke_acct", "/governance/", 200),
    ("auditor", "smoke_auditor", "/governance/", 200),
    ("teller", "smoke_teller", "/governance/", 403),
    ("loan_officer", "smoke_lo", "/governance/", 403),
]


@pytest.mark.parametrize(
    "role,username,path,expected",
    MATRIX,
    ids=[f"{r}-{p}" for r, _, p, _ in MATRIX],
)
def test_role_permits_page(
    client_for,
    role,
    username,
    path,
    expected,
):
    c = client_for(role, username)
    resp = c.get(path)
    assert resp.status_code == expected, (
        f"{role} GET {path} returned {resp.status_code}, "
        f"expected {expected}. "
        f"If the role is wrong: check app/core/security/rbac.py. "
        f"If the status is wrong: check the @require_permission "
        f"decorator on the route."
    )
