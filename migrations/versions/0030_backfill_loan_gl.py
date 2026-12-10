r"""Backfill 1090, 2050, 5060 for existing tenants

Phase 4 Part 1. Inserts the three loan-related GL accounts into
gl_accounts for every tenant that predates Phase 4. New tenants get
these from DEFAULT_GL_ACCOUNTS in provisioning.

`gl_accounts` carries RLS. The write must disable RLS, insert, then
re-enable. The pattern from 0021_cash_gl_accounts — with one
difference: try/finally is wrong here. If the INSERT fails, Postgres
aborts the transaction; the `finally` then tries to run ENABLE on an
aborted transaction and raises InFailedSqlTransaction, which hides the
original error. try/except/else is correct: re-enable on success only;
re-raise the original on failure and let the transaction roll back
(the DISABLE rolls back with it).

Column shape verified against `\d gl_accounts` on sacco_dev at
0028_tenant_domains_no_rls:
    id, tenant_id, code, name, type, active, created_at, updated_at
The third element of DEFAULT_GL_ACCOUNTS tuples maps to `type`.

Constants are inlined into the SQL (f-string, not bind parameters)
because they are module-level hardcoded tuples — no user input
reaches this code. Parameterised SQL was tried first and produced
psycopg3 AmbiguousParameter: the same placeholder appears in an
INSERT value context (target VARCHAR) and a WHERE comparison context
(against VARCHAR), and Postgres refuses to reconcile
'text vs character varying'. Same pattern as 0021_cash_gl_accounts.

Revision ID: 0030_backfill_loan_gl
Revises: 0029_loan_products
"""
from alembic import op


revision = "0030_backfill_loan_gl"
down_revision = "0029_loan_products"
branch_labels = None
depends_on = None


_NEW_ACCOUNTS = [
    ("1090", "Allowance for Loan Losses", "ASSET"),
    ("2050", "Member Loan Credits", "LIABILITY"),
    ("5060", "Loan Recoveries", "EXPENSE"),
]


def _insert_sql(code: str, name: str, category: str) -> str:
    """Build the insert for one (code, name, category).

    Values are hardcoded constants in _NEW_ACCOUNTS — no user input
    reaches this function. `code` and `name` contain no single quotes
    (verified by the tuples at the top of this module); `category` is
    one of three literals. Interpolation is safe here.
    """
    return f"""
        INSERT INTO gl_accounts
            (tenant_id, code, name, "type", created_at, updated_at)
        SELECT t.id, '{code}', '{name}', '{category}', now(), now()
        FROM tenants t
        WHERE NOT EXISTS (
            SELECT 1 FROM gl_accounts g
            WHERE g.tenant_id = t.id AND g.code = '{code}'
        )
    """


def upgrade():
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        for code, name, category in _NEW_ACCOUNTS:
            op.execute(_insert_sql(code, name, category))
    except Exception:
        # Postgres has aborted the transaction; a RLS ENABLE here would
        # fail with InFailedSqlTransaction and hide the real error.
        # Re-raise; the outer transaction rolls back (DISABLE with it).
        raise
    else:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")


def downgrade():
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        op.execute("""
            DELETE FROM gl_accounts
            WHERE code IN ('1090', '2050', '5060')
        """)
    except Exception:
        raise
    else:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")