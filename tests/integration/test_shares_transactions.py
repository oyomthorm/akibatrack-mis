"""Integration tests for share purchase, redeem, transfer.

Covers the ADR-0026 test matrix. Uses the same branch/member/account
helpers as ``test_shares_products_accounts.py``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.accounting.models import JournalEntry
from app.tenants.identity.models import Role, User
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.shares.models import ShareTransaction
from app.tenants.shares.services import (
    account_service,
    product_service,
    transaction_service,
)
from app.tenants.shares.services.transaction_service import SharesError

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_shares(app):
    def _wipe():
        clear_all()
        db.session.rollback()
        conn = db.engine.raw_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SET LOCAL app.is_platform_admin = 'true'")
                for stmt in (
                    "DELETE FROM share_transactions",
                    "DELETE FROM share_accounts",
                    "DELETE FROM share_products",
                    "DELETE FROM journal_lines",
                    "DELETE FROM journal_entries",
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
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    t = Tenant.query.filter_by(slug=tenant["slug"]).one()
    db.session.expunge(t)
    return t


@pytest.fixture
def override_user(app, tenant):
    """A tenant_admin who can override. Distinct from the actor."""
    with tenant_context(Tenant.query.filter_by(slug=tenant["slug"]).one()):
        role = Role.query.filter_by(
            name="tenant_admin",
            tenant_id=None,
        ).first()
        u = User.query.filter_by(
            tenant_id=tenant["id"],
            username="override_admin",
        ).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username="override_admin",
                email="override@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password("override-password-1")
            db.session.add(u)
            db.session.flush()
        return {
            "id": u.id,
            "username": "override_admin",
            "password": "override-password-1",
        }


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
            "first_name": "Share",
            "last_name": "Holder",
            "phone": phone,
            "date_of_birth": date(1990, 1, 1),
            "gender": "male",
            "branch_id": branch_id,
        },
    )
    # ``MemberService.create`` leaves the member in ``draft`` per
    # ADR-0023. Transfers require an active destination member, so
    # activate here.
    db.session.execute(
        text("UPDATE members SET status = 'active' WHERE id = :mid"),
        {"mid": m.id},
    )
    db.session.flush()
    return m.id


def _setup(
    t,
    *,
    code="t_ordinary",
    par="10000.00",
    minimum=5,
    member_id=None,
):
    """Return ``(account, member_id)`` for the given product config.

    If a product with ``code`` already exists under this tenant,
    reuse it — tests that need two accounts on the same product
    call ``_setup`` twice with the same code.
    """
    if member_id is None:
        b = _ensure_branch(t)
        member_id = _make_member(t, b)

    try:
        p = product_service.get_product_by_code(code)
    except Exception:
        p = product_service.create_product(
            code=code,
            name="Ordinary Shares",
            par_value=par,
            minimum_shares=minimum,
        )

    acct = account_service.get_or_create_account(
        member_id=member_id,
        product_id=p.id,
    )
    return acct, member_id


def _enable_override(t):
    """Set the tenant setting that enables the below-minimum override."""
    try:
        from app.platform.tenants.models import TenantConfig
    except ImportError:
        return
    config = (
        db.session.query(TenantConfig)
        .filter_by(
            tenant_id=t.id,
        )
        .one_or_none()
    )
    if config is None:
        config = TenantConfig(
            tenant_id=t.id,
            settings={},
        )
        db.session.add(config)
    settings = dict(config.settings or {})
    settings["allow_below_minimum_redemption_with_override"] = True
    config.settings = settings
    db.session.flush()


# ---------------------------------------------------------------------------
# Purchase
# ---------------------------------------------------------------------------


def test_purchase_increments_holding_and_posts_journal(
    app,
    tenant_model,
):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_pur1")
        txn = transaction_service.purchase(
            account_id=acct.id,
            shares=10,
            actor_id=None,
        )
        assert acct.shares_held == 10
        assert txn.kind == "purchase"
        assert txn.shares == 10
        assert txn.amount == Decimal("100000.00")

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="shares.purchase",
                source_id=txn.id,
            )
            .one()
        )
        by_code = {l.account.code: l for l in entry.lines}
        assert by_code["1000"].debit == Decimal("100000.00")
        assert by_code["2010"].credit == Decimal("100000.00")


def test_purchase_accumulates_across_calls(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_pur2")
        transaction_service.purchase(
            account_id=acct.id,
            shares=3,
            actor_id=None,
        )
        transaction_service.purchase(
            account_id=acct.id,
            shares=2,
            actor_id=None,
        )
        assert acct.shares_held == 5


def test_purchase_rejects_zero_or_negative(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_pur3")
        with pytest.raises(SharesError) as exc:
            transaction_service.purchase(
                account_id=acct.id,
                shares=0,
                actor_id=None,
            )
        assert exc.value.code == "invalid_count"
        with pytest.raises(SharesError) as exc:
            transaction_service.purchase(
                account_id=acct.id,
                shares=-1,
                actor_id=None,
            )
        assert exc.value.code == "invalid_count"


def test_purchase_rejects_inactive_product(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_pur4")
        product_service.deactivate_product(acct.product_id)
        with pytest.raises(SharesError) as exc:
            transaction_service.purchase(
                account_id=acct.id,
                shares=1,
                actor_id=None,
            )
        assert exc.value.code == "product_inactive"


# ---------------------------------------------------------------------------
# Redeem — happy path
# ---------------------------------------------------------------------------


def test_redeem_to_exactly_minimum_succeeds(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_rd1", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        txn = transaction_service.redeem(
            account_id=acct.id,
            shares=3,
            actor_id=None,
        )
        assert acct.shares_held == 5
        assert txn.kind == "redeem"
        assert txn.amount == Decimal("30000.00")

        entry = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="shares.redemption",
                source_id=txn.id,
            )
            .one()
        )
        by_code = {l.account.code: l for l in entry.lines}
        assert by_code["2010"].debit == Decimal("30000.00")
        assert by_code["1000"].credit == Decimal("30000.00")


def test_redeem_when_minimum_zero_allows_zero(app, tenant_model):
    """A product with no minimum permits redeeming to zero."""
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_rd2", minimum=0)
        transaction_service.purchase(
            account_id=acct.id,
            shares=3,
            actor_id=None,
        )
        transaction_service.redeem(
            account_id=acct.id,
            shares=3,
            actor_id=None,
        )
        assert acct.shares_held == 0


# ---------------------------------------------------------------------------
# Redeem — the minimum enforcement
# ---------------------------------------------------------------------------


def test_redeem_below_minimum_refused_without_override(
    app,
    tenant_model,
):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_rd3", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=4,
                actor_id=None,
            )
        assert exc.value.code == "below_share_minimum"
        # Nothing changed.
        assert acct.shares_held == 8


def test_redeem_below_minimum_refused_when_policy_off(
    app,
    tenant_model,
    override_user,
):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_rd4", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        # Override policy is off by default; supplying credentials
        # does not help.
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=4,
                actor_id=None,
                override_username=override_user["username"],
                override_password=override_user["password"],
                override_reason="test",
            )
        # Falls through to below_share_minimum because the code path
        # requires the policy to be on before even verifying creds.
        assert exc.value.code in (
            "below_share_minimum",
            "override_not_allowed",
        )


def test_redeem_below_minimum_with_override_succeeds(
    app,
    tenant_model,
    override_user,
):
    with tenant_context(tenant_model):
        _enable_override(tenant_model)
        acct, _ = _setup(tenant_model, code="t_rd5", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        txn = transaction_service.redeem(
            account_id=acct.id,
            shares=4,
            actor_id=None,
            override_username=override_user["username"],
            override_password=override_user["password"],
            override_reason="member relocating",
        )
        assert acct.shares_held == 4
        assert txn.overridden_by_user_id == override_user["id"]
        assert txn.override_reason == "member relocating"


def test_redeem_below_minimum_with_override_wrong_password(
    app,
    tenant_model,
    override_user,
):
    with tenant_context(tenant_model):
        _enable_override(tenant_model)
        acct, _ = _setup(tenant_model, code="t_rd6", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=4,
                actor_id=None,
                override_username=override_user["username"],
                override_password="wrong",
                override_reason="test",
            )
        assert exc.value.code == "override_invalid_credentials"
        assert acct.shares_held == 8  # unchanged


def test_redeem_below_minimum_override_self_refused(
    app,
    tenant_model,
    override_user,
):
    """The same user cannot both request and approve."""
    with tenant_context(tenant_model):
        _enable_override(tenant_model)
        acct, _ = _setup(tenant_model, code="t_rd7", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=4,
                actor_id=override_user["id"],  # same user
                override_username=override_user["username"],
                override_password=override_user["password"],
                override_reason="test",
            )
        assert exc.value.code == "override_cannot_be_self"


def test_redeem_below_minimum_no_reason_refused(
    app,
    tenant_model,
    override_user,
):
    with tenant_context(tenant_model):
        _enable_override(tenant_model)
        acct, _ = _setup(tenant_model, code="t_rd8", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=8,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=4,
                actor_id=None,
                override_username=override_user["username"],
                override_password=override_user["password"],
                override_reason="  ",  # whitespace only
            )
        assert exc.value.code == "override_reason_required"


def test_redeem_insufficient_shares(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_rd9", minimum=0)
        transaction_service.purchase(
            account_id=acct.id,
            shares=2,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.redeem(
                account_id=acct.id,
                shares=3,
                actor_id=None,
            )
        assert exc.value.code == "insufficient_shares"


# ---------------------------------------------------------------------------
# Redeem all for exit
# ---------------------------------------------------------------------------


def test_redeem_all_for_exit_bypasses_minimum(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_ex1", minimum=5)
        transaction_service.purchase(
            account_id=acct.id,
            shares=7,
            actor_id=None,
        )
        txn = transaction_service.redeem_all_for_exit(
            account_id=acct.id,
            actor_id=None,
        )
        assert txn is not None
        assert txn.shares == 7
        assert acct.shares_held == 0


def test_redeem_all_for_exit_no_op_at_zero(app, tenant_model):
    with tenant_context(tenant_model):
        acct, _ = _setup(tenant_model, code="t_ex2")
        txn = transaction_service.redeem_all_for_exit(
            account_id=acct.id,
            actor_id=None,
        )
        assert txn is None
        assert acct.shares_held == 0


# ---------------------------------------------------------------------------
# Transfer
# ---------------------------------------------------------------------------


def test_transfer_moves_shares_and_posts_journal(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, b, phone="0772111111")
        m2 = _make_member(tenant_model, b, phone="0772222222")
        acct1, _ = _setup(
            tenant_model,
            code="t_tr1",
            minimum=5,
            member_id=m1,
        )
        acct2, _ = _setup(
            tenant_model,
            code="t_tr1",
            minimum=5,
            member_id=m2,
        )

        transaction_service.purchase(
            account_id=acct1.id,
            shares=10,
            actor_id=None,
        )
        t_out, t_in = transaction_service.transfer(
            source_account_id=acct1.id,
            destination_member_id=m2,
            shares=3,
            actor_id=None,
        )
        assert acct1.shares_held == 7
        assert acct2.shares_held == 3
        assert t_out.kind == "transfer_out"
        assert t_in.kind == "transfer_in"
        assert t_out.transfer_group_id == t_in.transfer_group_id

        # One balanced entry, both legs on 2010.
        entries = (
            db.session.query(JournalEntry)
            .filter_by(
                source_kind="shares.transfer",
            )
            .all()
        )
        assert len(entries) == 1
        entry = entries[0]
        debits = sum((l.debit for l in entry.lines), Decimal("0"))
        credits = sum((l.credit for l in entry.lines), Decimal("0"))
        assert debits == credits == Decimal("30000.00")


def test_transfer_that_drops_source_below_minimum_refused(
    app,
    tenant_model,
):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, b, phone="0772333333")
        m2 = _make_member(tenant_model, b, phone="0772444444")
        acct1, _ = _setup(
            tenant_model,
            code="t_tr2",
            minimum=5,
            member_id=m1,
        )
        _setup(
            tenant_model,
            code="t_tr2",
            minimum=5,
            member_id=m2,
        )
        transaction_service.purchase(
            account_id=acct1.id,
            shares=7,
            actor_id=None,
        )
        with pytest.raises(SharesError) as exc:
            transaction_service.transfer(
                source_account_id=acct1.id,
                destination_member_id=m2,
                shares=3,  # leaves 4, below minimum 5
                actor_id=None,
            )
        assert exc.value.code == "below_share_minimum"
        assert acct1.shares_held == 7


def test_transfer_leaves_source_exactly_at_minimum(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, b, phone="0772555555")
        m2 = _make_member(tenant_model, b, phone="0772666666")
        acct1, _ = _setup(
            tenant_model,
            code="t_tr3",
            minimum=5,
            member_id=m1,
        )
        _setup(
            tenant_model,
            code="t_tr3",
            minimum=5,
            member_id=m2,
        )
        transaction_service.purchase(
            account_id=acct1.id,
            shares=8,
            actor_id=None,
        )
        transaction_service.transfer(
            source_account_id=acct1.id,
            destination_member_id=m2,
            shares=3,
            actor_id=None,
        )
        assert acct1.shares_held == 5


def test_transfer_to_inactive_member_refused(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m1 = _make_member(tenant_model, b, phone="0772777777")
        m2 = _make_member(tenant_model, b, phone="0772888888")
        acct1, _ = _setup(
            tenant_model,
            code="t_tr4",
            minimum=0,
            member_id=m1,
        )
        _setup(
            tenant_model,
            code="t_tr4",
            minimum=0,
            member_id=m2,
        )
        transaction_service.purchase(
            account_id=acct1.id,
            shares=3,
            actor_id=None,
        )
        # Suspend the destination.
        db.session.execute(
            text("UPDATE members SET status = 'suspended' WHERE id = :mid"),
            {"mid": m2},
        )
        db.session.flush()
        with pytest.raises(SharesError) as exc:
            transaction_service.transfer(
                source_account_id=acct1.id,
                destination_member_id=m2,
                shares=1,
                actor_id=None,
            )
        assert exc.value.code == "destination_member_not_active"
