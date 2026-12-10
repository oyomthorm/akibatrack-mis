"""HTTP tests for the loan approval workflow (ADR-0032 Part 3).

Scope: the HTTP layer — routes, forms, redirects, and the interaction
between `application_service` (state machine) and `approval_service`
(tier, self-approval, rejection codes).

## Fixtures for authenticated users

Two fixtures create tenant-scoped users and logged-in clients:

  * `tenant_admin` — role `tenant_admin`, holds all four approval
    permissions. Used by the two §D4 tests, which need the config
    flag + same-submitter to be the deciding factor.
  * `loan_officer` — role `loan_officer`, holds `loans.approve` but
    not `loans.approve.large`. Used by the tier-permission test.

Both use the Host-header login POST idiom (phase3_state §4.6) and
assert login succeeded inside the fixture, so a cookie regression
fails with a message that names the login, not a downstream status
mismatch. `http_client` covers the happy-path tests that do not
need a specific role.

## Self-approval and this fixture

ADR-0032 §D4 refuses approval when the approver is the same user who
submitted the application, with a narrow tenant_admin + small-tier +
config-flag exception. That engages only when `submitted_by` is set.

`make_application` accepts `actor_id`:

  * `actor_id=None` (default) — submit via `application_service.submit`
    with a NULL actor, so `submitted_by` stays NULL. §D4 does not
    fire; the test exercises §D3 and §D5 in isolation.
  * `actor_id=<tenant_admin id>` — submit attributed to that user,
    which engages §D4 on approval by the same user.

The `/submit` route is separately covered by
`tests/integration/test_loan_applications.py::test_submit_transitions`,
so routing coverage is not lost by using the service for submit here.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.models import TenantConfig
from app.tenants.loans.models import LoanApplication, LoanProduct
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def make_application(app, http_client, tenant):
    """Create member + product + draft; submit via service; return app id.

    `actor_id` sets `submitted_by` on the row. `None` (default) leaves
    it NULL, sidestepping §D4 so that §D3 / §D5 tests exercise their
    own invariant in isolation.
    """

    def _make(*, amount="100000.00", threshold="500000.00", actor_id=None):
        with app.app_context():
            with use_tenant(tenant):
                branch = Branch.query.filter_by(
                    tenant_id=tenant["id"],
                ).first()
                if branch is None:
                    branch = Branch(
                        tenant_id=tenant["id"],
                        code="MAIN",
                        name="Main",
                        active=True,
                    )
                    db.session.add(branch)
                    db.session.flush()

                member = MemberService.create(
                    tenant_id=tenant["id"],
                    actor_id=None,
                    data={
                        "first_name": "Appr",
                        "last_name": uuid4().hex[:6],
                        "phone": f"0770{uuid4().hex[:7]}",
                        "date_of_birth": date(1990, 1, 1),
                        "branch_id": branch.id,
                        "status": "active",
                    },
                )

                sp = SavingsProduct.query.filter_by(
                    tenant_id=tenant["id"],
                ).first()
                if sp is None:
                    sp = SavingsProduct(
                        tenant_id=tenant["id"],
                        code="ORD",
                        name="Ordinary",
                        interest_method="average_daily_balance",
                        interest_rate=Decimal("3.00"),
                        minimum_balance=Decimal("0.00"),
                        monthly_fee=Decimal("0.00"),
                        active=True,
                    )
                    db.session.add(sp)
                    db.session.flush()

                db.session.add(
                    SavingsAccount(
                        tenant_id=tenant["id"],
                        member_id=member.id,
                        product_id=sp.id,
                        account_no=f"SAV-{member.id}-{uuid4().hex[:4]}",
                        balance=Decimal("2000000.00"),
                        interest_accrued_unposted=Decimal("0.00"),
                        last_accrual_date=date.today(),
                        status="active",
                        opened_at=datetime.now(UTC),
                    )
                )

                lp = LoanProduct(
                    tenant_id=tenant["id"],
                    code=f"APPR{uuid4().hex[:4]}",
                    name="Approval Test Product",
                    interest_method="flat",
                    interest_rate=Decimal("2.500000"),
                    min_amount=Decimal("10000.00"),
                    max_amount=Decimal("5000000.00"),
                    min_term_months=1,
                    max_term_months=24,
                    max_savings_multiple=Decimal("5.00"),
                    requires_guarantors=0,
                    penalty_rate_per_day=Decimal("0.500000"),
                    schedule_frequency="monthly",
                    approval_threshold=Decimal(threshold),
                    active=True,
                )
                db.session.add(lp)
                db.session.commit()
                member_id, product_id = member.id, lp.id

        # Create the draft via HTTP — exercises the /new route.
        resp = http_client.post(
            "/loans/applications/new",
            data={
                "member_id": str(member_id),
                "product_id": str(product_id),
                "requested_amount": amount,
                "requested_term_months": "6",
                "purpose": "Approval test",
            },
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), resp.data[:200]
        app_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

        # Submit via the service so `actor_id` is explicit.
        from app.tenants.loans.services import application_service

        with app.app_context():
            with use_tenant(tenant):
                obj = db.session.get(LoanApplication, app_id)
                application_service.submit(obj, actor_id=actor_id)

        return app_id

    return _make


@pytest.fixture
def enable_self_approval(app, tenant):
    """Turn on §D4's exception for the tenant; restore on teardown.

    Both the setup and teardown queries run inside `use_tenant` so
    RLS on `tenant_configs` is satisfied. Teardown uses
    `one_or_none()` and skips the restore if the row has been
    removed — nothing to restore in that case, and forcing `.one()`
    there raised a spurious `NoResultFound` that obscured the real
    test failure.
    """
    original = None
    with app.app_context():
        with use_tenant(tenant):
            cfg = db.session.query(TenantConfig).filter_by(tenant_id=tenant["id"]).one()
            original = dict(cfg.settings or {})
            cfg.settings = {**original, "allow_self_approval_small": True}
            db.session.commit()

    yield

    if original is None:
        return
    with app.app_context():
        with use_tenant(tenant):
            cfg = db.session.query(TenantConfig).filter_by(tenant_id=tenant["id"]).one_or_none()
            if cfg is None:
                return
            cfg.settings = original
            db.session.commit()


def _make_hosted_client(app, tenant, username, password, label):
    """Create a logged-in client for `username`; assert login succeeded.

    `label` names the fixture in the failure message — `tenant_admin`
    or `loan_officer` — so a login regression does not surface as an
    unrelated status mismatch downstream.
    """
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": host},
    )
    assert login.status_code in (302, 303), (
        f"{label} login failed: status={login.status_code} "
        f"location={login.headers.get('Location')!r} "
        f"body={login.data[:300]!r}"
    )

    class _Hosted:
        def __init__(self, c, h):
            self._c, self._h = c, h

        def get(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.get(*a, **kw)

        def post(self, *a, **kw):
            kw.setdefault("headers", {})["Host"] = self._h
            return self._c.post(*a, **kw)

    return _Hosted(client, host)


def _create_role_user(app, tenant, username, role_name, password):
    """Create a tenant-scoped user with `role_name`; return its id."""
    from app.tenants.identity.models import Role, User

    with app.app_context():
        with use_tenant(tenant):
            role = Role.query.filter_by(
                name=role_name,
                tenant_id=None,
            ).one()
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@example.test",
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
            db.session.flush()
            user_id = u.id
            db.session.commit()
    return user_id


@pytest.fixture
def tenant_admin(app, tenant):
    """A dedicated tenant_admin user plus a logged-in client."""
    username = f"sa-{uuid4().hex[:6]}"
    password = "pw-12345678"
    user_id = _create_role_user(
        app,
        tenant,
        username,
        "tenant_admin",
        password,
    )
    return SimpleNamespace(
        id=user_id,
        client=_make_hosted_client(
            app,
            tenant,
            username,
            password,
            "tenant_admin",
        ),
    )


@pytest.fixture
def loan_officer(app, tenant):
    """A dedicated loan_officer user plus a logged-in client.

    Holds `loans.approve` but not `loans.approve.large` — exercises
    the tier-permission boundary at the HTTP layer.
    """
    username = f"lo-{uuid4().hex[:6]}"
    password = "pw-12345678"
    user_id = _create_role_user(
        app,
        tenant,
        username,
        "loan_officer",
        password,
    )
    return SimpleNamespace(
        id=user_id,
        client=_make_hosted_client(
            app,
            tenant,
            username,
            password,
            "loan_officer",
        ),
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _status(app, tenant, app_id):
    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(LoanApplication, app_id).status


# ---------------------------------------------------------------------------
# Happy-path transitions
# ---------------------------------------------------------------------------


def test_small_loan_goes_straight_to_approved(
    app,
    http_client,
    tenant,
    make_application,
):
    """ADR-0032 §D3 — small loan skips review."""
    app_id = make_application()
    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "approved"


def test_large_loan_must_review_then_approve(
    app,
    http_client,
    tenant,
    make_application,
):
    """ADR-0032 §D3 — large loan refused from submitted, allowed after review."""
    app_id = make_application(amount="1000000.00")

    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "submitted"

    resp = http_client.post(
        f"/loans/applications/{app_id}/review",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "under_review"

    resp = http_client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "approved"


def test_reject_from_submitted_records_both_fields(
    app,
    http_client,
    tenant,
    make_application,
):
    """ADR-0032 §D5 — code and reason land on the row together."""
    app_id = make_application()
    resp = http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={
            "rejection_code": "insufficient_savings",
            "rejection_reason": "Not enough savings history",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            a = db.session.get(LoanApplication, app_id)
            assert a.status == "rejected"
            assert a.rejection_code == "insufficient_savings"
            assert a.rejection_reason == "Not enough savings history"


# ---------------------------------------------------------------------------
# Validation refusals
# ---------------------------------------------------------------------------


def test_reject_with_invalid_code_does_not_change_state(
    app,
    http_client,
    tenant,
    make_application,
):
    """An invalid code fails form validation; the state machine is not touched."""
    app_id = make_application()
    resp = http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={"rejection_code": "hax", "rejection_reason": "x"},
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert _status(app, tenant, app_id) == "submitted"


def test_revise_from_rejected_clears_fields(
    app,
    http_client,
    tenant,
    make_application,
):
    """ADR-0032 §D6 — rejected → draft; rejection fields cleared."""
    app_id = make_application()
    http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={"rejection_code": "other", "rejection_reason": "Not suitable"},
        follow_redirects=False,
    )
    resp = http_client.post(
        f"/loans/applications/{app_id}/revise-rejected",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with app.app_context():
        with use_tenant(tenant):
            a = db.session.get(LoanApplication, app_id)
            assert a.status == "draft"
            assert a.rejection_code is None
            assert a.rejection_reason is None


def test_rejected_can_be_resubmitted(
    app,
    http_client,
    tenant,
    make_application,
):
    """ADR-0032 §D6 — rejected → draft → submitted is one continuous flow."""
    app_id = make_application()
    http_client.post(
        f"/loans/applications/{app_id}/reject",
        data={"rejection_code": "other", "rejection_reason": "Rethink"},
        follow_redirects=False,
    )
    http_client.post(
        f"/loans/applications/{app_id}/revise-rejected",
        follow_redirects=False,
    )
    resp = http_client.post(
        f"/loans/applications/{app_id}/submit",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "submitted"


# ---------------------------------------------------------------------------
# §D4 — self-approval
# ---------------------------------------------------------------------------


def test_self_approval_refused_in_full_mode(
    app,
    tenant,
    tenant_admin,
    make_application,
):
    """Default config has allow_self_approval_small = false; refusal fires.

    Submitter and approver are the same tenant_admin user.
    """
    from app.core.security.sod import SOD_FULL, set_sod_mode
    from app.extensions import db

    with app.app_context():
        set_sod_mode(tenant["id"], SOD_FULL)
        db.session.commit()

    app_id = make_application(actor_id=tenant_admin.id)
    resp = tenant_admin.client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "submitted"


def test_self_approval_allowed_in_limited_mode(
    app,
    tenant,
    tenant_admin,
    make_application,
):
    """§D4 exception: tenant_admin + small + config on + same submitter."""
    from app.core.security.sod import SOD_LIMITED, set_sod_mode
    from app.extensions import db

    with app.app_context():
        set_sod_mode(tenant["id"], SOD_LIMITED)
        db.session.commit()

    app_id = make_application(actor_id=tenant_admin.id)
    resp = tenant_admin.client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert _status(app, tenant, app_id) == "approved"


# ---------------------------------------------------------------------------
# Tier permission at the HTTP layer
# ---------------------------------------------------------------------------


def test_tier_permission_denied_is_403(
    app,
    tenant,
    loan_officer,
    make_application,
):
    """loan_officer lacks loans.approve.large → 403 on a large loan.

    The route's base decorator is loans.read, which the officer
    holds, so the request reaches the view. The service raises
    ApprovalError('permission_denied'); the route converts it to 403.
    If the route instead flashed-and-redirected, the permission model
    would be leaking into the flash channel — the test asserts the
    403 so that regression is caught.
    """
    app_id = make_application(amount="1000000.00")
    resp = loan_officer.client.post(
        f"/loans/applications/{app_id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code == 403, (
        f"expected 403 (permission_denied on large), got "
        f"{resp.status_code} — location="
        f"{resp.headers.get('Location')!r} body={resp.data[:400]!r}"
    )
    assert _status(app, tenant, app_id) == "submitted"
