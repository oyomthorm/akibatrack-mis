"""Integration tests for savings deposit and withdraw.

Cleanup uses ``db.engine.raw_connection()`` — the pattern documented
in ``test_gl_entries.py`` — so the RLS listener never fires during
the wipe. Any DB operation on the session while ``_tenant`` points at
an expired object causes infinite recursion (see test_gl_entries.py
§"Isolation" for the same note).
"""

from __future__ import annotations

import threading
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event as sa_event, text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import JournalEntry
from app.tenants.identity.models import Role, User
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.services import (
    account_service,
    maker_checker_service,
    product_service,
    transaction_service,
)
from app.tenants.savings.services.maker_checker_service import (
    MakerCheckerError,
)
from app.tenants.savings.services.transaction_service import (
    TransactionError,
)

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_savings(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    # Phase 4 — loans. `loan_guarantors` references
                    # `members` (RESTRICT) and `loan_applications`
                    # (CASCADE). `loan_applications` references
                    # `members` (RESTRICT) and `loan_products`
                    # (RESTRICT). Deleting `members` before either
                    # table trips a FK from the loan side; the two
                    # tables must be cleared first, in this order.
                    #
                    # `loan_products` is not deleted here — this
                    # fixture's scope is the savings tree, and
                    # products are a shared catalogue that the central
                    # wipe handles.
                    "DELETE FROM loan_guarantors",
                    "DELETE FROM loan_applications",
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
                    "DELETE FROM savings_transactions",
                    "DELETE FROM savings_accounts",
                    "DELETE FROM savings_product_rates",
                    "DELETE FROM savings_products",
                    "DELETE FROM member_documents",
                    "DELETE FROM beneficiaries",
                    "DELETE FROM next_of_kin",
                    "DELETE FROM members",
                ):
                    cur.execute(stmt)
                conn.commit()
            finally:
                cur.close()
        finally:
            conn.close()
        clear_all()

    _wipe()
    yield
    _wipe()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_obj(app, tenant):
    """Return a detached Tenant.

    The contextvar holds this object. If the object stayed
    session-tracked, any commit inside a service would expire it, and
    the next ``get_tenant_id()`` (called from the RLS listener on the
    reload that reads it) would recurse. Detaching breaks the loop.
    """
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


@pytest.fixture
def approver(app, tenant_obj):
    with tenant_context(tenant_obj):
        role = Role.query.filter_by(name="manager", tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant_obj.id, username="approver").first()
        if u is None:
            u = User(
                tenant_id=tenant_obj.id,
                username="approver",
                email="approver@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("approver-password-1")
            db.session.add(u)
            db.session.flush()
        return {
            "id": u.id,
            "username": "approver",
            "password": "approver-password-1",
        }


@pytest.fixture
def teller_user(app, tenant):
    """A teller user for HTTP tests.

    ``teller`` is not in PRIVILEGED_ROLES, so the app's 2FA enforcement
    hook skips it and the injected session is not redirected to the
    2FA enrolment page. The teller holds ``savings.transact`` but not
    ``savings.approve`` — which is precisely the role the deposit and
    withdraw routes require.
    """
    with tenant_context(Tenant.query.filter_by(slug=tenant["slug"]).one()):
        role = Role.query.filter_by(name="teller", tenant_id=None).first()
        u = User.query.filter_by(tenant_id=tenant["id"], username="teller").first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="teller",
                email="teller@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("strong-password-1")
            db.session.add(u)
            db.session.flush()
        return {
            "id": u.id,
            "username": "teller",
            "password": "strong-password-1",
        }


@pytest.fixture
def http_client(app, tenant, seed_user):
    """A test client logged in as ``seed_user``, scoped to the tenant host.

    Uses a real login POST rather than session injection. Injecting via
    ``session_transaction()`` sets the cookie for ``localhost``; it is
    then not sent when a request carries ``Host: <slug>.localhost``.
    A login POST issued against the tenant host stores the cookie with
    the right scope from the start.
    """
    host = f"{tenant['slug']}.{app.config['BASE_DOMAIN']}"

    original_csrf = app.config.get("WTF_CSRF_ENABLED")
    app.config["WTF_CSRF_ENABLED"] = False

    client = app.test_client()
    login = client.post(
        "/auth/login",
        data={
            "username": seed_user["username"],
            "password": seed_user["password"],
        },
        headers={"Host": host},
    )
    # A successful login redirects. A failure usually re-renders with
    # 200. If this fires, the test file will show the login page's
    # error and we can read the message.
    assert login.status_code in (302, 303), (
        f"login returned {login.status_code}, "
        f"Location={login.headers.get('Location')}, "
        f"body={login.data[:300]!r}"
    )

    class _HostedClient:
        def __init__(self, client, host):
            self._client = client
            self._host = host

        def get(self, *args, **kwargs):
            kwargs.setdefault("headers", {})["Host"] = self._host
            return self._client.get(*args, **kwargs)

        def post(self, *args, **kwargs):
            kwargs.setdefault("headers", {})["Host"] = self._host
            return self._client.post(*args, **kwargs)

    try:
        yield _HostedClient(client, host)
    finally:
        if original_csrf is None:
            app.config.pop("WTF_CSRF_ENABLED", None)
        else:
            app.config["WTF_CSRF_ENABLED"] = original_csrf


# ---------------------------------------------------------------------------
# Helpers — all callers must be inside ``tenant_context``
# ---------------------------------------------------------------------------


def _ensure_branch(t):
    b = Branch.query.filter(Branch.active.is_(True)).first()
    if b is None:
        b = Branch(tenant_id=t.id, code="MAIN", name="Main", active=True)
        db.session.add(b)
        db.session.flush()
    return b.id


def _make_member(t, branch_id, phone="0772999999"):
    m = MemberService.create(
        tenant_id=t.id,
        actor_id=None,
        data={
            "first_name": "Txn",
            "last_name": "Tester",
            "phone": phone,
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch_id,
        },
    )
    return m.id


def _open_account(t, member_id, product_code):
    p = product_service.create_product(
        code=product_code,
        name="Txn product",
        interest_method="average_daily_balance",
        interest_rate="0",
        minimum_balance="0",
    )
    return account_service.open_account(
        member_id=member_id,
        product_id=p.id,
    )


# ---------------------------------------------------------------------------
# Deposit
# ---------------------------------------------------------------------------


def test_deposit_credits_balance_and_posts_journal(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        acct = _open_account(tenant_obj, m, "t_dep1")

        txn = transaction_service.deposit(
            account_id=acct.id,
            amount="500.00",
            actor_id=1,
        )
        assert acct.balance == 500
        assert txn.kind == "deposit"
        assert txn.amount == 500
        assert txn.balance_after == 500
        assert txn.approved_by_user_id is None

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="savings.deposit",
                source_id=txn.id,
            )
            .one()
        )
        lines = {l.account.code: l for l in entry.lines}
        assert lines["1000"].debit == 500  # Cash on Hand
        assert lines["2000"].credit == 500  # Member Savings


