"""Integration tests for share products and accounts.

Cleanup follows the savings pattern: raw DBAPI connection, platform
admin, children before parents.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, tenant_context
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch
from app.tenants.shares.services import account_service, product_service
from app.tenants.shares.services.account_service import (
    AccountError,
    AccountNotFound,
)
from app.tenants.shares.services.product_service import (
    ProductError,
    ProductNotFound,
)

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
    return m.id


def _make_product(t, code="t_ordinary", **overrides):
    kwargs = {
        "name": "Ordinary Shares",
        "par_value": "10000.00",
        "minimum_shares": 5,
    }
    kwargs.update(overrides)
    return product_service.create_product(code=code, **kwargs)


# ---------------------------------------------------------------------------
# Product CRUD
# ---------------------------------------------------------------------------


def test_create_product_persists(app, tenant_model):
    with tenant_context(tenant_model):
        p = product_service.create_product(
            code="Ordinary",
            name="Ordinary Shares",
            par_value="10000",
            minimum_shares=5,
        )
        assert p.id is not None
        assert p.code == "ordinary"
        assert p.par_value == 10000
        assert p.minimum_shares == 5
        assert p.active is True
        assert p.tenant_id == tenant_model.id


def test_create_product_rejects_duplicate_code(app, tenant_model):
    with tenant_context(tenant_model):
        _make_product(tenant_model, code="t_dup")
        with pytest.raises(ProductError, match="already exists"):
            product_service.create_product(
                code="T_DUP",
                name="Another",
                par_value="100",
            )


def test_update_product_changes_fields(app, tenant_model):
    with tenant_context(tenant_model):
        p = _make_product(tenant_model)
        updated = product_service.update_product(
            p.id,
            name="Ordinary",
            minimum_shares=10,
        )
        assert updated.name == "Ordinary"
        assert updated.minimum_shares == 10
        assert updated.par_value == 10000  # unchanged


def test_deactivate_then_activate(app, tenant_model):
    with tenant_context(tenant_model):
        p = _make_product(tenant_model)
        product_service.deactivate_product(p.id)
        assert product_service.get_product(p.id).active is False
        product_service.activate_product(p.id)
        assert product_service.get_product(p.id).active is True


def test_list_products_active_only(app, tenant_model):
    with tenant_context(tenant_model):
        a = _make_product(tenant_model, code="t_a")
        b = _make_product(tenant_model, code="t_b")
        product_service.deactivate_product(b.id)
        active = product_service.list_products(active_only=True)
        assert a.id in {p.id for p in active}
        assert b.id not in {p.id for p in active}


# ---------------------------------------------------------------------------
# Account get-or-create
# ---------------------------------------------------------------------------


def test_get_or_create_creates_on_first_call(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(tenant_model, code="t_goc1")
        acct = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        assert acct.id is not None
        assert acct.shares_held == 0
        assert acct.opened_at is not None


def test_get_or_create_is_idempotent(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(tenant_model, code="t_goc2")
        a1 = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        a2 = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        assert a1.id == a2.id


def test_get_or_create_rejects_unknown_member(app, tenant_model):
    with tenant_context(tenant_model):
        p = _make_product(tenant_model, code="t_goc3")
        with pytest.raises(AccountError, match="member"):
            account_service.get_or_create_account(
                member_id=999_999,
                product_id=p.id,
            )


def test_get_or_create_rejects_inactive_product(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(tenant_model, code="t_goc4")
        product_service.deactivate_product(p.id)
        with pytest.raises(AccountError, match="not active"):
            account_service.get_or_create_account(
                member_id=m,
                product_id=p.id,
            )


# ---------------------------------------------------------------------------
# below_minimum
# ---------------------------------------------------------------------------


def test_below_minimum_true_when_zero(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(
            tenant_model,
            code="t_bm1",
            minimum_shares=5,
        )
        acct = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        assert account_service.below_minimum(acct) is True


def test_below_minimum_false_when_equal(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(
            tenant_model,
            code="t_bm2",
            minimum_shares=5,
        )
        acct = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        acct.shares_held = 5
        assert account_service.below_minimum(acct) is False


def test_below_minimum_false_when_above(app, tenant_model):
    with tenant_context(tenant_model):
        b = _ensure_branch(tenant_model)
        m = _make_member(tenant_model, b)
        p = _make_product(
            tenant_model,
            code="t_bm3",
            minimum_shares=5,
        )
        acct = account_service.get_or_create_account(
            member_id=m,
            product_id=p.id,
        )
        acct.shares_held = 100
        assert account_service.below_minimum(acct) is False


# ---------------------------------------------------------------------------
# RLS
# ---------------------------------------------------------------------------


def test_tenant_cannot_see_other_tenants_products(
    app,
    tenant_model,
    tenant,
    db_session,
):
    """Two tenants, one product each; neither can see the other's."""
    import uuid

    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    with tenant_context(tenant_model):
        _make_product(tenant_model, code="t_iso")
        db_session.commit()

    other, _ = ProvisioningService.create(
        slug=f"other-sh-{uuid.uuid4().hex[:8]}",
        name="Other Shares SACCO",
        edition="sacco",
        admin_email="admin@other-sh.ug",
        admin_password="strong-password-1",
    )
    other_id = other.id
    db_session.remove()
    from app.core.tenancy.context import set_tenant

    t = db.session.get(Tenant, other_id)
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
    try:
        codes = {p.code for p in product_service.list_products()}
        assert "t_iso" not in codes
    finally:
        clear_all()
        db_session.remove()


def test_get_account_missing_raises(app, tenant_model):
    with tenant_context(tenant_model), pytest.raises(AccountNotFound):
        account_service.get_account(999_999)
