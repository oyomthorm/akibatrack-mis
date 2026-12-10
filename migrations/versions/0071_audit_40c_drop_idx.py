"""alter_40c: drop 4 redundant indices (session 37).

Revision ID: 0071_audit_40c_drop_idx
Revises: 0070_audit_40b_timestamp_to_tz
Create Date: 2026-11-13 (session 37)

[40c] scope ONLY. Drops 4 structurally-redundant indices:
  ix_bank_accounts_tenant_active (leading col of ix_bank_accounts_tenant)
  ix_egress_events_tenant_id (leading col of ix_egress_events_tenant_created)
  ix_loan_product_rates_tenant_product (leading 2 cols of uq_...)
  ix_loan_product_fees_tenant_product (leading 2 cols of uq_...)

Broader drift (18 additional ops - renames, phantoms) is [40d],
NOT this migration. See docs/debt/40c-migration-plan.md.
"""
from alembic import op

revision = '0071_audit_40c_drop_idx'
down_revision = '0070_audit_40b_timestamp_to_tz'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index('ix_bank_accounts_tenant_active', table_name='bank_accounts')
    op.drop_index('ix_egress_events_tenant_id', table_name='egress_events')
    op.drop_index('ix_loan_product_rates_tenant_product', table_name='loan_product_rates')
    op.drop_index('ix_loan_product_fees_tenant_product', table_name='loan_product_fees')



def downgrade():
    op.create_index('ix_loan_product_fees_tenant_product', 'loan_product_fees', ['tenant_id', 'product_id'], unique=False)
    op.create_index('ix_loan_product_rates_tenant_product', 'loan_product_rates', ['tenant_id', 'product_id'], unique=False)
    op.create_index('ix_egress_events_tenant_id', 'egress_events', ['tenant_id'], unique=False)
    op.create_index('ix_bank_accounts_tenant_active', 'bank_accounts', ['tenant_id', 'active'], unique=False)

