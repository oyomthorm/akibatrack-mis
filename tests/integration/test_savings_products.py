"""Integration tests for the savings product catalogue.

The conftest ``tenant`` fixture returns a dict (for HTTP Host headers);
the services and the RLS listeners need a bound ``Tenant`` model. The
``tenant_model`` fixture below closes that gap.

The cross-tenant tests follow the pattern in
``tests/integration/test_gl_entries.py``:
provision a second tenant, switch with ``set_tenant``, clear on the way out.
"""

from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.core.tenancy.context import (
    clear_tenant,
    set_tenant,
    tenant_context,
)
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.savings.services import product_service
from app.tenants.savings.services.product_service import (
    ProductError,
    ProductNotFound,
)

# --- fixtures -------------------------------------------------------------


@pytest.fixture
def tenant_model(app, tenant):
    """The conftest ``tenant`` fixture returns a dict of scalar fields.

    Services need a real model so ``get_tenant_id()`` can read ``.id``.
    Reload by slug to get a bound instance.
    """
    return Tenant.query.filter_by(slug=tenant["slug"]).one()


@pytest.fixture(autouse=True)
def _clean_savings(app):
    """Wipe the savings tables before and after each test.

    Runs in the same session the tests use; a separate app context
    would deadlock on the test session's uncommitted row locks.
    """

    def _wipe():
        from app.core.tenancy.context import clear_all, set_platform_admin

        db.session.rollback()
        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            db.session.execute(text("DELETE FROM savings_transactions"))
            db.session.execute(text("DELETE FROM savings_accounts"))
            db.session.execute(text("DELETE FROM savings_product_rates"))
            db.session.execute(text("DELETE FROM savings_products"))
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            clear_all()

    _wipe()
    yield
    _wipe()


# --- helpers --------------------------------------------------------------


def _make_regular(tenant, code="t_regular", **overrides):
    """Create a plain regular product under the given tenant."""
    kwargs = {
        "code": code,
        "name": "Regular Savings",
        "interest_method": "average_daily_balance",
        "interest_rate": "5.00",
        "minimum_balance": "1000.00",
    }
    kwargs.update(overrides)
    with tenant_context(tenant):
        return product_service.create_product(**kwargs)


@contextmanager
def _switch_to_new_tenant(db_session):
    """Provision a fresh tenant and switch the session to its context.

    Mirrors ``test_cross_tenant_isolation`` in ``test_gl_entries.py``.
    """
    import uuid

    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    other, _ = ProvisioningService.create(
        slug=f"other-sav-{uuid.uuid4().hex[:8]}",
        name="Other Savings SACCO",
        edition="sacco",
        admin_email="admin@other-sav.ug",
        admin_password="strong-password-1",
    )
    other_id = other.id

    # Drop identity-map and RLS state from the previous tenant.
    db_session.remove()

    t = db.session.get(Tenant, other_id)
    set_tenant(t)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {other_id}"))
    try:
        yield t
    finally:
        clear_tenant()
        db_session.remove()


# --- create / read --------------------------------------------------------


def test_create_product_persists(app, tenant_model):
    with tenant_context(tenant_model):
        product = product_service.create_product(
            code="T_Regular",
            name="  Regular Savings  ",
            interest_method="average_daily_balance",
            interest_rate="5.00",
            minimum_balance="1000",
        )
        assert product.id is not None
        assert product.code == "t_regular"
        assert product.name == "Regular Savings"
        assert product.active is True
        assert product.interest_rate == 5
        assert product.tenant_id == tenant_model.id

        fetched = product_service.get_product(product.id)
        assert fetched.id == product.id


def test_create_product_rejects_duplicate_code(app, tenant_model):
    _make_regular(tenant_model, code="t_dup")
    with tenant_context(tenant_model), pytest.raises(ProductError, match="already exists"):
        product_service.create_product(code="T_Dup", name="Another")


def test_get_product_by_code(app, tenant_model):
    product = _make_regular(tenant_model, code="t_junior")
    with tenant_context(tenant_model):
        found = product_service.get_product_by_code("T_JUNIOR")
    assert found.id == product.id


def test_get_product_missing_raises(app, tenant_model):
    with tenant_context(tenant_model), pytest.raises(ProductNotFound):
        product_service.get_product(999_999)


# --- list / ordering ------------------------------------------------------


def test_list_products_ordered_by_code(app, tenant_model):
    _make_regular(tenant_model, code="t_regular")
    _make_regular(tenant_model, code="t_junior")
    _make_regular(tenant_model, code="t_fixed")
    with tenant_context(tenant_model):
        codes = [p.code for p in product_service.list_products() if p.code.startswith("t_")]
    assert codes == ["t_fixed", "t_junior", "t_regular"]


def test_list_products_active_only(app, tenant_model):
    active = _make_regular(tenant_model, code="t_active")
    retired = _make_regular(tenant_model, code="t_retired")
    with tenant_context(tenant_model):
        product_service.deactivate_product(retired.id)
        active_only = product_service.list_products(active_only=True)
    active_ids = {p.id for p in active_only}
    assert active.id in active_ids
    assert retired.id not in active_ids


# --- update / activate ----------------------------------------------------


def test_update_product_changes_fields(app, tenant_model):
    product = _make_regular(tenant_model)
    with tenant_context(tenant_model):
        updated = product_service.update_product(
            product.id,
            name="Regular Saver",
            minimum_balance="2000",
            monthly_fee="5.00",
            term_months=12,
        )
        assert updated.name == "Regular Saver"
        assert updated.minimum_balance == 2000
        assert updated.monthly_fee == 5
        assert updated.term_months == 12
        assert updated.code == "t_regular"  # unchanged


