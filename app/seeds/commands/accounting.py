"""Accounting subcommand group extracted from app/cli.py per debt [92c-b].

Functions preserved verbatim; outer 4-space indent dedented to column 0.
Inline function-body imports (if any) corrected 1-dot -> 3-dot because
app.seeds.commands.X needs 3 dots to reach the app package.
"""

import click
from flask.cli import with_appcontext

from ...extensions import db


@click.group("accounting")
def accounting_group():
    """Accounting module commands."""


@accounting_group.command("close-month")
@click.argument("period", metavar="YYYY-MM")
@click.option(
    "--tenant",
    "tenant_slug",
    default=None,
    help="Close for a single tenant slug; omit to close for all tenants.",
)
@with_appcontext
def close_month_command(period, tenant_slug):
    """Close a month. Locks the period; no journal entry is posted."""
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.accounting.services.period_close_service import (
        PeriodCloseService,
        PeriodError,
    )

    try:
        year_s, month_s = period.split("-")
        year, month = int(year_s), int(month_s)
        if not (1 <= month <= 12):
            raise ValueError
    except (ValueError, AttributeError):
        raise click.BadParameter(f"expected YYYY-MM, got {period!r}", param_hint="period")

    q = db.session.query(Tenant)
    if tenant_slug:
        q = q.filter_by(slug=tenant_slug)
    tenants = q.all()
    if not tenants:
        click.echo("No matching tenants.", err=True)
        raise SystemExit(1)

    closed = 0
    skipped = 0
    for tenant in tenants:
        with tenant_context(tenant):
            try:
                PeriodCloseService.close_month(
                    tenant_id=tenant.id,
                    year=year,
                    month=month,
                    user=None,
                )
                db.session.commit()
                closed += 1
                click.echo(f"  {tenant.slug}: closed {year}-{month:02d}")
            except PeriodError as e:
                db.session.rollback()
                skipped += 1
                click.echo(f"  {tenant.slug}: skipped ({e.code})", err=True)
    click.echo(f"Closed {closed}, skipped {skipped}.")


@accounting_group.command("close-year")
@click.argument("fiscal_year_start", metavar="YYYY")
@click.option(
    "--tenant",
    "tenant_slug",
    default=None,
    help="Close for a single tenant slug; omit to close for all tenants.",
)
@with_appcontext
def close_year_command(fiscal_year_start, tenant_slug):
    """Close a fiscal year starting YYYY-01-01. Posts the closing entry."""
    from datetime import date as _date

    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.accounting.services.period_close_service import (
        PeriodCloseService,
        PeriodError,
    )

    try:
        start = _date(int(fiscal_year_start), 1, 1)
    except (ValueError, TypeError):
        raise click.BadParameter(
            f"expected YYYY, got {fiscal_year_start!r}",
            param_hint="fiscal_year_start",
        )

    q = db.session.query(Tenant)
    if tenant_slug:
        q = q.filter_by(slug=tenant_slug)
    tenants = q.all()
    if not tenants:
        click.echo("No matching tenants.", err=True)
        raise SystemExit(1)

    closed = 0
    skipped = 0
    for tenant in tenants:
        with tenant_context(tenant):
            try:
                p = PeriodCloseService.close_year(
                    tenant_id=tenant.id,
                    fiscal_year_start=start,
                    user=None,
                )
                db.session.commit()
                closed += 1
                entry = (
                    "no entry (zero activity)"
                    if p.closing_entry_id is None
                    else f"entry #{p.closing_entry_id}"
                )
                click.echo(f"  {tenant.slug}: closed {p.label} ({entry})")
            except PeriodError as e:
                db.session.rollback()
                skipped += 1
                click.echo(f"  {tenant.slug}: skipped ({e.code})", err=True)
    click.echo(f"Closed {closed}, skipped {skipped}.")


@accounting_group.command("reopen-period")
@click.argument("period_id", type=int)
@click.option("--reason", required=True, help="Why is this period being reopened? (>=15 chars)")
@with_appcontext
def reopen_period_command(period_id, reason):
    """Reopen a closed period by ID. Reverses the closing entry if one exists."""
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.accounting.models import AccountingPeriod
    from app.tenants.accounting.services.period_close_service import (
        PeriodCloseService,
        PeriodError,
    )

    period = db.session.get(AccountingPeriod, period_id)
    if period is None:
        click.echo(f"Period #{period_id} not found.", err=True)
        raise SystemExit(1)

    tenant = db.session.get(Tenant, period.tenant_id)
    if tenant is None:
        click.echo(f"Tenant #{period.tenant_id} not found.", err=True)
        raise SystemExit(1)

    with tenant_context(tenant):
        try:
            PeriodCloseService.reopen(period=period, user=None, reason=reason)
            db.session.commit()
            click.echo(f"Reopened period #{period_id} ({period.label}).")
        except PeriodError as e:
            db.session.rollback()
            click.echo(f"Refused: {e.code} — {e}", err=True)
            raise SystemExit(1)
