from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db


def test_provision_creates_tenant_and_admin(app):
    from app.platform.tenants.models import Tenant
    from app.platform.tenants.services.provisioning_service import ProvisioningService
    from app.tenants.identity.models import Role, User

    tenant, admin = ProvisioningService.create(
        slug="test-sacco",
        name="Test SACCO",
        edition="sacco",
        admin_email="admin@test.ug",
        admin_password="strong-password-1",
    )

    assert tenant.id is not None
    assert tenant.status == "trial"
    assert Tenant.query.filter_by(slug="test-sacco").count() == 1

    # Set context so RLS allows reading the users
    set_tenant(tenant)
    try:
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
        assert User.query.filter_by(email="admin@test.ug").count() == 1
        assert Role.query.filter_by(name="teller", tenant_id=None).count() == 1
    finally:
        clear_tenant()