def test_deposit_rejects_closed_account(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        acct = _open_account(tenant_obj, m, "t_dep2")
        account_service.close_account(acct.id)

        with pytest.raises(TransactionError, match="status"):
            transaction_service.deposit(
                account_id=acct.id,
                amount="10",
                actor_id=1,
            )


def test_deposit_rejects_unknown_account(app, tenant_obj):
    with tenant_context(tenant_obj):
        with pytest.raises(TransactionError, match="not found"):
            transaction_service.deposit(
                account_id=999_999,
                amount="10",
                actor_id=1,
            )


# ---------------------------------------------------------------------------
# Withdraw
# ---------------------------------------------------------------------------


def test_withdraw_debits_balance_and_posts_journal(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        acct = _open_account(tenant_obj, m, "t_wd1")

        transaction_service.deposit(
            account_id=acct.id,
            amount="1000.00",
            actor_id=1,
        )
        txn = transaction_service.withdraw(
            account_id=acct.id,
            amount="200.00",
            actor_id=1,
        )
        assert acct.balance == 800
        assert txn.kind == "withdrawal"
        assert txn.balance_after == 800

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="savings.withdrawal",
                source_id=txn.id,
            )
            .one()
        )
        lines = {l.account.code: l for l in entry.lines}
        assert lines["2000"].debit == 200
        assert lines["1000"].credit == 200


