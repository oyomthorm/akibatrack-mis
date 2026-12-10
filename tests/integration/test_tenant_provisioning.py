import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.platform.tenants.services.provisioning_service import ProvisioningService
from app.tenants.identity.models import User


def test_provision_creates_tenant_and_admin(app):
    with app.app_context():
        tenant, admin = ProvisioningService.create(
            slug="pilot",
            name="Pilot SACCO",
            edition="sacco",
            admin_email="admin@pilot.ug",
            admin_password="strong-password-1",
        )
        assert tenant.id is not None
        assert tenant.status == "trial"
        assert Tenant.query.filter_by(slug="pilot").count() == 1

        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
            assert User.query.filter_by(tenant_id=tenant.id).count() == 1
            assert admin.email == "admin@pilot.ug"
        finally:
            clear_tenant()


def test_group_tenant_has_no_sacco_products(app):
    """Item 5 reproducer: group edition must not seed SACCO products.

    Today the three _seed_default_*_products() calls are siblings of
    the `if edition in ("sacco", "hybrid"):` gate at line 227, so they
    run for every edition. Group tenants get 4 savings + 1 share + 4
    loan products that are meaningless under the cash-box model.

    Expected: 0 across all three product tables for the group tenant.
    """
    import uuid

    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    tag = uuid.uuid4().hex[:8]
    slug = f"grp-prov-{tag}"
    email = f"admin@grp-prov-{tag}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="Group Prov Test",
            edition="group",
            admin_email=email,
            admin_password="strong-password-1",
        )
        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
            n_savings = SavingsProduct.query.filter_by(tenant_id=tenant.id).count()
            n_shares = ShareProduct.query.filter_by(tenant_id=tenant.id).count()
            n_loans = LoanProduct.query.filter_by(tenant_id=tenant.id).count()
            assert (
                n_savings == 0
            ), f"LEAK: group tenant has {n_savings} savings products (expected 0)"
            assert n_shares == 0, f"LEAK: group tenant has {n_shares} share products (expected 0)"
            assert n_loans == 0, f"LEAK: group tenant has {n_loans} loan products (expected 0)"
        finally:
            clear_tenant()


def test_sacco_tenant_still_has_default_products(app):
    """Guard: the fix must not gate the SACCO path.

    Asserts SACCO tenants still receive the full default catalogue:
    4 savings, 1 share, 4 loan products.
    """
    import uuid

    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    tag = uuid.uuid4().hex[:8]
    slug = f"sacco-prov-{tag}"
    email = f"admin@sacco-prov-{tag}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="SACCO Prov Test",
            edition="sacco",
            admin_email=email,
            admin_password="strong-password-1",
        )
        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
            n_savings = SavingsProduct.query.filter_by(tenant_id=tenant.id).count()
            n_shares = ShareProduct.query.filter_by(tenant_id=tenant.id).count()
            n_loans = LoanProduct.query.filter_by(tenant_id=tenant.id).count()
            assert (
                n_savings >= 4
            ), f"SACCO tenant has only {n_savings} savings products (expected >= 4)"
            assert n_shares >= 1, f"SACCO tenant has only {n_shares} share products (expected >= 1)"
            assert n_loans >= 4, f"SACCO tenant has only {n_loans} loan products (expected >= 4)"
        finally:
            clear_tenant()


