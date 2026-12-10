"""Seeding/CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim. Import header is a superset of the pre-split
cli.py header (per-module trims are a follow-up cleanup).
"""

import click
from flask.cli import with_appcontext

from ..extensions import db


@click.command("seed-platform")
@click.option(
    "--admin-username",
    default="platadmin",
    help="Username for the seeded platform admin.",
)
@click.option(
    "--admin-email",
    default="platadmin@sacco.local",
    help="Email for the seeded platform admin.",
)
@click.option(
    "--admin-password",
    default="demo-password-1",
    help="Password for the seeded platform admin.",
)
@click.option(
    "--no-admin",
    is_flag=True,
    help="Skip creating the platform admin.",
)
@with_appcontext
def seed_platform(admin_username, admin_email, admin_password, no_admin):
    """Ensure system roles, default plans, and a platform admin."""
    from ..platform.plans.services.plan_service import PlanService
    from ..tenants.identity.models import Role, User
    from ..tenants.identity.services.role_service import RoleService

    RoleService.ensure_system_roles()
    click.echo("System roles ensured.")

    plans = PlanService.seed_defaults()
    click.echo(f"Seeded {len(plans)} plans.")

    if no_admin:
        return

    role = Role.query.filter_by(
        name="platform_admin",
        tenant_id=None,
    ).first()
    if role is None:
        click.echo(
            "platform_admin role missing after seeding — check "
            "RoleService.ensure_system_roles().",
            err=True,
        )
        return

    u = User.query.filter_by(
        tenant_id=None,
        username=admin_username,
    ).first()
    if u is None:
        u = User(
            tenant_id=None,
            username=admin_username,
            email=admin_email,
            full_name="Platform Administrator",
            role_id=role.id,
            active=True,
        )
        db.session.add(u)
        click.echo(f"Platform admin {admin_username!r} created.")
    else:
        click.echo(f"Platform admin {admin_username!r} exists — reset.")

    u.set_password(admin_password)
    u.active = True
    u.deleted_at = None
    u.failed_logins = 0
    u.locked_until = None
    u.totp_secret = None
    u.role_id = role.id
    db.session.commit()

    click.echo(
        f"  username: {admin_username}\n"
        f"  password: {admin_password}\n"
        f"  login:    http://127.0.0.1:8000/auth/login"
    )
