"""loans schema hardening — CHECKs, FK action, UNIQUE, RLS policy fix

Revision ID: 0034_loans_hardening
Revises: 0033_loans

Phase 4 Part 4 close. Five fixes to what 0033 shipped:

  1. RLS policies on loans / loan_schedule / loan_transactions were
     missing the `current_setting('app.is_platform_admin', true) = 'true'`
     branch and the `NULLIF(..., '')` guard. On `sacco_dev` (where the
     migration created the policy) the platform admin could not bypass
     RLS and `app.current_tenant = ''` raised an invalid-bigint error.
     The test DB re-applies policies via conftest._apply_rls, which has
     the correct form, so the bug was invisible to the test suite.
  2. CHECK constraints on every enum and amount column, matching the
     precedent set by loan_applications (Part 2).
  3. UNIQUE (tenant_id, application_id) on loans — one loan per
     approved application, DB-level backstop for the service guard.
  4. loan_transactions.posted_by_user_id FK action was NO ACTION in
     0033 but SET NULL in the model — align at SET NULL.
  5. (Not applicable) No backfill required — the new constraints fire
     on future rows only. Existing rows are known-clean because Part 4
     has not shipped yet.
"""
from alembic import op
import sqlalchemy as sa


revision = "0034_loans_hardening"
down_revision = "0033_loans"
branch_labels = None
depends_on = None


_TENANT = ("loans", "loan_schedule", "loan_transactions")


def upgrade():
    # 1. RLS policies — replace the two-branch form from 0033 with
    # the three-branch form matching conftest._apply_rls.
    for table in _TENANT:
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}"')
        op.execute(f"""
            CREATE POLICY {table}_tenant_isolation ON "{table}"
            USING (
                current_setting('app.is_platform_admin', true) = 'true'
                OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
            )
            WITH CHECK (
                current_setting('app.is_platform_admin', true) = 'true'
                OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
            )
        """)

    # 2. CHECK constraints on enum / amount / term columns.
    op.create_check_constraint(
        "ck_loans_status", "loans",
        "status IN ('pending_disbursement','active','in_arrears',"
        "'closed','written_off','suspended')",
    )
    op.create_check_constraint("ck_loans_principal_positive", "loans", "principal > 0")
    op.create_check_constraint("ck_loans_term_positive", "loans", "term_months >= 1")
    op.create_check_constraint(
        "ck_loan_schedule_status", "loan_schedule",
        "status IN ('pending','partial','paid','overdue')",
    )
    op.create_check_constraint(
        "ck_loan_transactions_kind", "loan_transactions",
        "kind IN ('disbursement','repayment','penalty','fee',"
        "'writeoff','adjustment','reversal')",
    )
    op.create_check_constraint(
        "ck_loan_transactions_amount_positive", "loan_transactions", "amount > 0",
    )

    # 3. UNIQUE (tenant_id, application_id) — multiple NULLs allowed.
    op.create_unique_constraint(
        "uq_loans_tenant_application", "loans", ["tenant_id", "application_id"],
    )

    # 4. FK action on loan_transactions.posted_by_user_id.
    op.drop_constraint(
        "loan_transactions_posted_by_user_id_fkey",
        "loan_transactions", type_="foreignkey",
    )
    op.create_foreign_key(
        "loan_transactions_posted_by_user_id_fkey",
        "loan_transactions", "users",
        ["posted_by_user_id"], ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint(
        "loan_transactions_posted_by_user_id_fkey",
        "loan_transactions", type_="foreignkey",
    )
    op.create_foreign_key(
        "loan_transactions_posted_by_user_id_fkey",
        "loan_transactions", "users",
        ["posted_by_user_id"], ["id"],
    )
    op.drop_constraint("uq_loans_tenant_application", "loans", type_="unique")
    op.drop_constraint("ck_loan_transactions_amount_positive", "loan_transactions", type_="check")
    op.drop_constraint("ck_loan_transactions_kind", "loan_transactions", type_="check")
    op.drop_constraint("ck_loan_schedule_status", "loan_schedule", type_="check")
    op.drop_constraint("ck_loans_term_positive", "loans", type_="check")
    op.drop_constraint("ck_loans_principal_positive", "loans", type_="check")
    op.drop_constraint("ck_loans_status", "loans", type_="check")
    for table in _TENANT:
        op.execute(f'DROP POLICY IF EXISTS {table}_tenant_isolation ON "{table}"')
        op.execute(f"""
            CREATE POLICY {table}_tenant_isolation ON "{table}"
            USING (tenant_id = current_setting('app.current_tenant', true)::bigint)
            WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint)
        """)