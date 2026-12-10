"""
Thin wrapper around core.tenancy.provisioning.provision_tenant so blueprints
have a stable interface.
"""

from ....core.tenancy.provisioning import provision_tenant


class ProvisioningService:
    @staticmethod
    def create(
        slug,
        name,
        edition,
        admin_email,
        admin_password,
        plan="free",
        legal_name=None,
        umra_license_no=None,
        tin=None,
        primary_domain=None,
        fiscal_year_start_month=1,
    ):
        return provision_tenant(
            slug=slug,
            name=name,
            edition=edition,
            admin_email=admin_email,
            admin_password=admin_password,
            plan=plan,
            legal_name=legal_name,
            umra_license_no=umra_license_no,
            tin=tin,
            primary_domain=primary_domain,
            fiscal_year_start_month=fiscal_year_start_month,
        )