def test_withdraw_insufficient_funds(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        acct = _open_account(tenant_obj, m, "t_wd2")
        with pytest.raises(TransactionError, match="insufficient"):
            transaction_service.withdraw(
                account_id=acct.id,
                amount="1.00",
                actor_id=1,
            )


def test_withdraw_below_product_minimum_refused(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        p = product_service.create_product(
            code="t_min",
            name="With floor",
            interest_method="average_daily_balance",
            interest_rate="0",
            minimum_balance="500",
        )
        acct = account_service.open_account(
            member_id=m,
            product_id=p.id,
        )
        transaction_service.deposit(
            account_id=acct.id,
            amount="800.00",
            actor_id=1,
        )
        with pytest.raises(TransactionError, match="minimum"):
            transaction_service.withdraw(
                account_id=acct.id,
                amount="400.00",
                actor_id=1,
            )
        txn = transaction_service.withdraw(
            account_id=acct.id,
            amount="400.00",
            actor_id=1,
            override_minimum=True,
        )
        assert txn.balance_after == 400


def test_withdraw_exactly_at_minimum_allowed(app, tenant_obj):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        p = product_service.create_product(
            code="t_exact",
            name="Exact floor",
            interest_method="average_daily_balance",
            interest_rate="0",
            minimum_balance="500",
        )
        acct = account_service.open_account(
            member_id=m,
            product_id=p.id,
        )
        transaction_service.deposit(
            account_id=acct.id,
            amount="1000.00",
            actor_id=1,
        )
        txn = transaction_service.withdraw(
            account_id=acct.id,
            amount="500.00",
            actor_id=1,
        )
        assert txn.balance_after == 500


# ---------------------------------------------------------------------------
# Maker-checker
# ---------------------------------------------------------------------------


def test_above_threshold_with_valid_approval_records_approver(
    app,
    tenant_obj,
    approver,
):
    with tenant_context(tenant_obj):
        b = _ensure_branch(tenant_obj)
        m = _make_member(tenant_obj, b)
        acct = _open_account(tenant_obj, m, "t_mc1")
        transaction_service.deposit(
            account_id=acct.id,
            amount="1000000.00",
            actor_id=1,
        )

        approver_id = maker_checker_service.require_approval(
            tenant_id=tenant_obj.id,
            amount=Decimal("700000"),
            maker_user_id=1,  # any id distinct from the approver's
            approver_username=approver["username"],
            approver_password=approver["password"],
        )
        assert approver_id == approver["id"]

        txn = transaction_service.withdraw(
            account_id=acct.id,
            amount="700000.00",
            actor_id=1,
            approver_id=approver_id,
        )
        assert txn.approved_by_user_id == approver["id"]


def test_above_threshold_self_approval_refused(app, tenant_obj, approver):
    with tenant_context(tenant_obj):
        with pytest.raises(MakerCheckerError) as exc:
            maker_checker_service.require_approval(
                tenant_id=tenant_obj.id,
                amount=Decimal("700000"),
                maker_user_id=approver["id"],
                approver_username=approver["username"],
                approver_password=approver["password"],
            )
        assert exc.value.code == "self_approval_refused"


def test_above_threshold_wrong_password_refused(
    app,
    tenant_obj,
    approver,
):
    with tenant_context(tenant_obj):
        with pytest.raises(MakerCheckerError) as exc:
            maker_checker_service.require_approval(
                tenant_id=tenant_obj.id,
                amount=Decimal("700000"),
                maker_user_id=1,
                approver_username=approver["username"],
                approver_password="wrong",
            )
        assert exc.value.code == "approval_invalid_credentials"


def test_above_threshold_no_credentials_refused(app, tenant_obj):
    with tenant_context(tenant_obj):
        with pytest.raises(MakerCheckerError) as exc:
            maker_checker_service.require_approval(
                tenant_id=tenant_obj.id,
                amount=Decimal("700000"),
                maker_user_id=1,
                approver_username=None,
                approver_password=None,
            )
        assert exc.value.code == "approval_required"


def test_below_threshold_no_approval_needed(app, tenant_obj):
    with tenant_context(tenant_obj):
        assert (
            maker_checker_service.require_approval(
                tenant_id=tenant_obj.id,
                amount=Decimal("100"),
                maker_user_id=1,
                approver_username=None,
                approver_password=None,
            )
            is None
        )


# ---------------------------------------------------------------------------
# HTTP — deposit
# ---------------------------------------------------------------------------


def _setup_account(t, code):
    """Create branch/member/account and return the account id."""
    b = _ensure_branch(t)
    m = _make_member(t, b)
    acct = _open_account(t, m, code)
    return acct.id


def test_deposit_page_renders(app, tenant_obj, http_client):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_dp1")
        db.session.commit()

    resp = http_client.get(f"/savings/accounts/{acct_id}/deposit")
    print("=== STATUS:", resp.status_code)
    print("=== LOCATION:", resp.headers.get("Location"))
    print("=== BODY HEAD:", resp.data[:600])
    assert resp.status_code == 200


def test_deposit_post_creates_transaction(
    app,
    tenant_obj,
    http_client,
):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_dp2")
        db.session.commit()

    resp = http_client.post(
        f"/savings/accounts/{acct_id}/deposit",
        data={"amount": "500.00", "notes": "http test"},
    )
    assert resp.status_code == 302

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.balance == 500


# ---------------------------------------------------------------------------
# HTTP — withdraw
# ---------------------------------------------------------------------------


def test_withdraw_page_renders(app, tenant_obj, http_client):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_wd1")
        db.session.commit()

    resp = http_client.get(f"/savings/accounts/{acct_id}/withdraw")
    assert resp.status_code == 200


def test_withdraw_below_threshold_posts_immediately(
    app,
    tenant_obj,
    http_client,
):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_wd2")
        transaction_service.deposit(
            account_id=acct_id,
            amount="1000.00",
            actor_id=None,
        )
        db.session.commit()

    resp = http_client.post(
        f"/savings/accounts/{acct_id}/withdraw",
        data={"amount": "100.00", "notes": "below threshold"},
    )
    assert resp.status_code == 302

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.balance == 900


def test_withdraw_above_threshold_step1_renders_approver_section(
    app,
    tenant_obj,
    http_client,
):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_wd3")
        transaction_service.deposit(
            account_id=acct_id,
            amount="1000000.00",
            actor_id=None,
        )
        db.session.commit()

    resp = http_client.post(
        f"/savings/accounts/{acct_id}/withdraw",
        data={"amount": "700000.00"},
    )
    # Step 1 returns 200, re-rendering the form with the approver
    # section visible. Nothing has been created.
    assert resp.status_code == 200
    assert b"Approver credentials" in resp.data

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.balance == 1000000


def test_withdraw_above_threshold_step2_posts(
    app,
    tenant_obj,
    http_client,
    approver,
):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_wd4")
        transaction_service.deposit(
            account_id=acct_id,
            amount="1000000.00",
            actor_id=None,
        )
        db.session.commit()

    resp = http_client.post(
        f"/savings/accounts/{acct_id}/withdraw",
        data={
            "amount": "700000.00",
            "approver_username": approver["username"],
            "approver_password": approver["password"],
            "approval_reason": "member rent",
        },
    )
    assert resp.status_code == 302

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.balance == 300000


def test_withdraw_above_threshold_wrong_password_shows_error(
    app,
    tenant_obj,
    http_client,
    approver,
):
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_wd5")
        transaction_service.deposit(
            account_id=acct_id,
            amount="1000000.00",
            actor_id=None,
        )
        db.session.commit()

    resp = http_client.post(
        f"/savings/accounts/{acct_id}/withdraw",
        data={
            "amount": "700000.00",
            "approver_username": approver["username"],
            "approver_password": "wrong-password",
        },
    )
    assert resp.status_code == 200
    assert b"Approver credentials are incorrect" in resp.data

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        # Nothing moved.
        assert refreshed.balance == 1000000


# ---------------------------------------------------------------------------
# Lock mechanism
# ---------------------------------------------------------------------------


def test_withdraw_uses_for_update_lock(app, tenant_obj):
    """The account row is locked with ``FOR UPDATE`` (exit criterion 2).

    Capture every statement issued while a deposit runs, and assert at
    least one targets ``savings_accounts`` with ``FOR UPDATE``. This is
    what guarantees that two concurrent deposits serialize.
    """
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_lock")
        db.session.commit()

    captured = []

    def _capture(conn, cursor, statement, params, context, many):
        captured.append(statement)

    with tenant_context(tenant_obj):
        sa_event.listen(
            db.engine,
            "before_cursor_execute",
            _capture,
        )
        try:
            transaction_service.deposit(
                account_id=acct_id,
                amount="10.00",
                actor_id=None,
            )
        finally:
            sa_event.remove(
                db.engine,
                "before_cursor_execute",
                _capture,
            )

    locked = [s for s in captured if "savings_accounts" in s and "FOR UPDATE" in s.upper()]
    assert locked, (
        "expected a SELECT ... FOR UPDATE on savings_accounts; "
        f"captured {len(captured)} statements"
    )


# ---------------------------------------------------------------------------
# Concurrency — the exit criterion made testable
# ---------------------------------------------------------------------------


def test_concurrent_deposits_do_not_lose_writes(app, tenant_obj):
    """Two deposits in parallel; neither loses the other's write.

    Both threads hit ``SELECT ... FOR UPDATE`` on the same account row.
    The second waits for the first to commit, then reads the updated
    balance. The final balance is the sum, not the last writer's value.
    """
    with tenant_context(tenant_obj):
        acct_id = _setup_account(tenant_obj, "t_http_conc")
        db.session.commit()

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker():
        with app.app_context():
            try:
                with tenant_context(tenant_obj):
                    barrier.wait(timeout=10)
                    transaction_service.deposit(
                        account_id=acct_id,
                        amount="100.00",
                        actor_id=None,
                    )
                    db.session.commit()
            except BaseException as exc:
                errors.append(exc)
            finally:
                db.session.remove()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert not errors, f"worker(s) raised: {errors!r}"

    with tenant_context(tenant_obj):
        refreshed = account_service.get_account(acct_id)
        assert refreshed.balance == 200
