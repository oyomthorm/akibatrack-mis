"""Bank subcommand group extracted from app/cli.py per debt [92c-b].

Functions preserved verbatim; outer 4-space indent dedented to column 0.
Inline function-body imports (if any) corrected 1-dot -> 3-dot.
"""

from decimal import Decimal

import click
from flask.cli import with_appcontext

from ...extensions import db


@click.group("bank")
def bank_group():
    """Bank account utilities (ADR-0045)."""


@bank_group.command("create-account")
@click.option("--bank-name", required=True, help="Real bank name (e.g. 'Stanbic Current').")
@click.option("--account-number", required=True, help="Real account number.")
@click.option(
    "--gl-code", required=True, help="Asset-type GL code. Created on-demand if absent (e.g. 1011)."
)
@click.option("--account-name", default=None, help="As on statements. Defaults to --bank-name.")
@click.option("--branch-name", default=None)
@click.option(
    "--account-type",
    default="current",
    type=click.Choice(["current", "savings", "fixed_deposit", "loan", "momo"]),
)
@click.option("--currency", default="UGX", help="ISO 4217; default UGX.")
@click.option("--opening-balance", default="0.00", help="Decimal string; default 0.00.")
@click.option("--notes", default=None)
@click.option(
    "--force-placeholder",
    is_flag=True,
    help="Allow 'Bank - Main' / 'TBD' placeholders (break-glass only).",
)
@click.option("--tenant", "tenant_slug", default="demo", help="Tenant slug. Defaults to 'demo'.")
@with_appcontext
def create_account_command(
    bank_name,
    account_number,
    gl_code,
    account_name,
    branch_name,
    account_type,
    currency,
    opening_balance,
    notes,
    force_placeholder,
    tenant_slug,
):
    """Create a bank account from the shell (ADR-0045 D4)."""
    from app.core.tenancy.context import tenant_context
    from app.platform.tenants.models import Tenant
    from app.tenants.bank.services.bank_account_service import (
        BankAccountError,
        BankAccountService,
    )

    tenant = Tenant.query.filter_by(slug=tenant_slug).first()
    if tenant is None:
        click.echo(f"Tenant {tenant_slug!r} not found.", err=True)
        raise SystemExit(1)

    try:
        opening = Decimal(opening_balance)
    except Exception:
        click.echo(
            f"--opening-balance {opening_balance!r} is not a decimal.",
            err=True,
        )
        raise SystemExit(1)

    with tenant_context(tenant):
        try:
            account = BankAccountService.create(
                bank_name=bank_name,
                account_number=account_number,
                gl_code=gl_code,
                account_name=account_name,
                branch_name=branch_name,
                account_type=account_type,
                currency=currency,
                opening_balance=opening,
                notes=notes,
                force_placeholder=force_placeholder,
                user=None,
            )
            db.session.commit()
            click.echo(
                f"Created bank account id={account.id} "
                f"({account.bank_name} / {account.account_number}) "
                f"at gl_account_id={account.gl_account_id}."
            )
        except BankAccountError as e:
            db.session.rollback()
            click.echo(f"Refused: {e.code} — {e}", err=True)
            raise SystemExit(1)
