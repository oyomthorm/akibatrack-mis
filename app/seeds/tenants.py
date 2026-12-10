"""Seeding/CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim. Import header is a superset of the pre-split
cli.py header (per-module trims are a follow-up cleanup).
"""

import click
from flask.cli import with_appcontext

from ..extensions import db


@click.command("create-tenant")
@click.option("--slug", required=True)
@click.option("--name", required=True)
@click.option(
    "--edition",
    default="sacco",
    type=click.Choice(["sacco", "group", "moneylender", "hybrid"]),
)
@click.option("--admin-email", required=True)
@click.option("--admin-password", prompt=True, hide_input=True, confirmation_prompt=True)
@with_appcontext
def create_tenant(slug, name, edition, admin_email, admin_password):
    """Provision a new tenant (SACCO or Group edition)."""
    from ..platform.tenants.models import Tenant
    from ..platform.tenants.services.provisioning_service import ProvisioningService

    if Tenant.query.filter_by(slug=slug).first() is not None:
        click.echo(f"Tenant {slug!r} already exists.", err=True)
        raise SystemExit(1)
    try:
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=name,
            edition=edition,
            admin_email=admin_email,
            admin_password=admin_password,
        )
    except Exception as e:
        click.echo(f"Provisioning failed: {e}", err=True)
        raise SystemExit(1)
    click.echo(f"Tenant {t.slug!r} provisioned (id={t.id}, edition={t.edition}).")


@click.command("create-admin")
@click.option("--tenant-slug", prompt=True)
@click.option("--username", prompt=True)
@click.option("--email", prompt=True)
@click.option(
    "--password",
    prompt=True,
    hide_input=True,
    confirmation_prompt=True,
)
@with_appcontext
def create_admin(tenant_slug, username, email, password):
    """Create an admin user for a tenant."""
    from ..platform.tenants.models import Tenant
    from ..tenants.identity.models import Role, User

    tenant = Tenant.query.filter_by(slug=tenant_slug).first()
    if not tenant:
        click.echo("Tenant not found.")
        return
    role = Role.query.filter_by(
        name="tenant_admin",
        tenant_id=None,
    ).first()
    if not role:
        click.echo("Run 'flask seed-platform' first.")
        return
    if User.query.filter_by(
        tenant_id=tenant.id,
        username=username,
    ).first():
        click.echo("User already exists in this tenant.")
        return
    u = User(
        tenant_id=tenant.id,
        username=username,
        email=email,
        role_id=role.id,
        active=True,
    )
    u.set_password(password)
    db.session.add(u)
    db.session.commit()
    click.echo(f"Admin {username!r} created for tenant {tenant.slug!r}.")


@click.command("rotate-secrets")
@with_appcontext
def rotate_secrets():
    """Placeholder for secret rotation (implemented in Phase 9)."""
    click.echo("Rotation is manual in Phase 0.")


@click.command("seed-demo-tenant")
@click.option("--slug", default="demo", help="Tenant slug.")
@click.option("--name", default="Demo SACCO", help="Tenant name.")
@click.option(
    "--admin-email",
    default="admin@demo.ug",
    help="Admin email for the tenant.",
)
@click.option(
    "--admin-password",
    default="demo-password-1",
    help="Admin password for the tenant.",
)
@with_appcontext
def seed_demo_tenant(slug, name, admin_email, admin_password):
    """Provision a tenant for local development.

    Idempotent: if the tenant exists, its status is set to active
    and its admin password is reset. If not, it is provisioned.
    """
    from ..platform.tenants.models import Tenant
    from ..platform.tenants.services.provisioning_service import (
        ProvisioningService,
    )
    from ..tenants.identity.models import User

    t = Tenant.query.filter_by(slug=slug).first()
    if t is None:
        t, _admin = ProvisioningService.create(
            slug=slug,
            name=name,
            edition="sacco",
            admin_email=admin_email,
            admin_password=admin_password,
        )
        click.echo(f"Tenant {slug!r} provisioned (id={t.id}).")
    else:
        t.status = "active"
        db.session.commit()
        click.echo(f"Tenant {slug!r} exists — status set to active.")

    admin = User.query.filter_by(
        tenant_id=t.id,
        username="admin",
    ).first()
    if admin is not None:
        admin.set_password(admin_password)
        admin.active = True
        admin.deleted_at = None
        admin.failed_logins = 0
        admin.locked_until = None
        admin.totp_secret = None
        db.session.commit()

    click.echo(
        f"  login: http://127.0.0.1:8000/auth/login?__tenant={slug}\n"
        f"  admin: admin / {admin_password}"
    )
