"""POST /ussd/handler -- Africa's Talking gateway (ADR-0050 section 5).

Stateless protocol: every request resolves the member from the phone
number, dispatches on the first token of the text chain, and returns
plain text (CON / END). No session, no token, no OTP.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.organization.services.branch_service import BranchService
from app.tenants.savings.models import SavingsAccount, SavingsProduct
from app.tenants.savings.services import (
    account_service as sav_account_service,
    transaction_service as sav_txn_service,
)
from app.tenants.shares.models import ShareProduct
from app.tenants.shares.services import account_service as shr_account_service


@pytest.fixture
def client(app):
    return app.test_client()


def _make_member(app, tenant, *, phone=None, status="active"):
    tid = tenant["id"]
    tag = uuid.uuid4().hex[:8]
    if phone is None:
        # Digit-only suffix: uuid.uuid4().int % 10^8 is always 8 decimal
        # digits, so _normalize_phone's length check is deterministic.
        # (uuid4().hex[:8] would include a-f, which _normalize_phone
        # strips, sometimes leaving too few digits for phone detection.)
        phone = f"+2567{uuid.uuid4().int % 100_000_000:08d}"
    with app.app_context():
        with use_tenant(tenant):
            BranchService.ensure_default()
            branch = Branch.query.filter_by(tenant_id=tid).first()
            m = MemberService.create(
                tenant_id=tid,
                actor_id=None,
                data={
                    "first_name": f"Ussd{tag}",
                    "last_name": "Test",
                    "phone": phone,
                    "date_of_birth": dt.date(1990, 1, 1),
                    "gender": "male",
                    "branch_id": branch.id,
                },
            )
            m.status = status
            db.session.commit()
            return {"id": m.id, "member_no": m.member_no, "phone": phone}


def _seed_savings(app, tenant, member_id, amount="12500.00"):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            sp = SavingsProduct(
                tenant_id=tenant["id"],
                code=f"U-{tag}",
                name=f"USSD Sav {tag}",
                interest_method="flat",
                interest_rate=Decimal("0.00"),
                minimum_balance=Decimal("0.00"),
                monthly_fee=Decimal("0.00"),
                active=True,
            )
            db.session.add(sp)
            db.session.flush()
            acct = sav_account_service.open_account(
                member_id=member_id,
                product_id=sp.id,
            )
            sav_txn_service.deposit(
                account_id=acct.id,
                amount=Decimal(amount),
                actor_id=None,
            )
            db.session.commit()


def _seed_shares(app, tenant, member_id, shares=20):
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            sp = ShareProduct(
                tenant_id=tenant["id"],
                code=f"US-{tag}",
                name=f"USSD Share {tag}",
                par_value=Decimal("100.00"),
                minimum_shares=0,
                active=True,
            )
            db.session.add(sp)
            db.session.flush()
            acct = shr_account_service.get_or_create_account(
                member_id=member_id,
                product_id=sp.id,
            )
            acct.shares_held = shares
            db.session.commit()


def _post(client, tenant, *, phone, text):
    return client.post(
        "/ussd/handler",
        data={
            "sessionId": f"s-{uuid.uuid4().hex[:8]}",
            "phoneNumber": phone,
            "text": text,
            "serviceCode": "*123#",
        },
        headers={"Host": f"{tenant['slug']}.localhost"},
    )


def _seed_loan_with_schedule(app, tenant, member_id, *, days_out=14):
    """Seed an active loan with one pending schedule row for loan-status test."""
    from datetime import date, timedelta

    from app.tenants.loans.models import Loan, LoanProduct, LoanSchedule

    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        with use_tenant(tenant):
            lp = LoanProduct(
                tenant_id=tenant["id"],
                code=f"USL-{tag}",
                name=f"USSD Loan {tag}",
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
            db.session.flush()

            loan = Loan(
                tenant_id=tenant["id"],
                member_id=member_id,
                product_id=lp.id,
                application_id=None,
                principal=Decimal("50000.00"),
                interest_rate=Decimal("10.000000"),
                interest_method="flat",
                term_months=12,
                schedule_frequency="monthly",
                status="active",
                balance_principal=Decimal("45000.00"),
                balance_interest=Decimal("2000.00"),
                balance_penalty=Decimal("0.00"),
                balance_credit=Decimal("0.00"),
                days_past_due=0,
            )
            db.session.add(loan)
            db.session.flush()

            sched = LoanSchedule(
                tenant_id=tenant["id"],
                loan_id=loan.id,
                installment_no=1,
                due_date=date.today() + timedelta(days=days_out),
                principal_due=Decimal("5000.00"),
                interest_due=Decimal("500.00"),
                penalty_due=Decimal("0.00"),
                principal_paid=Decimal("0.00"),
                interest_paid=Decimal("0.00"),
                penalty_paid=Decimal("0.00"),
                status="pending",
            )
            db.session.add(sched)
            db.session.commit()
            return loan.id


# ===========================================================================
# Menu + protocol
# ===========================================================================


def test_main_menu(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="")
    assert resp.status_code == 200
    assert resp.mimetype == "text/plain"
    body = resp.get_data(as_text=True)
    assert body.startswith("CON "), body[:80]
    assert "1. Balance" in body
    assert "2. Mini-statement" in body
    assert "3. Loan status" in body
    assert "4. Apply for loan" in body


def test_balance_no_accounts(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="1")
    body = resp.get_data(as_text=True)
    assert body.startswith("END "), body[:80]
    assert "UGX 0" in body
    assert "0 held" in body


def test_balance_with_savings_and_shares(app, tenant, client):
    m = _make_member(app, tenant)
    _seed_savings(app, tenant, m["id"], amount="12500.00")
    _seed_shares(app, tenant, m["id"], shares=20)

    resp = _post(client, tenant, phone=m["phone"], text="1")
    body = resp.get_data(as_text=True)
    assert body.startswith("END "), body[:80]
    assert "UGX 12,500" in body
    assert "20 held" in body


# ===========================================================================
# Phone resolution
# ===========================================================================


def test_unknown_phone_not_registered(app, tenant, client):
    resp = _post(client, tenant, phone="+256700000000", text="")
    body = resp.get_data(as_text=True)
    assert body.startswith("END "), body[:80]
    assert "not registered" in body


def test_inactive_member_not_registered(app, tenant, client):
    m = _make_member(app, tenant, status="pending_kyc")
    resp = _post(client, tenant, phone=m["phone"], text="")
    body = resp.get_data(as_text=True)
    assert body.startswith("END "), body[:80]
    assert "not registered" in body


def test_phone_normalization_not_rejected(app, tenant, client):
    """Phone not rejected as unregistered; asserts absence of 'not registered' (no identity check)."""
    _ = _make_member(app, tenant, phone="+256700123456")
    # AT sends E.164 without the plus in some regions; try local 07... form.
    resp = _post(client, tenant, phone="0700123456", text="1")
    body = resp.get_data(as_text=True)
    assert body.startswith("END "), body[:80]
    # Should resolve to member, not "not registered"
    assert "not registered" not in body


# ===========================================================================
# Branch stubs (sessions 2-3 will fill these in)
# ===========================================================================


def test_apply_terminal(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="4")
    body = resp.get_data(as_text=True)
    assert body.startswith("END ")
    assert "Visit your branch" in body


def test_invalid_option(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="9")
    body = resp.get_data(as_text=True)
    assert body.startswith("END ")
    assert "Invalid option" in body


# ===========================================================================
# Stateless replay
# ===========================================================================


def test_stateless_replay(app, tenant, client):
    """Same phone, fresh text="" each request, always returns menu.

    AT replays the full chain each request; nothing persists between
    calls. Two successive empty-text calls must both return CON menu.
    """
    m = _make_member(app, tenant)
    for _ in range(2):
        resp = _post(client, tenant, phone=m["phone"], text="")
        body = resp.get_data(as_text=True)
        assert body.startswith("CON ")
        assert "1. Balance" in body


# ===========================================================================
# Mini-statement (branch 2)
# ===========================================================================


def test_mini_statement_empty(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="2")
    body = resp.get_data(as_text=True)
    assert body.startswith("END ")
    assert "No transactions" in body


def test_mini_statement_with_deposits(app, tenant, client):
    m = _make_member(app, tenant)
    _seed_savings(app, tenant, m["id"], amount="500.00")
    _seed_savings(app, tenant, m["id"], amount="1500.00")
    resp = _post(client, tenant, phone=m["phone"], text="2")
    body = resp.get_data(as_text=True)
    assert body.startswith("CON "), body[:120]
    assert "Last 3 transactions" in body
    assert "deposit" in body
    assert "0. Back" in body


def test_mini_statement_back_to_menu(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="2*0")
    body = resp.get_data(as_text=True)
    assert body.startswith("CON ")
    assert "1. Balance" in body


def test_mini_statement_invalid_secondary_rerenders(app, tenant, client):
    """text='2*9' shows the data again, does not error."""
    m = _make_member(app, tenant)
    _seed_savings(app, tenant, m["id"], amount="500.00")
    resp = _post(client, tenant, phone=m["phone"], text="2*9")
    body = resp.get_data(as_text=True)
    # Either shows data (CON ... Back) or empty (END No transactions).
    # With seeded deposit, must show CON + Back.
    assert body.startswith("CON ")
    assert "0. Back" in body


# ===========================================================================
# Loan status (branch 3)
# ===========================================================================


def test_loan_status_no_active_loan(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="3")
    body = resp.get_data(as_text=True)
    assert body.startswith("END ")
    assert "No active loans" in body


def test_loan_status_with_active_loan(app, tenant, client):
    m = _make_member(app, tenant)
    _seed_loan_with_schedule(app, tenant, m["id"])
    resp = _post(client, tenant, phone=m["phone"], text="3")
    body = resp.get_data(as_text=True)
    assert body.startswith("CON "), body[:160]
    assert "Active loan" in body
    assert "Outstanding" in body
    assert "Next due" in body
    assert "0. Back" in body


def test_loan_status_back_to_menu(app, tenant, client):
    m = _make_member(app, tenant)
    resp = _post(client, tenant, phone=m["phone"], text="3*0")
    body = resp.get_data(as_text=True)
    assert body.startswith("CON ")
    assert "1. Balance" in body


# ---------------------------------------------------------------------------
# Protocol-shape contract tests (Phase 9 Part 2 item 1, plan lines 232-235)
# ---------------------------------------------------------------------------


class TestProtocolContract:
    """Protocol-shape invariants every USSD branch must honor.

    These are contract tests, distinct from the behavioral coverage above.
    The invariant: every response is text/plain with a body starting with
    exactly one of "CON " or "END ", never both, never neither. A menu
    refactor that returns None, an empty string, or a body already
    starting with CON/END breaks the AT wire format silently today;
    these tests catch that class of regression explicitly.

    ADR-0050 section 5.4 commitments verified:
      - apply-terminal is always END (terminal branch by design)
      - back-to-menu token (*0) is always CON (session continues)
      - unknown phone is always END and does not echo the input
    """

    def _post(self, app, tenant, phone, text):
        host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"
        return app.test_client().post(
            "/ussd/handler",
            data={
                "phoneNumber": phone,
                "text": text,
                "sessionId": "contract-session-1",
                "serviceCode": "*123#",
            },
            headers={"Host": host},
        )

    def _assert_protocol_shape(self, resp):
        assert resp.status_code == 200, resp.status_code
        assert resp.mimetype == "text/plain", resp.mimetype
        body = resp.data.decode("utf-8")
        assert body.startswith(("CON ", "END ")), f"body does not start with CON/END: {body[:80]!r}"
        after_prefix = body[4:]
        assert not after_prefix.startswith(
            ("CON ", "END ")
        ), f"body double-prefixes CON/END: {body[:60]!r}"

    @pytest.mark.parametrize(
        "chain",
        ["", "1", "2", "2*0", "3", "3*0", "4", "0", "9"],
    )
    def test_every_branch_honors_protocol_prefix_contract(
        self,
        app,
        tenant,
        chain,
    ):
        """Every branch -- known/unknown, terminal/continuing -- responds
        with text/plain and a body prefixed exactly once with CON or END."""
        m = _make_member(app, tenant)
        resp = self._post(app, tenant, m["phone"], chain)
        self._assert_protocol_shape(resp)

    def test_apply_terminal_is_always_END(self, app, tenant):
        """ADR-0050 section 5.4: apply-for-loan is a terminal branch."""
        m = _make_member(app, tenant)
        resp = self._post(app, tenant, m["phone"], "4")
        self._assert_protocol_shape(resp)
        assert resp.data.startswith(b"END "), resp.data[:40]

    def test_back_to_menu_is_CON(self, app, tenant):
        """A chained branch returning to the main menu must keep the
        session alive -- CON, not END."""
        m = _make_member(app, tenant)
        resp = self._post(app, tenant, m["phone"], "2*0")
        self._assert_protocol_shape(resp)
        assert resp.data.startswith(b"CON "), resp.data[:40]

    def test_unknown_phone_terminal_END_no_echo(self, app, tenant):
        """Unknown phone -> END with a not-registered response, and the
        input phone number must not appear in the response body (no
        enumeration feedback)."""
        unknown = "+256799999999"
        resp = self._post(app, tenant, unknown, "")
        self._assert_protocol_shape(resp)
        assert resp.data.startswith(b"END "), resp.data[:40]
        assert unknown.encode() not in resp.data, "phone echoed in response"
