# [40d] Residual index drift - migration plan

Filed: 2026-11-13 session 38 (recon). Execution: session 39.

## Scope

14 ops across 12 tables (post-[40c] flask db migrate).
Classification: 3 renames (7 ops incl CREATE), 7 phantom drops
(KEEP-declare, eliminate from future drift), 3 catches-up creates.
Net migration 0072: 6 ops (3 ALTER INDEX RENAME + 3 CREATE INDEX).

## Current state

All 14 indices exist in PostgreSQL. Renames exist under pre-[40c]
short names; catches-up missing entirely; phantom drops are FKs and
composites that the model does not declare. Session-27 include_object
filter never covered index drift (only suppressed id alter_columns).

## Renames (3) - ALTER INDEX RENAME, preserves stats

| Table | Old | New | Reason |
|---|---|---|---|
| bank_accounts | ix_bank_accounts_gl | ix_bank_accounts_gl_account_id | Model index=True auto-name |
| bank_accounts | ix_bank_accounts_tenant | ix_bank_accounts_tenant_id | Same |
| group_shareout_payouts | ix_group_shareout_payouts_run_id | ix_group_shareout_payouts_shareout_run_id | Same |

## Phantom KEEP-declare (7) - add Index() in model, no migration op

| Table | Index | Columns | Why KEEP |
|---|---|---|---|
| group_attendance | ix_group_attendance_meeting_id | (meeting_id) | FK to group_meetings; JOIN perf |
| group_fines_applied | ix_group_fines_applied_meeting_id | (meeting_id) | FK |
| group_meeting_entries | ix_group_meeting_entries_meeting_id | (meeting_id) | FK |
| group_meetings | ix_group_meetings_cycle_id | (cycle_id) | FK to group_cycles |
| group_positions | ix_group_positions_cycle_id | (cycle_id) | FK |
| sms_delivery_log | ix_sms_delivery_log_created_at | (created_at) | Time-series query pattern |
| sms_outbox | ix_sms_outbox_poller | (tenant_id, status, scheduled_for) | Poller query composite - load-bearing |

## Catches-up (3) - apply CREATE INDEX as-is

| Table | Index | Columns | Reason |
|---|---|---|---|
| loan_product_fees | ix_loan_product_fees_tenant_id | (tenant_id) | Model index=True; composite-only created in migration |
| loan_product_rates | ix_loan_product_rates_tenant_id | (tenant_id) | Same |
| loan_products | ix_loan_products_tenant_id | (tenant_id) | Same |

## Model changes (session 39) - 3 files, 7 Index() additions

- app/tenants/group/models.py: 5 Index() entries across GroupAttendance,
  GroupFineApplied, GroupMeetingEntry, GroupMeeting, GroupPosition
- app/tenants/notifications/models.py SmsDeliveryLog:
  Index("ix_sms_delivery_log_created_at", "created_at")
- app/tenants/notifications/models.py SmsOutbox:
  Index("ix_sms_outbox_poller", "tenant_id", "status", "scheduled_for")

No model changes: bank_accounts (already declares via index=True),
loan_product_* (already declares via index=True).

## Migration 0072 scope

File: migrations/versions/0072_audit_40d_idx_align.py
Revision: 0072_audit_40d_idx_align (24 chars, within VARCHAR(32) limit)
down_revision: 0071_audit_40c_drop_idx

Upgrade (6 ops):
  op.execute("ALTER INDEX ix_bank_accounts_gl RENAME TO ix_bank_accounts_gl_account_id")
  op.execute("ALTER INDEX ix_bank_accounts_tenant RENAME TO ix_bank_accounts_tenant_id")
  op.execute("ALTER INDEX ix_group_shareout_payouts_run_id RENAME TO ix_group_shareout_payouts_shareout_run_id")
  op.create_index("ix_loan_product_fees_tenant_id", "loan_product_fees", ["tenant_id"])
  op.create_index("ix_loan_product_rates_tenant_id", "loan_product_rates", ["tenant_id"])
  op.create_index("ix_loan_products_tenant_id", "loan_products", ["tenant_id"])

Downgrade: reverse (3 renames back + 3 drop_index).
ALTER INDEX RENAME is metadata-only; CREATE INDEX on tenant_id
acquires SHARE lock briefly. Production window: 22:00-06:00 EAT
or CONCURRENTLY (requires no active txn in session).

## Verification (session 39)

1. Model Index() additions applied; flask db migrate produces ZERO index drift
2. flask db upgrade 0071 -> 0072 clean; db current shows 0072
3. Rollback drill: downgrade 0071, upgrade 0072, clean roundtrip
4. pytest test_schema_matches_migrations passes (8/8 targeted)
5. Full suite 2600/4/0 (no code logic changed; [84] daytime ritual)

## Out of scope

C-risky [40c] scope CLOSED s37. [40b] CLOSED s35. This is the last
audit-40 item. Post-[40d] the entire [40] arc retires.
