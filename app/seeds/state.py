"""Seeding/CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim. Import header is a superset of the pre-split
cli.py header (per-module trims are a follow-up cleanup).
"""

import click
from flask.cli import with_appcontext

from ..extensions import db
from ._common import (
    _print_group_state,
)


@click.command("state")
@click.option(
    "--tenant",
    default=None,
    help="Report on one tenant only. Default: all tenants.",
)
@with_appcontext
def state(tenant):
    """Report the current state of the database.

    Prints tenant count, per-tenant entity counts, GL chart size,
    and trial-balance status.
    """
    from sqlalchemy import func, text

    from ..core.tenancy.context import set_tenant
    from ..platform.tenants.models import Tenant
    from ..tenants.accounting.models import (
        BankAccount,
        GLAccount,
        JournalEntry,
        JournalLine,
    )
    from ..tenants.cash.models import CashSession
    from ..tenants.loans.models import (
        LoanApplication,
        LoanGuarantor,
        LoanProduct,
    )
    from ..tenants.members.models import Member
    from ..tenants.savings.models import SavingsAccount
    from ..tenants.shares.models import (
        DividendDeclaration,
        ShareAccount,
    )

    click.echo("== SACCO MIS state ==\n")

    tenants = (
        Tenant.query.filter_by(slug=tenant).all()
        if tenant
        else Tenant.query.order_by(Tenant.id).all()
    )
    if not tenants:
        click.echo("No tenants. Run 'flask demo-reset'.")
        return

    click.echo(f"Tenants: {len(tenants)}")
    for t in tenants:
        click.echo(
            f"  id={t.id:3d}  slug={t.slug:20s}  "
            f"status={t.status:8s}  "
            f"country={getattr(t, 'country_code', '?')}  "
            f"entity={getattr(t, 'edition', '?')}"
        )
    click.echo()

    for t in tenants:
        click.echo(f"-- Tenant {t.slug!r} --")
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {int(t.id)}"))

        if getattr(t, "edition", "sacco") == "group":
            _print_group_state(t)
            click.echo()
            continue

        gl_count = (
            db.session.query(func.count(GLAccount.id)).filter(GLAccount.tenant_id == t.id).scalar()
        )
        member_count = (
            db.session.query(func.count(Member.id)).filter(Member.tenant_id == t.id).scalar()
        )
        savings_count = (
            db.session.query(func.count(SavingsAccount.id))
            .filter(SavingsAccount.tenant_id == t.id)
            .scalar()
        )
        share_count = (
            db.session.query(func.count(ShareAccount.id))
            .filter(ShareAccount.tenant_id == t.id)
            .scalar()
        )
        dividend_count = (
            db.session.query(func.count(DividendDeclaration.id))
            .filter(DividendDeclaration.tenant_id == t.id)
            .scalar()
        )
        cash_count = (
            db.session.query(func.count(CashSession.id))
            .filter(CashSession.tenant_id == t.id)
            .scalar()
        )
        journal_count = (
            db.session.query(func.count(JournalEntry.id))
            .filter(JournalEntry.tenant_id == t.id)
            .scalar()
        )
        bank_count = (
            db.session.query(func.count(BankAccount.id))
            .filter(BankAccount.tenant_id == t.id)
            .scalar()
        )
        loan_product_count = (
            db.session.query(func.count(LoanProduct.id))
            .filter(LoanProduct.tenant_id == t.id)
            .scalar()
        )
        loan_app_count = (
            db.session.query(func.count(LoanApplication.id))
            .filter(LoanApplication.tenant_id == t.id)
            .scalar()
        )
        loan_guarantor_count = (
            db.session.query(func.count(LoanGuarantor.id))
            .filter(LoanGuarantor.tenant_id == t.id)
            .scalar()
        )

        click.echo(f"  GL accounts:       {gl_count}")
        click.echo(f"  Members:           {member_count}")
        click.echo(f"  Savings accounts:  {savings_count}")
        click.echo(f"  Share accounts:    {share_count}")
        click.echo(f"  Dividends:         {dividend_count}")
        click.echo(f"  Cash sessions:     {cash_count}")
        click.echo(f"  Bank accounts:     {bank_count}")
        click.echo(f"  Journal entries:   {journal_count}")
        click.echo(f"  Loan products:     {loan_product_count}")
        click.echo(f"  Loan applications: {loan_app_count}")
        click.echo(f"  Loan guarantors:   {loan_guarantor_count}")

        # Consistency: every member has a savings and a share account.
        consistent = member_count == 0 or (
            savings_count == member_count and share_count == member_count
        )
        consistency_mark = "OK" if consistent else "MISMATCH"
        click.echo(
            f"  Consistency:       savings/member="
            f"{savings_count}/{member_count}  "
            f"shares/member={share_count}/{member_count}  "
            f"[{consistency_mark}]"
        )

        dr = (
            db.session.query(func.coalesce(func.sum(JournalLine.debit), 0))
            .filter(JournalLine.tenant_id == t.id)
            .scalar()
        )
        cr = (
            db.session.query(func.coalesce(func.sum(JournalLine.credit), 0))
            .filter(JournalLine.tenant_id == t.id)
            .scalar()
        )
        balanced = dr == cr
        mark = "OK" if balanced else "MISMATCH"
        click.echo(f"  Trial balance:     debits={dr} credits={cr} [{mark}]")
        click.echo()
