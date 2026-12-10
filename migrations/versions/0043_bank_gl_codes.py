"""Bank account GL codes, seed, and 4015 backfill (ADR-0045 post-R1).

Revision ID: 0043_bank_gl_codes
Revises: 0042_period_close
Create Date: 2026-10-21

Phase 5 Part 5 (ADR-0045, post-R1). Operations, in order:

  0. Pre-check (R1.13): fail fast if any tenant has two or more
     `active=TRUE` bank_accounts rows at the same `gl_account_id`.
     Runs with RLS disabled so the SELECT sees every tenant's rows
     (the migration user is neither superuser nor BYPASSRLS).
     Python-level raise (not SQL RAISE EXCEPTION) so the finally
     block can re-enable RLS without hitting an aborted transaction.

  1. Create partial unique index `ux_bank_accounts_tenant_gl_active`
     on `(tenant_id, gl_account_id) WHERE active = TRUE`. This is
     the schema-level uniqueness constraint ADR-0042 §D10 relies on.

  2. Seed one `bank_accounts` row per tenant at the tenant's
     `1010 Bank - Main` GL account. Placeholder metadata
     (`bank_name='Bank - Main'`, `account_number='TBD'`). Both
     `account_name` and `bank_name` are seeded (R1.2 —
     `account_name` is NOT NULL).

  3. Backfill `4015 Bank Interest Income` for every tenant.
     ADR-0042 §D7's `bank.interest` source kind references this
     account; Part 2 shipped without it.

Idempotency: the index uses IF NOT EXISTS; the seed guards on both
`(tenant_id, gl_account_id)` and `(tenant_id, bank_name,
account_number)`; the 4015 backfill guards on `(tenant_id, code)`.

RLS envelope: both tables are RLS-disabled for the whole upgrade,
re-enabled in `finally`. The pre-check needs it (plain SELECT would
see 0 rows). The backfills need it (migration runs with no tenant
context, so `WITH CHECK` would reject inserts). CREATE INDEX is
RLS-independent but stays inside the envelope for symmetry.

See ADR-0045 Revision R1.13 (pre-check) and R1.14 (demo-seed
correction that stops re-creating the duplicate state).
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op


revision: str = "0043_bank_gl_codes"
down_revision: Union[str, None] = "0042_period_close"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


#: Placeholder notes text — downgrade matches against this exact string
#: to distinguish seeded rows from user-edited rows. Contains no
#: apostrophes; safe to interpolate into SQL via f-string.
SEED_NOTES = (
    "Created automatically during the Phase 5 upgrade. "
    "Please update bank_name, account_name, and account_number to "
    "match your actual bank account."
)


def _precheck_duplicate_active_gl_codes() -> None:
    """R1.13 — fail fast if any tenant has duplicate active accounts
    at the same GL code.

    Runs *inside* the RLS-disabled envelope (caller responsibility),
    so the SELECT sees every tenant's rows. Uses a plain SELECT plus
    Python ``raise`` so the calling ``upgrade()``'s ``finally`` block
    can re-enable RLS without hitting an aborted transaction. A
    ``RAISE EXCEPTION`` inside a DO-block would abort the transaction
    at the SQL level, and the subsequent ``ALTER TABLE ... ENABLE RLS``
    would fail with ``InFailedSqlTransaction``, burying this message.
    """
    rows = op.get_bind().execute(sa.text(
        "SELECT tenant_id, gl_account_id, COUNT(*) AS cnt "
        "FROM bank_accounts "
        "WHERE active = TRUE "
        "GROUP BY tenant_id, gl_account_id "
        "HAVING COUNT(*) > 1 "
        "ORDER BY tenant_id, gl_account_id"
    )).fetchall()

    if not rows:
        return

    details = "; ".join(
        f"tenant={r.tenant_id} gl_account_id={r.gl_account_id} "
        f"active_count={r.cnt}"
        for r in rows
    )
    raise RuntimeError(
        f"Migration 0043 cannot proceed: {len(rows)} duplicate active "
        f"bank account group(s) at the same GL code. Details: {details}. "
        f"Remediation: identify the duplicate rows via "
        f"SELECT id, bank_name, account_number, gl_account_id "
        f"FROM bank_accounts WHERE active = TRUE ORDER BY "
        f"tenant_id, gl_account_id, id; "
        f"then deactivate one row per group "
        f"(UPDATE bank_accounts SET active = FALSE WHERE id = <id>). "
        f"See ADR-0045 R1.13 for context."
    )


def upgrade() -> None:
    op.execute("ALTER TABLE bank_accounts DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        # 0. R1.13 — pre-check for pre-existing duplicate active
        #    accounts at the same GL code.
        _precheck_duplicate_active_gl_codes()

        # 1. Partial unique index.
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "ux_bank_accounts_tenant_gl_active "
            "ON bank_accounts (tenant_id, gl_account_id) "
            "WHERE active = TRUE"
        )

        # 2. Seed one bank account per tenant at gl_accounts.code='1010'.
        op.execute(
            f"INSERT INTO bank_accounts ("
            f"  tenant_id, bank_name, account_name, account_number, "
            f"  account_type, currency, gl_account_id, "
            f"  opening_balance, current_balance, active, notes, "
            f"  created_at, updated_at"
            f") "
            f"SELECT "
            f"  t.id, 'Bank - Main', 'Bank - Main', 'TBD', "
            f"  'current', 'UGX', ga.id, "
            f"  0, 0, TRUE, '{SEED_NOTES}', "
            f"  now(), now() "
            f"FROM tenants t "
            f"JOIN gl_accounts ga "
            f"  ON ga.tenant_id = t.id AND ga.code = '1010' "
            f"WHERE NOT EXISTS ("
            f"  SELECT 1 FROM bank_accounts b "
            f"  WHERE b.tenant_id = t.id AND b.gl_account_id = ga.id"
            f") "
            f"AND NOT EXISTS ("
            f"  SELECT 1 FROM bank_accounts b "
            f"  WHERE b.tenant_id = t.id "
            f"    AND b.bank_name = 'Bank - Main' "
            f"    AND b.account_number = 'TBD'"
            f")"
        )

        # 3. Backfill 4015 Bank Interest Income per tenant.
        op.execute(
            "INSERT INTO gl_accounts (tenant_id, code, name, type) "
            "SELECT t.id, '4015', 'Bank Interest Income', 'income' "
            "FROM tenants t "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM gl_accounts g "
            "  WHERE g.tenant_id = t.id AND g.code = '4015'"
            ")"
        )
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE bank_accounts FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Manual review before running.

    Drops the index, deletes placeholder `bank_accounts` rows (matched
    by their `notes` field), and deletes `4015` gl_accounts rows with
    no journal activity. A user-edited `bank_accounts` row (whose
    `notes` no longer matches `SEED_NOTES`) is preserved — deactivating
    it is a user action, not a migration action.
    """
    op.execute("ALTER TABLE bank_accounts DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        op.execute(
            f"DELETE FROM bank_accounts "
            f"WHERE notes = '{SEED_NOTES}'"
        )
        op.execute(
            "DELETE FROM gl_accounts "
            "WHERE code = '4015' "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM journal_lines jl "
            "  WHERE jl.account_id = gl_accounts.id"
            ")"
        )
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE bank_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE bank_accounts FORCE ROW LEVEL SECURITY")

    op.execute("DROP INDEX IF EXISTS ux_bank_accounts_tenant_gl_active")