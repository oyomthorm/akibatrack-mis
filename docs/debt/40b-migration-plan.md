# [40b] TIMESTAMP -> DateTime(timezone=True) migration plan

Filed: 2026-11-13 session 34 (recon). Execution: session 35+.

## Scope

32 columns across 16 tables (verified from raw autogenerate at
docs/audits/audit_40_migration_raw_2026-11-07.py). All columns are
created_at/updated_at, NOT NULL, default now(), model declares
DateTime(timezone=True), schema has naive TIMESTAMP().

Tables (16): group_attendance, group_cycles, group_fines_applied,
group_fines_catalog, group_fund_transactions, group_loan_repayments,
group_loans, group_meeting_entries, group_meetings, group_positions,
group_shareout_payouts, group_shareout_runs, notification_preferences,
sms_delivery_log, sms_outbox, sms_usage.

Count note: session-21 audit estimated "~30"; recon is exact 32.

## Current state

- Models declare DateTime(timezone=True) on all 32 columns
- Migrations 0001..0068 created them as postgresql.TIMESTAMP()
- Migration 0068 added query-level AT TIME ZONE wrappers as stopgap;
  column types unchanged
- Stored data timezone NOT documented. Data audit is mandatory.

## Pre-execution data audit (session 35, FIRST step)

Per table: SELECT MIN(c), MAX(c), COUNT(*),
  COUNT(*) FILTER (WHERE c > (now() AT TIME ZONE 'UTC')) FROM t;

Cross-check MIN/MAX against known-UTC anchor (audit_log.created_at).

Decision gate:
- All UTC: use USING c AT TIME ZONE 'UTC'
- All local: use USING c AT TIME ZONE 'Africa/Kampala'
- Mixed: file [40b-data]; do NOT migrate until data clean

## Upgrade SQL pattern

Per-table multi-action ALTER (1 lock/table, 16 statements):

    ALTER TABLE group_attendance
      ALTER COLUMN created_at DROP DEFAULT,
      ALTER COLUMN created_at TYPE TIMESTAMPTZ
        USING created_at AT TIME ZONE 'UTC',
      ALTER COLUMN created_at SET DEFAULT now(),
      ... (same pattern for updated_at)

Repeat for 15 more tables. File: 0070_alter_40b_timestamp_to_tz.py
(down_revision = '0069_audit_40_closeout').

## Rollback

TIMESTAMPTZ -> TIMESTAMP USING c AT TIME ZONE 'UTC'.
Roundtrip-safe when data is UTC. Uses raw op.execute SQL.

## Verification (session 35)

1. flask db upgrade 0069 -> 0070 succeeds
2. pytest test_schema_matches_migrations.py passes
3. flask db migrate -m check -> no B-category drift
4. Data spot-check 5 rows/table: UTC instant preserved
5. Full suite 2600/4/0 (no new tests unless added)
6. Rollback drill in dev: db downgrade -1 then db upgrade

## Production

ALTER COLUMN TYPE = ACCESS EXCLUSIVE + O(n) rewrite. Pilot SACCO:
backup, 22:00-06:00 EAT window, apply, verify 32 columns.

## Out of scope

[40c] C-risky indexes; A/C-safe/D/E already in 0069; behavior-level
query wrapping from 0068 unchanged.
