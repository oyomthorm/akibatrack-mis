"""HTTP tests for /loans/accounts/<id>/repay (ADR-0033, Phase 4 Part 5).

Fixture `make_disbursed_loan` walks the full chain: member →
savings → loan product → application → submit → approve → loan
created → disburse. Returns the loan_id.

Interest accrual (Part 6) is not yet implemented, so `balance_interest`
is `0.00` on a freshly disbursed loan and the interest allocation
never fires. `_seed_balance` simulates Part 6 for the two tests that
need to verify the D5 GL path (`CR 1110`).

The `test_gl_interest_credits_1110` test is the regression guard for
ADR-0033 §D5 as amended: if a future change makes the repayment credit
`4000 Interest Income` instead of `1110 Interest Receivable`, that
test fails with an explicit "cash-basis regression" message.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.accounting.models import (
    GLAccount,
    JournalEntry,
    JournalLine,
)
from app.tenants.loans.models import (
    Loan,
    LoanApplication,
    LoanProduct,
    LoanSchedule,
    LoanTransaction,
)
from app.tenants.loans.services import application_service
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.models import SavingsAccount, SavingsProduct

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def make_disbursed_loan(app, http_client, tenant):
    """Create, approve, create-loan, disburse. Returns loan_id."""

    def _make(*, principal="100000.00", term_months=6):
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
                        "first_name": "Repay",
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
                    code=f"R{uuid4().hex[:4]}",
                    name="Repayment Test",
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
                    approval_threshold=Decimal("500000.00"),
                    active=True,
                )
                db.session.add(lp)
                db.session.commit()
                member_id, product_id = member.id, lp.id

        # Draft + submit as NULL actor (avoids §D4 self-approval)
        resp = http_client.post(
            "/loans/applications/new",
            data={
                "member_id": str(member_id),
                "product_id": str(product_id),
                "requested_amount": principal,
                "requested_term_months": str(term_months),
                "purpose": "Repayment test",
            },
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), resp.data[:200]
        app_id = int(resp.headers["Location"].rstrip("/").split("/")[-1])

        with app.app_context():
            with use_tenant(tenant):
                application_service.submit(
                    db.session.get(LoanApplication, app_id),
                    actor_id=None,
                )

        # Approve via HTTP (manager has loans.approve)
        resp = http_client.post(
            f"/loans/applications/{app_id}/approve",
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), resp.data[:200]

        # Create loan from application
        resp = http_client.post(
            f"/loans/accounts/from-application/{app_id}",
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), resp.data[:200]

        with app.app_context():
            with use_tenant(tenant):
                loan_id = (
                    Loan.query.filter_by(
                        application_id=app_id,
                    )
                    .one()
                    .id
                )

        # Disburse
        d1 = date.today()
        d2 = d1 + timedelta(days=30)
        resp = http_client.post(
            f"/loans/accounts/{loan_id}/disburse",
            data={
                "disbursement_date": d1.isoformat(),
                "first_due_date": d2.isoformat(),
            },
            follow_redirects=False,
        )
        assert resp.status_code in (302, 303), resp.data[:200]
        return loan_id

    return _make


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _loan(app, tenant, loan_id):
    with app.app_context():
        with use_tenant(tenant):
            db.session.expire_all()
            return db.session.get(Loan, loan_id)


def _seed_balance(app, tenant, loan_id, **fields):
    """Manually seed a loan balance (simulates Part 6 accrual).

    Part 5 has no accrual engine, so `balance_interest` is always
    `0.00` on a freshly disbursed loan. The two tests that assert the
    interest-allocation path call this first, with e.g.
    `_seed_balance(app, tenant, loan_id, balance_interest="2500.00")`.

    Part 6 will replace this with a real accrual call. The helper
    stays useful as a test fixture — the direct write is simpler than
    invoking the full accrual engine from a Part 5 test.
    """
    with app.app_context():
        with use_tenant(tenant):
            loan = db.session.get(Loan, loan_id)
            for name, value in fields.items():
                setattr(loan, name, Decimal(str(value)))
            db.session.commit()


def _post_repay(http_client, loan_id, amount, posting_date=None):
    return http_client.post(
        f"/loans/accounts/{loan_id}/repay",
        data={
            "amount": amount,
            "repayment_date": (posting_date or date.today()).isoformat(),
        },
        follow_redirects=False,
    )


def _fetch_journal(txn_id):
    entry = JournalEntry.query.filter_by(
        source_kind="loans.repayment",
        source_id=txn_id,
    ).one()
    lines = JournalLine.query.filter_by(entry_id=entry.id).all()
    return entry, lines


# ---------------------------------------------------------------------------
# Core transitions
# ---------------------------------------------------------------------------


def test_partial_repayment_keeps_loan_active(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    before = _loan(app, tenant, loan_id)
    principal_before = before.balance_principal

    resp = _post_repay(http_client, loan_id, "5000.00")
    assert resp.status_code in (302, 303)

    loan = _loan(app, tenant, loan_id)
    assert loan.status == "active"
    assert loan.balance_principal == principal_before - Decimal("5000.00")
    assert loan.balance_interest == Decimal("0")
    assert loan.balance_penalty == Decimal("0")
    assert loan.balance_credit == Decimal("0")
    assert loan.closed_at is None


def test_full_repayment_closes_loan(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    before = _loan(app, tenant, loan_id)
    outstanding = before.balance_principal + before.balance_interest + before.balance_penalty

    resp = _post_repay(http_client, loan_id, str(outstanding))
    assert resp.status_code in (302, 303)

    loan = _loan(app, tenant, loan_id)
    assert loan.status == "closed"
    assert loan.balance_principal == 0
    assert loan.balance_interest == 0
    assert loan.balance_penalty == 0
    assert loan.balance_credit == 0
    assert loan.closed_at is not None


def test_overpayment_creates_credit(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    before = _loan(app, tenant, loan_id)
    outstanding = before.balance_principal + before.balance_interest + before.balance_penalty
    excess = Decimal("5000.00")

    resp = _post_repay(http_client, loan_id, str(outstanding + excess))
    assert resp.status_code in (302, 303)

    loan = _loan(app, tenant, loan_id)
    assert loan.status == "closed"
    assert loan.balance_credit == excess
    assert loan.balance_principal == 0


def test_repayment_refused_from_closed_loan(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    before = _loan(app, tenant, loan_id)
    outstanding = before.balance_principal + before.balance_interest + before.balance_penalty
    _post_repay(http_client, loan_id, str(outstanding))

    resp = _post_repay(http_client, loan_id, "100.00")
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            count = LoanTransaction.query.filter_by(
                loan_id=loan_id,
                kind="repayment",
            ).count()
            assert count == 1, "second repayment should have been refused"


def test_zero_amount_refused(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    resp = _post_repay(http_client, loan_id, "0")
    assert resp.status_code == 200  # form re-renders with validation error


# ---------------------------------------------------------------------------
# Schedule FIFO — ADR-0033 §D10
# ---------------------------------------------------------------------------


def test_schedule_fifo_principal(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    """Principal payments flow FIFO across installments.

    Part 5 has no interest accrual, so `balance_interest = 0` and all
    allocation lands in principal. The schedule's interest_due is set
    from disburse but `interest_paid` stays 0 — inst status stays
    `partial` for now, which Part 6 will refine when accrual lands.
    This test asserts the FIFO ordering of the principal column only.
    """
    loan_id = make_disbursed_loan(term_months=6)

    with app.app_context():
        with use_tenant(tenant):
            inst1 = LoanSchedule.query.filter_by(
                loan_id=loan_id,
                installment_no=1,
            ).one()
            inst1_principal_due = inst1.principal_due

    # Pay exactly one installment's worth of principal + 3,333 extra
    payment = inst1_principal_due + Decimal("3333.00")
    resp = _post_repay(http_client, loan_id, str(payment))
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            inst1 = LoanSchedule.query.filter_by(
                loan_id=loan_id,
                installment_no=1,
            ).one()
            inst2 = LoanSchedule.query.filter_by(
                loan_id=loan_id,
                installment_no=2,
            ).one()
            inst3 = LoanSchedule.query.filter_by(
                loan_id=loan_id,
                installment_no=3,
            ).one()

    # FIFO: inst1 fully paid on principal, remainder to inst2
    assert inst1.principal_paid == inst1_principal_due
    assert inst2.principal_paid == Decimal("3333.00")
    assert inst3.principal_paid == 0
    # Interest column untouched in Part 5 (nothing accrued)
    assert inst1.interest_paid == 0
    assert inst2.interest_paid == 0


# ---------------------------------------------------------------------------
# GL posting — ADR-0033 §D5 as amended (accrual-basis interest)
# ---------------------------------------------------------------------------


def test_gl_balanced(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    loan_id = make_disbursed_loan()
    _post_repay(http_client, loan_id, "5000.00")

    with app.app_context():
        with use_tenant(tenant):
            txn = LoanTransaction.query.filter_by(
                loan_id=loan_id,
                kind="repayment",
            ).one()
            entry, lines = _fetch_journal(txn.id)
            debits = sum((ln.debit or Decimal("0")) for ln in lines)
            credits = sum((ln.credit or Decimal("0")) for ln in lines)
            assert debits == credits == Decimal("5000.00")


def test_gl_interest_credits_1110(
    app,
    http_client,
    tenant,
    make_disbursed_loan,
):
    """ADR-0033 §D5 as amended — interest portion credits 1110, not 4000.

    This is the assertion that catches a Part 6 change silently
    reverting to cash-basis interest booking (`CR 4000 Interest
    Income`). It has three failure modes, each with a distinct
    message:

      1. `1110` missing from the chart — `GLService.post()` raises
         inside the route and rolls back; the `LoanTransaction` query
         below fails with `NoResultFound` and the failure points at
         the chart, not at the ADR.
      2. `1110` present but repayment credits `4000` — the `"4000"
         not in by_code` assertion fires with an explicit "cash-basis
         regression" message.
      3. Both correct — the test passes, and Part 6's accrual side
         (which will debit `1110` with the accrued interest) composes
         with the repayment side.
    """
    loan_id = make_disbursed_loan()

    # Simulate Part 6 accrual — 2,500 of interest has accrued
    _seed_balance(app, tenant, loan_id, balance_interest="2500.00")

    resp = _post_repay(http_client, loan_id, "5000.00")
    assert resp.status_code in (302, 303)

    with app.app_context():
        with use_tenant(tenant):
            txn = LoanTransaction.query.filter_by(
                loan_id=loan_id,
                kind="repayment",
            ).one()
            assert txn.allocated_to_interest == Decimal("2500.00")
            assert txn.allocated_to_principal == Decimal("2500.00")

            _entry, lines = _fetch_journal(txn.id)
            by_code = {}
            by_code = {ln.account.code: ln for ln in lines}

            assert "1110" in by_code, (
                "repayment GL entry is missing CR 1110 — ADR-0033 §D5 "
                "(amended) requires interest to credit 1110 Interest "
                "Receivable, not 4000 Interest Income. A Part 6 change "
                "that reverted to cash-basis would fail this assertion."
            )
            assert by_code["1110"].credit == Decimal("2500.00")
            assert by_code["1100"].credit == Decimal("2500.00")
            assert by_code["1000"].debit == Decimal("5000.00")
            assert "4000" not in by_code, (
                "repayment credited 4000 (Interest Income) — cash-basis "
                "regression. Only 1110 is permitted per amended §D5."
            )
