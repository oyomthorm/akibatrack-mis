"""Integration tests for /api/v1/reports (Phase 8.3 commit 12)."""

import random
from datetime import date
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.identity.models import Role, User
from app.tenants.loans.models import Loan, LoanApplication, LoanProduct
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch


def _make_user(app, tenant, username, password, role_name):
    with app.app_context():
        with use_tenant(tenant):
            role = Role.query.filter_by(name=role_name, tenant_id=None).first()
            assert role is not None
            u = User.query.filter_by(tenant_id=int(tenant["id"]), username=username).first()
            if u is None:
                u = User(
                    tenant_id=int(tenant["id"]),
                    username=username,
                    email=f"{username}@test.ug",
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


def _branch_id(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            b = Branch.query.filter(Branch.active.is_(True)).first()
            return b.id if b else None


def _seed_loan(app, tenant, *, status="active", balance_principal="10000.00", dpd=0):
    """Seed a Loan row directly for report aggregation.

    Returns loan_id. Skips the state machine (disbursement_service is
    0 bytes in Phase 8.3); the report aggregates on whatever Loan rows
    exist with an active status.
    """
    branch = _branch_id(app, tenant)
    assert branch is not None
    suffix = f"{random.randint(100000, 999999)}"
    phone = f"07{random.randint(10000000, 99999999)}"

    with app.app_context():
        with use_tenant(tenant):
            member = MemberService.create(
                tenant_id=int(tenant["id"]),
                actor_id=None,
                data={
                    "first_name": "Rpt",
                    "last_name": f"Tester{suffix}",
                    "phone": phone,
                    "date_of_birth": date(1990, 1, 1),
                    "gender": "female",
                    "branch_id": branch,
                    "status": "active",
                },
            )
            product = LoanProduct(
                tenant_id=int(tenant["id"]),
                code=f"RP{suffix}",
                name=f"Report Product {suffix}",
                interest_method="flat",
                interest_rate=Decimal("10.000000"),
                min_amount=Decimal("100.00"),
                max_amount=Decimal("1000000.00"),
                min_term_months=1,
                max_term_months=60,
                max_savings_multiple=Decimal("0.00"),
                active=True,
            )
            db.session.add(product)
            db.session.flush()

            loan = Loan(
                tenant_id=int(tenant["id"]),
                member_id=member.id,
                product_id=product.id,
                principal=Decimal("10000.00"),
                interest_rate=Decimal("10.000000"),
                interest_method="flat",
                term_months=12,
                schedule_frequency="monthly",
                status=status,
                balance_principal=Decimal(balance_principal),
                balance_interest=Decimal("0.00"),
                balance_penalty=Decimal("0.00"),
                balance_credit=Decimal("0.00"),
                days_past_due=dpd,
            )
            db.session.add(loan)
            db.session.commit()
            return loan.id


def _login(client, tenant, username, password):
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Tenant": tenant["slug"]},
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["access_token"]


def _manager_token(app, tenant, username):
    """Mint a manager JWT directly, bypassing /auth/login.

    The reports endpoints require report.view (reports/permissions.py).
    Only tenant_admin / manager / accountant hold it in rbac.py today --
    all three are in PRIVILEGED_ROLES, so /auth/login rejects them with
    422 2fa_required (commit 4, browser is the only 2FA path).

    Note: auditor is exercised end-to-end in test_par_200_auditor
    below -- it now inherits report.view via _PHASE5_REPORTS_PERMISSIONS
    in rbac.py. This helper remains for tenant_admin/manager/accountant
    JWT-mint cases where 2FA blocks the /auth/login flow.

    Minting directly mirrors the PII-reveal test in commit 6
    (test_api_members.py::test_detail_reveal_pii_with_direct_jwt).
    """
    from flask_jwt_extended import create_access_token

    uid = _make_user(app, tenant, username, "test-password-1", "manager")
    with app.app_context():
        return create_access_token(
            identity=str(uid),
            additional_claims={
                "tenant_id": int(tenant["id"]),
                "role": "manager",
                "jti": f"test-{username}-jti",
                "ver": 0,
            },
        )


# ===========================================================================
# PAR report
# ===========================================================================


def test_par_401(app, client, tenant):
    resp = client.get("/api/v1/reports/par")
    assert resp.status_code == 401


def test_par_403(app, client, tenant):
    # member: no report.* at all -> 403 (correct).
    _make_user(app, tenant, "rpt-member", "test-password-1", "member")
    token = _login(client, tenant, "rpt-member", "test-password-1")
    resp = client.get(
        "/api/v1/reports/par",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_par_200_auditor(app, client, tenant):
    """[102] regression: auditor inherits report.view via the fixed
    _PHASE5_REPORTS_PERMISSIONS applying loop. Auditor is not in
    PRIVILEGED_ROLES, so /auth/login is available end-to-end."""
    _make_user(app, tenant, "rpt-auditor-200", "test-password-1", "auditor")
    token = _login(client, tenant, "rpt-auditor-200", "test-password-1")
    resp = client.get(
        "/api/v1/reports/par",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200


def test_par_empty_portfolio(app, client, tenant):
    """Zero active loans -- endpoint must return zeroed structure cleanly."""
    token = _manager_token(app, tenant, "rpt-manager-par")
    resp = client.get(
        "/api/v1/reports/par",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert len(body["buckets"]) == 5
    assert {b["bucket"] for b in body["buckets"]} == {"1", "2", "3", "4", "5"}
    assert all(b["loan_count"] == 0 for b in body["buckets"])
    assert body["totals"]["loan_count"] == 0
    assert body["totals"]["outstanding"] == "0.00"
    assert body["totals"]["par_ratio"] == "0.0000"


def test_par_with_active_loan(app, client, tenant):
    """One active loan at DPD=0 lands in bucket 1."""
    token = _manager_token(app, tenant, "rpt-manager-par2")
    _seed_loan(app, tenant, status="active", balance_principal="5000.00", dpd=0)

    resp = client.get(
        "/api/v1/reports/par",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    b1 = next(b for b in body["buckets"] if b["bucket"] == "1")
    assert b1["loan_count"] == 1
    assert b1["outstanding"] == "5000.00"
    assert body["totals"]["loan_count"] == 1
    assert body["totals"]["outstanding"] == "5000.00"


# ===========================================================================
# Portfolio report
# ===========================================================================


def test_portfolio_401(app, client, tenant):
    resp = client.get("/api/v1/reports/portfolio")
    assert resp.status_code == 401


def test_portfolio_403(app, client, tenant):
    _make_user(app, tenant, "rpt-member-p", "test-password-1", "member")
    token = _login(client, tenant, "rpt-member-p", "test-password-1")
    resp = client.get(
        "/api/v1/reports/portfolio",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_portfolio_empty(app, client, tenant):
    token = _manager_token(app, tenant, "rpt-manager-pf")
    resp = client.get(
        "/api/v1/reports/portfolio",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["by_product"] == []
    assert body["totals"]["loan_count"] == 0
    assert body["totals"]["outstanding"] == "0.00"


def test_portfolio_with_loan(app, client, tenant):
    token = _manager_token(app, tenant, "rpt-manager-pf2")
    _seed_loan(app, tenant, status="active", balance_principal="7500.00", dpd=0)

    resp = client.get(
        "/api/v1/reports/portfolio",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert len(body["by_product"]) == 1
    entry = body["by_product"][0]
    assert entry["loan_count"] == 1
    assert entry["outstanding"] == "7500.00"
    assert entry["principal"] == "7500.00"
    assert entry["status_breakdown"]["active"] == 1
    assert body["totals"]["loan_count"] == 1
