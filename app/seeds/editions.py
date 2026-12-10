"""Editions/aggregate CLI commands extracted from app/cli.py per debt [92c].

Functions preserved verbatim; inline imports corrected for package move.
Sibling seeder modules are called directly (moneylender always was;
sacco/vsla internalized in [seeder-api-consistency] s112). state remains
a Click command and is invoked via ctx.invoke.
"""

import click
from flask.cli import with_appcontext

from ..extensions import db
from ._common import (
    _ensure_tenant,
    _reset_platform,
)
from .moneylender import seed_demo_moneylender
from .preflight import ensure_db_at_head
from .sacco import seed_demo_sacco
from .state import state
from .vsla import seed_demo_vsla

DEFAULT_DEMO_MEMBERS = 50


# =====================================================================
# flask demo-seed-editions
# =====================================================================


@click.command("demo-seed-editions")
@click.option(
    "--password",
    default="demo-password-1",
    help="Password for all demo users.",
)
@click.option(
    "--reset",
    is_flag=True,
    help="Wipe ALL tenants first (destructive; dev DB only).",
)
@click.option("--sacco-members", default=20, type=int)
@click.option("--vsla-members", default=20, type=int)
@click.option("--moneylender-members", default=20, type=int)
@click.option("--hybrid-members", default=20, type=int)
@click.option(
    "--history-days",
    default=0,
    type=int,
    help="If > 0, seed N business days of daily savings+cash history per sacco/hybrid tenant.",
)
@with_appcontext
def demo_seed_editions(
    password,
    reset,
    sacco_members,
    vsla_members,
    moneylender_members,
    hybrid_members,
    history_days,
):
    """Seed demo data for all 4 editions in one command.

    Produces 4 tenants, each with edition-appropriate data:

      demo-sacco       -- sacco edition, existing sacco seeder
      demo-vsla        -- group edition, existing vsla seeder
      demo-moneylender -- moneylender edition, new seeder (above)
      demo-hybrid      -- hybrid edition, sacco seeder
                          (hybrid's feature profile is identical to
                           sacco per ADR-0053 FLAG_DEFAULTS_BY_EDITION)

    Re-run safely; existing data preserved. Use --reset for a clean
    slate. Exits with code 2 if any tenant fails verification.
    """
    ensure_db_at_head()
    if reset:
        click.echo("== --reset: wiping all tenants ==")
        _reset_platform()
        click.echo()

    specs = [
        ("demo-sacco", "sacco", sacco_members),
        ("demo-vsla", "group", vsla_members),
        ("demo-moneylender", "moneylender", moneylender_members),
        ("demo-hybrid", "hybrid", hybrid_members),
    ]

    failures = []

    for slug, edition, member_count in specs:
        click.echo("=" * 66)
        click.echo(f"== {slug} ({edition}) ==")
        click.echo("=" * 66)
        try:
            _ensure_tenant(slug, password, edition=edition)
            if edition == "moneylender":
                seed_demo_moneylender(
                    tenant=slug,
                    members=member_count,
                    seed=42,
                    history_days=history_days,
                )
            elif edition == "group":
                seed_demo_vsla(
                    tenant=slug,
                    members=member_count,
                    seed=42,
                    history_days=history_days,
                )
            else:  # sacco or hybrid
                seed_demo_sacco(
                    tenant=slug,
                    members=member_count,
                    reset=False,
                    seed=42,
                    history_days=history_days,
                )
        except SystemExit as exc:
            if exc.code and exc.code != 0:
                failures.append((slug, f"exit code {exc.code}"))
                click.echo(
                    f"  !! {slug} FAILED: exit {exc.code}",
                    err=True,
                )
            db.session.rollback()
        except Exception as exc:
            failures.append((slug, repr(exc)))
            click.echo(f"  !! {slug} FAILED: {exc}", err=True)
            db.session.rollback()
        click.echo()

    click.echo("=" * 66)
    if failures:
        click.echo(
            f"== {len(failures)} tenant(s) failed ==",
            err=True,
        )
        for slug, msg in failures:
            click.echo(f"  {slug}: {msg}", err=True)
        raise SystemExit(2)

    click.echo("== All 4 tenants seeded and verified ==")
    click.echo()
    click.echo("Logins:")
    for slug, edition, _ in specs:
        click.echo(
            f"  {slug:20s} [{edition:11s}] " f"http://127.0.0.1:8000/auth/login?__tenant={slug}"
        )
    click.echo()
    click.echo("Feature-gating sanity:")
    click.echo("  demo-sacco       /savings/ + /shares/ => 200")
    click.echo("  demo-vsla        /savings/ => 404, /shares/ => 200")
    click.echo("  demo-moneylender /savings/ + /shares/ => 404")
    click.echo("  demo-hybrid      /savings/ + /shares/ => 200")
    click.echo()
    click.echo("Vocabulary sanity:")
    click.echo("  demo-sacco/vsla/hybrid => 'Member'/'Members'")
    click.echo("  demo-moneylender       => 'Customer'/'Customers'")


# =====================================================================
# flask demo-reset
# =====================================================================


@click.command("demo-reset")
@click.option("--tenant", default="demo", help="Tenant slug.")
@click.option(
    "--password",
    default="demo-password-1",
    help="Password for all demo users.",
)
@click.option(
    "--fresh",
    is_flag=True,
    help="Also reset the platform admin and system roles.",
)
@click.option(
    "--keep-members",
    is_flag=True,
    help="Skip member/savings reseed (keeps existing operational data).",
)
@click.option(
    "--members",
    default=DEFAULT_DEMO_MEMBERS,
    type=int,
    help="Number of SACCO members to create.",
)
@click.option(
    "--vsla-slug",
    default="vsla-demo",
    help="VSLA demo tenant slug.",
)
@click.option(
    "--vsla-members",
    default=20,
    type=int,
    help="Number of VSLA members to create (minimum 20 for demo).",
)
@click.option(
    "--skip-vsla",
    is_flag=True,
    help="Do not seed the VSLA demo tenant.",
)
@with_appcontext
def demo_reset(
    tenant,
    password,
    fresh,
    keep_members,
    members,
    vsla_slug,
    vsla_members,
    skip_vsla,
):
    """Take sacco_dev to a fully seeded demo in one command.

    Steps, in order:

      1. If --fresh, wipe and reseed platform data (roles, plans,
         platform admin).
      2. Provision the tenant if missing; ensure it is active.
      3. Reset the tenant admin's password.
      4. Wipe the tenant's operational data unless --keep-members.
      5. Seed members, savings, shares, dividend, cash session,
         loan products, and loan applications.
      6. Seed two demo bank accounts.
      7. Verify: print counts, GL chart size, trial-balance status.
    """
    ensure_db_at_head()
    click.echo(f"== demo-reset: tenant={tenant!r} ==\n")

    if fresh:
        click.echo("--fresh: reseeding platform data...")
        _reset_platform()
        click.echo()

    _ensure_tenant(tenant, password)
    click.echo()

    ctx = click.get_current_context()
    seed_demo_sacco(
        tenant=tenant,
        members=members,
        reset=not keep_members,
        seed=42,
    )

    if not skip_vsla:
        click.echo()
        _ensure_tenant(vsla_slug, password, edition="group")
        click.echo()
        seed_demo_vsla(
            tenant=vsla_slug,
            members=vsla_members,
            seed=42,
        )

    click.echo()
    ctx.invoke(state.callback, tenant=tenant)
    if not skip_vsla:
        click.echo()
        ctx.invoke(state.callback, tenant=vsla_slug)
