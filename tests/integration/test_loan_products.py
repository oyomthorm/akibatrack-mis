"""HTTP tests for /loans/products/.

Patterns follow the Phase 3 savings and shares HTTP tests:

  - Login is a POST to /auth/login with the tenant Host header.
  - `seed_user` is the manager; other roles come from `_make_user`.
  - A successful POST redirects 302/303; the follow-up GET asserts the
    row is visible (the "committed or not" guard).
  - RLS isolation is tested at the HTTP layer with a second tenant,
    not by dropping to the ORM.

`approval_threshold` (ADR-0032 §D1, migration 0032) is part of every
form payload. WTForms' `InputRequired` validator rejects the POST
when the field is absent — the model's `server_default` covers
direct-ORM creation but does not rescue a missing form field. Payload
values are deliberately non-default (`250,000` vs the DB default of
`500,000`) so `test_create_commits` can distinguish "the route
committed what was sent" from "the row fell back to the default
because `product_service` dropped the field on the floor".
"""

from decimal import Decimal
from uuid import uuid4

from sqlalchemy import text

from app.conftest import use_tenant
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import (
    ProvisioningService,
)
from app.tenants.identity.models import Role, User
from app.tenants.loans.models import LoanProduct

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    """Create (or reset) a user in `tenant` with a role. Returns the id."""
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant['id'])}"))
            role = Role.query.filter_by(name=role_name, tenant_id=None).first()
            u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
            if u is None:
                u = User(
                    tenant_id=tenant["id"],
                    username=username,
                    email=f"{username}@acme.ug",
                    role_id=role.id,
                    active=True,
                )
                u.set_password(password)
                db.session.add(u)
            else:
                u.active = True
                u.deleted_at = None
                u.failed_logins = 0
                u.locked_until = None
                u.role_id = role.id
                u.set_password(password)
            db.session.commit()
            return u.id
        finally:
            clear_tenant()


def _login_as(client, slug, username, password="test-password-1"):
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers={"Host": f"{slug}.localhost"},
        follow_redirects=False,
    )


def _make_product(app, tenant, *, code, **overrides):
    """Create a product via direct ORM. Returns the id.

    Opens its own app context and `use_tenant`, so callers do not need
    to wrap it. The `use_tenant` listener re-applies the RLS GUC on
    every commit — a manual `SET LOCAL` would not survive the commit
    inside this function.

    `approval_threshold` is listed explicitly for clarity; the model
    carries `server_default="500000.00"` so it would be satisfied
    without it, but stating the value documents that this helper
    produces a fully-configured product rather than relying on
    defaults for ADR-0032 semantics.
    """
    defaults = {
        "tenant_id": tenant["id"],
        "code": code,
        "name": f"Product {code}",
        "interest_method": "flat",
        "interest_rate": Decimal("2.5"),
        "min_amount": Decimal("1000"),
        "max_amount": Decimal("100000"),
        "min_term_months": 1,
        "max_term_months": 12,
        "max_savings_multiple": Decimal("3.0"),
        "requires_guarantors": 0,
        "schedule_frequency": "monthly",
        "approval_threshold": Decimal("500000.00"),
        "active": True,
    }
    defaults.update(overrides)
    with app.app_context():
        with use_tenant(tenant):
            p = LoanProduct(**defaults)
            db.session.add(p)
            db.session.commit()
            return p.id


def _provision_second_tenant(app, slug):
    """Provision a fresh tenant for RLS-isolation tests."""
    with app.app_context():
        t = Tenant.query.filter_by(slug=slug).first()
        if t is None:
            t, _admin = ProvisioningService.create(
                slug=slug,
                name=f"{slug.title()} SACCO",
                edition="sacco",
                admin_email=f"admin@{slug}.ug",
                admin_password="strong-password-1",
            )
        return {"id": t.id, "slug": t.slug, "name": t.name}


