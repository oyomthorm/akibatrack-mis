"""alter_40b: TIMESTAMP -> TIMESTAMPTZ (32 cols / 16 tables)

Revision ID: 0070_audit_40b_timestamp_to_tz
Revises: 0069_audit_40_closeout
Create Date: 2026-11-13 (session 35)

Data audit (session 35): all 32 columns empty in dev (n=0).
No data transformation; USING clause is forward-safe for empty
tables and evaluates lazily on any future data. If applying to a
DB with existing data, audit stored timezone FIRST (see
docs/debt/40b-migration-plan.md section 3).
"""
from alembic import op

revision = '0070_audit_40b_timestamp_to_tz'
down_revision = '0069_audit_40_closeout'
branch_labels = None
depends_on = None

TABLES = [
    'group_attendance', 'group_cycles', 'group_fines_applied',
    'group_fines_catalog', 'group_fund_transactions',
    'group_loan_repayments', 'group_loans', 'group_meeting_entries',
    'group_meetings', 'group_positions', 'group_shareout_payouts',
    'group_shareout_runs', 'notification_preferences',
    'sms_delivery_log', 'sms_outbox', 'sms_usage',
]

def upgrade():
    for t in TABLES:
        op.execute(f"""
            ALTER TABLE {t}
              ALTER COLUMN created_at DROP DEFAULT,
              ALTER COLUMN created_at TYPE TIMESTAMPTZ
                USING created_at AT TIME ZONE 'UTC',
              ALTER COLUMN created_at SET DEFAULT now(),
              ALTER COLUMN updated_at DROP DEFAULT,
              ALTER COLUMN updated_at TYPE TIMESTAMPTZ
                USING updated_at AT TIME ZONE 'UTC',
              ALTER COLUMN updated_at SET DEFAULT now()
        """)

def downgrade():
    for t in TABLES:
        op.execute(f"""
            ALTER TABLE {t}
              ALTER COLUMN created_at DROP DEFAULT,
              ALTER COLUMN created_at TYPE TIMESTAMP
                USING created_at AT TIME ZONE 'UTC',
              ALTER COLUMN created_at SET DEFAULT now(),
              ALTER COLUMN updated_at DROP DEFAULT,
              ALTER COLUMN updated_at TYPE TIMESTAMP
                USING updated_at AT TIME ZONE 'UTC',
              ALTER COLUMN updated_at SET DEFAULT now()
        """)
