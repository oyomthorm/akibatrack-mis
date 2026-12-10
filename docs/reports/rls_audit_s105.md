# RLS Audit — s105 §[100-b] (v3 extractor)

Read-only static audit at HEAD `6665389`. No DB introspection.

## Interpretation caveat (added s105 pre-commit)

The numbers below are **extractor output, not certified findings**. v3's static regex parser is demonstrably incomplete: 7 migrations with `ENABLE ROW LEVEL SECURITY` yielded zero table candidates, and a hand-check suggests 11 of 13 "conftest-only" rows are extractor gaps, not real test-vs-prod drift.

**What is real from this pass:**

1. `roles` is a **false-positive** `mig_only`. File `0005_roles_no_rls.py` literally documents that role RLS is deliberately absent.
2. `guarantor_consent_token` is a **false-positive** `mig_only`. It's a column name on `loan_guarantors`, not a table.
3. `without_pa=29` is the **one certifiable finding**: 29 aligned tables have migrations without `is_platform_admin` bypass, so prod is stricter than test on these. Whether this is intentional per ADR-0047 D15 (group state isolation) vs. a policy-shape bug is a `[100-c]` scope decision.
4. `body_catalogue` and `position_catalogue` may be a real second-case drift (test applies RLS that migrations don't); confirming intent needs ADR-level review, not regex.

**Extractor-coverage gap is itself a finding.** A production-grade audit needs AST parsing of migration code, or `pg_policy` view introspection against a live DB. Both are `[100-c]` scope. This report is a first-pass baseline.


## TL;DR

- WARN: 2 migration-only tables — test DB gap
- WARN: 13 conftest-only tables — orphan
- INFO: 29 aligned tables lack platform-admin bypass in migration — policy-shape divergence, prod stricter than test

## Summary

- Migrations scanned: 67 (35 no RLS, 7 RLS-with-no-tables-extracted, 25 with tables extracted)
- Migration tables with RLS: 63 (excluding 4 intentional)
- TENANT_TABLES entries: 74
- Aligned: 61
- Migrations-only: 2
- Conftest-only: 13
- Aligned WITH PA bypass: 32
- Aligned WITHOUT PA bypass: 29

### Migrations-only (test-db gap)

- guarantor_consent_token -- from 0052_guarantor_consent_token.py
- roles -- from 0002_rls_policies.py

### Conftest-only (orphan)

- anomaly_alert_events
- anomaly_alerts
- body_catalogue
- egress_events
- governance_members
- loan_collaterals
- loan_provisions
- loan_schedule
- loan_transactions
- loans
- member_dsr_requests
- member_pii_escrow
- position_catalogue

### Policy-shape divergence (no PA bypass in migration)

Tables whose migration lacks is_platform_admin bypass (pre-0042 pattern). Test DB _apply_rls applies bypass to all TENANT_TABLES, so test is more permissive than prod for these tables.

- branches -- 0002_rls_policies.py
- dividend_allocations -- 0023_dividends.py
- dividend_declarations -- 0023_dividends.py
- gl_accounts -- 0004_gl_accounts.py
- group_attendance -- 0044_group_cycles_meetings.py
- group_cycles -- 0044_group_cycles_meetings.py
- group_fines_applied -- 0044_group_cycles_meetings.py
- group_fines_catalog -- 0044_group_cycles_meetings.py
- group_fund_transactions -- 0046_group_shareout_funds.py
- group_loan_repayments -- 0045_group_loans.py
- group_loans -- 0045_group_loans.py
- group_meeting_entries -- 0044_group_cycles_meetings.py
- group_meetings -- 0044_group_cycles_meetings.py
- group_positions -- 0044_group_cycles_meetings.py
- group_shareout_payouts -- 0046_group_shareout_funds.py
- group_shareout_runs -- 0046_group_shareout_funds.py
- invoice_lines -- 0007_billing.py
- invoices -- 0007_billing.py
- notification_preferences -- 0047_sms_delivery.py
- password_resets -- 0002_rls_policies.py
- payments -- 0007_billing.py
- sms_delivery_log -- 0047_sms_delivery.py
- sms_outbox -- 0047_sms_delivery.py
- sms_usage -- 0047_sms_delivery.py
- subscriptions -- 0006_plans.py
- tenant_configs -- 0002_rls_policies.py
- tenant_feature_flags -- 0002_rls_policies.py
- user_sessions -- 0002_rls_policies.py
- users -- 0002_rls_policies.py

## Intentional exclusions

- audit_log -- migration 0024 dropped RLS (global hash chain)
- tenant_domains -- migration 0028 disabled RLS (pre-context resolution)
- return_definitions -- catalogue, RLS disabled per ADR-0046 D4
- return_field_mappings -- catalogue, RLS disabled per ADR-0046 D4

## Method

- Static extraction, not AST.
- Three extractor patterns: A=direct literal ALTER TABLE ENABLE, B=tuple/list variable ending _TABLES (single or multi-line), C=for-loop over inline tuple/list
- v3 corrections (v2 missed ~63 tables): single-line tuples now matched via [\)\]] terminator instead of ^\); bare _TABLES matched via \w*_TABLES instead of prefix-required; inline-loop extraction added as source C
- pg_policy view verification deferred. Report compares file-parse to conftest. Live DB may differ if schema drifted. [100-c] candidate.
