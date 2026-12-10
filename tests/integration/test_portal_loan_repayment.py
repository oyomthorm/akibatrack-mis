"""Portal loan repayment -- money movement, idempotency, ownership."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.loans.models import Loan, LoanProduct
from app.tenants.notifications.models import SmsOutbox


@pytest.fixture
def client(app):
    return app.test_client()


def _prime(client, tenant):
    client.get(f"/portal/login?__tenant={tenant['slug']}")


def _make_member(app, tenant):
    from app.tenants.members.services.member_service import MemberService
    from app.tenants.organization.models import Branch
    from app.tenants.organization.services.branch_service import BranchService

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
                    "first_name": f"Api{tag}",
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


def _make_loan_product(app, tenant):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"REP-{tag}",
                name=f"Repay Test {tag}",
                interest_method="flat",
                interest_rate=Decimal("10.0"),
                min_amount=Decimal("1000.00"),
                max_amount=Decimal("500000.00"),
                min_term_months=1,
                max_term_months=24,
                max_savings_multiple=Decimal("0.00"),
                requires_guarantors=0,
                active=True,
            )
            db.session.add(lp)
            db.session.commit()
            return lp.id


def _seed_loan(
    app, tenant, member_id, product_id, *, status="active", balance_principal="10000.00"
):
    with app.app_context():
        with use_tenant(tenant):
            loan = Loan(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=product_id,
                application_id=None,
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
                days_past_due=0,
            )
            db.session.add(loan)
            db.session.commit()
            return loan.id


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


def _pending_request_count(app, tenant, loan_id):
    """Count pending loan_repayment_requests rows for a loan."""
    from app.tenants.loans.models import LoanRepaymentRequest

    with app.app_context():
        with use_tenant(tenant):
            return LoanRepaymentRequest.query.filter_by(
                loan_id=loan_id,
                status="pending",
            ).count()


def _login(app, tenant, client):
    m = _make_member(app, tenant)
    _prime(client, tenant)
    resp = client.post(
        "/portal/api/login",
        json={"member_no": m["member_no"]},
    )
    assert resp.status_code == 200
    code = _get_otp(app, tenant)
    resp = client.post("/portal/api/verify", json={"code": code})
    assert resp.status_code == 200
    return m


@pytest.fixture
def sms_enabled(app, tenant):
    """Enable sms_notifications, preserve prior state on teardown.

    The prior teardown did a blanket .delete(), which (a) discarded any
    pre-existing flag state and (b) if tenant_feature_flags is not fully
    RLS-scoped, could wipe rows for other tenants. Save-and-restore is
    idempotent across test runs and safe for a shared dev DB.
    """
    from app.tenants.features.models import TenantFeatureFlag

    with app.app_context():
        with use_tenant(tenant):
            prior = TenantFeatureFlag.query.filter_by(
                flag="sms_notifications",
            ).first()
            if prior is None:
                db.session.add(
                    TenantFeatureFlag(
                        flag="sms_notifications",
                        enabled=True,
                    )
                )
                db.session.commit()
                _created = True
                _prior_enabled = None
            else:
                _created = False
                _prior_enabled = prior.enabled
                if not prior.enabled:
                    prior.enabled = True
                    db.session.commit()
    with app.app_context():
        from flask import g

        g.pop("_feature_flags_cache", None)
    yield
    with app.app_context():
        with use_tenant(tenant):
            if _created:
                TenantFeatureFlag.query.filter_by(
                    flag="sms_notifications",
                ).delete()
            else:
                row = TenantFeatureFlag.query.filter_by(
                    flag="sms_notifications",
                ).first()
                if row is not None and _prior_enabled is not None:
                    row.enabled = _prior_enabled
            db.session.commit()
    with app.app_context():
        from flask import g

        g.pop("_feature_flags_cache", None)


def _bal_principal(app, tenant, loan_id):
    with app.app_context():
        with use_tenant(tenant):
            return str(db.session.get(Loan, loan_id).balance_principal)


# ===========================================================================
# Tests
# ===========================================================================


def test_repayment_ok(app, tenant, client, sms_enabled):
    """Submit succeeds; creates pending request; money does NOT move."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)

    resp = client.post(
        f"/portal/api/loans/{lid}/repayments",
        json={
            "amount": "1000.00",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["ok"] is True
    assert body["status"] == "pending"
    assert body["request_id"] > 0
    assert body["amount"] == "1000.00"
    # Maker-checker: money moves on teller approval, not on submit.
    assert _bal_principal(app, tenant, lid) == "10000.00"
    assert _pending_request_count(app, tenant, lid) == 1


def test_repayment_missing_key_400(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)

    resp = client.post(
        f"/portal/api/loans/{lid}/repayments",
        json={
            "amount": "1000.00",
        },
    )
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "missing_idempotency_key"


def test_repayment_replay_409_no_duplicate_request(app, tenant, client, sms_enabled):
    """Request-duplication regression: replay must not create two pending requests."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)
    key = uuid.uuid4().hex
    payload = {"amount": "1000.00", "idempotency_key": key}

    first = client.post(f"/portal/api/loans/{lid}/repayments", json=payload)
    assert first.status_code == 200
    assert _pending_request_count(app, tenant, lid) == 1
    # Submit never moves money regardless of replay state.
    assert _bal_principal(app, tenant, lid) == "10000.00"

    second = client.post(f"/portal/api/loans/{lid}/repayments", json=payload)
    assert second.status_code == 409
    assert second.get_json()["error"] == "idempotency_conflict"
    assert _pending_request_count(app, tenant, lid) == 1
    assert _bal_principal(app, tenant, lid) == "10000.00"


def test_repayment_other_members_loan_404(app, tenant, client, sms_enabled):
    m1 = _make_member(app, tenant)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m1["id"], pid)
    m2 = _login(app, tenant, client)
    assert m2["id"] != m1["id"]

    resp = client.post(
        f"/portal/api/loans/{lid}/repayments",
        json={
            "amount": "100.00",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 404


def test_repayment_closed_loan_422(app, tenant, client, sms_enabled):
    """Closed loans reject the submit with 422 (unprocessable)."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid, status="closed")

    resp = client.post(
        f"/portal/api/loans/{lid}/repayments",
        json={
            "amount": "100.00",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 422
    assert "not_repayable" in resp.get_json()["error"]


def test_repayment_zero_amount_422(app, tenant, client, sms_enabled):
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)

    resp = client.post(
        f"/portal/api/loans/{lid}/repayments",
        json={
            "amount": "0",
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error"] == "invalid_amount"


# ===========================================================================


# Approval flow -- closes [101], s97


# ===========================================================================


# Above: 6 submission tests. Approval is the money-movement half:


# repayment_service.post runs, request flips approved, txn linked.


# Reject leaves loan untouched. These helpers + 3 tests close [101].


def _submit(app, tenant, loan_id, member_id, amount):
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    with app.app_context():
        with use_tenant(tenant):
            return lrrs.submit_repayment(
                loan_id=loan_id,
                amount=amount,
                member_id=member_id,
            )


def _approve(app, tenant, request_id):
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    with app.app_context():
        with use_tenant(tenant):
            return lrrs.approve(
                request_id=request_id,
                tenant_id=tenant["id"],
                approver_user_id=None,
            )


def _reject(app, tenant, request_id, reason):
    from app.tenants.loans.services import loan_repayment_request_service as lrrs

    with app.app_context():
        with use_tenant(tenant):
            return lrrs.reject(
                request_id=request_id,
                tenant_id=tenant["id"],
                approver_user_id=None,
                reason=reason,
            )


def _loan_status(app, tenant, loan_id):
    with app.app_context():
        with use_tenant(tenant):
            return db.session.get(Loan, loan_id).status


def test_approve_repayment_decrements_loan_balance(app, tenant, client):
    """Submit -> approve -> balance_principal drops; txn linked; loan still active."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)
    assert _bal_principal(app, tenant, lid) == "10000.00"

    sub = _submit(app, tenant, lid, m["id"], "3000.00")
    assert "id" in sub, f"submit result missing id; keys={list(sub.keys())}"
    assert sub["status"] == "pending"
    assert _bal_principal(app, tenant, lid) == "10000.00", "submit must not move money"

    res = _approve(app, tenant, sub["id"])
    assert (
        "transaction_id" in res
    ), f"approve result missing transaction_id; keys={list(res.keys())}"
    assert res["ok"] is True
    assert res["status"] == "approved"
    assert res["transaction_id"] > 0

    assert _bal_principal(app, tenant, lid) == "7000.00"
    assert _loan_status(app, tenant, lid) == "active"


def test_approve_fully_paid_closes_loan(app, tenant, client):
    """Approve full-balance repayment: balance 0, loan closed."""
    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)
    assert _bal_principal(app, tenant, lid) == "10000.00"
    assert _loan_status(app, tenant, lid) == "active"

    sub = _submit(app, tenant, lid, m["id"], "10000.00")
    res = _approve(app, tenant, sub["id"])
    assert (
        "transaction_id" in res
    ), f"approve result missing transaction_id; keys={list(res.keys())}"
    assert res["ok"] is True

    final_balance = _bal_principal(app, tenant, lid)
    assert final_balance == "0.00", f"expected 0.00, got {final_balance}"
    assert _loan_status(app, tenant, lid) == "closed"


def test_reject_leaves_balance_and_marks_request_rejected(app, tenant, client):
    """Reject a pending request: balance unchanged, request rejected."""
    from app.tenants.loans.models import LoanRepaymentRequest

    m = _login(app, tenant, client)
    pid = _make_loan_product(app, tenant)
    lid = _seed_loan(app, tenant, m["id"], pid)
    assert _bal_principal(app, tenant, lid) == "10000.00"

    sub = _submit(app, tenant, lid, m["id"], "3000.00")
    _reject(app, tenant, sub["id"], "test rejection reason")

    assert _bal_principal(app, tenant, lid) == "10000.00", "reject must not move money"
    with app.app_context():
        with use_tenant(tenant):
            req = db.session.get(LoanRepaymentRequest, sub["id"])
            assert req.status == "rejected"
            assert req.decided_at is not None
            assert req.resulting_transaction_id is None
