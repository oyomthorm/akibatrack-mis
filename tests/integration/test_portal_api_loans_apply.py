"""Portal JSON API loan application (S64-1: auto-submit on create).

Complements test_portal_loan_application.py (which tests the HTML form
route /portal/loans/new with its own draft-first semantics). Tests the
JSON API route /portal/api/loans called by the mobile app, which now
auto-submits on create with a soft-draft fallback when the product
requires guarantors.
"""

import datetime as dt
import uuid
from decimal import Decimal

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import LoanApplication, LoanProduct
from app.tenants.members.services.member_service import MemberService
from app.tenants.notifications.models import SmsOutbox
from app.tenants.organization.models import Branch
from app.tenants.organization.services.branch_service import BranchService


def _make_member(app, tenant):
    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            BranchService.ensure_default()
            branch = Branch.query.filter_by(tenant_id=tid).first()
            m = MemberService.create(
                tenant_id=tid,
                actor_id=None,
                data={
                    "first_name": f"Loan{tag}",
                    "last_name": "Test",
                    "phone": f"07{tag[:6]}01",
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            m.status = "active"
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no}


def _make_loan_product(app, tenant, *, requires_guarantors=0):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"APPLY-{tag}",
                name=f"Apply Test {tag}",
                interest_method="flat",
                interest_rate=Decimal("10.0"),
                min_amount=Decimal("1000.00"),
                max_amount=Decimal("500000.00"),
                min_term_months=1,
                max_term_months=12,
                max_savings_multiple=Decimal("0.00"),  # bypass savings check
                requires_guarantors=requires_guarantors,
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return lp.id


def _prime(client, tenant):
    client.get(f"/portal/login?__tenant={tenant['slug']}")


def _get_otp(app, tenant):
    with app.app_context():
        with use_tenant(tenant):
            row = (
                SmsOutbox.query.filter_by(template_code="member_otp")
                .order_by(SmsOutbox.id.desc())
                .first()
            )
            assert row is not None
            return row.context_json["code"]


def _login(app, tenant, client):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    resp = client.post("/portal/api/login", json={"member_no": m["member_no"]})
    assert resp.status_code == 200
    code = _get_otp(app, tenant)
    resp = client.post("/portal/api/verify", json={"code": code})
    assert resp.status_code == 200
    return m


def _find_application(app, tenant, app_id):
    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(LoanApplication, app_id)


def _ensure_savings_product(app, tenant):
    from app.tenants.savings.models import SavingsProduct

    with app.app_context():
        with use_tenant(tenant):
            if SavingsProduct.query.first() is not None:
                return
            from app.core.tenancy.provisioning import _seed_default_savings_products

            _seed_default_savings_products(tenant["id"])
            db.session.commit()


def _make_savings_account(app, tenant, member_id, balance):
    from app.tenants.savings.models import SavingsAccount, SavingsProduct

    _ensure_savings_product(app, tenant)
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        with use_tenant(tenant):
            product = SavingsProduct.query.first()
            acct = SavingsAccount(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product.id,
                account_no=f"SAV-{tag}",
                opened_at=dt.datetime.now(dt.UTC),
                balance=balance,
            )
            db.session.add(acct)
            db.session.commit()


def _make_guarantor_member(app, tenant, balance="500000.00"):
    m = _make_member(app, tenant)
    _make_savings_account(app, tenant, m["id"], Decimal(balance))
    return m


def _login_as(app, tenant, client, member_no):
    """Login an existing member by member_no, replacing any current session."""
    _prime(client, tenant)
    resp = client.post("/portal/api/login", json={"member_no": member_no})
    assert resp.status_code == 200, resp.get_json()
    code = _get_otp(app, tenant)
    resp = client.post("/portal/api/verify", json={"code": code})
    assert resp.status_code == 200, resp.get_json()


def _setup_borrower_with_guarantor_request(app, tenant, client, requires_guarantors=2):
    """Borrower creates app, adds 1 guarantor. Client left as borrower."""
    borrower = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=requires_guarantors)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    guarantor = _make_guarantor_member(app, tenant)
    add = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": guarantor["member_no"]},
    ).get_json()
    return borrower, guarantor, app_id, add["guarantor"]["id"]


