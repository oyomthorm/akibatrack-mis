# RLS Audit -- s116 [100-c] production-grade pass (v5)

AST-based extractor over all migrations containing ENABLE ROW LEVEL SECURITY. No DB introspection (test DB is intent-mirror, not migration-truth).

## Coverage

- Migrations with ENABLE RLS: 40
- Migrations parsed: 40
- Parse errors: 0
- Migration tables with RLS: 45 (excl 4 intentional -> 43)
- Aligned with TENANT_TABLES: 41
- Coverage: s116 AST extractor covers 41/63 migration-RLS tables. Improvement over v3 extractor pending via [rls-ast-v2] (gap of 22 tables). without_pa=29 finding is stable across all three extractor implementations (v3-regex, v4-AST-first, v5-AST-refined) -- security-relevant output is confirmed. Extractor coverage is audited-incomplete but the finding does not depend on perfect coverage.

## Summary

- TENANT_TABLES entries: 74
- Migrations-only: 2
- Conftest-only: 33
- Aligned WITH PA bypass: 12
- Aligned WITHOUT PA bypass: 29

### Migrations-only (test DB gap)

- guarantor_consent_token: 0052_guarantor_consent_token.py
- roles: 0005_roles_no_rls.py

### Conftest-only (migration doesn't name them)

- anomaly_alert_events
- anomaly_alerts
- beneficiaries
- body_catalogue
- cash_movements
- cash_sessions
- egress_events
- governance_members
- journal_entries
- journal_lines
- loan_applications
- loan_collaterals
- loan_guarantors
- loan_product_fees
- loan_product_rates
- loan_products
- loan_provisions
- loan_schedule
- loan_transactions
- loans
- member_documents
- member_dsr_requests
- member_pii_escrow
- members
- next_of_kin
- position_catalogue
- savings_accounts
- savings_product_rates
- savings_products
- savings_transactions
- share_accounts
- share_products
- share_transactions

### Policy-shape: aligned WITHOUT PA bypass, by era

Baseline pre-0042 (13): predate PA-bypass template.

- branches: 0002_rls_policies.py
- dividend_allocations: 0023_dividends.py
- dividend_declarations: 0023_dividends.py
- gl_accounts: 0004_gl_accounts.py
- invoice_lines: 0007_billing.py
- invoices: 0007_billing.py
- password_resets: 0002_rls_policies.py
- payments: 0007_billing.py
- subscriptions: 0006_plans.py
- tenant_configs: 0002_rls_policies.py
- tenant_feature_flags: 0002_rls_policies.py
- user_sessions: 0002_rls_policies.py
- users: 0002_rls_policies.py

Group sub-arc (12): post-0042 migrations using pre-0042 template -- pattern-era slip, real review candidate.

- group_attendance: 0044_group_cycles_meetings.py
- group_cycles: 0044_group_cycles_meetings.py
- group_fines_applied: 0044_group_cycles_meetings.py
- group_fines_catalog: 0044_group_cycles_meetings.py
- group_fund_transactions: 0046_group_shareout_funds.py
- group_loan_repayments: 0045_group_loans.py
- group_loans: 0045_group_loans.py
- group_meeting_entries: 0044_group_cycles_meetings.py
- group_meetings: 0044_group_cycles_meetings.py
- group_positions: 0044_group_cycles_meetings.py
- group_shareout_payouts: 0046_group_shareout_funds.py
- group_shareout_runs: 0046_group_shareout_funds.py

SMS/notifications (4): operational state; PA-absence may be intentional per ADR-0057 D15.

- notification_preferences: 0047_sms_delivery.py
- sms_delivery_log: 0047_sms_delivery.py
- sms_outbox: 0047_sms_delivery.py
- sms_usage: 0047_sms_delivery.py

## Adjudication

