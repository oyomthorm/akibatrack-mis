"""Integration tests for the savings account service.

Uses the same idioms as ``test_members_crud.py`` for member creation
(``MemberService.create``) and ``test_savings_products.py`` for tenant
context and RLS isolation.

HTTP-level tests are deliberately deferred: they need the
``sacco_client`` fixture, which is defined in ``test_members_crud.py``
and is not visible to this module. Adding it means either moving the
fixture into ``conftest.py`` or copying it here. Do that once, as a
small refactor, and the HTTP tests for this module land cleanly.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_tenant,
    set_tenant,
    tenant_context,
)
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.savings.services import account_service, product_service
from app.tenants.savings.services.account_service import (
    AccountError,
    AccountNotFound,
)

# --- fixtures -------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    """Return a detached Tenant.

    The conftest ``tenant`` fixture returns a dict; the services need
    a real ``Tenant`` object. Detaching it here means a
    ``db.session.commit()`` inside a test body does not expire it, so
    the id remains readable for later ``tenant_context`` entries.
    """
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


@pytest.fixture(autouse=True)
def _clean_savings(app):
    """Wipe savings and members tables before and after each test.

    Runs in the same app context and session the tests use. A separate
    app context would create a new session, which would then block on
    row locks the test session never released.

    The leading rollback() releases those locks.
    """

    def _wipe():
        from app.core.tenancy.context import clear_all, set_platform_admin

        db.session.rollback()
        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            # Children before parents. savings_accounts FKs members.id,
            # so savings first.
            db.session.execute(text("DELETE FROM savings_transactions"))
            db.session.execute(text("DELETE FROM savings_accounts"))
            db.session.execute(text("DELETE FROM savings_product_rates"))
            db.session.execute(text("DELETE FROM savings_products"))
            db.session.execute(text("DELETE FROM member_documents"))
            db.session.execute(text("DELETE FROM beneficiaries"))
            db.session.execute(text("DELETE FROM next_of_kin"))
            db.session.execute(text("DELETE FROM members"))
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            clear_all()

    _wipe()
    yield
    _wipe()


# --- helpers --------------------------------------------------------------


def _ensure_branch(t) -> int:
    """Return the id of an active branch, creating one if none exists."""
    branch = Branch.query.filter(Branch.active.is_(True)).first()
    if branch is None:
        branch = Branch(
            tenant_id=t.id,
            code="MAIN",
            name="Main Branch",
            active=True,
        )
        db.session.add(branch)
        db.session.flush()
    return branch.id


def _make_member(t, branch_id: int, phone: str = "0772123456") -> int:
    """Create a member via ``MemberService`` and return its id."""
    member = MemberService.create(
        tenant_id=t.id,
        actor_id=None,
        data={
            "first_name": "Test",
            "last_name": "Member",
            "phone": phone,
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch_id,
        },
    )
    return member.id


def _make_product(t, code: str = "t_regular", **overrides):
    """Create a savings product under the current tenant context."""
    kwargs = {
        "name": "Regular Savings",
        "interest_method": "average_daily_balance",
        "interest_rate": "5.00",
        "minimum_balance": "1000.00",
    }
    kwargs.update(overrides)
    return product_service.create_product(code=code, **kwargs)


@contextmanager
def _switch_to_new_tenant(db_session):
    """Provision a fresh tenant and switch the session to its context.

    Mirrors ``test_cross_tenant_isolation`` in ``test_gl_entries.py``.
    """
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    other, _ = ProvisioningService.create(
        slug=f"other-acct-{uuid.uuid4().hex[:8]}",
        name="Other Accounts SACCO",
        edition="sacco",
        admin_email="admin@other-acct.ug",
        admin_password="strong-password-1",
    )
    other_id = other.id

    db_session.remove()

    t = db.session.get(Tenant, other_id)
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
    try:
        yield t
    finally:
        clear_tenant()
        db_session.remove()


# --- open_account --------------------------------------------------------


def test_open_account_creates_row(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model)
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        assert acct.id is not None
        assert acct.member_id == member_id
        assert acct.product_id == product.id
        assert acct.status == "active"
        assert acct.balance == 0
        assert acct.account_no.startswith("SAV-")
        assert acct.tenant_id == tenant_model.id
        assert acct.opened_at is not None


def test_open_account_auto_generates_account_no(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, branch_id, phone="0772111111")
        m2 = _make_member(tenant_model, branch_id, phone="0772222222")
        product = _make_product(tenant_model, code="t_seq")
        db.session.commit()

    with tenant_context(tenant_model):
        a1 = account_service.open_account(
            member_id=m1,
            product_id=product.id,
        )
        a2 = account_service.open_account(
            member_id=m2,
            product_id=product.id,
        )

    seqs = sorted(int(no.split("-", 1)[1]) for no in (a1.account_no, a2.account_no))
    assert seqs[1] == seqs[0] + 1


def test_open_account_accepts_caller_supplied_no(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_custom")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
            account_no="my-custom-1",
        )
    assert acct.account_no == "MY-CUSTOM-1"


def test_open_account_rejects_unknown_member(app, tenant_model):
    with tenant_context(tenant_model):
        product = _make_product(tenant_model, code="t_nomem")
        db.session.commit()

    with tenant_context(tenant_model), pytest.raises(AccountError, match="member"):
        account_service.open_account(
            member_id=999_999,
            product_id=product.id,
        )


def test_open_account_rejects_unknown_product(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        db.session.commit()

    with tenant_context(tenant_model), pytest.raises(AccountError, match="product"):
        account_service.open_account(
            member_id=member_id,
            product_id=999_999,
        )


def test_open_account_rejects_inactive_product(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_inactive")
        product_service.deactivate_product(product.id)
        db.session.commit()

    with tenant_context(tenant_model), pytest.raises(AccountError, match="not active"):
        account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )


def test_open_account_rejects_duplicate_member_product(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_dup_acct")
        db.session.commit()

    with tenant_context(tenant_model):
        account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        with pytest.raises(AccountError, match="already has"):
            account_service.open_account(
                member_id=member_id,
                product_id=product.id,
            )


# --- reads ---------------------------------------------------------------


def test_get_account_and_by_no(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_read")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        by_id = account_service.get_account(acct.id)
        by_no = account_service.get_account_by_no(acct.account_no.lower())
    assert by_id.id == acct.id
    assert by_no.id == acct.id


def test_get_account_missing_raises(app, tenant_model):
    with tenant_context(tenant_model), pytest.raises(AccountNotFound):
        account_service.get_account(999_999)


def test_list_accounts_filters(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, branch_id, phone="0772333333")
        m2 = _make_member(tenant_model, branch_id, phone="0772444444")
        p1 = _make_product(tenant_model, code="t_f1")
        p2 = _make_product(tenant_model, code="t_f2")
        db.session.commit()

    with tenant_context(tenant_model):
        a1 = account_service.open_account(
            member_id=m1,
            product_id=p1.id,
        )
        a2 = account_service.open_account(
            member_id=m1,
            product_id=p2.id,
        )
        a3 = account_service.open_account(
            member_id=m2,
            product_id=p1.id,
        )
        by_member = {a.id for a in account_service.list_accounts(member_id=m1)}
        by_product = {a.id for a in account_service.list_accounts(product_id=p1.id)}
        by_status = {a.id for a in account_service.list_accounts(status="active")}

    assert by_member >= {a1.id, a2.id}
    assert a3.id not in by_member
    assert by_product >= {a1.id, a3.id}
    assert by_status >= {a1.id, a2.id, a3.id}


# --- close ---------------------------------------------------------------


def test_close_zero_balance_succeeds(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_close1")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        closed = account_service.close_account(acct.id)
        assert closed.status == "closed"
        assert closed.closed_at is not None


def test_close_nonzero_balance_refused(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_close2")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        db.session.execute(
            text("UPDATE savings_accounts SET balance = 100 " "WHERE id = :id"),
            {"id": acct.id},
        )
        db.session.expire(acct)
        with pytest.raises(AccountError, match="non-zero"):
            account_service.close_account(acct.id)


def test_close_nonzero_balance_force_succeeds(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_close3")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        db.session.execute(
            text("UPDATE savings_accounts SET balance = 100 " "WHERE id = :id"),
            {"id": acct.id},
        )
        db.session.expire(acct)
        closed = account_service.close_account(acct.id, force=True)
    assert closed.status == "closed"


def test_close_already_closed_refused(app, tenant_model):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_close4")
        db.session.commit()

    with tenant_context(tenant_model):
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        account_service.close_account(acct.id)
        with pytest.raises(AccountError, match="already closed"):
            account_service.close_account(acct.id)


# --- RLS -----------------------------------------------------------------


def test_tenant_cannot_see_other_tenants_accounts(
    app,
    tenant_model,
    db_session,
):
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        member_id = _make_member(tenant_model, branch_id)
        product = _make_product(tenant_model, code="t_rls")
        acct = account_service.open_account(
            member_id=member_id,
            product_id=product.id,
        )
        acct_id = acct.id
        db_session.commit()

    with _switch_to_new_tenant(db_session):
        with pytest.raises(AccountNotFound):
            account_service.get_account(acct_id)
        assert account_service.list_accounts() == []
