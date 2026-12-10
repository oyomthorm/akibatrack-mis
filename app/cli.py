"""Flask CLI commands for SACCO MIS.

Commands grouped by concern:

  Database lifecycle:
    flask seed-platform
    flask seed-demo-tenant
    flask demo-reset               (full chain in one command)
    flask state                    (reports current disk state)

  Users:
    flask create-admin
    flask rotate-secrets

  Savings:
    flask savings accrue
    flask savings post

  Loans:
    flask loans accrue
    flask loans penalise
    flask loans provision

  Demo data:
    flask seed-demo-sacco          (seeds 50 members and their full
                                    records: savings, shares,
                                    dividend, cash, bank accounts,
                                    loan products, loan applications)

`demo-reset` and `state` are the two commands a new session needs.
They replace the manual `flask shell` walkthrough that was the
default before Phase 4 pre-work. See `docs/29_phase4_scope_amendments.md`.

The default tenant slug is `demo`, matching `docs/phase3_state.md` §1,
`ops/scripts/check.py`, and the `sacco_dev` database.

Raw-connection reset helpers use session-scoped SET, not SET LOCAL.
psycopg3 on a pooled connection is in autocommit mode; SET LOCAL is
a no-op there and the RLS bypass never lands. See
`docs/phase3_state.md` §4.6.
"""

from app.seeds.commands.accounting import accounting_group
from app.seeds.commands.bank import bank_group
from app.seeds.commands.loans import loans_group
from app.seeds.commands.savings import savings_group
from app.seeds.editions import demo_reset, demo_seed_editions
from app.seeds.platform import seed_platform
from app.seeds.state import state
from app.seeds.tenants import create_admin, create_tenant, rotate_secrets, seed_demo_tenant
from app.seeds.vsla import vsla_verify


def register_cli(app):
    app.cli.add_command(accounting_group)
    app.cli.add_command(demo_reset)
    app.cli.add_command(demo_seed_editions)
    app.cli.add_command(state)
    app.cli.add_command(seed_platform)
    app.cli.add_command(seed_demo_tenant)
    app.cli.add_command(vsla_verify)
    app.cli.add_command(create_tenant)
    app.cli.add_command(create_admin)
    app.cli.add_command(rotate_secrets)

    app.cli.add_command(bank_group)

    app.cli.add_command(savings_group)

    app.cli.add_command(loans_group)