def test_create_auto_submits_when_no_guarantors_required(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=0)

    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
            "purpose": "Stock",
        },
    )
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["submitted"] is True, body
    assert body["warning"] is None, body
    assert body["application"]["status"] == "submitted", body

    app_id = body["application"]["id"]
    db_app = _find_application(app, tenant, app_id)
    assert db_app.status == "submitted"
    assert db_app.submitted_at is not None


def test_create_soft_drafts_when_guarantors_required(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)

    resp = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
            "purpose": "Stock",
        },
    )
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["submitted"] is False, body
    assert body["warning"] is not None
    assert "guarantor" in body["warning"].lower(), body["warning"]
    assert body["application"]["status"] == "draft", body

    app_id = body["application"]["id"]
    db_app = _find_application(app, tenant, app_id)
    assert db_app.status == "draft"
    assert db_app.submitted_at is None


# ---------------------------------------------------------------------------
# B1: guarantor endpoints + submit
# ---------------------------------------------------------------------------


def test_application_detail_includes_guarantor_fields(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    create = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()
    assert create["submitted"] is False
    app_id = create["application"]["id"]
    assert create["application"]["requires_guarantors"] == 2

    resp = client.get(f"/portal/api/applications/{app_id}")
    assert resp.status_code == 200
    a = resp.get_json()["application"]
    assert a["requires_guarantors"] == 2
    assert a["accepted_guarantors"] == 0
    assert a["guarantors"] == []


def test_application_add_guarantor_happy(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    gm = _make_guarantor_member(app, tenant, balance="500000.00")
    resp = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": gm["member_no"]},
    )
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["guarantor"]["status"] == "proposed"
    assert Decimal(body["guarantor"]["pledged_amount"]) == Decimal("12500.00")
    assert body["guarantor"]["member_no"] == gm["member_no"]
    assert body["accepted_guarantors"] == 0
    assert body["requires_guarantors"] == 2


def test_application_add_guarantor_duplicate(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    gm = _make_guarantor_member(app, tenant)
    client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": gm["member_no"]},
    )
    resp = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": gm["member_no"]},
    )
    body = resp.get_json()
    assert resp.status_code == 400
    assert body["error"] == "duplicate_guarantor"


def test_application_add_guarantor_self_guarantee(app, tenant, client):
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    resp = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": m["member_no"]},
    )
    body = resp.get_json()
    assert resp.status_code == 400
    assert body["error"] == "self_guarantee_refused"


def test_application_add_guarantor_insufficient_savings(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    poor = _make_member(app, tenant)
    resp = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": poor["member_no"]},
    )
    body = resp.get_json()
    assert resp.status_code == 400
    assert body["error"] == "insufficient_guarantor_savings"


def test_application_add_guarantor_not_draft(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=0)
    create = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()
    assert create["submitted"] is True
    app_id = create["application"]["id"]
    gm = _make_guarantor_member(app, tenant)
    resp = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": gm["member_no"]},
    )
    body = resp.get_json()
    assert resp.status_code == 409
    assert body["error"] == "not_draft"


