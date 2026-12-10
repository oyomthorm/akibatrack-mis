"""Savings subcommand group extracted from app/cli.py per debt [92c-b].

Functions preserved verbatim; outer 4-space indent dedented to column 0.
Inline function-body imports (if any) corrected 1-dot -> 3-dot.
"""

import click
from flask.cli import with_appcontext

from ...extensions import db


@click.group("savings")
def savings_group():
    """Savings module commands."""


@savings_group.command("accrue")
@click.option("--as-of", type=click.DateTime(formats=["%Y-%m-%d"]))
@with_appcontext
def accrue_command(as_of):
    """Run daily interest accrual for every active account."""
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.savings.services import interest_service

    when = as_of.date() if as_of else None
    total = 0
    for tenant in db.session.query(Tenant).all():
        with tenant_context(tenant):
            total += interest_service.accrue_all_active(as_of=when)
        db.session.commit()
    click.echo(f"Accrued {total} accounts.")


@savings_group.command("post")
@click.option("--for-date", type=click.DateTime(formats=["%Y-%m-%d"]))
@with_appcontext
def post_command(for_date):
    """Run the monthly interest posting for every active account."""
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.savings.services import interest_service

    when = for_date.date() if for_date else None
    total = 0
    for tenant in db.session.query(Tenant).all():
        with tenant_context(tenant):
            total += interest_service.post_all(posting_date=when)
        db.session.commit()
    click.echo(f"Posted {total} accounts.")
