"""alter_40d: index alignment (session 39).

Revision ID: 0072_audit_40d_idx_align
Revises: 0071_audit_40c_drop_idx
Create Date: 2026-11-13 (session 39)

[40d] scope only. 6 ops:
  3 renames (ALTER INDEX - preserves stats, no lock):
    ix_bank_accounts_gl -> ix_bank_accounts_gl_account_id
    ix_bank_accounts_tenant -> ix_bank_accounts_tenant_id
    ix_group_shareout_payouts_run_id -> ix_group_shareout_payouts_shareout_run_id
  3 catches-up (model index=True on tenant_id; never created):
    ix_loan_product_fees_tenant_id, ix_loan_product_rates_tenant_id,
    ix_loan_products_tenant_id

Phantom drops eliminated via model Index() additions (session 39).
"""
from alembic import op

revision = '0072_audit_40d_idx_align'
down_revision = '0071_audit_40c_drop_idx'
branch_labels = None
depends_on = None


def upgrade():
    # 3 renames (ALTER INDEX — preserves stats, no rewrite)
    op.execute("ALTER INDEX ix_bank_accounts_gl RENAME TO ix_bank_accounts_gl_account_id")
    op.execute("ALTER INDEX ix_bank_accounts_tenant RENAME TO ix_bank_accounts_tenant_id")
    op.execute("ALTER INDEX ix_group_shareout_payouts_run_id RENAME TO ix_group_shareout_payouts_shareout_run_id")
    # 3 catches-up (create missing tenant_id indices)
    op.create_index('ix_loan_product_fees_tenant_id', 'loan_product_fees', ['tenant_id'], unique=False)
    op.create_index('ix_loan_product_rates_tenant_id', 'loan_product_rates', ['tenant_id'], unique=False)
    op.create_index('ix_loan_products_tenant_id', 'loan_products', ['tenant_id'], unique=False)



def downgrade():
    op.drop_index("ix_loan_products_tenant_id", table_name="loan_products")
    op.drop_index("ix_loan_product_rates_tenant_id", table_name="loan_product_rates")
    op.drop_index("ix_loan_product_fees_tenant_id", table_name="loan_product_fees")
    op.execute("ALTER INDEX ix_bank_accounts_gl_account_id RENAME TO ix_bank_accounts_gl")
    op.execute("ALTER INDEX ix_bank_accounts_tenant_id RENAME TO ix_bank_accounts_tenant")
    op.execute("ALTER INDEX ix_group_shareout_payouts_shareout_run_id RENAME TO ix_group_shareout_payouts_run_id")

