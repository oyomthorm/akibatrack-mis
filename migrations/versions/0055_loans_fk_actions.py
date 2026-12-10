"""loans FK ondelete alignment - 8 FKs 0033 left at NO ACTION

Revision ID: 0055_loans_fk_actions
Revises: 0054_recovery_codes_nullable

Migration 0033_loans declared the loans / loan_schedule /
loan_transactions FK columns without an ``ondelete`` kwarg. Postgres
defaults to NO ACTION, which is not what the models declare.
0034_loans_hardening fixed ``loan_transactions.posted_by_user_id``
(NO ACTION -> SET NULL) but left the other eight FKs at NO ACTION.

Discovered 2026-11-03 by the constraint-parity extension to
``tests/architecture/test_schema_matches_migrations.py``. That test
builds a scratch DB from migrations in a subprocess and compares
CHECK / UNIQUE / FK constraints against the model metadata. It is
the guard the column-only test could not provide -- the 0033->0034
drift was invisible because the columns existed.

Alignment (all eight were NO ACTION before this migration):

    loan_schedule.loan_id              -> CASCADE
    loan_schedule.tenant_id            -> RESTRICT
    loan_transactions.loan_id          -> CASCADE
    loan_transactions.tenant_id        -> RESTRICT
    loans.application_id               -> RESTRICT
    loans.member_id                    -> RESTRICT
    loans.product_id                   -> RESTRICT
    loans.tenant_id                    -> RESTRICT

RESTRICT and NO ACTION block the same delete in Postgres; they differ
only in check timing and deferred-constraint interaction. The
functional change is the two CASCADEs -- deleting a loan now cascades
to its schedule rows and its transactions, as the model declares.

No data migration needed. FK-action changes do not affect existing
rows.
"""
from alembic import op


revision = "0055_loans_fk_actions"
down_revision = "0054_recovery_codes_nullable"
branch_labels = None
depends_on = None


# (constraint_name, source_table, ref_table, source_col, ref_col, ondelete)
_FKS = [
    ("loan_schedule_loan_id_fkey", "loan_schedule", "loans", "loan_id", "id", "CASCADE"),
    ("loan_schedule_tenant_id_fkey", "loan_schedule", "tenants", "tenant_id", "id", "RESTRICT"),
    ("loan_transactions_loan_id_fkey", "loan_transactions", "loans", "loan_id", "id", "CASCADE"),
    ("loan_transactions_tenant_id_fkey", "loan_transactions", "tenants", "tenant_id", "id", "RESTRICT"),
    ("loans_application_id_fkey", "loans", "loan_applications", "application_id", "id", "RESTRICT"),
    ("loans_member_id_fkey", "loans", "members", "member_id", "id", "RESTRICT"),
    ("loans_product_id_fkey", "loans", "loan_products", "product_id", "id", "RESTRICT"),
    ("loans_tenant_id_fkey", "loans", "tenants", "tenant_id", "id", "RESTRICT"),
]


def upgrade():
    for name, table, ref, col, ref_col, ondelete in _FKS:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, ref, [col], [ref_col], ondelete=ondelete)


def downgrade():
    # Restore the pre-0055 state: NO ACTION (Postgres default) on all eight.
    for name, table, ref, col, ref_col, _ in _FKS:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, ref, [col], [ref_col])