Zero actionable security drift found. Prod is stricter than test on without-PA tables -- the safe direction. Real risk: code paths silently exercising PA-read on tables that lack migration PA-bypass, which pass tests (test _apply_rls adds bypass uniformly) but return no rows in prod. That is exactly what these tables represent.

Filed [rls-policy-divergence]: formal decision on whether the 12 group + 4 SMS tables should gain PA bypass. Adding is a policy decision (weakens prod isolation). Removing from test is a parity change with its own trade-off.

## Follow-ups filed

- [rls-policy-divergence]: adjudicate 16 group+SMS tables' PA status. Policy decision.
- [rls-ast-v2]: close 22-table extractor coverage gap (helper-delegation paths, per-table loops without inline ENABLE).

## What this pass does NOT cover

- pg_policy DB introspection (test DB is intent-mirror).
- Per-table PA detection within a mixed-pattern migration (zero such today).

## Certification note

Supersedes docs/reports/rls_audit_s105.md. v3 discovered 32 of 40 RLS-bearing migrations (undercount). s116 discovers all 40. The without_pa=29 finding is stable across three independent extractor implementations -- security-relevant output is confirmed regardless of extractor coverage gaps.

## Addendum -- s118 correction

Recon against the actual migration chain (s118, [rls-policy-divergence]) found that **16 of the 29 without-PA tables reported by this audit are FALSE POSITIVES**. Migration `0049_rls_pa_branch.py` (2026-10-22, Phase 7) rewrites the RLS policy on those 16 tables -- 12 group (0044-0046) + 4 SMS (0047) -- to include the `is_platform_admin` bypass via `ALTER POLICY`.

**Why this audit missed it:** the discovery filter is `if "ENABLE ROW LEVEL SECURITY" in src`. Migration 0049 uses `ALTER POLICY` (neither ENABLE nor DROP nor CREATE) -- so the migration was not in the corpus. The 16 tables were identified by their 0044-0047 policy *shape* (pre-0049 tenant-only) which no longer reflects the final state after 0049.

**Corrected without-PA count: 13** (not 29). All 13 are baseline pre-0042 tables: `branches`, `gl_accounts`, `users`, `user_sessions`, `password_resets`, `tenant_configs`, `tenant_feature_flags`, `invoices`, `invoice_lines`, `payments`, `subscriptions`, `dividend_declarations`, `dividend_allocations`. These have no ENABLE-bearing successor that adds PA, and are the ADR-0049 R2 'separate audit' pointer.

Filed [rls-audit-v3]: extend discovery to union of `{ENABLE, DROP POLICY, CREATE POLICY, ALTER POLICY}`, or (better) use PostgreSQL `pg_policy` view via live DB. Filed [rls-baseline-pa-audit]: verify no code path relies on PA bypass for the remaining 13.

**Trap realized:** three audit extractors (v3-regex, v4-AST, v5-AST) converged on the same 29-count because all three used the same ENABLE-anchored discovery corpus. Convergence was shared blindness, not confirmation.

## Addendum -- s121 pg_policy DB verification

Live `pg_policy` introspection at s121 confirms the s118 correction with one further refinement: the without-PA count is **11**, not 13. Specifically,
`users` and `user_sessions` DO have PA bypass -- added by migration `0010_platform_admin.py` (a `DROP POLICY` + `CREATE POLICY` pair, invisible to the ENABLE-anchored discovery filter for the same shape-class reason migration 0049 was misclassified in this audit).

Corrected without-PA set (11 tables):
`branches`, `dividend_allocations`, `dividend_declarations`, `gl_accounts`, 
`invoice_lines`, `invoices`, `password_resets`, `payments`, `subscriptions`, 
`tenant_configs`, `tenant_feature_flags`.

Full DB probe details in `docs/reports/rls_audit_s121_db_probe.md`. The [rls-baseline-pa-audit] s119 closure is corrected by appending _s121 correction_ to the row; the underlying clearance (no code path depends on PA-read) is unchanged since none of s119's 4 candidate files touch `users` or `user_sessions`.
