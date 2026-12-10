"""Demo edition consistency tests (Phase 13.0.5, s55).

Verifies each edition provisions correct feature flags and data model,
matching ADR-0047 (hybrid = sacco), ADR-0053 (moneylender exclusions).
"""

import uuid

import pytest


def _provision(app, edition):
    from app.platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )

    slug = f"demo-{edition}-{uuid.uuid4().hex[:8]}"
    with app.app_context():
        t, _ = ProvisioningService.create(
            slug=slug,
            name=f"{edition.title()} Consistency",
            edition=edition,
            admin_email=f"admin@{slug}.test",
            admin_password="test-password-1",
        )
        return {"id": t.id, "slug": slug, "edition": edition}


@pytest.mark.parametrize(
    "edition,savings,shares",
    [
        ("sacco", True, True),
        ("hybrid", True, True),
        ("moneylender", False, False),
        ("group", False, True),
    ],
)
def test_edition_feature_flags_match(app, edition, savings, shares):
    """Effective flag state (via FeatureService.is_enabled) matches edition default.

    Provisioning does NOT seed TenantFeatureFlag rows; absence = registry
    default, with FLAG_DEFAULTS_BY_EDITION applied by FeatureService. Test
    the effective state, not raw row presence.
    """
    from sqlalchemy import text

    from app.core.tenancy.context import clear_tenant, set_tenant
    from app.extensions import db
    from app.platform.tenants.models import Tenant
    from app.tenants.features.services.feature_service import FeatureService

    info = _provision(app, edition)
    with app.app_context():
        tenant = db.session.get(Tenant, info["id"])
        set_tenant(tenant)
        try:
            db.session.execute(text(f"SET LOCAL app.current_tenant = {int(info['id'])}"))
            assert (
                FeatureService.is_enabled("savings") == savings
            ), f"{edition} effective savings flag expected {savings}"
            assert (
                FeatureService.is_enabled("shares") == shares
            ), f"{edition} effective shares flag expected {shares}"
        finally:
            clear_tenant()


def test_moneylender_data_model_consistency(app):
    """No savings/shares/governance; ML products; GL excludes SACCO-only."""
    from app.tenants.accounting.models import GLAccount
    from app.tenants.governance.models import GovernanceMember
    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    info = _provision(app, "moneylender")
    with app.app_context():
        tid = info["id"]
        assert (
            SavingsProduct.query.filter_by(tenant_id=tid).count() == 0
        ), "moneylender must have no savings products"
        assert (
            ShareProduct.query.filter_by(tenant_id=tid).count() == 0
        ), "moneylender must have no share products"
        assert (
            GovernanceMember.query.filter_by(tenant_id=tid).count() == 0
        ), "moneylender must have no governance rows"
        ml_codes = {p.code for p in LoanProduct.query.filter_by(tenant_id=tid).all()}
        assert {"ML_SHORT", "ML_MEDIUM", "ML_SALARY"}.issubset(
            ml_codes
        ), f"moneylender must have ML products, got {ml_codes}"
        gl_codes = {a.code for a in GLAccount.query.filter_by(tenant_id=tid).all()}
        sacco_only = {"2000", "2010", "2030", "2050", "5000"}
        assert not (
            gl_codes & sacco_only
        ), f"moneylender GL must exclude SACCO-only codes, got {gl_codes & sacco_only}"


def test_sacco_data_model_consistency(app):
    """Inverse sanity: sacco has expected products, no ML codes."""
    from app.tenants.loans.models import LoanProduct
    from app.tenants.savings.models import SavingsProduct
    from app.tenants.shares.models import ShareProduct

    info = _provision(app, "sacco")
    with app.app_context():
        tid = info["id"]
        assert SavingsProduct.query.filter_by(tenant_id=tid).count() >= 4
        assert ShareProduct.query.filter_by(tenant_id=tid).count() >= 1
        sacco_codes = {p.code for p in LoanProduct.query.filter_by(tenant_id=tid).all()}
        assert "EMERG" in sacco_codes
        assert "ML_SHORT" not in sacco_codes
