"""Fix gl_accounts types for 1090, 2050, 5060

Revision ID: 0038_fix_gl_account_types
Revises: 0037_loans_provisioning
Create Date: 2026-10-19

Phase 4 seed bug. Three accounts were seeded with wrong type strings:

  1090 Allowance for Loan Losses   'ASSET'    -> 'asset'
  2050 Member Loan Credits         'LIABILITY' -> 'liability'
  5060 Loan Recoveries             'EXPENSE'  -> 'income'

The first two are case bugs: 'ASSET' does not match 'asset' in the
Python display-sign logic, and does not match 'income'/'expense' in
the balance sheet guard's case-sensitive check.

5060 is a semantic bug. ADR-0037 §D10 says Loan Recoveries is income
(it credits a recovery-income account on the recovery entry). Seeding
it as EXPENSE meant the income statement SQL 'ga.type IN (income,
expense)' silently excluded 5060 activity — invisible in Phase 4
because 5060 had no test activity.

This migration corrects the existing gl_accounts rows. New tenants
provisioned after this commit are correct via the DEFAULT_GL_ACCOUNTS
fix in the same commit.

Idempotent: the WHERE clauses match on the old value, so re-running
on an already-fixed DB updates zero rows.
"""
from alembic import op

revision = "0038_fix_gl_account_types"
down_revision = "0037_loans_provisioning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        op.execute(
            "UPDATE gl_accounts SET type = 'asset' "
            "WHERE code = '1090' AND type = 'ASSET'"
        )
        op.execute(
            "UPDATE gl_accounts SET type = 'liability' "
            "WHERE code = '2050' AND type = 'LIABILITY'"
        )
        op.execute(
            "UPDATE gl_accounts SET type = 'income' "
            "WHERE code = '5060' AND type = 'EXPENSE'"
        )
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Revert the type corrections.

    NOT recommended: reverting re-introduces the seed bug. This is
    provided for migration-chain integrity only.
    """
    op.execute("ALTER TABLE gl_accounts DISABLE ROW LEVEL SECURITY")
    try:
        op.execute(
            "UPDATE gl_accounts SET type = 'ASSET' "
            "WHERE code = '1090' AND type = 'asset'"
        )
        op.execute(
            "UPDATE gl_accounts SET type = 'LIABILITY' "
            "WHERE code = '2050' AND type = 'liability'"
        )
        op.execute(
            "UPDATE gl_accounts SET type = 'EXPENSE' "
            "WHERE code = '5060' AND type = 'income'"
        )
    finally:
        op.execute("ALTER TABLE gl_accounts ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE gl_accounts FORCE ROW LEVEL SECURITY")