def test_application_remove_guarantor_happy(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    gm = _make_guarantor_member(app, tenant)
    add = client.post(
        f"/portal/api/applications/{app_id}/guarantors",
        json={"member_no": gm["member_no"]},
    ).get_json()
    g_id = add["guarantor"]["id"]
    resp = client.delete(f"/portal/api/applications/{app_id}/guarantors/{g_id}")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    detail = client.get(f"/portal/api/applications/{app_id}").get_json()
    assert detail["application"]["guarantors"] == []


def test_application_submit_without_enough_guarantors(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]
    resp = client.post(f"/portal/api/applications/{app_id}/submit")
    body = resp.get_json()
    assert resp.status_code == 422
    assert body["error"] == "insufficient_accepted_guarantors"


def test_application_submit_happy_after_guarantors_accepted(app, tenant, client):
    _login(app, tenant, client)
    pid = _make_loan_product(app, tenant, requires_guarantors=2)
    app_id = client.post(
        "/portal/api/loans",
        json={
            "product_id": pid,
            "amount": "25000.00",
            "term_months": 6,
        },
    ).get_json()["application"]["id"]

    from app.tenants.loans.services import guarantor_service as _gs

    for _ in range(2):
        gm = _make_guarantor_member(app, tenant)
        add = client.post(
            f"/portal/api/applications/{app_id}/guarantors",
            json={"member_no": gm["member_no"]},
        ).get_json()
        g_id = add["guarantor"]["id"]
        with app.app_context():
            with use_tenant(tenant):
                g = _gs.get(g_id)
                _gs.accept(g, actor_id=None)

    resp = client.post(f"/portal/api/applications/{app_id}/submit")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["application"]["status"] == "submitted"


# ---------------------------------------------------------------------------
# Guarantor incoming-request endpoints (B1)
# ---------------------------------------------------------------------------


def test_guarantor_requests_list_happy(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    resp = client.get("/portal/api/guarantor/requests")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["count"] == 1
    rows = body["requests"]
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == g_id
    assert row["status"] == "proposed"
    assert row["loan"]["application_id"] == app_id
    assert row["loan"]["requested_amount"] == "25000.00"
    assert row["loan"]["requested_term_months"] == 6
    assert row["loan"]["borrower_no"] == borrower["member_no"]


def test_guarantor_requests_list_empty(app, tenant, client):
    _login(app, tenant, client)
    resp = client.get("/portal/api/guarantor/requests")
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["ok"] is True
    assert body["count"] == 0
    assert body["requests"] == []


def test_guarantor_requests_only_proposed_in_list(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    from app.tenants.loans.services import guarantor_service as _gs

    with app.app_context():
        with use_tenant(tenant):
            _gs.decline(_gs.get(g_id), actor_id=None)

    _login_as(app, tenant, client, guarantor["member_no"])
    body = client.get("/portal/api/guarantor/requests").get_json()
    assert body["count"] == 0
    assert body["requests"] == []


def test_guarantor_requests_detail_happy(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    resp = client.get(f"/portal/api/guarantor/requests/{g_id}")
    body = resp.get_json()
    assert resp.status_code == 200, body
    req = body["request"]
    assert req["id"] == g_id
    assert req["status"] == "proposed"
    assert req["pledged_amount"] == "12500.00"
    assert req["loan"]["borrower_no"] == borrower["member_no"]
    assert req["loan"]["requested_amount"] == "25000.00"


def test_guarantor_requests_detail_cross_member_404(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login(app, tenant, client)

    resp = client.get(f"/portal/api/guarantor/requests/{g_id}")
    assert resp.status_code == 404


def test_guarantor_requests_accept_happy(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    resp = client.post(f"/portal/api/guarantor/requests/{g_id}/accept")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    assert body["guarantor"]["status"] == "accepted"

    from app.tenants.loans.models import LoanGuarantor

    with app.app_context():
        with use_tenant(tenant):
            db_row = db.session.get(LoanGuarantor, g_id)
            assert db_row.status == "accepted"


def test_guarantor_requests_accept_already_decided_409(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    first = client.post(f"/portal/api/guarantor/requests/{g_id}/accept")
    assert first.status_code == 200

    second = client.post(f"/portal/api/guarantor/requests/{g_id}/accept")
    body = second.get_json()
    assert second.status_code == 409
    assert body["error"] == "already_decided"


def test_guarantor_requests_decline_happy(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    resp = client.post(f"/portal/api/guarantor/requests/{g_id}/decline")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["guarantor"]["status"] == "declined"


def test_guarantor_requests_decline_already_decided_409(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    first = client.post(f"/portal/api/guarantor/requests/{g_id}/decline")
    assert first.status_code == 200
    second = client.post(f"/portal/api/guarantor/requests/{g_id}/decline")
    assert second.status_code == 409


def test_guarantor_requests_accept_triggers_auto_submit(app, tenant, client):
    borrower, guarantor, app_id, g_id = _setup_borrower_with_guarantor_request(
        app,
        tenant,
        client,
        requires_guarantors=1,
    )
    _login_as(app, tenant, client, guarantor["member_no"])

    resp = client.post(f"/portal/api/guarantor/requests/{g_id}/accept")
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["application"]["status"] == "submitted"

    from app.tenants.loans.models import LoanApplication

    with app.app_context():
        with use_tenant(tenant):
            db_app = db.session.get(LoanApplication, app_id)
            assert db_app.status == "submitted"
