"""Loans subcommand group extracted from app/cli.py per debt [92c-b].

Functions preserved verbatim; outer 4-space indent dedented to column 0.
Inline function-body imports (if any) corrected 1-dot -> 3-dot.
"""

from datetime import date

import click
from flask.cli import with_appcontext

from ...extensions import db


@click.group("loans")
def loans_group():
    """Loans module commands."""


@loans_group.command("accrue")
@click.option(
    "--as-of",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    default=None,
    help="Accrual date (defaults to today).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Compute and report, do not persist.",
)
@with_appcontext
def accrue_loans_command(as_of, dry_run):
    """Run daily interest accrual for every active loan.

    Per ADR-0031 §D7: daily accrual, month-end posting. Re-running
    for the same --as-of is a no-op (idempotent per loan).
    """
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.loans.services import accrual_service

    when = as_of.date() if as_of else date.today()

    total_processed = 0
    total_posted = 0
    total_skipped = 0
    for tenant in db.session.query(Tenant).all():
        with tenant_context(tenant):
            result = accrual_service.run_accrual(as_of=when, dry_run=dry_run)
            if not dry_run:
                db.session.commit()
            total_processed += result.processed
            total_posted += result.posted
            total_skipped += result.skipped

    click.echo(
        f"as_of={when.isoformat()} dry_run={dry_run} "
        f"processed={total_processed} posted={total_posted} "
        f"skipped={total_skipped}"
    )


@loans_group.command("penalise")
@click.option(
    "--as-of",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    default=None,
    help="Accrual date (defaults to today).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Compute and report, do not persist.",
)
@with_appcontext
def penalise_loans_command(as_of, dry_run):
    """Run daily penalty accrual for every active/in-arrears loan.

    Per ADR-0034 §D6: daily accrual, month-end posting. Nightly cron:
    `flask loans accrue && flask loans penalise`.
    """
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.loans.services import penalty_service

    when = as_of.date() if as_of else date.today()

    total_processed = 0
    total_posted = 0
    total_skipped = 0
    total_dpd = 0
    for tenant in db.session.query(Tenant).all():
        with tenant_context(tenant):
            result = penalty_service.run_penalty_accrual(as_of=when, dry_run=dry_run)
            if not dry_run:
                db.session.commit()
            total_processed += result.processed
            total_posted += result.posted
            total_skipped += result.skipped
            total_dpd += result.dpd_updated

    click.echo(
        f"as_of={when.isoformat()} dry_run={dry_run} "
        f"processed={total_processed} posted={total_posted} "
        f"skipped={total_skipped} dpd_updated={total_dpd}"
    )


@loans_group.command("provision")
@click.option(
    "--as-of",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    default=None,
    help="Provision run date (defaults to today).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Compute and report, do not persist.",
)
@with_appcontext
def provision_loans_command(as_of, dry_run):
    """Run the monthly loan loss provisioning (ADR-0035 §D9).

    Computes the required allowance from aging buckets, diffs
    against the current `1090` balance, and posts a single
    aggregate delta entry. Idempotent within a run date (§D12).
    """
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.loans.services import provision_service

    when = as_of.date() if as_of else date.today()

    total_delta = 0
    total_rows = 0
    for tenant in db.session.query(Tenant).all():
        with tenant_context(tenant):
            result = provision_service.run_provision(as_of=when, dry_run=dry_run)
            if not dry_run:
                db.session.commit()
            total_delta += result.delta
            total_rows += result.rows_written

    click.echo(
        f"as_of={when.isoformat()} dry_run={dry_run} "
        f"rows_written={total_rows} delta={total_delta}"
    )
