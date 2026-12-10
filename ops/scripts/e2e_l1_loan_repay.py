"""E2E verification for L1 loan repayment maker-checker.

Runs against a live Flask via test client (in-process). Monkeypatches
OtpService.verify so we do not need a real 6-digit code.

Pass criteria:
  - submit returns status=pending
  - member list shows the pending request
  - teller queue shows the pending request
  - approve returns status=approved + transaction_id
  - loan.balance_principal decreased by exactly 5000
  - loan_transactions has one new row kind=repayment amount=5000
  - request.decided_by_user_id is set, resulting_transaction_id matches
"""
import os
import sys
import uuid

os.environ.setdefault("FLASK_ENV", "dev")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev"
)

from app import create_app
from app.extensions import db
from app.core.tenancy.context import set_platform_admin
from app.tenants.members.models import Member
from app.tenants.identity.services.otp_service import OtpService

APP = create_app()
APP.config["TESTING"] = True


def install_otp_bypass():
    orig = OtpService.__dict__.get("verify")

    def fake_verify(*args, **kwargs):
        member_no = None
        for a in args:
            if isinstance(a, str) and a.startswith("MBR-"):
                member_no = a
                break
        if not member_no:
            member_no = kwargs.get("member_no")
        if not member_no:
            return None
        m = Member.query.filter_by(member_no=member_no).first()
        return m.id if m else None

    if isinstance(orig, classmethod):
        OtpService.verify = classmethod(lambda cls, *a, **kw: fake_verify(*a, **kw))
    else:
        OtpService.verify = staticmethod(fake_verify)


def step(n, msg):
    print(f"\n[{n}] {msg}")


