"""Factories for creating test tenants."""

from app.platform.tenants.services.provisioning_service import ProvisioningService


def make_tenant(slug="factory", name="Factory SACCO", edition="sacco"):
    """
    Create a tenant and return the Tenant object (not the (tenant, admin) tuple).

    Uses ProvisioningService.create which handles:
      - tenant row
      - tenant_configs row
      - system roles
      - GL accounts (edition='sacco' or 'hybrid')
      - first admin user
    """
    tenant, _admin = ProvisioningService.create(
        slug=slug,
        name=name,
        edition=edition,
        admin_email=f"admin@{slug}.ug",
        admin_password="strong-password-1",
    )
    return tenant