def test_deactivate_then_activate(app, tenant_model):
    product = _make_regular(tenant_model)
    with tenant_context(tenant_model):
        product_service.deactivate_product(product.id)
        assert product_service.get_product(product.id).active is False
        product_service.activate_product(product.id)
        assert product_service.get_product(product.id).active is True


# --- rates ----------------------------------------------------------------


def test_create_product_has_no_rate_rows_initially(app, tenant_model):
    """A newly created product has no rate history until ``set_rate`` runs.

    ``interest_rate`` on the product is a display cache; the
    ``SavingsProductRate`` rows are the authoritative history. A product
    is legitimately rate-less until someone sets one.
    """
    with tenant_context(tenant_model):
        product = product_service.create_product(
            code="t_norate",
            name="No rate yet",
            interest_rate="5.25",
        )
        assert product_service.rate_in_force(product.id) is None
        assert product_service.rate_history(product.id) == []
        # The display cache still holds what we passed.
        assert product.interest_rate == 5.25


def test_set_rate_and_rate_in_force(app, tenant_model):
    product = _make_regular(tenant_model, code="t_rate1")
    tomorrow = date.today() + timedelta(days=1)
    with tenant_context(tenant_model):
        product_service.set_rate(
            product.id,
            annual_rate="6.75",
            effective_from=tomorrow,
        )
        rate = product_service.rate_in_force(product.id, as_of=tomorrow)
    assert rate is not None
    assert rate.annual_rate == 6.75


def test_rate_in_force_picks_latest_on_or_before(app, tenant_model):
    product = _make_regular(tenant_model, code="t_rate2")
    today = date.today()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    with tenant_context(tenant_model):
        product_service.set_rate(
            product.id,
            annual_rate="5.00",
            effective_from=yesterday,
        )
        product_service.set_rate(
            product.id,
            annual_rate="6.00",
            effective_from=today,
        )
        product_service.set_rate(
            product.id,
            annual_rate="7.00",
            effective_from=tomorrow,
        )
        as_of_today = product_service.rate_in_force(product.id, as_of=today)
        as_of_yesterday = product_service.rate_in_force(
            product.id,
            as_of=yesterday,
        )
    assert as_of_today.annual_rate == 6.00
    assert as_of_yesterday.annual_rate == 5.00


def test_rate_in_force_before_any_rate_is_none(app, tenant_model):
    product = _make_regular(tenant_model, code="t_rate3")
    long_ago = date.today() - timedelta(days=365)
    with tenant_context(tenant_model):
        assert product_service.rate_in_force(product.id, as_of=long_ago) is None


def test_duplicate_rate_for_same_day_rejected(app, tenant_model):
    product = _make_regular(tenant_model, code="t_rate4")
    today = date.today()
    with tenant_context(tenant_model):
        product_service.set_rate(
            product.id,
            annual_rate="5.00",
            effective_from=today,
        )
        with pytest.raises(ProductError, match="already exists"):
            product_service.set_rate(
                product.id,
                annual_rate="5.50",
                effective_from=today,
            )


def test_set_rate_updates_product_interest_rate_cache(app, tenant_model):
    product = _make_regular(
        tenant_model,
        code="t_rate5",
        interest_rate="1.00",
    )
    tomorrow = date.today() + timedelta(days=1)
    with tenant_context(tenant_model):
        product_service.set_rate(
            product.id,
            annual_rate="9.00",
            effective_from=tomorrow,
        )
        refreshed = product_service.get_product(product.id)
        assert refreshed.interest_rate == 9.00


def test_rate_history_newest_first(app, tenant_model):
    product = _make_regular(tenant_model, code="t_rate6")
    today = date.today()
    older = today - timedelta(days=30)
    with tenant_context(tenant_model):
        product_service.set_rate(
            product.id,
            annual_rate="5.00",
            effective_from=older,
        )
        product_service.set_rate(
            product.id,
            annual_rate="6.00",
            effective_from=today,
        )
        history = product_service.rate_history(product.id)
    assert [r.effective_from for r in history] == [today, older]


# --- RLS isolation --------------------------------------------------------


def test_tenant_cannot_see_other_tenants_products(
    app,
    tenant_model,
    db_session,
):
    with tenant_context(tenant_model):
        _make_regular(tenant_model, code="t_isolated")
        db_session.commit()

    with _switch_to_new_tenant(db_session):
        codes = {p.code for p in product_service.list_products()}
        assert "t_isolated" not in codes


def test_tenant_cannot_fetch_other_tenants_product_by_id(
    app,
    tenant_model,
    db_session,
):
    with tenant_context(tenant_model):
        product = _make_regular(tenant_model, code="t_hidden")
        db_session.flush()
        product_id = product.id
        db_session.commit()

    with _switch_to_new_tenant(db_session), pytest.raises(ProductNotFound):
        product_service.get_product(product_id)


def test_codes_are_unique_per_tenant_not_globally(
    app,
    tenant_model,
    db_session,
):
    with tenant_context(tenant_model):
        _make_regular(tenant_model, code="t_shared")
        db_session.commit()

    with _switch_to_new_tenant(db_session):
        # Same code, different tenant — should not collide.
        product = product_service.create_product(
            code="t_shared",
            name="Other tenant's shared",
        )
        assert product.code == "t_shared"