def main():
    install_otp_bypass()
    client = APP.test_client()

    # ---------- 0. resolve member id (sanity) -----------------------------
    with APP.app_context():
        set_platform_admin(True)
        m = Member.query.filter_by(member_no="MBR-2026-000005").first()
        if m is None:
            print("FAIL: MBR-2026-000005 not found")
            return 1
        print(f"member MBR-2026-000005 id={m.id} tenant_id={m.tenant_id}")

    # ---------- 1. login ---------------------------------------------------
    step(1, "POST /login")
    r = client.post("/portal/api/login", json={"member_no": "MBR-2026-000005"})
    assert r.status_code == 200, f"login {r.status_code}: {r.text}"
    assert r.json["ok"] is True, r.json
    print(f"   ok")

    step(2, "POST /verify (OTP monkeypatched)")
    r = client.post("/portal/api/verify", json={"code": "000000"})
    assert r.status_code == 200, f"verify {r.status_code}: {r.text}"
    assert r.json["ok"] is True, r.json
    print(f"   ok as {r.json['member']['member_no']}")

    # ---------- 2. baseline ------------------------------------------------
    step(3, "GET /loans/111 (baseline)")
    r = client.get("/portal/api/loans/111")
    assert r.status_code == 200, f"loan detail {r.status_code}: {r.text}"
    loan = r.json["loan"]
    bal_p_before = loan["balance_principal"]
    txn_count_before = len(r.json["transactions"])
    print(f"   balance_principal={bal_p_before}  prior_txn_count={txn_count_before}")
    from decimal import Decimal
    if Decimal(bal_p_before) < Decimal("5000"):
        print(f"FAIL: baseline {bal_p_before} < 5000; cannot test 5k repayment")
        return 1

    # ---------- 3. submit repayment request --------------------------------
    step(4, "POST /loans/111/repayments  {amount: 5000}")
    idem = str(uuid.uuid4())
    r = client.post(
        "/portal/api/loans/111/repayments",
        json={"amount": 5000, "idempotency_key": idem},
    )
    print(f"   HTTP {r.status_code}  {r.json}")
    assert r.status_code == 200, r.text
    assert r.json["ok"] is True, r.json
    assert r.json["status"] == "pending", r.json
    req_id = r.json["request_id"]

    # ---------- 4. member list ---------------------------------------------
    step(5, "GET /loans/requests (member view)")
    r = client.get("/portal/api/loans/requests")
    assert r.status_code == 200, r.text
    pending = [x for x in r.json["requests"] if x["id"] == req_id]
    assert pending, f"request {req_id} missing from member list"
    assert pending[0]["status"] == "pending", pending[0]
    print(f"   req {req_id} pending; amount={pending[0]['amount']}")

    # ---------- 5. teller queue --------------------------------------------
    step(6, "GET /teller/loan-repayment-requests (X-Admin-Key: dev-teller)")
    th = {"X-Admin-Key": "dev-teller", "X-Tenant": "demo-sacco"}
    r = client.get("/portal/api/teller/loan-repayment-requests", headers=th)
    assert r.status_code == 200, r.text
    in_q = [x for x in r.json["requests"] if x["id"] == req_id]
    assert in_q, f"request {req_id} missing from teller queue"
    print(f"   queued: amount={in_q[0]['amount']} member={in_q[0]['member_no']}")

    # ---------- 6. approve -------------------------------------------------
    step(7, "POST /teller/loan-repayment-requests/<id>/approve")
    r = client.post(
        f"/portal/api/teller/loan-repayment-requests/{req_id}/approve",
        headers=th,
        json={"reason": "e2e_test"},
    )
    print(f"   HTTP {r.status_code}  {r.json}")
    assert r.status_code == 200, r.text
    assert r.json["ok"] is True, r.json
    assert r.json["status"] == "approved", r.json
    txn_id = r.json["transaction_id"]

    # ---------- 7. DB verify -----------------------------------------------
    step(8, "DB verify")
    with APP.app_context():
        set_platform_admin(True)
        db.session.rollback()  # fresh read
        bal_p_after = db.session.execute(
            db.text("SELECT balance_principal FROM loans WHERE id=111")
        ).scalar()
        txn = db.session.execute(
            db.text(
                "SELECT id, amount, kind, posted_by_user_id "
                "FROM loan_transactions WHERE id=:t"
            ),
            {"t": txn_id},
        ).fetchone()
        req = db.session.execute(
            db.text(
                "SELECT status, decided_by_user_id, resulting_transaction_id "
                "FROM loan_repayment_requests WHERE id=:r"
            ),
            {"r": req_id},
        ).fetchone()
        print(f"   loans.balance_principal = {bal_p_after}")
        print(f"   loan_transactions row   = {txn}")
        print(f"   loan_repayment_requests = {req}")

        # assertions
        expected_after = Decimal(bal_p_before) - Decimal("5000")
        assert Decimal(str(bal_p_after)) == expected_after, (
            f"balance mismatch: expected {expected_after}, got {bal_p_after}"
        )
        assert txn is not None, "no loan_transactions row created"
        assert Decimal(str(txn[1])) == Decimal("5000.00"), f"txn amount: {txn[1]}"
        assert txn[2] == "repayment", f"txn kind: {txn[2]}"
        assert txn[3] is not None, "posted_by_user_id is NULL (FK landmine!)"
        assert req is not None, "request row vanished"
        assert req[0] == "approved", f"req status: {req[0]}"
        assert req[1] is not None, "decided_by_user_id is NULL"
        assert req[2] == txn_id, (
            f"resulting_transaction_id {req[2]} != approve()'s txn id {txn_id}"
        )

    # ---------- 8. final re-read via API -----------------------------------
    step(9, "GET /loans/111 (final)")
    r = client.get("/portal/api/loans/111")
    assert r.status_code == 200, r.text
    final_p = r.json["loan"]["balance_principal"]
    assert Decimal(final_p) == Decimal(bal_p_before) - Decimal("5000"), (
        f"API balance mismatch: {final_p}"
    )
    assert len(r.json["transactions"]) == txn_count_before + 1, (
        f"txn count {len(r.json['transactions'])} != {txn_count_before}+1"
    )
    print(f"   balance_principal={final_p}  txn_count={len(r.json['transactions'])}")

    print("\n" + "=" * 60)
    print("=== L1 E2E PASS ===")
    print(f"  req_id       = {req_id}")
    print(f"  txn_id       = {txn_id}")
    print(f"  bal_p        = {bal_p_before} -> {final_p}  (-5000)")
    print(f"  txn_count    = {txn_count_before} -> {txn_count_before + 1}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())