def _product_form_data(code, **overrides):
    """Form payload for /loans/products/new.

    `approval_threshold` is required by `LoanProductForm`'s
    `InputRequired` validator (WTForms does not fall back to the field
    default on submit). The value here is deliberately non-default so
    `test_create_commits` can distinguish "the route committed the
    submitted value" from "the row fell back to the DB `server_default`
    because `product_service` dropped the field".
    """
    data = {
        "code": code,
        "name": f"Product {code}",
        "interest_method": "flat",
        "interest_rate": "2.50",
        "min_amount": "1000",
        "max_amount": "100000",
        "min_term_months": "1",
        "max_term_months": "12",
        "max_savings_multiple": "3.00",
        "requires_guarantors": "0",
        "penalty_rate_per_day": "0.50",
        "schedule_frequency": "monthly",
        "approval_threshold": "250000.00",
        "active": "y",
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# Happy path (manager has loans.read and loans.product.manage)
# ---------------------------------------------------------------------------


def test_list_renders_for_manager(http_client):
    """Create via HTTP, then list via HTTP — the full path."""
    code = "LIST-" + uuid4().hex[:4]
    resp = http_client.post(
        "/loans/products/new",
        data=_product_form_data(code),
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    resp = http_client.get("/loans/products/")
    assert resp.status_code == 200
    assert code.encode() in resp.data


def test_new_form_renders(http_client):
    resp = http_client.get("/loans/products/new")
    assert resp.status_code == 200
    assert b"New Loan Product" in resp.data


def test_create_commits(app, http_client, tenant):
    """The 'route commits or not' guard — POST, then verify the row.

    The `approval_threshold` assertion is a second class of guard:
    even if the route commits, `product_service.create_product` might
    drop the field and let the DB `server_default` fill it in. That
    would look like success at the HTTP layer and would still fail
    ADR-0032 §D1's intent — every product carries an operator-set
    threshold. The non-default value in the payload makes the two
    outcomes distinguishable.
    """
    code = "COMMIT-" + uuid4().hex[:4]
    resp = http_client.post(
        "/loans/products/new",
        data=_product_form_data(code),
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            p = LoanProduct.query.filter_by(code=code).first()
            assert p is not None, "route returned 302 but no row was committed"
            assert p.tenant_id == tenant["id"]
            assert Decimal(p.approval_threshold) == Decimal("250000.00"), (
                f"approval_threshold was not persisted from the form "
                f"(got {p.approval_threshold!r}). Either the route "
                f"dropped the field, or product_service.create_product "
                f"does not forward it — the column fell back to the "
                f"DB server_default."
            )


def test_detail_renders(app, http_client, tenant):
    code = "DET-" + uuid4().hex[:4]
    pid = _make_product(app, tenant, code=code)
    resp = http_client.get(f"/loans/products/{pid}")
    assert resp.status_code == 200
    assert code.encode() in resp.data


def test_edit_updates_row(app, http_client, tenant):
    code = "EDIT-" + uuid4().hex[:4]
    pid = _make_product(app, tenant, code=code)

    payload = _product_form_data(
        code,
        name="Renamed Product",
        interest_rate="3.75",
    )
    resp = http_client.post(
        f"/loans/products/{pid}/edit",
        data=payload,
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303), resp.data[:200]

    with app.app_context():
        with use_tenant(tenant):
            p = db.session.get(LoanProduct, pid)
            assert p.name == "Renamed Product"
            assert p.interest_rate == Decimal("3.75")
            assert Decimal(p.approval_threshold) == Decimal("250000.00")


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


def test_teller_gets_403_on_list(app, client, tenant):
    _make_user(app, tenant, username="loans-teller", role_name="teller")
    _login_as(client, tenant["slug"], "loans-teller")

    resp = client.get(
        "/loans/products/",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 403


def test_loan_officer_gets_403_on_new(app, client, tenant):
    _make_user(app, tenant, username="loans-officer", role_name="loan_officer")
    _login_as(client, tenant["slug"], "loans-officer")

    resp = client.get(
        "/loans/products/new",
        headers={"Host": f"{tenant['slug']}.localhost"},
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# RLS isolation
# ---------------------------------------------------------------------------


def test_products_are_isolated_between_tenants(app, client):
    acme = _provision_second_tenant(app, "iso-acme")
    beta = _provision_second_tenant(app, "iso-beta")

    _make_product(app, acme, code="ACME-ONLY")
    _make_product(app, beta, code="BETA-ONLY")

    client.post(
        "/auth/login",
        data={"username": "admin", "password": "strong-password-1"},
        headers={"Host": "iso-acme.localhost"},
        follow_redirects=False,
    )
    resp = client.get(
        "/loans/products/",
        headers={"Host": "iso-acme.localhost"},
    )
    assert resp.status_code == 200
    assert b"ACME-ONLY" in resp.data
    assert b"BETA-ONLY" not in resp.data
