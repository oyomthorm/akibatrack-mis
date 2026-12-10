"""Factory for creating test users within a tenant."""

from sqlalchemy import text

from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db


def make_user(tenant, username="user1", role_name="teller"):
    """Create a user inside `tenant`. Sets the RLS context first."""
    from app.tenants.identity.models import Role, User

    set_tenant(tenant)
    db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))

    try:
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        u = User(
            tenant_id=tenant.id,
            username=username,
            email=f"{username}@{tenant.slug}.ug",
            role_id=role.id,
            active=True,
        )
        u.set_password("strong-password-1")
        db.session.add(u)
        db.session.commit()
        return u
    finally:
        clear_tenant()