def test_provision_moneylender_seeds_ml_catalogue(app):
    """ADR-0053 D5/D6/D7: moneylender gets 21 GL, 3 ML loan products,
    no savings, no shares, no SACCO governance catalogues, mode LIMITED.
    """
    import uuid

    from app.platform.tenants.models import TenantConfig
    from app.tenants.accounting.models import GLAccount
    from app.tenants.governance.models import BodyCatalogue, PositionCatalogue
    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    tag = uuid.uuid4().hex[:8]
    slug = f"ml-prov-{tag}"
    email = f"admin@ml-prov-{tag}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="ML Prov Test",
            edition="moneylender",
            admin_email=email,
            admin_password="strong-password-1",
        )
        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))

            # 21 GL accounts = 26 total minus 5 SACCO-only codes.
            gl_codes = {a.code for a in GLAccount.query.filter_by(tenant_id=tenant.id).all()}
            assert len(gl_codes) == 21, f"moneylender GL count {len(gl_codes)}, expected 21"
            for sacco_only in ("2000", "2010", "2030", "2050", "5000"):
                assert (
                    sacco_only not in gl_codes
                ), f"SACCO-only code {sacco_only} leaked into moneylender GL"
            for kept in ("1100", "4000", "5020"):
                assert kept in gl_codes, f"kept account {kept} missing"

            # 3 moneylender products with per-field shaping.
            products = LoanProduct.query.filter_by(tenant_id=tenant.id).all()
            codes = {p.code for p in products}
            assert codes == {
                "ML_SHORT",
                "ML_MEDIUM",
                "ML_SALARY",
            }, f"moneylender product codes {codes}"
            for p in products:
                assert (
                    p.requires_guarantors == 0
                ), f"{p.code}: requires_guarantors={p.requires_guarantors}"
                assert (
                    str(p.penalty_rate_per_day) == "0.300000"
                ), f"{p.code}: penalty_rate_per_day={p.penalty_rate_per_day}"
                assert (
                    str(p.approval_threshold) == "999999999.99"
                ), f"{p.code}: approval_threshold={p.approval_threshold}"
                assert (
                    str(p.max_savings_multiple) == "0.00"
                ), f"{p.code}: max_savings_multiple={p.max_savings_multiple}"

            # No savings, no shares.
            assert SavingsProduct.query.filter_by(tenant_id=tenant.id).count() == 0
            assert ShareProduct.query.filter_by(tenant_id=tenant.id).count() == 0

            # No SACCO-shaped governance catalogues.
            assert BodyCatalogue.query.filter_by(tenant_id=tenant.id).count() == 0
            assert PositionCatalogue.query.filter_by(tenant_id=tenant.id).count() == 0

            # SOD mode = LIMITED explicitly set (ADR-0058 D7 / Decision A).
            cfg = TenantConfig.query.filter_by(tenant_id=tenant.id).one()
            assert (
                cfg.settings.get("sod_operating_mode") == "LIMITED"
            ), f"sod_operating_mode = {cfg.settings.get('sod_operating_mode')}"
        finally:
            clear_tenant()


def test_provision_sacco_still_complete(app):
    """Guard: SACCO edition seeded unchanged by the moneylender split.

    26 GL accounts (all SACCO-only codes present), full SACCO loan
    catalogue, savings/shares/governance intact, mode LIMITED.
    """
    import uuid

    from app.platform.tenants.models import TenantConfig
    from app.tenants.accounting.models import GLAccount
    from app.tenants.governance.models import BodyCatalogue, PositionCatalogue
    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    tag = uuid.uuid4().hex[:8]
    slug = f"sacco-prov2-{tag}"
    email = f"admin@sacco-prov2-{tag}.test"

    with app.app_context():
        tenant, _ = ProvisioningService.create(
            slug=slug,
            name="SACCO Prov2 Test",
            edition="sacco",
            admin_email=email,
            admin_password="strong-password-1",
        )
        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
            gl = GLAccount.query.filter_by(tenant_id=tenant.id).all()
            assert len(gl) == 26, f"SACCO GL count {len(gl)}, expected 26"
            gl_codes = {a.code for a in gl}
            for sacco_only in ("2000", "2010", "2030", "2050", "5000"):
                assert sacco_only in gl_codes, f"SACCO-only code {sacco_only} missing from SACCO GL"

            products = LoanProduct.query.filter_by(tenant_id=tenant.id).all()
            product_codes = {p.code for p in products}
            expected_sacco = {"EMERG", "BUSINESS", "DEVELOP", "AGRI"}
            assert expected_sacco.issubset(
                product_codes
            ), f"SACCO loan products missing: {expected_sacco - product_codes}"

            assert SavingsProduct.query.filter_by(tenant_id=tenant.id).count() >= 4
            assert ShareProduct.query.filter_by(tenant_id=tenant.id).count() >= 1
            assert BodyCatalogue.query.filter_by(tenant_id=tenant.id).count() > 0
            assert PositionCatalogue.query.filter_by(tenant_id=tenant.id).count() > 0

            cfg = TenantConfig.query.filter_by(tenant_id=tenant.id).one()
            assert cfg.settings.get("sod_operating_mode") == "LIMITED"
        finally:
            clear_tenant()


def test_signup_whitelist_accepts_moneylender(app):
    """ADR-0053 D12: signup_service._validate_common accepts 'moneylender'."""
    from app.platform.tenants.services.signup_service import (
        SignupServiceError,
        _validate_common,
    )

    # valid: must not raise.
    _validate_common(
        "ml-signup-1",
        "ML Signup 1",
        "admin@ml-signup-1.test",
        "strong-password-1",
        "moneylender",
    )

    # invalid: still refuses unknown editions.
    with pytest.raises(SignupServiceError) as exc_info:
        _validate_common(
            "ml-signup-2",
            "ML Signup 2",
            "admin@ml-signup-2.test",
            "strong-password-1",
            "not-an-edition",
        )
    assert (
        getattr(exc_info.value, "code", None) == "invalid_edition"
        or "invalid_edition" in str(exc_info.value)
        or "Unknown edition" in str(exc_info.value)
    )
