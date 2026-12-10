"""Verify that Tenant A cannot see Tenant B's data."""

from app.conftest import use_tenant
from app.extensions import db
from app.platform.tenants.services.provisioning_service import ProvisioningService
from app.tenants.identity.models import User


def _create_tenant(slug):
    return ProvisioningService.create(
        slug=slug,
        name=f"{slug} SACCO",
        edition="sacco",
        admin_email=f"admin@{slug}.ug",
        admin_password="strong-password-1",
    )[0]


def test_tenant_filter_isolates_users(app):
    with app.app_context():
        a = _create_tenant("alpha")
        b = _create_tenant("beta")

        from tests.factories.user import make_user

        make_user(a, username="alice")
        make_user(b, username="bob")

        with use_tenant(a):
            names_a = {u.username for u in User.query.all()}
            assert "alice" in names_a
            assert "bob" not in names_a

        with use_tenant(b):
            names_b = {u.username for u in User.query.all()}
            assert "bob" in names_b
            assert "alice" not in names_b
