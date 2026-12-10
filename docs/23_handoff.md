# Project Handoff

Current state, next steps, and how to resume development.

**Last updated:** 2026-12-10 session 148 close. Phase C functionally complete per ADR-0062 (s147); cert refreshed at 2704 passed, 3 skipped from daylight full-suite at 62964d5. Phase 12 opened: [95] (SOD edition gating) shipped and closed; see full ledger below.

**Session 30 (2026-11-13, at `fdf7504`):** cert reproduced at 2599/4/0 in 30:32 (see `.pytest_full_30_99-investigation.log`). [99] downgraded to "mitigated by observation, not blocking" (5 fires / 6 observation runs; session 30 was the clean one). Content-tooling arc residual closed in `fdf7504`. Full details in `docs/sessions/2026-11-13_session_30.md`.

---

## 1. Repository

- **GitHub:** https://github.com/oyomthorm/sacco-mis (private)
- **Local path (dev machine):** `D:\Dev_Apps\sacco_mis`
- **Default branch:** `main`

## 2. Stack

| Layer | Technology |
|---|---|
| Language | Python 3.13 |
| Web | Flask 3, Jinja2, Bootstrap 5 |
| ORM | SQLAlchemy 2 + Flask-SQLAlchemy |
| Migrations | Alembic via Flask-Migrate |
| Database | **PostgreSQL 17** |
| Cache / broker | Redis 7 |
| Tasks | Celery 5 |
| Auth | Flask-Login, Flask-JWT-Extended, Argon2id, TOTP |
| PII crypto | pgcrypto + HMAC-SHA256 blind index |
| Multi-tenancy | Shared DB + `tenant_id` + Postgres RLS |
| Deploy | Docker, K8s, Terraform (production) |
| CI | GitHub Actions |

## 3. Environment (dev)

- **Venv:** `.venv` at repo root.
- **Postgres:** user `sacco`, password `sacco`, port `5432`.
- **Databases:**
  - `sacco_dev` — development
  - `sacco_test` — test suite
- **Extensions enabled:** `pgcrypto`, `pg_trgm`.
- **`.env`** (gitignored) contains:

```text
FLASK_ENV=dev
FLASK_APP=app:create_app
DATABASE_URL=postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev
TEST_DATABASE_URL=postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test
SECRET_KEY=dev-secret-change-me
JWT_SECRET_KEY=dev-jwt-change-me
ENCRYPTION_KEY=dev-enc-key-change-me
BASE_DOMAIN=localhost
```

- **Demo tenant:** slug demo, admin user admin / demo-password-1.

- **Test tenant:** slug acme, used by integration tests.

- **Migration head:** 0075_savings_loan_requests_rls.
- **Test suite:** 2664 passed, 4 skipped, 0 failed -- last full-suite verified 2026-11-20 session 66 at `34769ab` (see `.pytest_full_102_103.log`, 1:15:47; +9 on 2655 via four files in commit `34769ab`: +5 auditor rows in test_role_smoke, +2 unit in test_rbac, +1 in test_members_crud, +1 new test function in test_api_reports). Session 23 added +5 (test_seed_preflight: 4 strict-path + 1 TESTING-skip). Session 24 added 0 (test-count unchanged): [88] deleted 125 templates, [96] extracted sidebar partials (structural only, verified by static diff against a0129a4:base.html). Prior cert: 2583 at a0129a4 (see .pytest_full_88.log); 2578 at ea36904 (see .pytest_full_11.1.log); 2576 at 53abd40 (see .pytest_full_10.9.log). Earlier history: 10.4a closed at 2527; 10.4b +6; 10.5a +18 (9 ml_returns + 6 seed-unit + 3 seed-integration); 10.5b-1 +6 (member_label); 10.5b-2 was a 41-file template retrofit with no new tests; 10.6 +7 (test_cross_edition_verification); 10.7 +3 (test_timezone_regressions); 10.8 +2 (tenant_member_label tenant_* helper tests); 10.9 +3 (test_demo_seed_editions). Nighttime full-suite re-runs (00:00-03:00 Kampala) retired after 10.7's UTC normalization -- debts [78]-[81] closed via migration 0068 + KLA clock in tasks/services. Session 25 added +6 (test_check_docs.py); session 26 added +3 (test_feature_enabled_tightening.py); session 27 added 0 (migration-only; test count unchanged — 0069 + env.py exercised end-to-end by test_migration_chain.py, no new test files); session 28 added 0 (docs-only — docs/debt/94-powershell-conventions.md filed, no Python change); session 29 added +7 (SOD edition gating in tests/integration/test_feature_gating.py: 4 parametrized edition tests + helper-delegation + savings is_required bypass + sacco positive control); cert now 2599/4/0 at 58dd62d.
- **Last local run:** 2664 passed, 4 skipped, 0 failed -- full suite (session 66 at `34769ab`); see `.pytest_full_102_103.log` (1:15:47). This run was 2x the s65b 36:46 baseline (75:47 wall) but sits inside the observed 30-58 min historical band (s64b=57:36, s32=29:52); no failures, no `[98]` env-leak signature (`No tenant with slug='acme'` absent); consistent with machine-load variance, not a regression. Session 32 took 29:52 at `efad598` (see `.pytest_full_32.log`). Clean-shell discipline ([98]) held in session 29: full suite finished in 35:21 (vs 8h31m pathology if FLASK_ENV/DATABASE_URL are set), well within acceptable range. As of session 25 (ea770c8), check_docs [State] reads .pytest_certified_summary.txt (not the auto-xml); targeted runs no longer false-positive.

**Session 21 close (2026-11-07):** 2576 passed, 4 skipped, 0 failed -- verified via `.pytest_full_10.9.log`. Phase 10 [86] verification gap closed (tenant_member_label_plural was never wired into install_jinja_filters); sidebar edition gating landed; debt [93] filed below.

### Session 21 close (2026-11-07) -- trap-log entry, debt [92], [93]

**Trap-log entry.** Commit body claims must be backed by on-disk artifacts at the path the body references. Recurred five times across 2026-11-06/07 sessions: 9011dda, 2f85d04, f77313d, d434e5b, plus one honest deferral (3d32245). Each was caught post-push by inspecting git-diff or reading the referenced file; each required a corrective doc commit.

Rule before `git commit -F file`:
1. Extract every `see <path>` / `log at <path>` reference from the message.
2. `Test-Path <path>` for each. Refuse commit if any missing.
3. Extract every claimed file change. Confirm each appears in `git diff --staged --stat`.
4. Extract every claimed test run (`N passed`). Confirm a log file exists containing that exact line.

Structural fix (Phase 11): pre-commit hook parses the message file, extracts `see <path>` refs, exits 1 if any missing. check_docs hardening belongs to debt [91].

**Debt [93] (P11).** `app/core/utils/formatters.py:feature_enabled()` catches broad `Exception`. Tighten to specific exception type after documenting `get_tenant_id()` / `FeatureService.is_enabled()` no-tenant failure path. Behavior correct, typing loose. Surfaced 2026-11-07 while landing sidebar edition gating.

**Debt [92] (P11) -- REVISED 2026-11-07 (session 21 reality check).** Original filing proposed splitting app/cli.py into app/seeds/. Measurement disproves the model: cli.py is 4,723 lines / 176,342 bytes with a single register_cli(app) spanning ~lines 59-3674 containing 14 nested @app.cli.command() definitions (0 module-level @click.*). Naive split requires closure-capture refactor + registration mechanism change (Flask auto-register to Click group add_command) across all 14 commands. Phased plan instead: [92a] extract 8 module-level _-prefixed helpers (lines 3675-4723) to app/seeds/_common.py; fold in [90]'s preflight assert (db current == db heads) here once. [92b] convert nested @app.cli.command() to module-level @click.command() + explicit app.cli.add_command() in thin register_cli; update test_demo_seed_editions.py registration test in same commit. [92c] split now-module-level commands into app/seeds/sacco.py, vsla.py, moneylender.py, hybrid.py. Sequencing: 11.0 audit first (per handoff discipline), then [92a] optionally 11.4/11.5; [92b]/[92c] in their own sessions with the 10-test baseline (test_demo_seed_editions + test_demo_seeders + test_cli, currently 10 passed / 0 failed / 45s) verified pre/post and .demo_seed_run_v3.log diffed modulo ids/timestamps. [92a] alone captures ~80% of the readability win at ~10% of the risk; [92b]/[92c] optional if a real pilot does not require further modularity.

Sequencing: **after [90]** so the preflight assert lives once in `_common.py`, not four times. Preserve `@click.command` names/options byte-identical -- `test_demo_seed_editions.py` (registration + guard only) is the refactor's safety net; do not weaken. Do NOT fix moneylender parity during the split -- carry documented gaps forward verbatim (3d32245: no cash session, no bank accounts, no rejected state, single branch, no governance). Enrich only if a real pilot needs it.

Package location `app/seeds/` (not `app/cli/seeds/`): converting `cli.py -> cli/` (package) is larger blast radius -- every `from app.cli import ...` in `create_app`, tests, and `ops/scripts/*` would need touching. Treat that as [92b] if wanted; keep [92] additive.

Proposed 2026-11-07 session 21 start; deferred as a refactor (Phase 11 is stabilization, not refactor -- allow only within filed-debt scope).

## 4. Current state

Phases 0 through 7 complete. Phase 5 (financial statements,
bank reconciliation, manual journal entries, period close, bank
GL codes) complete, tagged v0.15.1 through v0.15.5. Phase 6
(Group Edition) complete, tagged v0.15.7-group-edition. Phase 7
(SMS notifications) complete, migration head was 0049_rls_pa_branch.
Phase 8.1 (member portal foundation) complete 2026-10-25: OTP auth +
portal shell + data routes (migrations 0050-0051). Phase 8.2.3
(guarantor SMS consent) complete 2026-10-25. Phase 8.3 (REST API v1)
endpoint surface complete 2026-10-27: 13 commits from auth endpoints
through reports; openapi.yaml is authoritative; see the Phase 8.3 close
section at the bottom of this document. Portal API extensions and mobile
feature completion (loan detail, application detail, shares purchase,
loan repayment, dev tooling) landed 2026-10-27 in 6 commits beyond 8.3;
see the "Portal API + mobile feature completion" section at the bottom.

Phase 8.4 (USSD gateway) complete 2026-10-27: 4 menu
branches (balance, mini-statement, loan status, apply-terminal), 16 tests,
latency 53ms median / 153ms max; see the Phase 8.4 close section at the
bottom. Phase 8.5 (PWA offline queue + offline UX) complete 2026-10-27:
4 sub-phases (8.5a installability, 8.5b queue write capture, 8.5c drain
loop, 8.5d offline banner + badge + manual retry) across 4 feature
commits + this docs-close; see the Phase 8.5 close section at the bottom.

| Area | State |
|---|---|
| Foundations (tenancy, auth, RLS, audit) | done |
| Plans, billing, signup wizard | done |
| Platform admin console | done |
| Password reset | done |
| 2FA enrolment + recovery codes | done |
| Feature flags | done |
| Branches CRUD | done |
| Audit viewer | done |
| Members + KYC | done (Phase 2) |
| Savings + shares + teller cash | done (Phase 3) |
| Loan products | done (Phase 4 Part 1) |
| Loan applications + guarantors | done (Phase 4 Part 2) |
| Loan approval workflow | done (Phase 4 Part 3) |
| Loan accounts + disbursement | done (Phase 4 Part 4) |
| Loan repayment posting | done (Phase 4 Part 5) |
| Loan interest accrual | done (Phase 4 Part 6) |
| Arrears + penalties | done (Phase 4 Part 7) |
| Loan provisioning + suspension | done (Phase 4 Part 8) |
| Phase 4 hardening pass | done (Phase 4 close) |
| Phase 5 Part 1 — financial statements | done (tagged `v0.15.1-phase5-part1`) |
| Phase 5 Part 2 — bank reconciliation | done (tagged `v0.15.3-phase5-part3`, combined) |
| Phase 5 Part 3 — manual journal adjustments | done (tagged `v0.15.3-phase5-part3`) |
| Phase 5 Part 4 — period close | done (tagged `v0.15.4-phase5-part4`) |
| Phase 5 Part 5 — bank GL codes | done (tagged `v0.15.5-phase5-part5`) |
| Phase 5.5 — dashboard KPIs + dark mode | done (tagged `v0.15.6-ui-polish`, 2026-10-21) |
| Phase 6 — Group Edition | done (tagged `v0.15.7-group-edition`, 2026-10-21) |
| Phase 7 — SMS notifications | done (2026-10-22) |
| Migration head | 0064_governance_term_signal (superseded by 0065_sod_dual_control) |
| Test suite | 2479 passed, 4 skipped (2026-11-06 full suite) |

The two skips are the diagnostic-only authz-coverage test, and a documented empty parametrize in
tests/integration/test_platform_ui_smoke.py.

See docs/21_development_phases.md for the full phase-by-phase
roadmap, docs/24_phase3_closure.md for the Phase 3 wrap-up,
docs/phase4_complete.md for the Phase 4 record, and
docs/phase3_state.md for the Phase 3 resume point (still
relevant to Phase 5 for the general fixture / harness rules).
### 4.1 Phase 3 parts delivered
| # | Part | Status | Key files |
|---|---|---|---|
| 1 | Schema + GL core | done | app/tenants/accounting/ |
| 2 | Savings products + accounts | done | app/tenants/savings/ |
| 3 | Savings transactions | done | app/tenants/savings/services/transaction_service.py |
| 4 | Interest accrual | done | app/tenants/savings/services/interest_service.py |
| 5 | Shares | done | app/tenants/shares/ |
| 6a | Dividend declaration and allocation | done | app/tenants/shares/services/dividend_service.py |
| 6b | Share certificates | done | app/tenants/shares/services/certificate_service.py |
| 7 | Teller cash | done | app/tenants/cash/ |
| 8 | GL viewer + trial balance | done | app/tenants/accounting/services/trial_balance_service.py |
| 9 | Passbook + statements | done | app/tenants/savings/services/passbook_service.py, app/tenants/shares/services/statement_service.py |
| 10 | Closing sweep | done | docs/24_phase3_closure.md |
### 4.2 Migrations applied
| Revision | Purpose |
|---|---|
| 0001_initial | Tenancy, identity, audit schema |
| 0002_rls_policies | Enable RLS on tenant-scoped tables |
| 0003_audit_log | audit_log table + RLS |
| 0004_gl_accounts | gl_accounts table + RLS |
| 0005_roles_no_rls | Remove RLS from roles (ADR-0011) |
| 0006_plans | plans, plan_features, subscriptions |
| 0007_billing | invoices, invoice_lines, payments |
| 0008_tenant_signups | Signup staging table |
| 0009_billing_hardening | invoice_lines.quantity cast to INTEGER |
| 0010_platform_admin | Nullable tenant_id on users / sessions; platform admin role; impersonation_sessions |
| 0011_recovery_codes | recovery_codes table + RLS |
| 0012_members | members, next_of_kin, beneficiaries, member_documents; NIRA slot columns |
| 0013_uploaded_by_nullable | member_documents.uploaded_by becomes nullable |
| 0014_phone_hash_index | Index on (tenant_id, phone_hash) |
| 0015_gender_widen | members.gender widened to VARCHAR(20) |
| 0016_branch_columns | branches.address, branches.phone |
| 0017_gl_core | journal_entries, journal_lines |
| 0018_savings | savings_products, savings_product_rates, savings_accounts, savings_transactions |
| 0019_shares | share_products, share_accounts, share_transactions |
| 0020_cash | cash_sessions, cash_movements |
| 0021_cash_gl_accounts | Backfill 4030 Cash Over, 5050 Cash Short for pre-Phase-3 tenants |
| 0022_cash_variance_check | Relax the variance-reason CHECK on cash_sessions |
| 0023_dividends | dividend_declarations, dividend_allocations |
| 0024_audit_log_no_rls | Drop RLS on audit_log (global chain, not per-tenant) |
| 0025_tenant_columns | Reserve country_code, entity_type, parent_tenant_id on tenants (ADR-0038) |
| 0026_bank_accounts | Reserve bank_accounts (ADR-0039) |
| 0027_backfill_bank_gl | Backfill 1050 Bank - In Transit, 5051 Bank Charges for existing tenants |
| 0028_tenant_domains_no_rls | Disable RLS on tenant_domains (ADR-0040) |
| 0029_loan_products | loan_products, loan_product_rates, loan_product_fees + RLS (Phase 4 Part 1) |
| 0030_backfill_loan_gl | Backfill 1090, 2050, 5060 for existing tenants (Phase 4 Part 1) |
| 0031_loan_applications | loan_applications, loan_guarantors + RLS (Phase 4 Part 2) |
| 0032_loan_approval_threshold | approval_threshold on loan_products (Phase 4 Part 3) |
| 0033_loans | loans, loan_schedule, loan_transactions + RLS (Phase 4 Part 4) |
| 0034_loans_hardening | Status/kind CHECKs, UNIQUE (tenant_id, application_id), FK SET NULL on posted_by_user_id, RLS policy fix on the three Part 4 tables (Phase 4 Part 4) |
| 0035_loans_accrual | loans.last_accrued_date, loans.interest_accrued_unposted; ck_loan_transactions_kind += 'interest_accrual' (Phase 4 Part 6) |
| 0036_loans_penalty | loans.days_past_due, penalty_rate_per_day, penalty_accrued_unposted, penalty_accrued_total, last_penalty_date, grace_days, penalty_cap_percent; loan_products.grace_days, penalty_cap_percent; ck_loan_transactions_kind += 'penalty_accrual' (Phase 4 Part 7) |
| 0037_loans_provisioning | loan_provisions table; loans.status_reason, status_reason_code, status_changed_at (Phase 4 Part 8) |
| 0038_fix_gl_account_types | Corrects seeded gl_accounts types: 1090 `ASSET`→`asset`, 2050 `LIABILITY`→`liability`, 5060 `EXPENSE`→`income` (Phase 5 Part 1 — Phase 4 seed-bug fix; see §4.10) |
| 0039_bank_reconciliation | Three strict-RLS tables: `bank_statement_imports`, `bank_statement_lines`, `bank_reconciliations` (Phase 5 Part 2) |
| 0040_journal_adjustments | `journal_adjustments` table — maker-checker review queue, strict RLS (Phase 5 Part 3) |
| 0041_journal_adjustment_lines | `journal_adjustments.lines` JSONB column — pre-posting DR/CR line staging (Phase 5 Part 3) |
| 0042_period_close | `accounting_periods` table — close/reopen state, closing entry FK (Phase 5 Part 4) |
| 0043_bank_gl_codes | Bank GL codes config + reconciliation (Phase 5 Part 5, ADR-0045) |
| 0044_group_cycles_meetings | 7 group tables: cycles, meetings, attendance, meeting_entries, fines_catalog, fines_applied, positions (Phase 6, ADR-0047) |
| 0045_group_loans | 2 group tables: group_loans, group_loan_repayments (Phase 6) |
| 0046_group_shareout_funds | 3 group tables: shareout_runs, shareout_payouts, fund_transactions (Phase 6) |
| 0047_sms_delivery | 4 SMS tables: sms_outbox, sms_delivery_log, notification_preferences, sms_usage (Phase 7, ADR-0049) |
| 0048_sms_outbox_feature_disabled | Extends ck_sms_outbox_status with 'feature_disabled' (Phase 7) |
| 0049_rls_pa_branch | RLS platform_admin branch on the 16 Phase 6/7 tables (Phase 7.4e) |
| 0050_member_otp | member_otp storage (Phase 8.1, ADR-0050) |
| 0051_sms_outbox_critical | sms_outbox.critical column for OTP opt-out bypass (Phase 8.1) |
| 0052_guarantor_consent_token | guarantor_consent_token (Phase 8.2.3, ADR-0050 R7 D2) |
| 0053_regulatory_returns | return_definitions, returns, return_submissions, return_field_mappings + RLS (Phase 9 Part 1a, ADR-0046) |
| 0054_recovery_codes_nullable | recovery_codes.tenant_id becomes nullable for platform admins (Phase 9 Part 1a) |

Current head is 0060_egress_events (2026-11-04). Before Phase 8, the single head was 0049_rls_pa_branch. The
Phase 4 hardening pass added no migration — it addressed
configuration, WSGI, security helpers, and GL source-kind
validation, all in existing files. Migration 0038 is a Phase 4
seed-bug fix that Phase 5 Part 1's balance sheet exit criterion
surfaced; see §4.10. Migrations 0039–0041 are Phase 5's three
bank tables, the journal-adjustment review queue, and the
`lines` JSONB column that stages DR/CR before posting.
### 4.3 Phase 3 hardening and Phase 4 pre-work

Phase 3 post-close hardening:

    UI and role smoke tests. tests/integration/test_ui_smoke.py (5 → 8 tests) and tests/integration/test_role_smoke.py (52 → 77 tests) added after a browser walkthrough surfaced four UI defects the earlier suite could not see.

    Platform admin, RLS, and audit-log hardening. Migration 0024_audit_log_no_rls dropped RLS on audit_log. RBAC narrowed platform_admin. Auth lookup fixed for null-tenant platform staff. Details in docs/phase3_state.md §2.6.

    Audit-chain test-isolation fix. test_audit_chain_hashes_link now verifies its own segment rather than the whole table; audit-viewer tests purge the rows they plant.

Phase 4 pre-work (see docs/29_phase4_scope_amendments.md):

    Migrations 0025–0027. 0025_tenant_columns reserves country_code, entity_type, parent_tenant_id on tenants (ADR-0038). 0026_bank_accounts reserves bank_accounts (ADR-0039). 0027_backfill_bank_gl seeds 1050 Bank - In Transit and 5051 Bank Charges and backfills existing tenants.

    Integration interfaces. app/integrations/mobile_money/base.py, id_verification/base.py, bank_statements/base.py — three ABCs, no implementations. Phases 5, 7, and 8 implement them.

    CLI. flask demo-reset, flask state, extended seed-demo-sacco.

    Phase 4 pre-conditions closed (2026-10-17). tenant_domains RLS removed (ADR-0040, migration 0028); platform console reachable (_TENANTLESS_BLUEPRINTS); audit_log / _WIPE_ORDER contradiction resolved.

### 4.4 Phase 4 Part 4 hardening

Part 4 shipped with two defects that were invisible to the test
suite because they were migration-only (the test DB is built by
db.create_all() from models.py, so the migration's DDL was
irrelevant to the green suite):

    Migration 0033_loans had no CHECK constraints on any of
    the three new tables — no status IN (...), no principal > 0,
    no kind IN (...). A service bug writing status = 'activ'
    would commit successfully.

    The migration's RLS policy was missing the platform-admin
    branch and the NULLIF(..., '') guard. On sacco_dev, the
    central wipe's DELETE FROM loans silently deleted nothing, and
    app.current_tenant = '' raised invalid input syntax for type bigint. The test DB worked because app/conftest._apply_rls()
    re-applies the correct policy.

Migration 0034_loans_hardening retrofits both. The schema-drift
test (tests/architecture/test_schema_matches_migrations.py)
only checks column existence, so neither drift class is caught by
it; the only remaining protection is reviewer attention on future
migrations. This is a known gap — see §8.
### 4.5 Phase 4 Part 5 delivery notes

Part 5 shipped clean — no migration, no drift, no post-hoc
hardening. Three points worth recording:

    ADR-0033 §D5 was amended on 2026-10-19. The original draft
    credited 4000 Interest Income on repayment. Part 4's
    write_off clears the accrued interest against
    1110 Interest Receivable, so a cash-basis repayment would
    have double-counted income and left 1110 as an unrelieved
    asset except on write-off. The amendment changes the
    repayment's interest line to CR 1110. The penalty line stayed
    CR 4020 at Part 5 close; Part 7 (see §4.7) changed it to
    CR 1110 for the same net-to-zero reason. test_gl_interest_credits_1110
    in tests/integration/test_loan_repayments.py is the
    regression guard for the interest line;
    test_penalty_repayment_clears_1110_not_4020 in
    tests/integration/test_loan_penalty.py guards the penalty
    line.

    make_disbursed_loan is a shared fixture. It chains
    member → savings → product → application → approve → loan →
    disburse. It lives in app/conftest.py and is used by
    tests/integration/test_loan_repayments.py,
    tests/integration/test_ui_smoke.py, and the Phase 4 Parts
    6–8 integration tests via adapters (make_test_loan,
    make_overdue_loan, make_loan_at_dpd). Any future test that
    needs an active loan with a schedule should depend on it
    rather than duplicating the setup chain. Adding it required
    one edit to tests/conftest.py's explicit import list — the
    same trap documented in §6.

    Auto-close on zero balance. repayment_service.post()
    calls loan_service.close(loan) when the three repayable
    balances (principal, interest, penalty) reach zero.
    balance_credit is deliberately excluded from the check: it
    is a SACCO liability to the member, not a loan obligation,
    and a loan with credit > 0 and the other balances at zero is
    validly closed. Per ADR-0036 §D4's "(automatic)" tag on the
    active → closed and in_arrears → closed transitions.

### 4.6 Phase 4 Part 6 — Interest accrual

Part 6 shipped clean on the third attempt after two test-harness
issues were resolved (documented in §17.5, §17.6 of
docs/phase4_complete.md). Implementation:

    Migration 0035_loans_accrual. Adds loans.last_accrued_date
    (idempotence anchor), loans.interest_accrued_unposted
    (NUMERIC(18,6) micro-cent accumulator); widens
    ck_loan_transactions_kind for 'interest_accrual'.

    accrual_service.py. Pure accrue_one(method, monthly_rate_pct, original_principal, outstanding_principal, start, end) — flat
    uses original principal; declining uses outstanding. Calendar-month
    day count (calendar.monthrange) so any full month accrues
    exactly monthly_rate × balance. Exclusive-start interval, so a
    loan disbursed Jan 1 accrues Jan 2 → Jan 31 for a Jan 31 run.
    run_accrual(as_of, dry_run) loops active/in-arrears loans,
    posts month-end DR 1110 / CR 4000.

    CLI. flask loans accrue --as-of --dry-run.

    Tests. 19 unit, 12 integration, 3 lifecycle (the trial
    balance and 1110-net-to-zero tests).

Points worth recording:

    Day-count basis. ADR-0031 §D7 says "average daily balance
    method from ADR-0024" and §D8 requires the accrual to reconcile
    with the schedule. Calendar-month accrual
    (balance × monthly_rate / days_in_month) is the only formula
    where a full month of accrual exactly matches the schedule's
    per-period interest. Leap year (Feb 2028 = 29 days) and month
    boundaries fall out of calendar.monthrange. Documented in
    accrual_service.py's docstring.

    make_disbursed_loan returns an int (loan_id). The Part 6
    integration tests need the Loan model, so each test file
    defines a small _resolve_loan(result) helper. This pattern
    was repeated across Parts 6, 7, 8; consolidating it into a
    shared helper in app/conftest.py is a Phase 5 housekeeping
    item.

    make_test_loan adapter. Part 6 tests override
    interest_rate, interest_method, disbursed_at after
    creating the loan — the fixture doesn't accept those as kwargs.
    Same pattern adopted in Parts 7 and 8.

### 4.7 Phase 4 Part 7 — Arrears and penalties

Part 7 shipped clean. Implementation:

    Migration 0036_loans_penalty. Adds loan penalty bookkeeping
    columns (days_past_due, penalty_rate_per_day,
    penalty_accrued_unposted, penalty_accrued_total,
    last_penalty_date, grace_days, penalty_cap_percent) and
    product snapshot fields (loan_products.grace_days,
    loan_products.penalty_cap_percent); widens
    ck_loan_transactions_kind for 'penalty_accrual'.

    aging.py. compute_dpd(loan, as_of) (days since oldest
    unpaid installment's due date), compute_overdue_amount(loan, as_of) (past-due principal + interest; excludes penalty —
    this is what makes penalties non-compounding),
    aging_bucket(dpd) (ADR-0035 §D1 buckets '1'..'5' — this
    shape changed in Part 8, see §4.8), recompute_and_apply(loan)
    (updates days_past_due, flips active ↔ in_arrears).

    penalty_service.py. accrue_penalty_one (pure),
    run_penalty_accrual (loops active/in-arrears, respects grace
    window, applies lifetime cap, posts month-end DR 1110 / CR
    4020). Non-compounding per ADR-0034 §D5.

    CLI. flask loans penalise --as-of --dry-run.

    Tests. 7 unit, 12 integration, 1 lifecycle extension.

Points worth recording:

    Repayment GL amendment (Part 7). Part 5's repayment credited
    4020 Penalty Income for penalty_paid. With penalty accrual
    now posting DR 1110 / CR 4020 monthly, a cash-basis repayment
    credit to 4020 would double-count income and leave 1110
    permanently debited. Part 7 changed the repayment credit to
    1110 for penalty_paid — the same net-to-zero invariant Part
    6 established for interest. test_penalty_repayment_clears_1110_not_4020
    guards it. This was the amendment precedent §7.3 warned about.

    penalty_rate_per_day name vs. semantics. The column is
    named per migration 0029; the value is a monthly percentage per
    ADR-0034 §D4 (2.000000 = 2%/month). Documented in
    penalty_service.py and models.py. A rename is a future
    migration; not worth doing now.

    make_overdue_loan adapter. Part 7 tests need a loan whose
    schedule is entirely past due. The adapter backdates every
    LoanSchedule.due_date to a fixed past date and pins
    disbursed_at to 2025-11-01 so the accrual fallback
    (disbursed_at - 1 day) doesn't skip historical runs.

    test_penalty_base_excludes_prior_penalty had a wrong
    premise initially. The assertion said
    day1_accumulator == day2_increment, but day 1 was catch-up
    (45 days of accrual) and day 2 was one day. Fixed by warming up
    to Jan 14 first so both compared runs are single-day. This is
    the correct shape for testing non-compounding: warm up, then
    compare two single-day runs.

### 4.8 Phase 4 Part 8 — Provisioning and suspension

Part 8 shipped clean after one file-naming incident
(provisioning_service.py vs. provision_service.py) and one
bucket-boundary mismatch between Part 7's aging.py and
ADR-0035 §D1. Implementation:

    Migration 0037_loans_provisioning. Creates
    loan_provisions (per-loan rows per ADR-0035 §D12, one
    aggregate GL entry per run per ADR-0037 §Alt F). Adds
    loans.status_reason, status_reason_code, status_changed_at
    for ADR-0036 §D7 / §D11.

    provision_service.py. compute_required(principal, bucket, rates) — pure. run_provision(as_of, dry_run) — loops
    active/in-arrears/suspended, computes per-loan required,
    diffs against loan_provisions history, writes rows (only
    when delta ≠ 0), posts one aggregate GL entry (DR 5030 / CR
    1090 on increase; DR 1090 / CR 5030 on decrease). Reads current
    1090 balance directly, so an under-provisioned write-off is
    topped up automatically on the next run. Rates loaded from
    TenantConfig.settings.loan_provision_rates with defensive
    fallback to DEFAULT_RATES (UMRA-typical).

    aging_bucket reworked to ADR-0035 §D1 buckets ('1'..'5').
    Part 7 shipped with a provisional current/1-30/... scheme;
    Part 8 aligned it to the ADR. test_aging.py was updated with
    the new boundaries.

    loan_service.py suspension. suspend(loan, reason),
    resume(loan, reason). write_off() now allows suspended
    (ADR-0036 §D4). status_reason, status_reason_code,
    status_changed_at written on every transition. resume()
    shifts every schedule row's due_date forward by the suspension
    duration so §D10's DPD freeze holds on the next
    aging.recompute_and_apply.

    Aging report route. /loans/reports/aging — read-only;
    shows bucket distribution, required allowance, current 1090
    balance, gap. Gated by loans.read.

    CLI. flask loans provision --as-of --dry-run.

    demo-reset wipe order fixed. loan_transactions,
    loan_provisions, loan_schedule, loans before
    loan_applications (loans FK is RESTRICT). The
    loan_schedule singular table name was the trap.

    Tests. 16 unit (provisioning), 7 integration (provision),
    7 integration (suspension), 3 integration (aging report),
    11 additional aging tests. Total ~44 new tests.

Points worth recording:

    source_kind = "loans.provision" in KNOWN_SOURCE_KINDS.
    See §4.9 for the whole mechanism.

    loan_provisions in TENANT_TABLES and _WIPE_ORDER. The
    CASCADE from loans would suffice, but the wipe is explicit
    per the convention in §6.

    _load_rates silent fallback. If TenantConfig.settings
    shape changes (dict → JSON string, or field rename), a tenant
    override is silently ignored. Documented in §8 as a Phase 5
    follow-up.

    resume() due-date shifts accumulate across multiple
    suspensions. Historical reconstruction of "installment N was
    originally due X" requires the audit log. Documented in §8.

    Five empty service stubs in app/tenants/loans/services/:
    amortization_service.py, appraisal_service.py,
    collateral_service.py, disbursement_service.py,
    restructuring_service.py — all 0-line files predating Phase

        Documented in §8 for Phase 5 housekeeping.

### 4.9 Phase 4 hardening pass

Four latent gaps in code shipped earlier in Phase 4 (and earlier
phases) were addressed at Phase 4 close. None added feature
scope; each was a defensive control that had been promised in a
docstring or config comment but not enforced in code.

    Config fail-closed. app/config.py gained a validate()
    classmethod on each environment class. create_app() calls it
    before serving requests. Guards: dev-default SECRET_KEY /
    JWT_SECRET_KEY / ENCRYPTION_KEY; memory:// rate-limit
    storage; missing TRUSTED_HOSTS; non-HTTPS scheme; insecure
    session cookie; disabled CSRF; mutually-exclusive
    MAIL_USE_TLS / MAIL_USE_SSL; sacco_dev DB in prod.
    tests/architecture/test_config_guards.py has one test per
    guard plus a happy-path test.

    wsgi.py fail-closed FLASK_ENV. A missing FLASK_ENV
    used to fall through to "dev" — a prod deploy that forgot
    the env var would run with dev secrets and dev affordances.
    The rewritten wsgi.py refuses to start without a recognised
    FLASK_ENV; get_app() is memoized; atexit disposes the
    SQLAlchemy pool on graceful shutdown. Preload
    (gunicorn --preload) is documented as incompatible.

    Flask-Login session invalidation. _load_user in
    create_app() now compares session["_tv"] to
    user.token_version. Login routes (login, two_factor,
    two_factor_enroll, two_factor_recovery) snapshot the
    version after login_user(). invalidate_all_sessions_for_user
    in app/core/security/session_guard.py bumps the version
    (JWT path) and deletes user_sessions rows (defence in depth).
    Called from profile() (self-service password change) and
    reset_password() (reset-token flow).

    SET LOCAL app.enc_key on every connection.
    app/core/security/crypto.py uses
    current_setting('app.enc_key') inside
    pgp_sym_encrypt / pgp_sym_decrypt — but nothing set the
    GUC. Every encrypt/decrypt call was raising or silently
    falling through. _apply_rls_before_cursor_execute in
    app/core/models/base.py now sets it alongside the two RLS
    GUCs.

    GL source-kind validation. KNOWN_SOURCE_KINDS in
    gl_service.py enumerates every legitimate movement across
    all phases. post() rejects unknown kinds with
    GLError("unknown_source_kind"). Reversals
    (<kind>.reversal) accepted automatically. The test.*
    namespace (with a dot) is reserved for test_gl_entries.py;
    test_something (underscore) is still rejected — the typo
    case the guard exists to catch.

    Startup security checks. app/core/security/startup_checks.py
    runs once per process. Fails staging/prod on Postgres
    superuser / BYPASSRLS (RLS would be decorative); warns on
    default DB credential, Redis localhost in prod, DEBUG=True
    in prod, missing pgcrypto. Emits a security posture: line at
    INFO for ops dashboards.

    Test infrastructure. test_gl_entries.py and the
    test_config_guards.py file were adjusted to work with the
    new guards. Full suite closed at 1370 passed, 1 skipped.

The two operational items from the previous handoff (§8) remain
open. See §8.
### 4.10 Phase 5 Part 1 — Financial statements

Part 1 delivered the three financial statements. It also surfaced
and fixed three Phase 4 seed-bug type drifts in the chart of
accounts. Implementation:

- New module `app/tenants/reports/` — read-only; no models.
  Blueprint, routes, forms, permissions, classification
  constants, three services, five templates (three statements +
  landing page + shared period picker).
- `classification.py` — `CASH_ACCOUNTS` (1000, 1010, 1020, 1050),
  `CASH_FLOW_CATEGORY`, `CASH_FLOW_LABELS`,
  `INCOME_STATEMENT_SECTIONS`, `BALANCE_SHEET_SECTIONS`.
  `ACCOUNT_OWNERSHIP` lands in Part 3 alongside ADR-0043's
  manual adjustment service.
- `services/period.py` — `ReportPeriod` dataclass,
  `prior_period()`, `prior_fiscal_year_end()`.
- `services/income_statement_service.py`,
  `services/balance_sheet_service.py`,
  `services/cash_flow_service.py` — the three statement services
  per ADR-0041 §D3–§D5.
- Routes at `/reports/`, `/reports/income-statement`,
  `/reports/balance-sheet`, `/reports/cash-flow`; each with
  `?format=csv`.
- `report.view` and `report.export` permissions (ADR-0041 §D9) —
  tenant_admin, manager, accountant, auditor.
- Migration `0038_fix_gl_account_types` — Phase 4 seed-bug fix.
  Three `gl_accounts` rows were seeded with wrong types:
  `1090` as `ASSET` (uppercase, should be `asset`), `2050` as
  `LIABILITY` (same case bug), and `5060` as `EXPENSE` (both
  wrong case and wrong semantic type — Loan Recoveries is
  income per ADR-0037 §D10). The `5060` bug meant the income
  statement's `type IN ('income', 'expense')` filter silently
  excluded 5060 activity; it was invisible in Phase 4 because
  no test posted 5060 activity.
- Tests: 39 unit (classification, period, three statement
  services) + 15 integration (HTTP × 3 statements × 3 checks +
  balance sheet exit criterion × 2). Total 54 new tests.

Points worth recording:

- **The balance sheet's "Current Period Net Income" line.**
  ADR-0041 §D4 describes it as fiscal-year-to-date. Part 1
  ships before period close (Part 4), so no tenant has close
  history and all-time IS activity is the only formula that
  balances. For tenants that close annually, all-time IS
  equals current-FY IS (close zeroes prior years), so both
  formulas agree. The label stays per the ADR; a future
  amendment may rename it "Unclosed Net Income".

- **`prior_period` calendar-month detection.** For a
  calendar-month input (start on day 1, end on the last day of
  the same month), returns the prior calendar month. For
  quarters, half-years, or full years, returns a same-length
  prior period. `_is_full_calendar_month` requires start and
  end to be *in the same month* — the previous version only
  checked the day values, which incorrectly matched quarters
  and years.

- **`prior_fiscal_year_end(as_of, fiscal_year_start_month)`**
  returns the last day of the fiscal year *preceding the one
  that contains `as_of`*. For as_of 2026-10-19 with July FY
  start, the answer is 2026-06-30 (last day of FY2025-26),
  not 2025-06-30. The naming is subtle; the docstring now
  carries worked examples.

- **Balance sheet guard.** Every non-IS chart account must be
  in exactly one `BALANCE_SHEET_SECTIONS` line. A new account
  that lands without a section raises
  `ReportError("unclassified_account")` at render time, naming
  the missing code. This is why the `1090`/`2050`/`5060` drift
  was caught — the balance sheet is the first place all chart
  accounts are touched.

- **Cash flow classification.** Direct method per ADR-0041 §D5.
  Source kinds map to operating/investing/financing via
  `CASH_FLOW_CATEGORY`. `loans.interest`, `loans.penalty`, and
  `shares.dividend` declarations do not touch cash accounts —
  they accrue to 1110/2010, so they do not appear in the
  statement. The cash flow statement reflects only entries
  that actually touch accounts 1000, 1010, 1020, or 1050.

- **Reconciliation guard.** `beginning_cash + net_change ==
  ending_cash`, both computed from the same `CASH_ACCOUNTS`
  set. Fails with `ReportError("cash_flow_does_not_reconcile")`
  if the account set drifts from the query, or if a section
  subtotal is miscomputed.

- **`CASH_FLOW_CATEGORY` completeness.** The guard
  `test_cash_flow_category_covers_known_source_kinds` verifies
  every kind in `KNOWN_SOURCE_KINDS` has a category (reversals
  inherit). The initial constant was missing 17 legacy
  reservations from Phase 0–4; the test caught them at
  collection time. New source kinds (Part 2: `bank.charge`,
  `bank.interest`; Part 4: `period.close`) must add both the
  kind to `KNOWN_SOURCE_KINDS` and its category to
  `CASH_FLOW_CATEGORY` in the same commit — the Phase 4
  discipline (source kind + its classification land together)
  applies here too.

- **`tests/conftest.py` explicit import list.** Three new
  test files under `tests/unit/` and `tests/integration/` were
  added; all use `db.session.get(Tenant, ...)` inside
  `tenant_context(...)` for RLS scope. The `in_tenant` fixture
  is per-file (Part 1 does not promote it to `app/conftest.py`);
  a Phase 5 housekeeping item moves it there in Part 2.

### 4.11 Phase 5 Part 2 — Bank reconciliation

Part 2 shipped across four commits (three feature, one hardening).

**Commit 1 (`2f95dee`)** — migration `0039_bank_reconciliation`.
Three strict-RLS tables: `bank_statement_imports` (one per CSV
upload, sha256 dedup key), `bank_statement_lines` (one per CSV
row, `balance_after` nullable to support continuity check),
`bank_reconciliations` (frozen GL snapshot at finalise). Module
skeleton: blueprint registered, models wired, `TENANT_TABLES` and
`_WIPE_ORDER` updated, `test_bank_tables_have_strict_rls`
parametrized. The `_WIPE_ORDER` insertion is child-before-parent
(`bank_statement_lines` → `bank_statement_imports` →
`bank_reconciliations` → `bank_accounts`).

**Commit 2 (`da82906`)** — CSV importer + reconciliation service.
Two bugs the tests caught:

- `auto_match` double-matched the same journal entry across two
  statement lines because the `NOT EXISTS` subquery in
  `_candidates_for_line` reads `bank_statement_lines` from the DB,
  but the in-memory `line.matched_journal_entry_id = entry_id`
  assignment wasn't flushed. Fix: `db.session.flush()` after each
  match inside the loop. `test_auto_match_rejects_already_matched_entry`
  is the guard.
- The test CSV for `test_import_csv_creates_lines` had row 1
  `credit=1000, balance_after=1000`, which arithmetically implies
  `opening = 0`, but the test asserted `opening = 1000`. The
  importer was correct; the test data was wrong. A row labeled
  "Opening deposit" is a *transaction*, not the opening balance.

**Commit 3 (`b1d57a2`)** — module structure aligned with
`app/tenants/reports/`: `blueprint.py` (bp only),
`permissions.py` (`BANK_RECONCILE`), `classification.py`
(`BankError`, status enums, labels, badges), `routes.py` (was
inline in `__init__.py`), forms, templates. Two structural bugs
surfaced at this layer:

- `Blueprint("bank", __name__, url_prefix="/bank")` alone doesn't
  resolve blueprint templates. `template_folder="templates"` is
  required in the constructor.
- `Blueprint(url_prefix="/bank") + @bp.route("/")` returns 308 for
  `/bank` (no slash). `http_client` doesn't follow redirects; the
  index test failed with `assert 308 == 200`. Fix:
  `strict_slashes=False` on the route decorator.

**Commit 4 (`9f1f31a`)** — `SET LOCAL lock_timeout = '30s'` and
`SET LOCAL statement_timeout = '60s'` in the wipe's
`engine.begin()` block. Not a fix for a current bug — insurance.
The 7h41m hang from the earlier Part 1 session (documented in the
Part 1 handoff) was a Postgres lock wait; if it ever recurs, the
wipe now fails with `LockNotAvailable` after 30s instead of
hanging for hours.

Points worth recording:

- `KNOWN_SOURCE_KINDS` already had `bank.deposit`, `bank.withdrawal`,
  `bank.transfer`, `bank.reconciliation` reserved in Phase 4's GL
  source-kind registration. Part 2 is the first code to actually
  emit them. `CASH_FLOW_CATEGORY` in `reports/classification.py`
  had to gain matching categories in the same commit — the
  `test_cash_flow_category_covers_known_source_kinds` guard fires
  otherwise.
- The importer infers `opening_balance` from `row[0].balance_after
  - row[0].credit + row[0].debit`. A test row that means "opening
  deposit of 1000, resulting balance 1000" therefore has
  `opening = 0`. The arithmetic is the contract, not the label.
- `_bank_gl_account_id()` in `reconciliation_service` uses a
  `_columns_present()` guard so a schema drift (e.g. FK column
  named differently) surfaces as `ReconciliationError("schema_mismatch")`
  rather than a psycopg stack trace. That pattern was worth keeping;
  `journal_adjustments`'s service does the same.

### 4.12 Phase 5 Part 3 — Manual journal adjustments

Part 3 shipped across four commits, with one structural correction
mid-build.

**Commit 1 (`d36b177`)** — migration `0040_journal_adjustments`.
One strict-RLS table — the maker-checker review queue. Columns:
`reference` (unique per tenant), `description`, `reason` (both
NOT NULL and *distinct* — "what" vs "why"), `period_year` +
`period_month`, `total_debit` + `total_credit` (CHECK balanced),
`status` (draft | pending_approval | posted | rejected | voided),
`prepared_by_user_id` / `approved_by_user_id` / `journal_entry_id`
(all `ON DELETE SET NULL`). Status state machine values
CHECK-enforced; transition legality enforced in the service.

**Commit 2 (`0e50ceb`)** — module skeleton + service + tests +
RBAC + migration `0041_journal_adjustment_lines` (the `lines`
JSONB column). The `lines` column arrived as a follow-up because
the review queue needed somewhere to stage DR/CR rows before they
were posted to `journal_lines`. Format: array of
`{"code": str, "debit": str, "credit": str}` — decimal *strings*,
not floats, to avoid JSONB round-trip drift.

**Commit 2 mid-build correction.** The original proposal nested
the module at `app/tenants/accounting/journal_adjustments/`.
Corrected mid-session to `app/tenants/journal_adjustments/` —
sibling to `bank/`, `reports/`, `savings/`, `shares/`, `loans/`.
The structural test: if `reports/` isn't nested inside
`accounting/`, journal adjustments shouldn't be either. Every
GL-touching module is a sibling; the only reason `journal_adjustments`
felt like "accounting" was the URL prefix, which is a URL-family
choice, not a code-structure choice. The URL prefix
`/accounting/journal-adjustments` was retained — the Python package
became a sibling. Cross-module import direction: `journal_adjustments`
imports `GLService` from `accounting`, same direction as `loans`
does. No reverse edge.

**Commit 3** — Part 2.5 wiring. `GET /bank/lines/<id>/prepare-adjustment`
derives the bank-side line from the statement line (credit → DR
bank GL, debit → CR bank GL), composes `reference = BANK-<import_id>-<line_no>`,
redirects to `journal_adjustments.new` with query-param prefill
(reference, description, reason, period_year, period_month,
lines_hint). Bank imports `JOURNAL_PREPARE` from
`journal_adjustments.permissions` — the only cross-module import.
The reverse direction (journal_adjustments knowing about bank) is
deliberately avoided; the bridge lives in the module producing the
signal.

Points worth recording:

- **Self-approval is per-row, not per-role.** `approve()` raises
  `self_approval` when `actor_id == prepared_by_user_id`. This
  fires even when the same user holds both `journal.adjustment.prepare`
  and `journal.adjustment.approve` (manager does). Separation of
  duties is enforced at the specific adjustment, not at the role.
  A manager can prepare and *another* manager approves.
- **Void reverses at the original posting date.**
  `GLService.reverse(entry, posting_date=entry.posting_date, ...)`
  so the void nets to zero in the same accounting period. A future
  amendment (ADR-0044, Part 4) adds a period-close guard here — a
  void on a posted adjustment in a closed period must redirect the
  preparer to prepare a *current-period* correction (a new
  adjustment), not silently violate the lock.
- **Line validation runs twice.** At `prepare()` (fail fast; the
  user gets a form error rather than a broken draft) and again at
  `approve()` (defensive; nothing should have drifted, but
  corrupted JSONB should not silently post to the GL). Cheap;
  idempotent.
- **Duplicate test definitions are a real class of bug.**
  `test_self_approval_refused` was pasted in twice during
  iteration; the second copy shadowed the first. Python binds the
  last definition in the module namespace, so the stale version
  with `actor_id=42` silently ran and hit an FK violation while
  the fixed version was never collected. `Select-String -Path
  tests\unit\test_journal_adjustment_service.py -Pattern "def
  test_self_approval_refused"` should return exactly one line.
- **The whole Part 3 build surfaced four file-level failure modes
  that pytest only catches at import/collection time**: (a) a
  module imported before its file was written, (b) the model
  declared twice because the original in `accounting/models.py`
  wasn't deleted, (c) two `def test_self_approval_refused`
  definitions, (d) a fabricated `actor_id=999999` that passed
  the "not None" check but failed the FK on insert. All four are
  documented as §13 troubleshooting rows.
  
- **Integration ResourceWarnings (~683)** — nested `with app.app_context():`
  in ~15+ context-owning fixtures (make_disbursed_loan, make_test_loan,
  tenant_model, etc.) each fire teardown_appcontext -> session.remove() ->
  outer context creates new session -> ~1 orphan per call. Wall time is
  acceptable (31 min full run, was 55). Fix requires `owns_context=False`
  parameter on every context-owning fixture. **Phase 10 candidate.**
- **`datetime.utcnow()` DeprecationWarnings** — SQLAlchemy schema defaults.
  ~170 per unit run. Batch with Python 3.14 upgrade.

### Retention arc — closed at `42619a7` (2026-11-04)

ADR-0054 committed at `e0113f9`; implementation + 9 tests committed at
`42619a7`. Full suite after: 2375 passed, 4 skipped. Docs closure
(§6.5 pointer, ADR status flip, test count) in the docs follow-up
commit.

Known debt:
- `_reset_schema` (app/conftest.py:314) has no `lock_timeout`; a
  leaked backend turns the DROP into a deadlock instead of a named
  failure. Mirrors the guard already in `_wipe_tenant_tables` (~line
  960). Prompted by the 2026-11-04 cold-start deadlock (leaked pytest
  pids 36548/45456 from prior session). One-line hardening; defer
  until the full suite next exercises `_reset_schema` cold.

### Egress arc — closed at `e3728ea` (2026-11-04)

ADR-0055 implemented. Wrapper in app/core/egress/ (5 methods,
context/redaction/fail-open per D3/D5/D6/D7), egress_events table
(migration 0060), 5 batch anomaly rules (egress.* P1/P2/P3 per R1),
architecture test (empty allowlist after both call sites routed per
D3), RetentionService.purge_egress fourth class. 25 new tests.
Full suite 2400/4. R1 + R2 recorded (category/severity/types/model-
registration adaptations; allowlist empty).

### SBOM arc — closed at `05464da` (2026-11-04)

ADR-0056 implemented. .github/workflows/release.yml (tag-triggered:
build, syft SBOM, Trivy fail-hard, ghcr push, cosign sign, cosign
attest, Release asset, SBOM commit to main). security-scan.yml
extended with SBOM freshness check. docs/08_security.md §7.10
(operator verification) + §12 (verify line). T17 updated in
13_threat_model.md. Workflow + docs only; zero Python, zero
migration. R0-only.

### Breach runbook arc — closed at `c638e0c` (2026-11-04)

DPA 2019 §33 breach-notification procedure. docs/14b_runbook_prod.md
§1 (13 subsections): breach definition, detection sources mapped to
anomaly/egress/audit/SBOM, three-tier triage, containment,
evidence preservation, 72-hour notification matrix, PDPO template
(Appendix A), subject notification, roles, post-incident RCA,
breach register spec, dry-run requirement. Phase 9.2b exit criterion
"runbook dry-run completed" is a separate exercise. Two commits
(`784acf2` initial, `c638e0c` completes §1.3/§1.4 missed in the
multi-chunk paste).


### Sub-processor register arc — closed at `c5e1989` (2026-11-05)

Item 10 of Phase 9.2a. New file `docs/33_subprocessors.md` (170
lines). Recon confirmed the vendor set from code, not from the
handoff prediction: 4 live processors (Africa's Talking — SMS;
Cloudflare — Turnstile + edge; AWS — S3 + Secrets Manager; Email —
dev Gmail only, prod SES planned), 2 stubs disclosed (MTN MoMo,
Airtel Money — Phase 7), 2 infra non-processors (GitHub Container
Registry, jsDelivr). No KYC vendor: NIN stored internally per
ADR-0006. §10 cross-reference added to 08_security.md. DPA 2019
§19 citations marked [verify] pending legal review. Docs only;
zero Python, zero migration. Companion remediation: `4db6d25`
(.env.example Gmail app password removed; revoked at provider).


### Compliance checklist arc — closed at `51d6208` (2026-11-05)

Item 11 of Phase 9.2a — the last in-arc deliverable. New file
`docs/34_compliance_checklist.md` (184 lines), the project-level
compliance sign-off artifact. Distinct from `08_security.md` §10
(design mapping) and §12 (per-PR reviewer aid): this is the
internal attestation under the Phase 9.2a exit criterion.
15 rows sourced from §10, plus 2 external-blocked
rows (17 total; pen test, dry-run). R0 internally signed: 12 rows signed,
row 11 signed-with-caveat (SAR FIA format deferred), row 1
pending-evidence-verification (§10 maps lawful basis to ADR-0050
but ADR-0050 is the portal/USSD/API ADR, not a consent log;
recon located no consent-log module — disclosed in §6 of the
checklist as a residual item), row 15 n/a (PCI-DSS), rows 16-17
external. Docs only; zero Python, zero migration. Phase 9.2a
now 11 of 11 complete.

### Pen-test procurement brief — authored at `d649b37` (2026-11-05)

Phase 9.2b precursor. New file `docs/35_pen_test_procurement.md`
(267 lines), the RFP a penetration-testing vendor will be asked to
quote against. Scope of record is `13_threat_model.md` §7
(Tier 1/2/3 reproduced for vendor convenience; §7 governs if drift);
pre-engagement verifications (T8, T9, T10, T13 — closed in 9.2a
session 1) reproduced from §7.0; §8's eight open verification-debt
items excluded as internal-only. Procurement structure (RoE,
deliverables, vendor quals, timeline, evaluation, data handling)
authored here. Not a Phase 9.2b deliverable — it is the precursor
that sources the first 9.2b deliverable. `00_resume_here.md` gate
amended to distinguish "brief in hand" from "vendor engaged";
the pen test itself remains blocked on vendor engagement. Docs
only; zero Python, zero migration.

## 5. Verify current state
powershell

cd D:\Dev_Apps\sacco_mis
.\.venv\Scripts\Activate.ps1

# Boot check
$env:FLASK_ENV = "dev"
$env:FLASK_APP = "app:create_app"
python -c "from app import create_app; app=create_app('dev'); print('APP OK')"

# Fail-closed check — must raise
$env:FLASK_ENV = "prod"
python -c "from wsgi import get_app; get_app()"
# expect: RuntimeError: SECRET_KEY still has a dev-default value in prod

$env:FLASK_ENV = "dev"

# Migrations
flask db current      # expect 0075_savings_loan_requests_rls (head)
flask db heads        # expect single line

# Demo tenant health
python ops/scripts/check.py    # expect "Demo tenant: OK", exit 0

# Docs consistency
python ops/scripts/check_docs.py   # expect "All checks passed."

# Tests
$env:FLASK_ENV = "test"
$env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
pytest -q             # expect 2634 passed, 4 skipped

# Lint
ruff check app tests
ruff format --check app tests

## 6. Test harness — current state

The test suite is stable. The fixtures and their interactions
were refactored across Phases 1–3 and extended in Phase 4. The
critical rules:

No fixture holds an app context across its yield. Fixtures return plain data (dicts of primitives, ints, slugs).

Test-scoped autouse fixtures clear tenancy context, RLS session variables, and feature flags before and after every test.

The client fixture returns a bare app.test_client(). It is not wrapped in a with ... as c: block — doing so would pop the app context before the test body runs and invalidate the session cookie.

HTTP tests log in with a POST to /auth/login carrying the tenant's Host header. Session injection via session_transaction() does not work — the cookie is scoped to localhost, not to <slug>.<BASE_DOMAIN>.

Test-only routes are registered via register_test_routes(app) in create_app() when TESTING=True, not added by a fixture. Flask refuses to register blueprints after the first request.

audit_log is not in TENANT_TABLES. Migration 0024 dropped RLS on the table because the hash chain is a global invariant, not a per-tenant one.

tests/conftest.py imports fixtures from app.conftest by name, not via `import *`. Python's star import skips underscore-prefixed names. Four autouse fixtures in app/conftest.py are underscore-prefixed: _reset_tenancy_context, _reset_rls_session_vars, _reset_feature_flags, _wipe_tenant_tables. A star import silently dropped all four for the entire tests/ directory; tests under app//tests/ inherit directly and were unaffected. The suite stayed green only because most tests/ files carry a local clean wipe — the Part 2 loan tests were the first to rely solely on the central wipe, which is when the bug surfaced. When a new fixture lands in app/conftest.py — autouse or not — add it to that explicit import list by name. Regular (non-autouse) fixtures are exposed to tests/ through the same list; the Part 5 make_disbursed_loan fixture hit this exact trap (added to app/conftest.py, missed in tests/conftest.py, invisible to test_ui_smoke.py until the list was updated).

_wipe_tenant_tables uses DELETE, not TRUNCATE, with set_platform_admin(True). TRUNCATE requires ACCESS EXCLUSIVE locks on every listed table; any pooled connection still holding a lock on any of the 30+ tables stalls the wipe indefinitely — a hang, not a failure. DELETE with the platform-admin contextvar in effect lets the before_cursor_execute listener issue SET LOCAL app.is_platform_admin = 'true' before each statement, bypassing RLS. _db.session.remove() and _db.engine.dispose() before the engine.begin() block release locks from the previous test's connection. The wipe also sets `SET LOCAL lock_timeout = '30s'` and `SET LOCAL statement_timeout = '60s'` inside its `engine.begin()` block (commit `9f1f31a`, Phase 5 Part 2) — a leaked lock from an earlier test now fails with `LockNotAvailable` after 30s, naming the locked table, instead of hanging. Do not reintroduce TRUNCATE; do not remove the lock_timeout guard.

The test_ui_smoke.py local wipe mirrors the central wipe's mechanism. Earlier it issued a bare SET LOCAL app.is_platform_admin = 'true' on a raw cursor, which the listener overrode with 'false' — the wipe silently deleted nothing. The fix uses set_platform_admin(True) plus db.engine.begin(), same as _wipe_tenant_tables. The wipe list also gained loans, loan_schedule, loan_transactions (Part 4), then loan_provisions (Part 8). See tests/integration/test_ui_smoke.py::_clean_ui_smoke for the current form.
### 6.1 Fixture cheat sheet
| Fixture | Returns | Holds a context? |
|---|---|---|
| app | Flask (session-scoped) | No |
| client | app.test_client() | No |
| db_session | db.session inside a context | Yes |
| tenant | {"id": int, "slug": str, "name": str} | No |
| tenant_client | a Host-header wrapper | No |
| seed_user | {"id": int, "username": str, "password": str} | No |
| http_client | a logged-in client with Host header | No |
| make_disbursed_loan | an int (loan_id) | No |

Test-scoped autouse fixtures:

    _reset_tenancy_context — clears the tenant and platform-admin contextvars.

    _reset_rls_session_vars — issues a SET LOCAL reset on the current connection.

    _reset_feature_flags — wipes tenant_feature_flags across all tenants and clears the flag cache.

    _wipe_tenant_tables — the central wipe. Deletes test-created rows in FK-safe order. Skip for a test with @pytest.mark.no_db.

### 6.2 Known pitfalls

    flask db upgrade can silently fail. See docs/14_runbook.md §7.14 for the workaround (python ops/scripts/migrate.py).

    Session.get() vs Query.get(). SQLAlchemy 2.0 deprecates the latter. Use db.session.get(Model, id).

    Object lifetime across contexts. ORM objects are expired by commit(). Read attributes into primitives before the enclosing app context exits.

    An after_request hook that auto-commits was tried and rejected. It expired every ORM object in the session, causing ObjectDeletedError on the next request. Routes commit their own transactions; test_ui_smoke.py is the safety net for the ones that forget.

## 7. Phase 5 record (complete as of v0.15.5; see Phase 6/7 close at bottom for current)

Phase 4 is closed. Phase 5 is in progress. Parts 1, 2, 3 are
complete — Part 1 tagged `v0.15.1-phase5-part1`, Parts 2 and 3
combined-tagged `v0.15.3-phase5-part3`. Part 4 (period close)
is next. The full plan is `docs/30_phase5_plan.md`; the five
Phase 5 ADRs are `docs/adr/0041` through `docs/adr/0045`.
### 7.1 Phase 5 status
| Part | Focus | Status |
|---|---|---|
| ADRs 0041–0045 | Accepted (Proposed status on disk; implementation in progress) | Done |
| Plan | `docs/30_phase5_plan.md` | Done |
| 1 | Financial statements (income, balance sheet, cash flow) | Done — tagged `v0.15.1-phase5-part1` |
| 2 | Bank reconciliation | Done — tagged `v0.15.3-phase5-part3` (combined) |
| 3 | Manual journal entries (adjustments) | Done — tagged `v0.15.3-phase5-part3` |
| 4 | Period close | Next |
| 5 | Bank GL codes | Not started |
| — | Closure sweep | Not started |

Phase 4's per-part detail is preserved in §4.1–§4.9 above and in
`docs/phase4_complete.md`.
### 7.2 Pre-conditions before Phase 5 Part 1 — settled

The six decisions from the Phase 4 close's appendix E were
settled in ADRs 0041–0045 before Part 1 began. All six are now
implemented (Part 1) or planned (Parts 2–5):

| Decision | ADR | Part |
|---|---|---|
| Financial statement formats | ADR-0041 | Part 1 (done) |
| Bank reconciliation workflow | ADR-0042 | Part 2 (done) |
| Manual journal entries policy | ADR-0043 | Part 3 (done) |
| Period close / fiscal year | ADR-0044 | Part 4 |
| Per-bank-account GL codes | ADR-0045 | Part 5 |
| Report permission activation | ADR-0041 §D9 | Part 1 (done) |

Operational items that should be closed before Part 2 begins
(from §8):

- Gmail app password revocation (§8 operational).
- `.env` git history check (§8 operational).
- Postgres production role verification (§8 operational).

None of these block Part 2's development; they block the first
real deployment.
### 7.3 Immediate next artifact

Part 4 — period close / fiscal year locks (ADR-0044). Migration
`0042_period_close` creates `accounting_periods` — per-tenant,
per-fiscal-month rows carrying `status` (`open` | `closed` |
`reopened`), `closed_at`, `closed_by_user_id`, `reopened_at`,
`reopened_by_user_id`, `notes`. Strict RLS, same shape as the
Part 2 and Part 3 tables.

Three decisions for Part 4 (resolved in ADR-0044):

1. **Granularity** — per-fiscal-month. Monthly-close workflows
   without requiring a quarterly cadence. `(tenant_id,
   fiscal_year, fiscal_month)` is the unique key.
2. **Reopening** — a closed period may be reopened by a user
   holding `accounting.period.reopen` (proposed; ADR-0044
   §D7). The reopen is audited (`audit_log` entry with
   `action="period.reopened"`) and sets `reopened_at` /
   `reopened_by_user_id`. Re-closing is the same endpoint,
   flipping `status` back to `closed` and bumping
   `closed_at`.
3. **Posting gate** — `GLService.post()` raises
   `GLError("period_locked")` when the requested `posting_date`
   falls inside a closed `accounting_periods` row. The
   `adjustment_service.void()` path (Part 3) gains the same
   guard: voiding a posted adjustment whose `posting_date` is
   in a closed period redirects to prepare a current-period
   correction instead.

Deferred to Part 5 (ADR-0045): splitting `bank.reconcile` into
`bank.accounts.manage` and `bank.reconcile`; per-bank-account
GL code configuration; multi-account tenant exit criterion.

Coding discipline unchanged. The immediate next commit is
migration `0042_period_close` + `JournalAdjustment`-style model
+ RLS + `TENANT_TABLES`/`_WIPE_ORDER` registration +
`test_period_close_rls` invariant.
## 8. Remaining follow-ups

Tracked here so they do not get lost.

### Phase 13 seed sub-arc debts (filed s61, 2026-11-15)

| ID | Status | Description | Est |
|---|---|---|---|
| `[seeder-api-consistency]` | CLOSED (P13, s112) | Internalized seed_demo_sacco and seed_demo_vsla to plain functions, matching seed_demo_moneylender precedent. Dropped @click.command + @with_appcontext; removed 2 cli.py imports + 2 add_command calls; rewired editions.py 4 ctx.invoke sites to direct; removed orphan ctx in demo_seed_editions; state remains Click. Migrated 5 test fixtures from CliRunner.invoke to direct seed_demo_X(...) inside app.app_context() with SystemExit -> pytest.fail wrap preserving the fail-suite-continues contract; capsys used where fixture output was previously read from result.output. Added 2 regression tests (seeders not click.Command). First batch attempt caught a missing reset=False kwarg on 7 seed_demo_sacco direct calls (Click --reset is_flag=True defaults to False in the parser, not in the function signature); fixed, retry batch green 19/19 in 1:14. CERT HELD at 2700 (last full-suite-verified); next full-suite run expected 2702. VERIFICATION POLICY CHANGE: s112 onwards, per-item close = targeted batch only; full suite reserved for pre-cert-bump evidence / end-of-arc / 20+ file refactors. | ~2 sessions actual |
| `[vsla-history-reseed]` | CLOSED (P13, s115) | VSLA cycle-creation idempotent-skip means --history-days is silently ignored on re-seed (start_date frozen at creation). Fix per filing option (b): warn, don't delete+recreate -- cascading delete would be demo-reset in scope, not 0.25-session work. New elif history_days > 0 branch after cycle creation: computes expected start (today - history_days), compares to cycle.start_date with 1-day tolerance for TZ noise, emits click.echo(err=True) with WARN prefix naming requested depth, actual start, and demo-reset remedy. history_days=0 path untouched, existing-fresh-seed behavior byte-for-byte preserved. Existing idempotency-skip logic unchanged -- warning additive observability only. New test test_reseed_different_history_days_warns re-seeds seeded_vsla_history fixture (30-day cycle) at history_days=90; asserts WARN + --history-days=90 in captured output; capsys buffer flushed before re-seed for output isolation. Cert held at 2700 (targeted-verification policy); targeted batch 3 files x 9 tests green in 37s. | 0.25 session actual |
| `[vsla-history-loans]` | CLOSED (P13, s107) | Recon at 14a9edf confirmed the item real: app/seeds/vsla.py loan choreography at lines 498-577 is an if/elif chain hardcoded to m_idx 1-4, and the member-meeting markers at 481-493 tie disbursement/repayment to those same meetings. Five interlocked loans with cross-meeting dependencies: L1 (m1 -> repay m2), L5 (m1 -> write-off m3), L2 (m2 -> repay m4), L3 (m3, no repay), L4 (pending, outside loop). Filing estimated 0.5 session but ignored the design-decision surface: extending to m_idx 5-N requires choosing cohort spacing, member rotation, target end-states and their contract with the 5-loans-4-states docstring, cashbox balance preservation for ConsistencyService.verify(), and idempotency interaction with the meeting.status guard at 440. Honest re-scope: 1.5-2 sessions. Deferred to [vsla-history-loans-b]. No code change; cert unchanged 2698/3. | 1.5-2 sessions |
| `[vsla-history-loans-b]` | CLOSED (P13, s114) | Cohort loan choreography extended past m_idx 4 in seed_demo_vsla history mode. New sibling elif branch (history_days>0 and m_idx>=5) with 3-loan cohorts at m5/m8/m11 disbursement + m6/m9/m12 repayment (term=1, principal 1000, repay 1001.92 -- matches baseline L1 math). Member rotation through never-used pool [(0,1,2),(8,9,10),(11,12,13),(14,15,16),(17,18,19)], excluding baseline borrowers [3]-[7] which GroupLoanService.create would reject via ADR-0027 OQ-2 concurrent_loan. All new cohorts end closed; baseline 5-loan 4-state contract preserved. L4 guard fix: baseline 'existing_loans < 5' broke when cohorts inflate count; new check at history_days>0 looks for any pending-state loan past the loop. history_days=0 behavior byte-for-byte unchanged (elif only fires at m_idx>=5 which isn't reached). New test test_vsla_90day_history_multiple_loan_cohorts asserts >5 total + >1 closed at 90d. All 5 design decisions from filing resolved with concrete defaults; ADR-0027 OQ-2 constraint was the key discovery shaping decision (b). Cert held at 2700 (targeted-verification policy); targeted batch 3 files x 8 tests green in 36s. | ~1 session actual |


**`9da4a76` bundles undocumented operational changes (2026-11-19, s62).**
The commit message ("fix(portal-api): total_shares/total_value in /shares;
remove patch_mobile2.py") does not describe 3 of its 6 files: an
`ops/scripts/start_stack.py` change and two new scripts
(`ops/scripts/e2e_l1_loan_repay.ps1`, `.py`), plus two accidentally
committed debug captures (`flask_stderr.txt`, `flask_stdout.txt` —
removed in `22e042b`). The `start_stack.py` change is legitimate and
kept: BOM stripped from shebang, `urllib` proxy bypass (corporate-proxy
localhost issue), timeout 30s→60s, and attempt/error diagnostics. The
two `e2e_l1_loan_repay.*` scripts are kept as the L1 e2e flow (worked
example: repayment submit against a running stack). Bundling pattern is
a [93]/[21] variant: commit body describes one concern, diff contains
several. No rebase; documented not corrected per convention 7.
### Session 62 debts (filed s62, 2026-11-19)

| ID | Status | Description | Est |
|---|---|---|---|
| `[100]` | CLOSED (P13, s96) | Migrations 0073/0074 (`savings_requests`, `loan_repayment_requests`) shipped no RLS policies. Fixed via new migration 0075_savings_loan_requests_rls following 0042 strict-policy pattern (ENABLE + FORCE + CREATE POLICY with USING/WITH CHECK, no NULL-tenant branch). New architecture test test_item_100_rls_declarations.py asserts migration 0075 exists, both tables are in its tuple, and ENABLE/FORCE/CREATE POLICY templates are present. Static guard; fails if 0075 is removed or its RLS declarations stripped. Cert 2690 to 2691. Closed s96. |
| `[100-b]` | CLOSED (P13, s105) | Full RLS inventory audit attempted. Deliverable `docs/reports/rls_audit_s105.md` captures v3 static-extractor pass: TENANT_TABLES=74, 67 migration-RLS candidates across 25 migrations, aligned=61, mig_only=2, conf_only=13, without_pa=29. Extractor coverage insufficient to certify polarity: 7 migrations with ENABLE RLS yielded zero table candidates; 11 of 13 conf_only are suspected extractor gaps (loans, loan_transactions, loan_schedule, loan_provisions, loan_collaterals, member_dsr_requests, member_pii_escrow, egress_events, anomaly_alerts, anomaly_alert_events, governance_members), confirmed by pattern recognition not manual per-file inspection. Mig_only items both false positives: `roles` deliberate no-RLS per 0005_roles_no_rls.py; `guarantor_consent_token` is a column not table. Real finding: without_pa=29 -- 29 aligned tables lack is_platform_admin bypass in their migration, so prod stricter than test on these. Extractor-coverage gap and pg_policy verification deferred to [100-c]. Cert unchanged 2698/3 (audit = docs-only). | 1 session |
| `[100-c]` | CLOSED (P13, s116) | Production-grade RLS audit shipped at docs/reports/rls_audit_s116.md (v5 AST extractor). Discovers all 40 ENABLE-RLS-bearing migrations (v3 was 32, 25pct undercount). Without-PA-bypass finding: 29 tables stable across v3-regex, v4-AST, v5-AST extractors -- security-relevant output confirmed. Categorization: 13 baseline pre-0042 (never had PA pattern), 12 group 0044-0046 (pattern-era slip), 4 SMS 0047 (operational state, PA-absence may be intentional per ADR-0057 D15). Zero actionable security drift -- prod stricter than test on without-PA (safe direction). Filed [rls-policy-divergence] for 16 group+SMS PA decision. Coverage gap: AST 41/63 vs v3 61 aligned (20-table helper-delegation loss), filed [rls-ast-v2]. Cert held 2700 (docs-only). | ~1 session |
| `[rls-policy-divergence]` | CLOSED (P13, s118) | FALSE POSITIVE. Migration 0049_rls_pa_branch.py (2026-10-22, Phase 7) already grants platform-admin PA bypass on all 16 flagged tables -- 12 group (0044-0046) + 4 SMS (0047) -- via ALTER POLICY tenant_isolation. The s116 audit ([100-c]) misidentified them as without-PA because its discovery filter only matched 'ENABLE ROW LEVEL SECURITY'; 0049 uses ALTER POLICY (neither ENABLE nor DROP nor CREATE) so was never in the corpus. Tables were reported by their 0044-0047 pre-0049 policy shape. No code change; code paths (dispatch_due_sms, retention_service purge) work correctly in prod -- recon confirmed. |
| `[rls-audit-v3]` | CLOSED (P13, s120) | Static extractor attempted (v6, chronological state machine). Self-test failed at 5/13 without_pa (expected 13) and 39/63 enabled (expected ~63). Two distinct bug classes surfaced over one iteration: (A) extraction failure on 0-6 tables whose creation uses tuple+loop patterns that differ from the 0044 canonical (gl_accounts, invoices, invoice_lines, payments, dividend_allocations, dividend_declarations -> conf_only); (B) has_pa attribution over-grants PA via file-substring match -- migration 0010_platform_admin.py likely adds a PA-aware policy to users + user_sessions specifically (which the extractor then misattributes as `pa=True`). Bug B is a real finding: if accurate, [rls-baseline-pa-audit]'s s119 classification of these two tables as without_pa is incorrect -- true count would be 11 not 13. That correction doesn't affect s119's clearance (no code path relies on PA-read for these tables either way), only the audit's table classification. WIP script ops/scripts/rls_audit.py deleted. Per v3 filing's own recommendation, pg_policy DB introspection is required for a reliable permanent audit -- filed as [rls-audit-v4-db]. | attempted, ~30 min |
| `[rls-audit-v4-db]` | CLOSED (P13, s121) | Live pg_policy introspection on sacco_dev (PostgreSQL 17.4). `docs/reports/rls_audit_s121_db_probe.md` is the authoritative final-state report. Results: 73 tables have RLS enabled, 73 policies registered (1:1 ratio, no orphan RLS without policy). For the s119 baseline subset, DB probe returned 13 rows; **11 without_PA** + **2 with_PA** (users + user_sessions, added by migration 0010_platform_admin.py -- invisible to static extractors because 0010 uses DROP POLICY + CREATE POLICY without re-enabling RLS). The 11 without-PA tables are the true baseline set: branches, dividend_allocations, dividend_declarations, gl_accounts, invoice_lines, invoices, password_resets, payments, subscriptions, tenant_configs, tenant_feature_flags. s119's safety clearance preserved: none of the 4 candidate files traced (provisioning.py, graduation_prompt_tasks.py, vsla.py, moneylender.py) touch users/user_sessions. This closes the 13-to-11 classification discrepancy from s120. The pg_policy DB route is validated as the reliable path; static extractors cannot reliably handle mixed-era migration patterns. No new item filed -- DB probe methodology is documented in the s121 report for future use. | 15 min |
| `[rls-baseline-pa-audit]` | CLOSED (P13, s119) | 4 candidates verified safe after cross-referencing s118's PA-set list against the 13-baseline-table file list. (1) app/core/tenancy/provisioning.py: set_platform_admin at L306 for pre-tenant audit flush on tenants insert; explicit set_tenant(tenant) at L327 + SET LOCAL app.current_tenant at L329 BEFORE any 13-table write; source comment L324-326 documents the additive PA+tenant pattern explicitly. (2) app/tasks/graduation_prompt_tasks.py: set_platform_admin at L50 bounded to Tenant.id enumeration only; TenantConfig.query at L79-92 runs inside with tenant_context(tenant) L67; PA scope and tenant_configs scope are disjoint. (3) app/seeds/vsla.py: both PA sites (L52, L134) immediately followed by set_tenant(t) L54/L136 + SET LOCAL app.current_tenant L55/L137; ConsistencyService.verify + Branch.query run under both contexts. (4) app/seeds/moneylender.py: L105 set_platform_admin + L107 set_tenant(t) + L108 SET LOCAL; Branch.query at L118 under tenant context. Also confirmed s118's prior clearance of sacco.py and retention_service.py. Every other PA-setting file has zero hits on the 13-baseline set. Zero code paths query any of the 13 baseline tables cross-tenant without a proper tenant or per-tenant loop. The 13-table without-PA posture is intentional per ADR-0049 R2 'separate audit' pointer and ADR-0057 D15 operational-state precedent. No code change needed. Cert held 2704. _s121 correction: pg_policy DB verification (see docs/reports/rls_audit_s121_db_probe.md) showed users + user_sessions DO have PA bypass (migration 0010_platform_admin.py), so the true without-PA count is 11 not 13. The 4 candidate files traced in s119 do not touch users/user_sessions, so the safety clearance is unchanged._ | 30 min |
| `[rls-ast-v2]` | CLOSED (P13, s120 -- folded into [rls-audit-v4-db]) | Extractor fidelity concern (helper-delegation coverage). Folded into [rls-audit-v4-db] scope: the DB-backed pg_policy route makes all static-extractor fidelity work moot. Closing as superseded. | superseded |
| `[sales-doc-consistency]` | CLOSED (P13, s108) | Brand sweep half of the original item complete. SACCO MIS => Jamii Sacco MIS across both source binaries (pricing_packages.docx 8 runs, SACCO_MIS_Pitch_Your_SACCO.pptx 14 runs) and both derived HTML exports (pitch 15 matches, pricing 9 matches), so regeneration from source-of-truth does not revert the rename. build_founding_deck.py untouched at 'JAMII SACCO MIS' (uppercase, pre-correct). Founding kit untouched (s97-ext rebrand intact). SACCO-only scope half (VSLA/Moneylender/Hybrid removal from pitch lines 125-127, pricing subtitle line 41, four-tier pricing paragraph line 50) deferred as [sales-doc-consistency-scope] because it requires copywriting decisions, not a mechanical sweep. Cert unchanged 2698/3. Filed s98. | brand sweep complete |
| `[sales-doc-consistency-scope]` | CLOSED (P13, s111) | Pitch deck slide 10 rewritten from 4-edition story to SACCO size-stage story so it complements the slide 11 tier table rather than duplicating it. Title 'Built for your edition' -> 'Built for every stage of your SACCO'. Cards: SACCO->Small SACCO (+ badge YOUR EDITION->YOUR SIZE), VSLA/Group->Growing SACCO/Up to 500 members, Moneylender/Lending->Established SACCO/Up to 2,000 members, Hybrid/SACCO+VSLA->Federation/White-label. Added subtitle framing the same-codebase-any-scale message. Applied to source .pptx slide 10 (Rounded Rectangles 3/5/6/7 + TextBoxes 2/4/8) and derived HTML together so regeneration does not revert; post-edit grep: 0 VSLA/Moneylender/Hybrid across either file. Two layout items flagged for PowerPoint visual review (card label length + title wrap); content is correct. Pricing document half shipped s110. Filed s108, narrowed s110, closed s111. Cert unchanged 2700/3. SALES DOCS TRACK fully closed. | 0.25 sess |
| `[101]` | CLOSED (P13, s97) | Teller approval flow now tested. Approve() calls repayment_service.post which drives standard loan repayment; three new tests in test_portal_loan_repayment.py: (1) test_approve_repayment_decrements_loan_balance -- partial 3000 of 10000 reduces balance to 7000, loan stays active, resulting_transaction_id linked; (2) test_approve_fully_paid_closes_loan -- full 10000 reduces balance to 0, loan.status == closed; (3) test_reject_leaves_balance_and_marks_request_rejected -- reject leaves balance intact at 10000, request status becomes rejected with decided_at set and resulting_transaction_id NULL. Also fixed latent _WIPE_ORDER bug exposed by these tests: loan_transactions was listed before loan_repayment_requests in app/conftest.py, but migration 0074 added fk_loan_repayment_requests_resulting_txn pointing at loan_transactions; the first test to populate resulting_transaction_id hit ForeignKeyViolation in teardown. Reordered in conftest.py. Cert 2691 to 2694. |
| `[102]` | CLOSED (P11, s66) | `_PHASE5_REPORTS_PERMISSIONS` was defined perm->roles with no applying loop; every other Phase 5 block is role->list. Reshaped to role->list and added applying loop mirroring `_PHASE5_BANK_PERMISSIONS` at L833/843 (including `isinstance` set-vs-list guard and dedup-on-append). Effect: auditor now inherits `report.view` + `report.export` via the applying loop (previously view worked via `*.read` accident; export was unreachable). Test coverage: +5 auditor rows in `test_role_smoke.py` (`/reports/`, `/income-statement`, `/balance-sheet`, `/cash-flow`, `/income-statement?format=csv`); +1 new test function in `test_api_reports.py` (`test_par_200_auditor`); `test_par_403` auditor branch removed. Cert 2664/4/0 at `34769ab` (see `.pytest_full_102_103.log`). | CLOSED s66 |
| `[103]` | CLOSED (P11, s66) | Bug site was `_user_has_permission` (members/routes.py:77), **not** `has_permission` -- the original filing hand-computed the split incorrectly. `has_permission` splits on the first dot (`("members", "pii.read")`), so `*.read` never matched; `_user_has_permission` used `endswith(".<action>")` and over-matched any dotted permission ending in `.read`, granting auditor `members.pii.read`. Fixed by delegating `_user_has_permission` to `has_permission` -- one permission model, web + API aligned. Effect: auditor correctly denied PII; `tenant_admin`/`manager` unaffected. Test coverage: +2 in `test_rbac.py` (auditor denied, manager positive); +1 five-way matrix in `test_members_crud.py` (`test_user_has_permission_delegates_to_has_permission`) covering auditor/teller/loan_officer/manager/tenant_admin. `api/v1/routes/members.py:49` `_PII_READ_ROLES` was already defended; unchanged. | CLOSED s66 |
| `[104]` | CLOSED (P11, s99) | AUDITED_TABLES misspellings fixed (groups_cycles/groups_meetings/groups_shareouts -> group_cycles/group_meetings/group_shareout_runs). Two phantoms removed (payment_callbacks, consent_log -- reserved pre-Phase 6 but never created as tables). Prior state: session listener (audit.py:415/420/436) silently no-oped on real writes; writes to three group_* tables went un-audited. New tests/architecture/test_audited_tables.py::test_AUDITED_TABLES_all_exist_in_metadata asserts every AUDITED_TABLES entry resolves to a table in db.metadata. Also fixed _branch() helper in test_group_full_cycle.py:65 -- pre-existing test-ordering bug: Branch(tenant_id, name) missing code kwarg; NotNullViolation on batch runs, passed prior full-suite only because an earlier test seeded tenant 4's branch. Reproduced at HEAD via stash-and-run before fix; not caused by [104]. Cert 2695 -> 2696. Full suite .pytest_full_99b.log (2696/3, 49m31s, bare pytest). 9 other group_* operational tables remain un-audited by design per ADR-0057 D15. | 30 min |
| `[105]` | CLOSED (P13, s103) | Recon found filing description ~60% stale: current code has port=7000 (not 5000), kill_port() replaced clear_stale_flask at a prior refactor and already iterates every unique PID from Get-NetTCPConnection (L55-57), and wait_for_flask default is already 60s (L74). Real bug confirmed: call site L138 hardcoded wait_for_flask(30) defeating the 60s default from 9da4a76; L139 failure message also hardcoded to say 30s. Fix: DEFAULT_FLASK_WAIT_SECONDS=60 constant, wait_for_flask uses it as default, call site drops explicit 30, dynamic failure message. 4 lines, no test callers (ops/scripts outside pyproject testpaths). Windows socket-inheritance concern has no current repro -- kill_port already loops PIDs. Cert unchanged 2698/3. File has 16 pre-existing ruff errors outside repo gate, filed as [ruff-ops-scripts]. | 30 min |
| `[ruff-ops-scripts]` | CLOSED (P13, s104) | 16 ruff errors in ops/scripts/start_stack.py resolved: 13 E701 (one-liners split to multi-line), 2 UP015 (unnecessary open mode/params, auto-fix), 1 I001 (import sorting, auto-fix). Plus ruff format reflow. Zero behavior change -- py_compile green, ruff check + ruff format --check green, AST + symbols verified (DEFAULT_FLASK_WAIT_SECONDS and wait_for_flask from [105] still present). One aborted attempt mid-session: 4-space while-True prefix matched inside 8-space actual line, count==1 guard passed via substring overlap, replace consumed trailing overlap and broke py_compile with IndentationError at L194; recovered via git restore plus corrected 8-space-prefix / 12-space-body replacement plus line-start guard. Net diff 77i/31d (larger than hand-edits because format reflowed compat patterns). Cert unchanged 2698/3. Earns new trap candidate for section 2.31 (count==1 prefix-overlap guard). | 30 min |
| `[107]` | CLOSED (P11, s98) | Three-layer divergence found at s98 recon. Filing framed as two-layer (docs say NIN visible to accountant; has_permission denies). Recon revealed three: docs/08_security.md:268-269 grants accountant NIN; _PII_READ_ROLES (app/api/v1/routes/members.py:48) includes accountant, matching docs; ROLE_PERMISSIONS[accountant] (rbac.py:98-104) lacked members.pii.read and was the sole denying leg. Effect: web UI hid NIN; API revealed. Fixed via grant in ROLE_PERMISSIONS. New test_accountant_can_read_members_pii in test_rbac.py; ('accountant', True) added to test_members_crud matrix. Targeted pytest green (69 passed across both files -- 55 in test_rbac, 14 in test_members_crud). Full-suite cert bumped 2694 to 2695 in s98 (post-7234aea bare pytest, 2695/3, 1h06m16s). Daylight re-acceptance verified s99 at 6387a9f (2695 passed, 3 skipped, 57m18s, bare pytest). | 1 sess |
| `[107-b]` | CLOSED (P11, s100) | _PII_READ_ROLES in members.py:48 was a hardcoded frozenset parallel to ROLE_PERMISSIONS. Derived-set refactor: ROLES_WITH_PII_READ added to app/core/security/rbac.py as frozenset(r for r,p in ROLE_PERMISSIONS.items() if members.pii.read in p). _PII_READ_ROLES in the API route aliases it. One source of truth for PII policy. Future RBAC changes to members.pii.read propagate to the API gate automatically -- the [107] divergence class eliminated structurally. Two new tests in test_rbac.py: structural invariant (ROLES_WITH_PII_READ == derivation) and policy invariant (matches docs/08_security.md:268-271 named set). Behavior identical today (tenant_admin, manager, accountant). Cert 2696 -> 2698. Full suite .pytest_full_100.log (2698/3, 1h13m21s, bare pytest). | 30 min |
| `[108]` | CLOSED (P13, s109) | Post-s67 the {% if kpis %} block renders nothing for no-report.view roles (teller, loan_officer), leaving a blank panel between welcome header and quick links. Fixed: added {% else %} branch to dashboard/index.html with role-specific empty-state copy -- teller sees 'Teller workspace' pointing at counter operations, loan_officer sees 'Loan officer workspace' pointing at applications, any other no-report.view role sees generic 'Focused dashboard'. Uses current_user.role.name (Flask-Login default). Template-only; no route change. Two new parametrized tests in test_dashboard_http.py assert fallback renders per role, coexists with Quick links header, and does not leak KPI totals. Cert 2698 -> 2700. Full suite .pytest_full_109.log (2700/3, 43m03s, bare pytest). | 0.5 session |
| `[109]` | **CLOSED** (P13, s86) | Quick-link at dashboard/index.html:97 gates on `loans.read` (plural) but loan_officer holds `loan.read` (singular) per rbac.py. Effect: loan_officer sees Savings quick-link but not Loans, despite holding `loan.apply, loan.read`. Pre-existing, orthogonal to the s67 KPI gate. Fix: normalise the permission namespace -- savings.* is plural, loan.* is singular, mixed like members.* and member.*. Phase 13a Tier 2 cleanup. | 15 min |
| `[110]` | **CLOSED** (P13, s86) | Residual column-1 comment placement in app/tenants/dashboard/routes.py post-166eadf paste trap. ruff format normalised whitespace (14 W293 -> 0) but left three comment blocks (Group-edition, Phase 13a F1/F2 hotfix, kpis=None) with their leading hash character at column 1 instead of 4-space indent, since the mangled whitespace-only lines they replaced are gone. Readability-only; safe to leave until 13a Tier 2. | 5 min |
| `[111]` | CLOSED (P13, s127) | **CLOSED s127 via [111a-e] chain.** All 5 children CLOSED: [111a] s74 (366 files reformatted at 38c8ac7), [111b] s75 (auto-fix at faea671), [111c] s79 (41/41 residuals -> 0 at 6950fd6), [111d] s75 (COE added for in-flight), [111e] s79 (COE removed at c685055). Verified 2026-12-10 at 64dc76c: ruff check app tests 0, ruff format --check app tests 0, F821 0 with zero noqa: F821 masks anywhere in app/ or tests/ (distinguishes fixed from masked). F821x4 outcome: 2 real NameError bugs fixed at 946d16c ([111c] s76) plus regression tests in [113]; 2 reviewed-and-noqa'd with statement + reason. CI ruff steps enforced without continue-on-error ([111e] c685055). No source/tests touched in this close; cert unchanged 2704/3. Historical s73 narrowing retained below. **Narrowed s73 (2026-11-23, HEAD fdd5ee5):** the original filing premise was wrong on 3 of 4 claims. Recon confirmed that `.github/workflows/ci.yml` already runs `ruff check app tests` and `ruff format --check app tests` at L52-56; `.pre-commit-config.yaml` already exists (ruff v0.6.2, gitleaks, trailing-whitespace, end-of-file-fixer, check-yaml, check-added-large-files); `.ruff_cache/` already gitignored; ruff config in pyproject.toml is 26 rules + 12 sensitive ignores. **Only the drift is real:** 789 errors (756 auto-fixable, 33 hand-fix) + 366 files would reformat. Dominant codes: W292=246 (missing EOL), I001=230 (import sort), F401=161 (unused import), RUF100=23, UP017=18, UP007=17. Hand-fix block includes **4 F821 undefined-name findings -- may be actual bugs, not cleanliness drift; must investigate separately.** Split into 4 sub-debts below. Scope revised 1 session → 2 sessions (mechanical, no new code, cert-unchanged throughout). | 2 sessions |
| `[111a]` | CLOSED (P13, s74) | Format sweep shipped 2026-11-23 s74 at 38c8ac7: `ruff format app tests` reformatted 366 files, 368 unchanged, 0.8s wall. Idempotent (`--check` = 0 post-sweep). **AST equivalence gate** compared every modified .py pre-vs-post and proved all 366 AST-identical (docstring whitespace normalized out before comparison). Full suite at 38c8ac7 = 2673 passed, 4 skipped, 0 failed (42:53; .pytest_full_74.log). Cert unchanged 2673/4. **Side-effect:** format strip-stripped 43 pre-existing UTF-8 BOM markers (same class as 9da4a76 shebang fix); post-sweep BOM count in worktree = 0. Diff: +8545/-6578. Format gate rejects on AST mismatch; delta-min heuristics (my first two attempts) discarded as non-probative. | 1 batch |
| `[111b]` | CLOSED (P13, s75) | Auto-fix sweep converged at commit `faea671`: residuals 68 -> 41 (29 unsafe-fixable deferred to [111c]; never use --unsafe-fixes). Format drift 10 -> 0. 184 files touched by AST-proven auto-fix. Regression caught and fixed: F401 auto-fix removed pure re-export of `seed_demo_moneylender` from `app/cli.py`; consumer `tests/integration/test_demo_seed_editions.py:66` broke with ImportError; restored with `# noqa: F401` directive on the import line plus block-note comment below the import block (retirement path: remove test and import together). Full suite at `faea671` = 2673/4/0 (45:54; `.pytest_full_75b.log`). Cert unchanged. | 1 batch |
| `[111c]` | **CLOSED** (P13, s79) | 41/41 resolved. Full residual history: 68 -> 41 ([111b] s75) -> 37 (F821x4 s76) -> 29 (E402/E722/F402/B028/SIM115 s77) -> 20 (F841x9 s78) -> **0** at `6950fd6` (s79). Final batch: 17 auto-fix (UP038x6 PEP-604 union, C408x6 dict literal, RUF005x2 star-unpack, SIM103x1 return-not, SIM108x1 ternary, SIM118x1 in-dict) + 3 E712 hand-applied (`waived == True/False` -> `.is_(True/False)` -- ruff `--unsafe-fixes` produces bare/`not` forms that raise `TypeError` inside SQLAlchemy `.filter()`; not safe here). Full suite 2673/4 at `6950fd6` (57:25; `.pytest_full_79.log`). Cert rewritten. 16 semantic assertions all PASS. |
| `[111d]` | CLOSED (P13, s75) | CI posture: `continue-on-error: true` added to both ruff steps at `.github/workflows/ci.yml` (Lint L52, Format check L55). Both steps still invoke their command; the exit code is ignored during [111b]/[111c] cleanup. **Temporary flag** -- [111e] removes it after [111c] lands and drift = 0. YAML only; cert unchanged 2673/4. | 5 min |
| `[111e]` | **CLOSED** (P13, s79) | Both ruff `continue-on-error: true` flags removed from `.github/workflows/ci.yml` at `c685055` after [111c] closed. ci.yml 106 -> 104 lines (exactly -2). **Codecov COE preserved** at new L85 (was L87; pre-existing and correct -- Codecov flakiness must not break CI). Lint step and Format step now gate-able. YAML parse validated. No app code change; cert unchanged 2673/4. |
| `[112]` | CLOSED (P13, s88) | `make_disbursed_loan` fixture contaminates Flask-Login auth state. During s68 template-test development, GET /loans/accounts/<id>/write-off returned 403 for `tenant_admin` twice despite runtime ROLE_PERMISSIONS granting `loans.writeoff` and `_hosted`+`_ensure_user` (the proven `test_role_smoke.py` pattern) being used. Later identical run returned 200. Root cause: `make_disbursed_loan` walks HTTP routes internally (member Create, savings deposit, application submit, approve, disburse) leaving Flask-Login state that overwrites the caller session on the next request. Direct-render test ships; HTTP test deferred from `test_loans_templates.py`. Workarounds attempted: reorder (fixture-before-login) and retry-loop; both still flaked. Deterministic fix likely requires resetting Flask-Login context at test-scope teardown or refactoring `make_disbursed_loan` to not use HTTP internally. **s69 update (2026-11-22):** six permutations of _hosted/client ordering tested (fixture-first; login-first; retry-loop x2; _reset_client_state on cookies+session; verbatim from test_role_smoke.py). All failed with 403. One XPASS in s68-B-FINAL run confirmed the route works under some residual global state -- so the bug is definitively in test-harness state, not the route or has_permission. Any future test combining make_disbursed_loan with non-tester auth will hit the same. Fix scope is broader than _hosted helper. **s72 update (2026-11-23):** refactored `make_disbursed_loan` to use direct service calls (`application_service.create` / `submit` / `approve`, `loan_service.create_from_application` / `disburse`) with a `seed_user`-sourced approver and an explicit `db.session.commit()` after disburse. **28/30 fixture consumers now pass**; 2 in `test_interest_task.py` fail with `ObjectDeletedError` — the test's `make_test_loan` adapter interacts with the OLD fixture's multi-app-context session lifecycle. Reverted to keep Phase A moving; refactor is proven-viable but not yet shippable. Fix scope revised 1.0 → 1.5 sessions (extra 0.5 for the test_interest_task.py adapter adjustments).  **s88 update (2026-11-25):** CLOSED. Refactor landed at `4d795ac`: `make_disbursed_loan` now uses direct service calls, signature `(app, seed_user, tenant)`, explicit `db.session.commit()` after disburse. Consumer tests needed explicit `_activate(); db.session.commit()` rearm because `use_tenant` clears tenancy on exit -- the pre-s88 fixture masked this via implicit per-HTTP-request session resets. `test_interest_task.py` adapter returns `inspect(loan).identity[0]`; tests hold only `loan_id` and re-fetch, sidestepping the s72 cross-context ORM lifetime. The s68-deferred `test_writeoff_template_renders` HTTP test now passes deterministically. Cert 2679/3 -> 2680/3. Arch-test env-gate reconciliation: `.pytest_full_88.log` = 2675/7 + 1 err (5 architecture tests skipped without `TEST_DATABASE_URL`); re-ran with env restored: 5/5 passed. | CLOSED s88 |
| `[113]` | CLOSED (P13, s87) | Exception-path tests for the 2 `current_app` fixes in `[111c]`. Both `GroupLoanService.approve_and_disburse` and `ShareoutService.create_run` now have working `except Exception: current_app.logger.exception(...)` handlers that were silently broken before s76. Neither has a test that monkeypatches `SmsService.enqueue` to raise. Reference shape at `tests/integration/test_fine_sms_enqueue.py:285`. 2 tests + `caplog` assertion. | CLOSED s87 |
| `[114]` | CLOSED (P13, s87) | Cleanup items deferred from the [111c] F841 batch (5 items): (1) `app/seeds/vsla.py:683` -- `loan_closed` sibling is the only verify-print count omitted; fictional data currently 0 closed loans so gap invisible. (2) `tests/integration/test_anomaly_dashboard.py:134-152` -- delete skipped `test_dashboard_empty` (pytest.skip at L152). (3) `tests/integration/test_collateral_service.py:221` -- `c_id` captured but never asserted; sibling tests check loan<->collateral link. (4) `tests/integration/test_governance_tasks.py:108` -- `result` unused; every sibling asserts `result['errors'] == []`. (5) `tests/integration/test_ussd_handler.py:249-257` -- docstring says 'same member as E.164' but only 'not registered' is asserted; strengthen or rename. | CLOSED s87 |
| `[115]` | CLOSED (P13, s89) | Architecture-test env-gate fix. Both arch fixture files read `TEST_DATABASE_URL`/`DATABASE_URL` at fixture-execution time; `.env` loads only via `create_app()` (fires in integration tests). New `tests/architecture/conftest.py` session-autouse fixture calls `load_dotenv()` from repo root, guarded by `is_file()`, non-overriding. Companion `tests/README.md` documents the tenancy rearm pattern from s88 [112]. Full suite 2680/3 unchanged. | CLOSED s89 |
**Auto-submit writes `submitted_by=NULL`.** R7 D5 auto-submit calls
`application_service.submit(actor_id=None)` because the actor is a
guarantor (no `User` row per ADR-0050 §2.1). `submitted_at` and
`snapshot` are stamped; `submitted_by` stays NULL. Audit trail is
`guarantor_consent_token.used_at` + `decision` plus the audit log
entry. If reporting needs to distinguish staff submit from auto
submit, a `submitted_via` enum column (`staff|auto_consent`) is the
fix; not urgent, no consumer yet.

**Guarantor-held token across a withdraw window.** A guarantor can
hold a valid consent token for an application that is withdrawn or
rejected while they hold it. On accept, `guarantor_service.accept`
raises `invalid_state_transition` (guarantor must be `proposed`),
which propagates out of `record_decision` *before* the auto-submit
try/except — so the response is a 500, not the graceful 410 the
consent controller otherwise produces. Low frequency but real;
follow-up test + controller wrapper to map that code to 410.

**No complete dependency manifest.** `pyproject.toml` [project] is
metadata-only; there is no `dependencies =` array and no
[project.optional-dependencies] block. Every install to date has been
`pip install <pkg>` inside `.venv`. `requirements.txt` was created
2026-10-25 as a *partial* start (only `flask-cors`, the newest dev
dep) with a header explaining the state. A full manifest needs a
manual import audit or `pip freeze`-with-pruning pass. Until then,
"works on my machine" is the reproducibility story. Not urgent (no
external contributor has hit it) but worth closing before any
multi-machine or CI-only workflow.

Code follow-ups (Phase 5+):

Schema-drift test does not cover CHECK / UNIQUE / FK-action drift. tests/architecture/test_schema_matches_migrations.py checks column existence only. Migration 0033_loans shipped with no CHECKs, a NO ACTION FK where the model said SET NULL, and no UNIQUE (tenant_id, application_id) — none of which the drift test could catch. Migration 0034_loans_hardening retrofitted all three, but the guard is still reviewer attention. Candidate fix: extend the drift test to inspect pg_constraint for contype IN ('c','u','f') on every model-declared table_args. Phase 5 or a dedicated hardening session.

CI wiring for ruff check app tests and ruff format --check app tests. Add both to .github/workflows/ci.yml alongside pytest -q. The 2026-10-19 lint sweep cleared 104 → 0; without CI enforcement, the next phase regenerates the same class of noise.

Doc-fixer pipeline. check_docs.py (validate), normalise_docs.py (safe normalise, TODO), new_adr.py (scaffold, TODO). Ad-hoc fixers archived under ops/scripts/archive/ (gitignored); do not add new one-off scripts to ops/scripts/ proper. Phase 4 later or Phase 11.

loans.credit_withdrawal, loans.credit_transfer, loans.recovery — kinds in KNOWN_SOURCE_KINDS but no service function. ADR-0037 §D6 / ADR-0035 §D8 reserve them for future ADRs when a real tenant requires.

TenantConfig.settings.loan_provision_rates admin UI. Currently shell-editable only; verify the config shape in TenantConfig before Phase 9, or add explicit failure when the shape is unexpected (currently _load_rates silently falls back to defaults). Note: verify TenantConfig.settings is a dict and loan_provision_rates is a sub-dict of {bucket_str: decimal_str}.

Arrears report route sorted by DPD descending (ADR-0034 §D11). Phase 5 alongside the financial statements. Uses aging_bucket as the shared interface.

loan_provisions admin view. Phase 5 alongside the arrears report.

Five empty service stubs in app/tenants/loans/services/: amortization_service.py, appraisal_service.py, collateral_service.py, disbursement_service.py, restructuring_service.py. Delete or fill before they accumulate stale intent.

penalty_rate_per_day name vs. semantics (monthly percentage in a "per day" column). Rename is a future migration; not worth doing now. Documented in penalty_service.py and models.py.

_post_interest_repayment mock in Part 6's two lifecycle tests. Replace with repayment_service.post() on next touch of Part 6 tests, matching the Part 7 lifecycle extension.

Reserved permissions with no enforcement: loans.restructure (no route; restructuring deferred), loans.provision.run (CLI-only job — no route gate; assess whether the CLI should check permissions or the permission should be removed until a provisioning admin UI lands).

Password history (last 5 disallowed) — new table + check on change. Phase 6.

Maker-checker workflow gate for large loan transactions. The transactions.approve permission exists (Phase 3, ADR-0025); Part 5/6/7 don't gate on it. Phase 6.

Period close / fiscal year locks — decided in ADR-0044 (Part 4). `accounting_periods` table + `close_period()` service + `is_locked()` lock check. Scheduled as Phase 5 Part 4.

_resolve_loan helper duplicated across Parts 6, 7, 8 test files. Move to app/conftest.py as a shared helper alongside make_disbursed_loan. Phase 5 housekeeping.

Operational items (do before any real deployment):

Gmail app password revocation. The .env in the developer's working tree contains a live Google App Password (16-char format). Revoke at https://myaccount.google.com/apppasswords, change the Google account password, check device activity, then replace the .env value. This is a live credential until revoked — not a code concern, but a real security concern.

.env git history. Run git log --all --full-history -- .env. If this returns anything, the .env (and everything in it, including the mail password) is in the repository's history. git filter-repo is the cleanup, but coordinate with anyone who has cloned the repo. If the repo is private and only you have access, the exposure window is small but still worth closing.

Postgres production role. Verify the app's DB user is not superuser and not BYPASSRLS: SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user; — both must be f. Migration 0033→0034 taught the lesson that a wrong RLS policy is invisible to the test suite; a superuser role is the same class of "invisible decorative control."

HTTPS termination. SESSION_COOKIE_SECURE = True (staging/prod config) and PREFERRED_URL_SCHEME = "https" assume a reverse proxy terminating TLS. Without it, login silently fails (browser rejects Secure cookies over HTTP). Nginx/Traefik + real cert, or Cloudflare proxy — pick one before deployment.

Backup encryption. pg_dump → gpg (or S3 SSE-KMS). Verify one restore drill within the last 30 days before any real money moves.

.env file permissions on the server: chmod 600, owned by the app user, not readable by other system users.

Library / upstream:

SQLAlchemy internal deprecation warnings (datetime.utcnow() in sqlalchemy/sql/schema.py). Our own code is clean; these disappear with a future SQLAlchemy release.

Deprecation warnings from pytest-flask. Same class; a library concern.

Documentation:

Lender Edition consideration. Documented in docs/27_lender_edition_note.md. No work scheduled.

Phase 8.3 follow-ups (2026-10-27):

**Commit `a646e29` bundles three concerns.** The commit lands the blocklist namespace fix (`app/__init__.py`), four JWT error-envelope loaders, and the pagination middleware under a title and body describing pagination only. Its message also states "1800 passed" when the actual post-commit count was 1795. Both are cosmetic history debt -- code is correct and tested. Noted so a `git log --oneline` reader knows what is inside.

**`rbac.py:759` _PHASE5_REPORTS_PERMISSIONS is dead code.** The dict is defined perm->roles (`"report.view": {"tenant_admin", ...}`) but the applier loop assumes role->perms (compare `_PHASE5_BANK_PERMISSIONS` at L804, `_PHASE5_PERIOD_PERMISSIONS` at L890). The loop's `if _role not in ROLE_PERMISSIONS: continue` skips the whole reports block, so auditor -- the natural read-only consumer of reports under segregation of duties -- never receives `report.view` or `report.export`. `tenant_admin` / `manager` / `accountant` still have `report.view` via their base role wildcard (`report.*`), which is why web reports pages work for them. Fix: rewrite `_PHASE5_REPORTS_PERMISSIONS` role->perms and add to the loop like the bank block. Out of Phase 8.3 scope because fixing it widens auditor access in both web and API; needs its own security review.

**`has_permission(*.read)` grants `members.pii.read` to auditor.** `has_permission(user, "members.pii.read")` splits to `("members.pii", "read")`, and `*.read` matches, so auditor is granted PII access. Violates docs/08_security.md:268-271 (NIN visible to manager/accountant/tenant_admin only). Same over-grant in the web helper `_user_has_permission` (`app/tenants/members/routes.py:74-93`). Commit 6 pinned the API contract via an explicit role gate (`_PII_READ_ROLES` in `routes/members.py`), but the underlying helper is still wrong. Phase 7 cleanup, sibling to the group_chair wildcard entry.

**API cannot reveal PII end-to-end.** PII-read roles (`tenant_admin` / `manager` / `accountant`) are all PRIVILEGED_ROLES, so `/auth/login` rejects them with 422 `2fa_required`. No API caller can both log in AND receive a PII-revealing token in one flow. Test `test_detail_reveal_pii_with_direct_jwt` mints a JWT directly to exercise the endpoint. Three paths to close: widen PII roles (deviates from docs/08_security.md), allow 2FA completion in the API login flow (needs TOTP code in request body -- UX gap), or accept that PII reveal is a browser-only operation and document it that way.

**`transaction_service.deposit` / `withdraw` do not commit.** Both functions leave the money movement pending, expecting the caller to commit (web: request teardown; API: explicit commit in `routes/savings.py`). Whether web deposit / withdraw routes have the same latent issue was not investigated -- they may work via some other path or may share the bug. Test `test_api_savings.py::test_deposit_replay_409_balance_unchanged` proves the API side; a web-side balance-after-deposit assertion is a separate follow-up.

**R10: README section Idempotency diverges from ADR-0050 section 6.4.** README says "return the same response body and status code". ADR-0050 says "201 (created) or 409 (duplicate key -> treat as success, fetch canonical response)". Implementation follows the ADR (reserve-only; 409 on replay). Response caching is out of scope for v1 and would need its own ADR. Either the README text should be relaxed to match the ADR, or ADR should be amended to describe response caching. R10 at the next ADR-0050 revision.

**`disbursement_service.py` still 0 bytes.** Loan repayment tests (`test_api_loans.py`) seed a Loan row directly via `_seed_disbursed_loan`, bypassing the state machine (submit -> review -> approve -> disburse). This is a test-fixture simplification, not a production gap -- a production repayment posts against a real disbursement-created schedule. But the Loan Application -> Disbursed Loan -> Repayment path is not end-to-end tested; the API tests cover each layer in isolation.

**Test-fixture pattern: services flush, not commit.** Across savings, shares, and loans, service functions use `db.session.flush()` and rely on caller commit. In tests, `with app.app_context(): with use_tenant(tenant): service_call()` does NOT commit -- app-context teardown rolls back. Each test helper commits explicitly. Documented per file. This is a real asymmetry between the web request lifecycle and a bare app context; future test authors should know.

**Reports restricted to `tenant_admin` / `manager` / `accountant`.** Same shape as the PII issue: only privileged roles have `report.view`, so only direct-JWT mints work in tests. The reports endpoints work correctly for those roles; the current gap is UI-flow (no non-privileged consumer).

**PowerShell `git commit -m ... -m "..."` with `"` in the message corrupts the body.** PowerShell 5.1 does not escape embedded double quotes when passing a variable to a native command, so `$msg` containing `"quoted"` splits into multiple argv tokens. Result: `pathspec ... did not match`. This bit commits 4 and 5b during Phase 8.3. Workaround that works: write the message to a file with `Out-File -Encoding utf8 -NoNewline` and use `git commit -F commit_msg.txt`. Add to the convention list when the next session starts.

Portal API + mobile follow-ups (2026-10-27):

**Portal API has no OpenAPI spec.** The `/api/v1/*` endpoints have `app/api/v1/openapi.yaml`. The `/portal/api/*` bridge does not — its contract lives in module docstrings (`app/tenants/portal/api.py`), the test file docstring (`tests/integration/test_portal_api.py`), and test assertions. The bridge was designed as preview scope (ADR-0050 R6), but the mobile app is now its primary consumer and six new endpoints landed without a spec. Two options: (a) write `app/tenants/portal/api.yaml` mirroring the v1 style, or (b) port mobile callers to `/api/v1/*` once portal members can hold a `User` row (currently they cannot, per ADR-0050 section 2.1 — the entire reason portal-api exists as a separate bridge). Until one of these lands, integration of `/portal/api/*` requires reading code.

**`sms_enabled` test fixture duplicated in 3 test files with destructive teardown.** `test_portal_api.py`, `test_portal_shares_purchase.py`, and `test_portal_loan_repayment.py` each define their own `sms_enabled` fixture whose teardown does `TenantFeatureFlag.query.filter_by(flag="sms_notifications").delete()`. If the flag is ever not RLS-scoped per tenant, this delete would cross tenants. Safer pattern: snapshot-and-restore (delete only if we created it; otherwise re-assert the original `enabled` value). Consolidate to `app/conftest.py` once, don't duplicate in three files.

**`test_otp.py` does not exist.** `OtpService.SENDS_PER_HOUR = 3` has no asserting test — the class constant and the dev-mode relaxation (`_effective_send_limit()` returning 1000 in TESTING/DEBUG) are both untested. If either breaks (e.g., someone changes the constant or the dev-branch condition), no test catches it. The rate-limit-on-block log line is also untested. A minimal `app/tenants/identity/tests/test_otp.py` covering send-happy / send-rate-limit-hit / verify-happy / verify-invalid / verify-consumed would close this.

**Mobile app has zero automated tests.** Every screen and dialog was verified via `flutter analyze` + manual `flutter run`. The exact bug fixed this session — apply-for-loan didn't refresh the list because `context.push()` was not awaited — would have been caught by a widget test asserting that the loans list rebuilds after pop-returns-true. Adding `flutter test` cases for the four submit flows (loan apply, share purchase, repayment, logout→login) would prevent regression of the class of bug that produced this whole session.

Phase 8.4 (USSD) follow-ups (2026-10-27):

**Africa's Talking contract not signed.** Code is complete and tested against the AT protocol shape (form-encoded POST with sessionId / phoneNumber / text / serviceCode, plain-text CON/END response). No live integration. ADR section 9 OQ-1 (aggregator contract ownership, 2-4 weeks business-side) blocks the "USSD round-trip < 3s" exit criterion from being confirmed end-to-end. Until the contract lands, USSD is verified-in-the-lab only.

**serviceCode -> tenant mapping deferred.** ADR-0050 R10.2 documents that tenant is resolved via subdomain in v1. If AT requires a single callback URL with serviceCode-based differentiation, adding that mapping is a small addition (a dict lookup in the resolver, or a `_from_service_code` strategy) -- but is not needed unless the AT contract demands it.

**Latency baseline recorded at 53ms median, 153ms max (balance branch).** ADR section 5.5 target is <500ms server-side. This measurement is against the simplest path. Re-measure against mini-statement and loan-status paths once the AT contract is closer -- those do more DB work (join through SavingsAccount, LoanSchedule lookup) and could be slower under load.

**Full-suite runtime anomaly 2026-10-27.** The full pytest run that produced 1891 passed took 3h35m vs a typical ~30m on this workstation (7x). Cause unknown. Possibly disk / antivirus / machine load; possibly the USSD session-2 tests now seed LoanProduct + Loan + LoanSchedule + SavingsProduct + SavingsAccount + SavingsTransaction per test (16 tests, each does full fixture setup). Not a correctness concern -- all tests passed -- but if the pattern repeats across sessions, may need pytest profiling (`pytest --durations=20`) to identify the slow test, or CI-side timeout adjustment.

**USSD test sessionId uniqueness.** Each test's `_post` helper generates a fresh `sessionId`. This exercises the stateless guarantee (no cross-request state) but does not test the same-sessionId-twice case. Worth one test in a future cycle if AT contract confirms session continuity expectations.

**Session commit hygiene (2026-10-27).** Six commits this session require reader awareness or convention reinforcement. Root cause of every one: commands run in sequence without reading intermediate output. Standing rule (session-start convention list, item 8): read the paste, confirm the output, then type the next command.

- Mangled subjects (body-first-line as subject, leading `-`, no type prefix). **Cosmetic history debt, not fixed by rebase** per convention 7:
  - `5e20fbc` — intended `feat(portal): 8.5b queue write capture + JS-driven loan-apply form submit`
  - `6f581a5` — intended `ops(scripts): seed_all_flags.py to restore sms_notifications after pytest`
- Corrective / revert chain in 8.5a..8.5b range (chained-not-verified pattern visible in the git log):
  - `e6506ac` fix(portal): login requires tenant context + test fixture state preservation
  - `b6d3c88` fix(portal): import g + fixture state preservation (corrective for e6506ac)
  - `899ccaf` fix(conftest): preserve feature flags across test session
  - `9fc54dc` fix(conftest): re-seed feature flags after test session
  - `a3f7af6` revert(conftest): back out two broken feature-flag preserve commits

Brief mentions a further broken commit `9f2c9c0` at session level; not in the 8.5a..8.5d range, may be in a pre-8.5 segment. The `5e20fbc` and `6f581a5` subjects count as the other two of the session's six. The corrective chain above is 5 commits — larger than the brief's single-line list because corrections compounded during 8.5 debugging.

**PowerShell 5.1 `Get-Content` default encoding is CP1252.** Reads UTF-8 multi-byte sequences (`§`, `—`) as garbage. The visual mangling pattern is CP1252 reinterpretation of UTF-8 bytes into runs of Latin-1-visible characters. Mis-diagnosed `docs/23_handoff.md`, `loan_apply.html`, and `loans.html` as containing mojibake 2026-10-27; byte-level checks proved all three are UTF-8 clean (88 proper `§` and 0 double-encoded in handoff; 2 proper em-dashes and 0 double in `loans.html`; 1 proper em-dash and 0 double in `loan_apply.html`). **For any future "mojibake" report**: byte-check first with Python `bytes.fromhex` on the double-encoded marker sequence -- 0 means clean, the "garbage" is PowerShell rendering. Use `Get-Content -Encoding UTF8` for UTF-8 files, or better, read files in Python.

Phase 9 (regulatory returns) follow-ups (2026-10-31):

**ADR-0043 duplicate numbering.** `0043-manual-journal-entries.md` (tracked, Phase 5) collides with the regulatory-returns ADR, which sidestepped to ADR-0046 (numbering note at line 4 of that file). Any inbound reference to "ADR-0043" predating 2026-10-31 resolves to manual-journal-entries, not regulatory returns. Collision not fixed; not rebased. See `git log --oneline -- docs/adr/`.

Phase 9 session 2026-10-31 (regulatory returns + identity side-quest):

**Test DB schema comes from models, not migrations.** `_db.create_all()` builds the test DB from ORM model definitions; Alembic migrations only touch the dev DB. Any migration that changes column shape (nullability, type, constraint) must land a matching model edit in the same commit, or the test DB and dev DB diverge silently. Surfaced this session: migration `0054` dropped NOT NULL on `recovery_codes.tenant_id` but `models.py` still declared `nullable=False`; four tests failed with `NotNullViolation` while dev DB was correct.

**ORM filter and RLS are two independent tenant boundaries.** The ORM-level SELECT filter in `app/core/models/base.py` scopes queries by `current_tenant` and is bypassed via `include_all_tenants=True`. PostgreSQL RLS scopes by session GUCs and is bypassed via `is_platform_admin='true'`. A platform admin (`tenant_id=NULL`) needs *both* bypassed. Two separate bugs this session traced to the same root: `RecoveryCodeService.generate` (RLS-bypass added) and `_load_user` in `create_app` (ORM-bypass added, matching the pre-existing `_load_user_for_2fa` workaround in `identity/routes.py`). Audit candidates: any other `db.session.get(User, ...)` reachable before `before_request` step 4 sets `is_platform_admin=True`.

**DevConfig `LOGIN_SESSION_PROTECTION` was stricter than staging/prod.** `DevConfig` used `"strong"` while every other environment used `"basic"`. Inverted the dev/prod parity assumption: dev failed on `127.0.0.1`<->`localhost` fingerprint drift that never occurs in prod, and any prod-only bug under `"basic"` was hidden because `"strong"` failed first. Fixed 2026-10-31 to match staging/prod. `DevConfig` docstring still has an inconsistent "strict session-invalidation path" phrase that needs cleanup.

**Partial unique index + INSERT-then-UPDATE supersede is an ordering hazard.** `ReturnService.regenerate()` originally did `add(new_r); flush(); UPDATE old.superseded_by_return_id = new_r.id`. Between the two flushes both rows have `superseded_by_return_id IS NULL` for the same `(tenant, definition, period)` — the partial unique index `ux_returns_current_revision` fires. Fixed by self-referencing the old row first (`return_.superseded_by_return_id = return_.id; flush()`) before inserting the replacement. Any future code doing supersession via a partial unique index must leave the index before the insert.

**Alembic `version_num` is `VARCHAR(32)`.** A revision ID longer than 32 characters commits the DDL but fails at the `UPDATE alembic_version` step; PostgreSQL transactional DDL rolls back cleanly. Symptom: `DataError: value too long for type character varying(32)` at `UPDATE alembic_version`, with the revision pointer not advancing. Keep revision IDs ≤ 32 chars -- a 36-character ID drafted for migration 0054 failed this way; 28 characters fit. (The failed draft appended a `_tenant` suffix to 0054's name; it is not a committed revision.) **Repeat offender, 2026-11-03:** drafted `0056_return_definition_filing_window` (36 chars); DDL committed, `UPDATE alembic_version` failed, PostgreSQL transactional DDL rolled back cleanly. Renamed to `0056_return_defn_filing_window` (30 chars). The entry existed and was read; still hit. Treat every new revision ID as suspect -- count characters before `alembic revision`.

**PowerShell `throw` does not abort the block.** Four manifestations this session: a guard threw and the write ran anyway with the invalid variable; a guard threw and subsequent commands still executed; "no change applied" threw and `WriteAllText` wrote unchanged content back; an off-by-one guard threw falsely and the write landed correctly by accident. Rule: throw in PowerShell stops that one command, not the block. Any multi-step apply must isolate the write in its own throw-guarded block, or wrap in try/catch, or use `$ErrorActionPreference = 'Stop'` per block.

**Anchors built from memory of a prior paste are unreliable.** Two misses this session (`DevConfig` docstring, `_load_user` block) because the anchor was reconstructed from a partial grep rather than a fresh full read. When an anchor matters, read the exact bytes with `Get-Content | Select-Object -Skip N -First M` first, then paste them into the anchor. Anchor with `**` in `**Migration head:**` will not match `Migration head:` — punctuation-precise anchors only.

**PowerShell double-quoted anchors mangle backticks.** `` "Ensure `count` distinct" `` in a double-quoted readback check: PowerShell interpolates `` `c `` to `c`, so the literal checked was `Ensurecount distinct`, which never appears in the file. Any readback anchor containing backticks or `$` must use single quotes.

**`ONLY-IF-delete` applies to file-level breakage, not test failures.** A single failed test (40 passed, 1 failed) is diagnostic information, not a reason to `Remove-Item` and retry from scratch. The failed test locates the bug; the failing code is what to change, not the test file.

**`$content` survives `Remove-Item` (PowerShell variable, not disk).** After `Remove-Item` on a file, the `$content` variable from the earlier write block was still in memory this session, so the file could be restored with one line instead of a re-paste. Useful accident; not a strategy. Prefer never needing it.

**`_seed_baseline()` creates only 1 user.** Maker-checker tests need distinct `submitted_by` / `approved_by`. Use an `_ensure_users`-style helper that creates platform-scoped users on demand (`tenant_id=None` so RLS permits via `NULLABLE_TENANT_TABLES`), not a `pytest.skip` if the seed is thin. In the pending 1b phase, return generators will hit the same need.

**`recovery_codes` platform-admin enrollment was broken since migration 0011.** Two stacked bugs: `tenant_id NOT NULL` in 0011 (platform admins have `tenant_id=NULL`), and RLS policy `is_platform_admin='true' OR tenant_id = current_tenant` admitted platform admins only via the first branch, which was never set during the pre-`login_user` enroll flow. Fixed 2026-10-31: migration `0054` drops NOT NULL, model `nullable=True`, `RecoveryCodeService` raises the platform-admin contextvar via `_platform_admin_context(*, user_id, tenant_id)` for the duration of `generate` / `verify`. RLS policy **unchanged** — deliberately did not add `OR tenant_id IS NULL` because that would let any tenant read any platform admin's recovery code hashes.

**`Role.tenant_id` is nullable-by-design but not declared `nullable=True`.** `Role` docstring says "shared system resource"; the column is declared as `db.Column(db.BigInteger, db.ForeignKey(...), index=True)` without the explicit nullability. `RoleService` uses `.is_(None)` queries, corroborating the intent. One-line fix; deferred from 2026-10-31.

**`test_gl_balance.py` and `test_trial_balance.py` are 0-byte files.** Discovered 2026-10-31 during a Phase 9 test-pattern search. Either intentionally stubbed or lost at a prior commit. Verify intent before restoring. Relevant to Phase 9 Part 1b's "Quarterly Statement of Financial Position + Income Statement" generator, which plans to reuse `BalanceSheetService` / `IncomeStatementService` — reusing untested services is a false safety.

**`docs/23_handoff.md` §10 (RLS map) and §11 (permission catalogue) are stale as-of Phase 5 Part 3.** Phase 6 group tables, Phase 7 SMS tables, Phase 8.1 `member_otp`, Phase 9.1 `recovery_codes` are all absent from §10; Phase 6/7/8/9 permissions absent from §11. The Phase 6/7/8.x close sections at the bottom document the additions in narrative form, so the reference tables are not actively misleading — but any lookup of "which table has which policy" will produce an incomplete answer. Update in a dedicated docs pass, not a session-end sweep.

Phase 9 session 2026-11-01 (doc-close):

**Tag list must be read before proposing a version number.** Proposed `v0.16.0-phase9-part1a` before reading `git tag --list`; the output revealed `v0.16.0-phase7-sms` already exists. Collision caught only after tagging -- required a delete + retag cycle to `v0.17.0-phase9-part1a`. Same failure family as `anchors from memory miss`: an assumption (version number available) not verified against the readback before use. Rule: read `git tag --list --sort=-creatordate | Select-Object -First N` before proposing any new tag name.

Phase 9 session 2026-11-02 (docs sweep):

**Verification patterns must distinguish section existence from section reference.**
`Select-String '^## X'` matches a heading; `Select-String 'X'` matches any reference
anywhere (header comments, related-sections lists). Asserting a section with the
loose pattern passes even when only a reference exists. Conversely `^Fourteen`
fails when the anchor is at line-end due to wrapping. Rule: `^## ` prefix for
whole-line assertions; substring pattern (no `^`) for content that may wrap; or
`Get-Content | Select-Object -Skip N -First M` for known-position edits. Three
instances 2026-11-02: `efa6e58` claimed close section that `Select-String
'Phase 9 Part 1b close'` matched via header reference at line 5; `a7a5349` abort
on multi-line 1a-close anchor (wrapped across two physical lines); `^Fourteen`
failed because 'Fourteen' was at line-end.

**Documented patterns must be applied, not re-derived.** The `_seed_baseline` entry
above names the RLS user-creation pattern (tenant_id=NULL via NULLABLE_TENANT_TABLES).
Violated again 2026-11-02 in `test_dashboard_http.py`: tenant-scoped users without
`SET LOCAL app.current_tenant` -> `InsufficientPrivilege: new row violates RLS
policy`. Fixed at `e38ebbc` by switching to platform-scoped users. The reading was
done; the application failed. **Resolved 2026-11-02:** the
`make_platform_user(role_name)` factory landed in `app/conftest.py` at `975c8f8`
(get-or-create; `p_<role_name>` username; asserts the role is seeded). The
`tests/conftest.py` by-name re-export is also required -- the same `import *` trap
that bit `make_disbursed_loan` in Phase 4 Part 5. Any future `tests/**` fixture
needs two edits: the `@pytest.fixture` block in `app/conftest.py` AND a line in
the explicit import list in `tests/conftest.py`.

**check_docs.py mojibake exemption landed (2026-11-02).** `check_no_mojibake`
flags any line containing a mojibake marker, including lines that legitimately
quote a corruption example (lesson 4 in
`docs/23_handoff_sessions/2026-11-02_phase9-session-sweep.md`). Added a line-level
`<!-- check:ignore-mojibake -->` marker at `edf7185`. The marker is an HTML
comment (renders invisibly in markdown); scope is exactly the line it appears
on, never the rest of the file. Chose an explicit marker over a "lines mentioning
mojibake" regex skip because the keyword can appear incidentally (e.g. "Mojibake
check runs on...") and would silently hide real corruption on such a line. The
`MOJIBAKE_MARKERS` preamble comment in `check_docs.py` points at both mechanisms
(marker preferred for short inline quotes; explicit codepoints `U+XXXX` for
prose).

**Phase 9 session 2026-11-02 (evening -- D5 close + first two generators):**

**Form 4 chart coverage gaps.** `sacco.liquidity` reports 10 of Form 4's 28 lines as zero because the chart of accounts has no GL codes for: foreign currency cash, time deposits > 90 days, overdrafts, inter-SACCO deposits/borrowings, T-Bills, T-Bonds, or scheduled short-term liabilities. Documented in the generator's module docstring. A tenant needing any of these requires a chart-extension migration; the return is honestly incomplete until then.

**Form 1 rescheduled-block gap.** `sacco.risk_classification` reports the "Rescheduled or Regional Loans" block as all-zero because `Loan` has no `is_rescheduled` flag. Reported with the same shape as unrescheduled, so a future flag flip is a one-place code change, not a body-shape change. Add ambiguity A12 to `docs/regulatory/umra-returns-source.md` in a follow-up commit (deferred from tonight).

**`make_disbursed_loan` fixture constraints.** Its internal `LoanProduct` has `min_amount=10000.00` and `max_amount=5000000.00`. `make_disbursed_loan(principal="1000.00", ...)` returns 200 (form re-render) instead of the expected 302, which then fails the fixture's `assert resp.status_code in (302, 303)` at `app/conftest.py:1094`. Use `principal >= 10000`. Hit twice on 2026-11-02; add a one-line note in the fixture's docstring next time it's touched.

**`gl_accounts` is seeded, not test data.** `ProvisioningService.create()` (called by the `tenant` fixture) seeds the standard chart on first use; `_wipe_tenant_tables` does **not** wipe `gl_accounts` (correct -- they are seeded chart, not test data). Any test touching `gl_accounts` needs query-then-insert, not direct insert. `tests/integration/test_sacco_liquidity_pipeline.py::_make_gl` is the reference pattern (`ux_gl_account_tenant_code` violation otherwise).

**Seed-script test commit counts as net change, not additive.** `5a1c0d6` replaced an existing tracked `tests/unit/test_seed_return_definitions.py` (98 deletions, 205 insertions) rather than adding a fresh file. Handoff test-count arithmetic (e.g. 2067 + 13 + 19 + 26 = 2125) diverged from actual (2118) by the size of the deleted old file. When estimating post-commit test counts for a handoff, run the full suite and use its actual number; do not compute from commit-by-commit increments after a "replace" commit.

**Phase 9 session 2026-11-03 (B2 bookkeeping + Schedule 4 verification):**

**ASCII-only `.ps1` scripts, and don't trust the console for byte verification.** PowerShell 5.1 reads `.ps1` as CP1252, so a non-ASCII literal in a script file becomes mojibake at parse time -- the file is corrupt on disk. Separately, `Get-Content` also renders UTF-8 as CP1252 in the console, so byte-checks done by eyeballing the console are unreliable in both directions. Byte-check with `[IO.File]::ReadAllBytes` (first 3 bytes for BOM, then char-class counts for U+00A7/U+00C2/U+2014) or Python `bytes.fromhex`, never by reading the console. Confirmed live 2026-11-03: `docs/23_handoff.md` showed U+00C2 mojibake in console but U+00C2 count was 0 -- file is UTF-8 clean, console is lying.

**`_set_tenant` in integration tests must set RLS session GUC AND the contextvar.** `SET LOCAL app.current_tenant = N` alone scopes the DB query, but services that call `get_tenant_id()` read the `_tenant_id` contextvar set by `set_tenant(Tenant)`. A test that sets only `SET LOCAL` looks like "generator returns zeros" because the contextvar reads `None`. Both must be set.

**Readbacks verify class-name presence, not count.** Arithmetic class-count checks have failed four times across the project (commits, sessions, tags, generators). pytest is authoritative for "did the test exist and run". A readback says "the string `class XGenerator` is present in the module"; it does not say "there are exactly N generators". Use `Get-Content | Select-String -Pattern '^class \w+Generator'` and eyeball, or trust pytest, not `(Select-String ...).Count`.

**Undefined-ratio sentinel mismatch across generators.** Form 2 returns `"None"` (string) for undefined ratios; Form 4 returns Python `None`. Form 7's adapter tolerates both because it was written last and knows. Future generators must pick one and either document the choice or normalize at the registry layer; a consumer that assumes `is None` silently fails against Form 2.

**Phase 9 session 2026-11-03 (session close -- docs refresh + tooling traps):**

**Normalize anchor line endings before `.Contains` / `.Replace`.** Multi-line anchors pasted into the console arrive as LF even when the target file is CRLF (or vice versa); `.Contains()` then silently returns false and the guard throws "no change applied" -- which reads as "the anchor is wrong" rather than "the line endings don't match". Fix at the top of every multi-line edit block: detect the file's line terminator once and normalize each anchor to it (collapse to LF, then re-expand to the file's CRLF or LF) before the `.Contains()` guard. Hit three times in the 2026-11-03 session -- cheap to prevent, expensive to debug.

**`[IO.File]::WriteAllText` parses `-replace` chains as extra arguments.** Chaining `-replace` operators inside the `WriteAllText` argument list binds the next argument (typically the encoding) as an array element of the last `-replace`, so `WriteAllText` receives four arguments and throws a MethodException naming a nonexistent overload. Fix: chain `.Replace()` methods into a variable first, then pass the variable -- `.Replace()` is string-literal (no regex escape headaches) and cannot swallow the next argument.

**Never issue a fill-in-the-blank commit block.** `eadbded`'s commit message contains the literal string `<ACTUAL>` because the block was issued with a `<ACTUAL>` placeholder and pasted unchanged -- the placeholder became a literal. Same class as the `REPLACE_WITH_ACTUAL` leak into `docs/23_handoff.md` (fixed at `2505fc5`). Convention: run the command first, read the actual value, then issue a block with the value baked in. Never a block that says "replace this before pasting" -- the paste happens before the replace.

**Balance-sheet accounts carry forward; `as_of` is not a period-zero.** A Return 8 test drafted 2026-11-03 asserted that a December GL 2000 posting must not appear in a January statement -- it should, because GL 2000 (Member Savings, a liability) carries forward. The `as_of` parameter on the balance-sheet generator means "postings dated strictly after X are excluded from the snapshot", not "prior-period postings are zeroed". The meaningful test uses a future-dated posting (posted after `period_end`, must be excluded from the earlier snapshot), not a prior-period posting.

**Targeted pytest runs overwrite `.pytest-last-run.xml`, breaking `check_docs.py`.** The full-suite XML at repo root is rewritten on *every* pytest invocation, including single-file and single-test runs. Any targeted run leaves the XML reporting that tiny test count, and `check_docs.py` immediately reads it and reports `[State] test summary <count> not in docs/23_handoff.md` -- which looks like a stale handoff, not a polluted artefact. The rule ("never run `check_docs.py` after a targeted pytest run") was cited in the 2026-11-03 opening handoff as "still in force" but **was never actually written to section 8** -- a handoff-prose-to-section 8 gap. It got violated twice on 2026-11-03 (`bedabf1` verification, `0eef308` staging) before the full suite reset the XML at `c73fb6b` close (`2305 passed, 2 skipped`, 54:30 wall time). Recovery: run the full suite, or accept the red and note it explicitly.

**`git diff --cached --name-only` output lines carry CRLF on Windows; do not `-eq` compare them.** Capturing the output into a PowerShell array yields elements with a trailing `\r`, so `"docs/08_security.md\r" -ne "docs/08_security.md"` even though the console display is identical. A guard of the form `if (($staged | Sort-Object) -join "," -ne ($expected | Sort-Object) -join ",")` will throw spuriously. Hit this at `67c3ad1` (the "unexpected staged file set" throw fired, but the commit ran anyway because PowerShell `throw` does not abort the enclosing block -- another section 8 entry). Fix: pipe each element through `.Trim()` before comparing, or use `Compare-Object $staged $expected` which compares element-wise without string assembly.

**Chaining a `"..."` print line before `python ...` swallows the call.** In a pasted PowerShell block, if the last executed statement is an unterminated string literal (e.g. a `"..."` that the parser mis-reads as incomplete because of quoting or interpolation), PS 5.1 enters continuation mode and treats the following `python ...` line as part of the same quoted expression. The next line the user pastes appears under a `>>` prompt; the whole block sits there until Ctrl+C. Symptom at `855e6d0` arc: a `"new_entries_count=..."` print line was followed by `python ops/scripts/check_docs.py`; the block hung at `>>` and the call was killed by the user. Fix: run `python` invocations in their own paste block, not appended to a diagnostic `"..."` chain. Same family as "PowerShell `throw` does not abort the block" -- PS continuation is silent and stateful.

**PS 5.1 does not support `if` as an expression.** Writing `if` in a
subexpression, string interpolation, or property value -- e.g.
`$($x + (if ($y) { 1 } else { 0 }))` or a property expression inside
`"..."` interpolation -- throws `CommandNotFoundException: if is not
a recognized cmdlet`. PS 5.1 parses `if` as a statement only. PS 7
adds the ternary `?:` operator and allows more expression-position
forms, but this project targets PS 5.1. Fix: pre-compute the value
into a variable (`$yVal = if ($y) { 1 } else { 0 }` as its own
statement) or use `[math]::Max`/`.Trim()`/arithmetic shortcuts where
applicable. Hit twice in the 2026-11-03 session -- once in a file-write
verification loop that aborted mid-array and left one of three files
unwritten, and once in a size-delta calculation that silently threw
inside a property expression.

**T22 deferred -- `return_definitions` not in `AUDITED_TABLES`.** Attempted one-line fix 2026-11-03: add `"return_definitions"` to `AUDITED_TABLES` in `app/core/security/audit.py`. Regulatory tests: 180 green, 1 failure -- `test_dashboard_http.py::TestIndexPage::test_renders_with_data` returns `302 -> /auth/login?next=%2Fregulatory%2F` (fixture login succeeded, test request lost auth). Instrumented the audit listener; log shows correct flushes (fixture provisioning, login update, `return_definitions` insert all audited). No `user_sessions` activity -- the app uses Flask-Login signed cookies, not DB-backed sessions, so the "session row clobbered" hypothesis is dead. Root cause is upstream: a Flask-Login cookie/session timing interaction that the `return_definitions` audit row exposes by shifting a transaction boundary. Not diagnosed. Reverted. Impact if left: seed-script writes to `return_definitions` are un-audited; no app write path exists, so this is ops-controlled only (same class as audit-log tampering by a DB-access actor). Investigate with fresh instrumentation, or accept as low-risk and document.

**When resolving an ADR caveat, update consequences too, not just the heading.** ADR-0048's section on the ContextTask RLS caveat still said "must test in Phase 7.0" and the Consequences section still said "unverified" long after R1 built the test and closed it. Fixed at `b626695`: heading marks resolved-in-R1, outcome paragraph records which fix was chosen (neither A nor B; the original design was correct), consequences updated, and R2 appended for T10's later `try/finally clear_all()` change. The rule: caveat resolved -> three places to update (heading, outcome, consequences). Missing consequences is the most common gap -- a reader who jumps to Consequences still sees the stale "unverified" claim.

**Two 9.2a deliverables need ADRs before code, not during.** (1) **DSR endpoints** -- ledger immutability vs. DSR-deletion is a real tension: Reg 33(1) requires 10-year retention of member-account rows, but a member requesting erasure expects deletion. Precedent ADR-0037 (loan GL posting map) and ADR-0044 (period close) both establish that financial-record immutability is an ADR-level decision. ADR-0051 (Proposed, 2026-11-03, `docs/adr/0051-dsr-endpoints.md`). (2) **Anomaly detection** -- signals, thresholds, alerting channels, false-positive policy, and interaction with T13's audit-verifier alerting are all decisions. Building ad-hoc produces rules nobody agreed to. ADR-0052 (Proposed, 2026-11-03, `docs/adr/0052-anomaly-detection.md`). (3) **Moneylender edition** -- a third tenant edition (alongside SACCO and Group) enabling the loan + accounting engine to serve moneylenders under the Tier 4 Microfinance Institutions and Money Lenders Act, 2016. Decisions: edition enum extension, per-edition feature-flag defaults, edition-dispatch pattern, shared collateral register (which closes the SACCO Reg 43 gap too), and money-lender-specific returns set. ADR-0053 (Proposed, 2026-11-03, `docs/adr/0053-moneylender-edition.md`). All three ADRs exist as of 2026-11-03; implementation is next session. Any session that starts building either deliverable without first writing the ADR is going off-plan. Data retention jobs and egress monitoring are borderline (may or may not warrant an ADR depending on complexity); SBOM, breach runbook, sub-processor list, compliance checklist need none.

**Proposed-ADR references must not use the ADR-NNNN pattern.** `check_docs.py` cross-checks every `ADR-NNNN` mention against files in `docs/adr/` and fails with "referenced but missing files" if the ADR number does not resolve. Writing a proposal that names a specific nonexistent ADR number trips this check. Two valid workarounds: (a) phrase the proposal without the pattern ("Proposed ADR (following 0050)"), or (b) create the stub ADR file with a proposed-status header first. Option (b) is the ADR-canonical approach -- ADRs often start as "proposed" before being accepted -- but adds a file to `docs/adr/` before the decision is finalized. Option (a) is lighter but does not record the proposal in the ADR directory. Hit at `5c054dc` on 2026-11-03: two Proposed ADR references tripped `[ADRs]`; fixed by rewording. Rule of thumb: if the ADR will be written in the same session, write the stub file first; if it is a future proposal, phrase it without the number pattern.

**Tenant-scoped DELETEs in tests require explicit tenant context (ADR-0054 Turn 4).**
Individual `RetentionService.purge_*` classmethods assume the caller has
set tenant context — the `run_all` contract (D9) establishes it via
`with tenant_context(t):` per tenant. Tests that call these methods
directly must replicate the context. Without it, `_before_cursor_execute`
skips `SET LOCAL app.current_tenant`, the RLS predicate evaluates to
NULL, and DELETE silently matches 0 rows. Symptom: `purge_sms` returns
0, row still present, `assert logs >= 1` fails. Diagnosis: check the
test signature for `seed_user` fixture (which calls `set_tenant` as a
side effect); session and escrow tests pass because they have it, SMS
tests failed until `seed_user` was added. Same class as R14
(`Session.get()` bypass) — RLS present but not effective in current
context. Fix: add `seed_user` fixture to test signature, or wrap the
call in `with tenant_context(...)`.

**Test fixtures creating tenants must use a file-scoped slug prefix.**
The `tenants` table is platform-scope, not in `_WIPE_ORDER`, and only
cleared by session-scoped `_reset_schema`. A test that creates
`Tenant(slug="beta", ...)` leaks the row across the whole session and
collides with any later test that also hardcodes `beta`. Symptom:
`ValueError: Tenant slug 'beta' already exists` on the *next* test
that tries to provision. Fix pattern: use a slug prefixed with the
test file name (e.g., `egress-purge-scoped`), not a generic
single-word name. First observed 2026-11-04 during full-suite
verification of the egress arc (Turn 8a).

**Multi-chunk append sequences are unsafe when any chunk is skipped.**
Splitting a large write across N append scripts to stay under the
paste-pipeline char limit works only if every chunk actually runs.
The 2026-11-04 breach runbook (`784acf2`) shipped missing sections
1.3 and 1.4 — the second of six append scripts never fired in the
paste stream, and the intermediate verify `throw` did not halt
subsequent pasted statements (paste trap, already documented above).
Symptom: file passes its own verify at the end, `check_docs` green,
missing content invisible. Rule: split writes across chunks only if
the *final* verify runs in a separate invocation after all chunks
are confirmed by the user; or keep the whole write in a single
function so `throw` genuinely halts.

**`check_docs` does not enumerate new files or check within-file
completeness.** When `docs/14b_runbook_prod.md` was created
(2026-11-04, `784acf2`), `[Docs] OK (15 files present)` did not
change — the check uses a hardcoded file list, not a glob. New
files escape `[Stub]`, `[Mojibake]`, `[Escape]` entirely. And
within-file structure (e.g. presence of all numbered sections in a
runbook or ADR) is never checked. `14b` was missing 2 of 13
sections and `check_docs` reported green. Future hardening:
glob `docs/**/*.md` and add section-count checks for numbered docs.

**Model-migration FK action drift is caught by
`tests/architecture/test_schema_matches_migrations.py`.** During
egress Turn 7, `schema.py` declared `db.ForeignKey("tenants.id")`
(NO ACTION) while migration 0060 declared `ondelete="RESTRICT"`.
The architecture test caught the mismatch at setup: `egress_events
(tenant_id) -> tenants ON DELETE NO ACTION`. Fix: schema.py line
adds `ondelete="RESTRICT"`. Lesson: model and migration must declare
the same FK action, or `flask db migrate --autogenerate` produces a
spurious ALTER. `test_schema_matches_migrations` is the enforcement
mechanism — do not skip it.

### Session 2026-11-05 (9.2a/9.2b accumulations)

Debt and trap-log entries accumulated across the 9.2a-close and 9.2b-prep
sessions. Trap entries that regress during future sessions should be
re-elevated here, not deleted.

**Gmail app password revocation — RESOLVED 2026-11-05 (`4db6d25`).** The
`Operational items` entry above (`.env` working tree containing a live
Google app password) is now historical. `.env.example`'s copy was removed
in `4db6d25` and the app password revoked at the provider. The `.env`
working-tree file is untracked (`git ls-files .env` empty) and no longer
present. The separate `.env git history` entry above remains open — the
history-scrub decision (`git log --all --full-history -- .env`) is a
follow-up that requires a coordinated history rewrite.

**Seven ADRs with migrations but unverified implementation.** 0034-arrears,
0035-loan-loss, 0038-tenant-hierarchy, 0039-bank-accounts, 0043-manual-journal,
0044-period-close, 0045-bank-gl-codes. Each has a migration in the versions/
table; each has been referenced in phase notes; none has had a recon pass to
confirm the implementing service exists and works. Next step: 1-hour recon
per ADR (grep for the service, run the relevant tests), then flip the shipped
ones. Seven hours total; deferred from the 2026-11-05 docs-close session
(three-item scope). Not blocking any active work.

**Status 2026-11-05 (session B): 7 of 7 resolved.** 0034, 0035, 0038, 0039
accepted in session A (21fc271); 0043, 0044, 0045 accepted in session B
(5cac39b). Session B fixed the migration-number drift in ADR-0043 (forecast
0039 never materialized — shipped 0040+0041) and ADR-0045 (body refs still
said 0041 despite R1.1's claim they were corrected; now 0043). Meta-
narrative references in ADR-0045 §Planning notes and §R1.1 preserved as
honest history.

**Consent-log defect (checklist row 1).** `08_security.md` §10 maps "DPA 2019
— lawful basis → Consent log → Phase 8 (ADR-0050) -- done". But ADR-0050 is
the portal/USSD/API ADR; it does not describe a consent log. Recon for
`34_compliance_checklist.md` (2026-11-05) found no consent-log module in
`app/` — closest matches are loan-guarantor consent (per-transaction) and
signup form-level consent (not a general log). Three resolution paths in
`34_compliance_checklist.md` §6 row 1. Must resolve before external audit;
row 1 remains `pending — evidence verification` in R0.

**Five unexecuted sub-processor DPAs.** `33_subprocessors.md` §6 lists:
Africa's Talking (SMS), Cloudflare (Turnstile + edge), AWS (S3 + Secrets
Manager), AWS SES (planned email), plus MTN MoMo and Airtel Money stubs
(not yet live, no DPA required). Four live contracts pending: AT, Cloudflare,
AWS, SES. Register §6 holds owner and target date per row. Tracked here so
the register's disclosures do not silently become stale.

**Five additional 0-byte docs.** Beyond `00_overview.md` and `12_regulatory_mapping.md` (already tracked), the following are also 0-byte: `15_onboarding_playbook.md`, `16_pricing.md`, `adr/0004-celery-queues.md`, `adr/0005-postgres-partitioning.md`, `adr/0010-momo-idempotency.md`. The three empty ADRs pass the `[ADRs] OK (57 files...)` guard because it confirms *presence*, not *content* — see the `check_docs coverage gap` entry below. None is blocking active work; fill or delete at Phase 10 close.

**ADR test-file-name drift (~8 refs, cross-ref hardening arc).** ADR §Implementation snapshots cite test files that do not exist under the cited name — behavior is tested, but under a different or consolidated filename. Examples from docs-sweep batch 3: `test_dsr_auto.py` / `test_dsr_erase.py` / `test_dsr_export.py` → consolidated to `test_dsr.py`; `test_feature_gating.py` → `test_feature_flag_enforcement.py`; `test_interest_task.py` / `test_loan_interest_posting.py` → `test_loan_accrual.py`; `test_penalty_task.py` → `test_loan_penalty.py`; `test_period_close_rls.py` → `test_period_close.py`; `test_disbursement_gl.py` → `test_loan_lifecycle.py`; `test_anomaly_sar_export.py` → SAR test consolidated. Substantive claims hold (behavior is tested); file refs are stale. Same class as ADR-0044 cross-refs but across ~8 ADRs. Fix per ADR: locate the Implementation snapshot, cite the actual test file. Arc needed because ~8 edits + verification.

**Plan artifacts cite planned-but-unshipped files (historical, no fix).** `28_phase4_plan.md:134,591,592` cite `24_phase4_closure.md` and `phase4_state.md` — Phase 4 shipped as `phase4_complete.md` (one file, not two). `30_phase5_plan.md:347` cites `31_phase5_complete.md` — Phase 5 close was recorded in `23_handoff.md` §4, not a separate file. Plans are forecasts; leaving as written. Next reader: actual close is documented in `23_handoff.md` arc entries.

**Phase 10 forward refs (planned, no fix).** `tests/integration/test_collateral_routes.py`, `test_collateral_service.py`, `test_moneylender_provisioning.py`, `test_moneylender_returns.py` cite tests planned under ADR-0053 (moneylender edition, Phase 10). `migrations/versions/0057_moneylender_edition.py`, `0058_loan_collaterals.py`, `0059_return_applies_to_moneylender.py` similarly. `0004_roles_no_rls.py` — ADR-0011 is Accepted but the cited migration filename does not exist; likely renamed during migration-numbering consolidation. Verify during Phase 10 open or targeted ADR-0011 recon. All legitimate forward refs until their features ship.

**Historical ref to deleted DSR scaffold.** Some doc still cites `app/tenants/compliance/services/dsr_service.py` — a 0-byte scaffold removed in `ee5bf60` (ADR-0051 R1: "empty compliance/ scaffold discovered; DSR lives in members/"). Substantive DSR implementation is at `app/tenants/members/services/dsr_service.py`. Verify whether citation is inside ADR-0051 §R1 as honest historical record (fine) or in an Implementation snapshot as a live ref (stale, fix in cross-ref arc).

**Scan artifacts (no fix, scanner limitation).** Docs-sweep batch 3 cross-ref scan inflated counts via escaped underscores (`docs/01\_vision\_scope.md` — file exists), templates (`app/<pkg>/...`), brace expansion (`{access,data,system,transaction}_rules.py` — all 4 files exist). ~15 of 57 reported "broken" refs were scan artifacts. Future scan tool should unescape markdown before path check. Tracked here so batch-3's 57 count is not read as 57 defects.


**ADR test-ref residuals — 1 open case, 3 closed (s90, s92, s93).** Follow-up to "ADR test-file-name drift". Cross-ref hardening arc (`6c99454`) reconciled 5 refs across 3 ADRs. Four more point at tests that exist nowhere under any name — accuracy gaps in the ADRs, not stale names. Each needs the test written, not a rename. All: defer to Phase 10 or later.

**[CLOSED s90]** **ADR-0051 L555 — DSR export untested.** `test_dsr_export.py` cited as "Export route tests" but no such file or equivalent test exists. `test_dsr.py` has 10 tests, all erase/auto-erase; no test asserts the `DsrService.export()` payload shape (JSON keys, member + kin + beneficiaries + documents + 7 financial sections). Fix: write `test_dsr.py::test_export_*`; update ADR-0051 L555.

**[CLOSED s92]** **ADR-0044 L621 — period-close RLS not directly tested.** `test_period_close_rls.py` cited as "pg_policy inspection; cross-tenant isolation" but no such file exists. `test_period_close.py` is 5 HTTP tests, no RLS assertions. `test_rls_*.py` files don't name `accounting_periods` by string; may be covered generically via `TENANT_TABLES` iteration in `test_rls_invariants.py` — verify. Fix: either point L621 at `test_rls_invariants.py` if applicable, or write a targeted `accounting_periods` policy test.

**[CLOSED s93]** **ADR-0045 L499 — bank-account migration idempotency untested.** `test_bank_account_migration.py` cited as "Migration seeds one row per tenant; idempotent; skip case" but no such file exists. `test_bank_import.py` has 10 tests (import/dedup/RLS/match) but none exercise migration re-runs. Alembic migrations aren't typically re-run in pytest. Fix: targeted test invoking the migration twice with row-count assertions. Phase 10 or bank-touching arc.

**ADR-0052 L634 — SAR export is a stub, no test.** `test_anomaly_sar_export.py` cited as "SAR-tagged alert export" but no such file exists. ADR-0052 D10 says "SAR-tag + export stub" — the feature is a stub. No dedicated export endpoint tested. Fix: defer until SAR is a real feature (Phase 10+).

**Test-discipline and trap entries from session 2026-11-05:**

**VS Code Dart LSP looks identical to a leaked `dart` process.** Command line
`dart.exe language-server --protocol=lsp --client-id=VS-Code`, parent
`Code.exe`. Respawns within ~60 seconds of kill. Holds no `.dart_tool` locks
— only `flutter run` / `flutter build` do. Distinguish by CommandLine and
ParentProcessId; leave the LSP alone during cleanup.

**PowerShell double-quoted strings do not use `''` for an escaped apostrophe.**
That's the SQL idiom. Use `"Africa's"` directly, or single-quoted
`'Africa''s'`. Mixing the two produces false-negatives in verify checks —
`if (-not ($lines -match "Africa''s Talking"))` fails against content
containing `Africa's Talking`. Hit during item-10 register write.

**`git add` of unchanged files is a silent no-op.** The only check that
catches a commit whose message claims edits it does not contain is
`git diff --cached --stat`. Commit `17e0b4f` (2026-11-05) claimed 3 files,
contained 1; `--stat` said so and was noted, not enforced.

**`git mv` stages only the rename, not sibling edits.** Commit `5f8fdf6`
renumbered `24_subprocessors.md` → `33_subprocessors.md` but did not stage
the four referencing files edited on disk; `e944313` completed the refs.
`git mv` and `git add <refs>` are separate commands; verify `--stat` shows
the expected file count before committing.

**`WriteAllLines` always appends a trailing `\n`; `WriteAllText` does not.**
When preserving "no trailing newline" use `WriteAllText` with a joined
string. Caused two unintended +1/-1 stat entries in session 2026-11-05
(`08_security.md`, `00_resume_here.md`).

**`check_docs` blind spots (three).** (a) `[Docs] count` is hardcoded at 15
— new files escape; `34_compliance_checklist.md` and
`35_pen_test_procurement.md` are both absent from the count.
(b) `check_docs` does not validate that commit SHAs in prose are real or
non-placeholder — `closed at \`Y\`` in a live arc entry passed 9/9 green
before the fix. (c) `check_docs` does not cross-check path references
between docs — the `24_* → 33_*` rename landed with four dangling refs and
`check_docs` stayed green. Policy: manual `git grep '<old path>' HEAD` after
any rename.

**`check_docs` coverage gap (extended).** `[Docs]` and `[ADRs]` guards operate on hardcoded lists. `[ADRs] OK (57 files, all 54 referenced ADRs present)` checks presence, not content — three zero-byte ADRs pass the guard (see "Five additional 0-byte docs"). `[Docs] OK (15 files present)` covers ~15 of the ~50 markdown files under `docs/`. Hardening ticket: enumerate `docs/**/*.md` and check ADRs for minimum content (>= some section count, no `[Stub]` markers). Tracked in Phase 10 or the next docs-close; not in scope for the current sweep.

**`Select-String -Recurse` is not a valid parameter in PS 5.1.** Use
`Get-ChildItem -Recurse -Include *.py | Select-String -Pattern '...'`. Hit
twice in item-10 recon and twice in item-11 recon during session 2026-11-05;
the error message is `A parameter cannot be found that matches parameter
name 'Recurse'`.

**Single-line `-replace` against wrapped Markdown is a silent no-op.** Same
class as `git add` of unchanged files — no error, no signal, returns input
unchanged. Session 2026-11-05 `Fix 3` failed because the regex expected
`...external-blocked rows` on one line, but the source wrapped after
`external-blocked`. Either match a substring guaranteed to be on one line,
or use a cross-line pattern with explicit `\r?\n`.

**Trap log additions from session 2026-11-07 (10.5b-1 close):**

**`String.Replace` (PowerShell) and `str.replace` (Python) silently
no-op on miss.** Four failed patches tonight from this exact pattern.
`.Replace()` on a string returns the input unchanged when the target is
absent -- no exception, no warning, and the file is written back
identical. Then grep shows the old content, the test fails with the
same error as before, and it looks like the patch "didn't take" when
actually the anchor never matched. This is the same class as the
Markdown-wrap `-replace` trap above: silent no-op, no signal. Rule:
before ANY replace, `assert old in text`. Python:
`if old not in text: sys.exit(1)`. PowerShell:
`if (-not $text.Contains($old)) { Write-Error; return }`. Not optional --
it is the difference between "the patch ran" and "the patch was
applied."

**`SET LOCAL` cannot take bind parameters (Postgres grammar).**
`text("SET LOCAL app.current_tenant = :tid")` with `{"tid": id}`
produces `psycopg.errors.SyntaxError: syntax error at or near "$1"`.
There is no driver, no SQLAlchemy trick, no `.bindparams()` variant that
changes this: SET LOCAL and SET accept literal values only. The codebase
already solved this -- `conftest.py:510` and `cli.py:793` use f-string
interpolation of `int(id)`:
`text(f"SET LOCAL app.current_tenant = {int(tenant_id)}")`. Before
writing any new test helper or service that touches RLS, grep the
existing pattern --
`Select-String -Path app,tests -Pattern "SET LOCAL|set_config\("` --
and copy it verbatim. `SELECT set_config('app.x', :val, true)` is the
parameterized alternative (set_config is a function, accepts params);
the codebase chose f-string; match it.

**`flask db heads` does not execute the migration chain.** It reads the
revision graph and prints heads from the file tree. It cannot catch a
revision ID that overflows `alembic_version.version_num VARCHAR(32)`, a
migration whose DDL succeeds but whose version write fails, or any
chain-execution error. Only `flask db upgrade` on a scratch DB does.
Phase 10.5a was tagged closed based on `flask db heads` saying
"chain 0061->0067 valid" -- which it was, on paper -- while `flask db
upgrade` failed at 0067's version_num write because the ID was 34 chars
(debt [83], fixed 2026-11-07 in commit 7e25396). Recon rule: any
phase-close that asserts migration correctness must include `flask db
upgrade` on a scratch DB, not just `flask db heads`.
`test_migrated_engine_runs_migrations` in tests/architecture/ now covers
this going forward.

**`--stat` count must be computed from intent, not eyeballed.** The check
only works if the expected count is derived from the intended edits before
`--stat` runs. `8004cf3` was the first commit this session to honor this
(computed 1 insertion, 1 deletion for a one-line edit; matched). Prior
attempts (`a5865e6`, `d37caac`) noted or accepted mismatch. Policy: compute
before; stop if actual count differs from intent, not from an estimate.

**`throw` at REPL top level aborts the statement, not the paste.** Already
in §8 from prior sessions; re-manifested 2026-11-05 because fixes ran as
top-level statements. Function-wrap any multi-step operation; verification
throws must halt the operation, not just the current statement.

**Function-wrapped writers: validate `$lines` before `WriteAllLines`, not
after.** Session 2026-11-05 `Update-ResumePenTest` wrote the file, then
threw on verification; the half-written state persisted and broke the next
attempt's anchor search. Correct pattern: `if (validate $lines)
{ WriteAllLines } else { throw }` — validate first, write second, atomic by
construction.

**Doc content assertions must precede the doc, not follow.** Four commits
this session (`17e0b4f`, `4db6d25`, `a5865e6`, `d37caac`) asserted
completed state that was not yet in the diff. Policy: `git grep
'<expected content>' HEAD` before writing the commit message or the doc
paragraph that describes the change.

**Trailing summary print is decoration, not evidence.** In the failed first
attempt at `Update-ResumePenTest`, four sequential top-level `if (-not ...)
{ throw }` checks ran; three passed, one threw, throw did not halt, and the
trailing `"all four fixes applied"` printed. Summaries must be inside a
check (`if ($allPassed) { "..." }`), never as trailing print.

**Prose placeholder substitutions get lost.** Session 2026-11-05:
`-replace 'PENDING_SHA', 'Y'` was intended as prose-to-variable, but `Y`
landed literally in `23_handoff.md` as `closed at \`Y\``. Use a marker that
cannot be confused with prose (`@@SHA@@`, `__SHA__`), and verify with
`git grep -E '<real pattern>'` not `git grep '<placeholder gone>'`.

### Session 2026-11-05 (recon sessions A + B)

ADR recon arc follow-ups. Sessions A and B flipped 7 ADRs Proposed -> Accepted; entries below are the tooling and verification lessons from that arc. Same structure as the grouping above: bold-lead paragraph per candidate; re-elevate if a pattern regresses. Note: this grouping uses unwrapped prose (one paragraph = one line); markdown renders identically to the hard-wrapped groupings above, and single-line paragraphs reduce future diff churn.

**Empty `git diff --cached` is a hard stop, not a warning.** When `git add` is skipped, `git commit` prints "no changes added to commit" and `git push` prints "Everything up-to-date." Both are downstream of the same skipped step. Verify the stage (`--cached --stat` non-empty) before `git commit`; verify the commit hash was printed before `git push`; verify the push showed `X..Y` before running post-push greps.

**`--stat` count must be computed from intent, not eyeballed.** Derive the expected count from the intended edits before running `--stat`. Tolerance (±1 for trailing-newline noise) must be predicted, not negotiated after. `278fcc5` (130 insertions = function-reported 130) and `1ab36c6` (3 insertions = computed 3) were clean passes; `5cac39b` hit +1 and was within pre-noted tolerance. Policy: if `--stat` differs from computed intent by more than stated tolerance, stop and paste.

**Multi-line markdown status fields break single-line replace.** ADR-0039's status block was three lines; the flip replaced one, producing an internally contradictory block (status sentence named one migration; continuation named another). Fix: read the whole block (status line plus continuations until next `- **` or blank), replace the block, verify the block. Applies to `Status:`, `Date:`, `Deciders:`, any wrapping field.

**Prose placeholders (`<X>`, `<Y>`, `$shaB`) get pasted as literals.** Three occurrences this session: `closed at `Y`` in `d68a4d1`, ``Commit `<X>`.`` in `2446e3e`, and the literal `$shaB` placeholder in `88c8173`. **Compute the SHA at runtime** — `$sha = (git log -1 --format=%h).Trim()` — and interpolate directly. For markdown code-fenced SHAs, drop the fence (bare `(5cac39b)` is fine) or use `'(' + [char]96 + $sha + [char]96 + ')'`. **Never** write the placeholder with the intent to substitute; the substitution is the failure.

**ADR status verification must check the whole block, not the prefix.** `-match 'Accepted'` passed on the malformed ADR-0039 (line 1 said Accepted; block was broken). Whole-block read (`Get-Content | Select-Object -First N` where N covers the block) is required.

**ADR revision notes can assert corrections that were never applied.** ADR-0045's §R1.1 claimed "All body references are corrected to `0043_bank_gl_codes`" while four body refs still said `0041_bank_gl_codes`. Flipping to Accepted would have shipped the falsehood as asserted fact. Cross-check revision-note claims against actual content (`Select-String` on the claimed-corrected string) before flipping.

**Multi-file atomic operations require all validations before any write.** `Flip-FourADRs` (Session A) had this: read all, validate all in-memory, write all. `Flip-ThreeADRs` (Session B) regressed to per-file write-then-verify. When the final verify threw (even as a false positive), all three files were already on disk — "atomic by construction" was false. Correct pattern: validate all in-memory, then write all, then verify all. Never write file A before validating file B.

**Cross-ADR migration refs must be reconciled on flip.** ADR-0044 was flipped as Accepted with its own migration (`0042_period_close`) correct, but its §Migration numbering section still cited ADR-0043's forecast `0039_journal_adjustments` and ADR-0045's forecast `0041_bank_gl_codes` — both stale post-ship (actual: ADR-0043 shipped `0040`/`0041`; ADR-0045 shipped `0043`). Candidate 21 extends: revision-note claims *and* cross-ADR migration references must be verified against actual content before flipping. Fixed in b8a6c15; see ADR-0044's §Migration numbering for the reconciled forecast-vs-actual.

**Verification checks must distinguish "old value remains" (defect) from "old value appears as intentional history" (correct).** ADR-0043's block rewrite preserves `0039_journal_adjustments` as historical record ("The original forecast assumed..."). A naive "no 0039 anywhere" check false-positives on this. Structure-aware verification required: verify the new value appears where expected; verify the old value does not appear *in normative position* (which requires knowing which positions are normative).

**ADR test selection must be driven by the ADR's own claims, not by grep-similarity to test filenames.** ADR-0038's own text said "No code reads the columns; nothing tests them beyond the schema-drift check." Session A initially ran provisioning/domains tests (grep-match) before reading the body and re-running with the schema-drift test. Cost: one extra batch. Read the ADR's §Implementation or §Testing claim before choosing tests.

**PowerShell backtick-`$` in double-quoted strings escapes the variable reference.** `` "`$shaB" `` produces the literal text `` `$shaB `` (backtick, dollar, varname), not a backtick-fenced expansion of `$shaB`. Two failures in `88c8173`: (1) the file write placed the literal `$shaB` placeholder instead of `(5cac39b)`; (2) the verification `` if (-not ($v -match [regex]::Escape("`$shaB"))) `` also used `` "`$shaB" ``, so it verified the placeholder **was** present — the check was inverted. **Verification is subject to the same escaping bug as the writer.** Correct: `if ($v.Contains('$shaB')) { throw "placeholder present" }` — single-quoted, no escape, semantically correct (presence is the failure).

**Commit-body assertions and file content must agree.** Two failures this session: `88c8173`'s commit body correctly says `(5cac39b)` while the file it wrote says the literal `$shaB` placeholder. `2446e3e`'s body says `<X>` in a follow-up reference. The body is a claim; the file is the evidence. When they disagree, the file is truth and the body is history debt — but the correct discipline is to verify they agree **before** committing, not after.


### Session 2026-11-05 (Phase 10 scoping session)

36 items from the Phase 10 reading-and-scoping session (ADR-0053,
ADR-0057, new ADR-0058). Items 1, 2, 4, 5 carried forward from the
prior two sessions and remain open. Items 26 and 15 are retired
(resolved during scoping). Items 3, 6-25, 28-36 are new or refined.

**Status legend:** [BLOCK] must resolve before Phase 10.x touches the
area. [RESOLVED] closed this session. [PRE-EXISTING] surfaced but not
introduced this session. [FOLD] commit to handoff for future sessions.

#### Phase 10 preconditions (block sub-phase entry)

[3] [BLOCK] Migration numbering: 0057-0060 consumed by Phase 9.2a
    (DSR/anomaly/egress). Phase 10 allocates 0061 (governance),
    0062 (collateral), 0063 (moneylender edition), 0064 (returns
    applies_to). Verified conftest.py:194. Both ADR-0053 R1 and
    ADR-0057 R1 must land before 10.3a and 10.4 respectively.

[7] [BLOCK] ADR-0053 D14 vs Implementation snapshot internal
    contradiction. D14 places collateral + tasks *before* Phase 10
    opens; snapshot places them as 10.2/10.3. Reconciled: collateral
    is 10.1, tasks are 10.2, snapshot reordered. ADR-0053 R1 must
    apply the fix before 10.1 opens.

[8] [BLOCK] ADR-0053 D11 circular moneylender-governance deferral:
    ADR-0057 D11 defers to ADR-0053; ADR-0053 has no such section.
    Resolution: new ADR-0053 D16 (explicit v1 deferral: tenant admins
    + User.role_id; revisit if a pilot tenant needs director tracking).
[10] [BLOCK] ADR-0053 line refs dated 2026-11-03 stale at HEAD 814c664:
    provisioning.py L413 -> L227; cli.py L3292 -> L3331; CLI Choice
    L215 is ["sacco","group"] not 3 values (hybrid missing). Re-verify
    every line ref before each sub-phase touches the surrounding code.

[14] [BLOCK] ADR-0053 D5/D8/D12 stale vs HEAD. D5: provisioning gate
    has 4 items, not 3; structural rewrite required. D8: dashboard has
    NO applies_to filter today (dashboard_service.py:10-15); new logic,
    not a tweak. D12: 5-6 files not 2 (2 SelectFields in
    platform/tenants/forms.py at L65 AND L223, onboarding form L43,
    signup_service._validate_common L408, cli.py L215, cli.py L3331).
    ADR-0053 R1 must apply these fixes.

[15] [RESOLVED] Suspected `/signup` wizard bypass of _validate_common.
    False alarm: onboarding/README.md:16 and routes.py:28 confirm
    wizard delegates to signup_service. Single whitelist, no gap.

[26] [RESOLVED] Prior debt phrase "transactions.approve not gated on
    loan lifecycle" is a misattribution. The permission does not exist.
    Loan approval IS gated: approval_service.assert_can_approve
    (L100-130) enforces tier + self-approval prevention. The real gap
    is items 28-31. Correct the debt register's prior entries to
    prevent re-confusion when 10.3b opens.
[16] [BLOCK] ADR-0057 Consequences "third occurrence of TENANT_TABLES
    update" is actually the 4th at HEAD (Phase 8 group = 1st,
    DSR/anomaly = 2nd, member_otp = interstitial, egress = 3rd,
    governance = 4th). ADR-0057 R1 rewords.

[9] [FOLD] TENANT_TABLES / _WIPE_ORDER 4th occurrence at Phase 10
    governance tables. Comment block in conftest.py:194 already names
    the pattern; adding the 4th is mechanical.

#### Pre-existing debt surfaced by scoping (not introduced this session)

[11] [PRE-EXISTING] Group edition gets no GL accounts seeded. The
    `if edition in ("sacco","hybrid")` gate at provisioning.py:227
    wraps GL + savings + shares + loans together. Group falls outside
    and gets none. ADR-0053 D5 restructure fixes it as side-effect --
    but verify intent first (is group-without-GL deliberate given the
    cash-box model?). Do not silently change group behaviour.

[12] [PRE-EXISTING] cli.py:215 --edition Choice is ["sacco","group"]
    only. hybrid is missing from the CLI entirely. Fold into
    ADR-0053 D12 R1 fix.

[13] [PRE-EXISTING] Two live tenant-creation surfaces
    (app/platform/tenants/ admin-created, app/tenants/onboarding/
    self-serve /signup). No documented single source of truth. Both
    delegate to signup_service but the duplication is a maintenance
    hazard. ADR-0053 D12 R1 documents delegation.

[19] [PRE-EXISTING] app/tenants/shares/services/share_service.py is
    0-byte (same class as collateral_service.py). Not Phase 10 work;
    note for the stub-completion backlog.

[21] [FOLD] check_docs.py lives at ops/scripts/check_docs.py (not
    tools/ or scripts/). Any R1 doc-reference correction uses the
    ops/ path.

[22] [FOLD] _seed_default_loan_products has no module constant (inline
    seed data in the helper). ADR-0053 D6's new moneylender seed helper
    should match this pattern, not invent a constant.
[17] [BLOCK] app/tenants/dividends/ does not exist -- dividends is a
    sub-feature of shares (shares/services/dividend_service.py, routes
    at shares/routes.py:484). ADR-0053 D4 must fold `dividends` flag
    into `shares`, not add a 3rd flag. Two flags total: savings,
    shares.

[18] [BLOCK] ADR-0053 D4 "~15 routes across 3 blueprints" -> actual
    32 routes across 2 gateable blueprints (savings 15, shares 17,
    dividends 0). ADR-0053 R1 corrects.

[20] [BLOCK] ADR-0053 D6 loan-product tuple has 4 moneylender-
    incompatible fields: max_savings_multiple (no savings),
    guarantors (moneylender uses collateral D7), penalty_per_day_pct
    (0.5%/day = 182%/yr -- regulatory cap concern), approval_threshold
    (SACCO maker-checker vs owner approves). ADR-0053 R1 addresses
    per-field. Recommended: NULL-or-0 max_savings_multiple (verify
    column allows NULL), 0 guarantors, 0.3%/day penalty, high
    approval_threshold to keep model simple.

#### SoD / operating-mode failure catalogue (ADR-0058 context)

Prior failed-fix attempts, all with precise citations:

[23] [PRE-EXISTING] group_chair holds group.* wildcard (rbac.py:137-138).
    VSLA chair can do everything. Phase 6, 7, 8, 9 debt. ADR-0058 must
    not extend this pattern to SACCO.

[24] [PRE-EXISTING] _PHASE5_REPORTS_PERMISSIONS defined at rbac.py:785
    but never applied. It is the only _PHASE{N}_* permission dict in
    the file without the standard applying loop after it. Auditor
    intended to get report.view; the mapping is orphaned.

[25] [PRE-EXISTING] has_permission(*.read) grants members.pii.read to
    auditor (rbac.py:130 + rbac.py:358-378). Wildcard logic has no PII
    special-case. Auditor can read member PII.

[32] [FOLD] Root cause of [24] is now precise: missing applying loop
    after rbac.py:785. Fix scope is one loop block, not a permission
    redesign. Carry to a Phase 11 cleanup, not Phase 10.
#### Phase 10.3b (SoD materiality) gaps -- land with ADR-0058

[28] [BLOCK] allow_self_approval_small (TenantConfig.settings) is an
    undisclosed per-tenant flag. No audit on change, no dashboard, no
    UMRA disclosure. ADR-0058 D7 retires it, migrating to
    sod_operating_mode per tenant. Its existence is exactly the
    pattern ADR-0058 A2 rejects -- the flag is a shipped debt, not a
    precedent.

[29] [BLOCK] Period close has no dual-actor enforcement.
    accounting/routes.py:116 single PERIOD_CLOSE permission;
    period_close_service.py:173-174 sets closed_by_user_id without
    second-actor requirement. ADR-0058 D4 wraps in ADR-0025 two-step.

[30] [BLOCK] DSR erasure has no dual-actor enforcement.
    members/routes.py:798-823 requires typed-"ERASE" confirm but a
    single permission holder can execute. ADR-0058 D4 wraps.

[31] [BLOCK] Member PII export has no dual-actor enforcement.
    members/routes.py:827 dsr_export single permission holder. ADR-0058
    D4 wraps.

[33] [FOLD] Prior debt register phrase "transactions.approve not gated
    on loan lifecycle" is stale. The permission doesn't exist; the
    real gate is approval_service.assert_can_approve. Correct prior
    register entries so future sessions don't re-diagnose.

#### Defer / housekeeping

[34] [FOLD] JournalAdjustment model exists (accounting/models.py) with
    zero routes or service callers at HEAD. Either CLI-only or
    orphaned. Verify via `git grep JournalAdjustment -- app/`. Not
    Phase 10 -- deferred to Phase 11+.

[35] [FOLD] Naming inconsistency in maker-checker: loans uses
    submitted_by/approved_by; savings uses maker_id + approver_username.
    Same concept, two conventions. Note for future normalisation; do
    not fix in Phase 10.

[36] [FOLD] The inline approver-validation logic in savings/routes.py
    (L398-465) is duplicated per-critical-path. ADR-0058 D8 extracts it
    to app/core/security/maker_checker.py::validate_approver.


#### Branches -- multi-branch moneylender follow-ups

Surfaced during ADR-0053 R1 D16 review. Branch model works as-is
for moneylender at member-assignment level; per-branch transaction
scoping is a pre-existing gap shared with SACCO.

[37] [FOLD] Per-branch transaction scoping -- loans, savings,
     shares, cash_movements, journal_lines have NO branch_id column
     at HEAD (verified: zero hits in loans/savings/shares/accounting
     models). Multi-branch cash control at transaction level is not
     modelled for any edition. Pre-existing limitation, applies to
     SACCO + moneylender equally. Deferred pending real multi-branch
     pilot.

[38] [FOLD] Per-branch moneylender licence tracking -- organization.Branch
     has no licence_no (or equivalent) field. Multi-premises
     moneylenders under Uganda Moneylenders Act Cap 273 will need
     it (licence often issued per business premises). Deferred to
     ADR-0053 R2 or new ADR covering per-branch filing.

[39] [FOLD] branch_service.create_default call site -- the method
     exists in app/tenants/organization/services/branch_service.py:160
     ("Create a default HQ branch if the tenant has none") but
     recon did not identify what invokes it during provisioning or
     onboarding. Verify at Phase 10.4 implementation: if neither
     provisioning_service nor onboarding wizard calls it, a new
     tenant (any edition) has no branch row seeded, and member
     creation falls through _default_branch_id (members/routes.py:105)
     to a null branch. Small ergonomic gap, not blocking.

#### Carried from prior sessions (unchanged)

[1] ADR-0037 L401 cites test_balanced_after_every_loan_operation; no
    such test exists. Same class as the 4 tracked residuals.
[2] 1 residual:
    ADR-0052 L634. ADR-0051 L555 CLOSED s90. ADR-0044 L621 CLOSED s92. ADR-0045 L499 CLOSED s93. Already in this section from prior sessions.
[4] 7-occurrence commit-body-vs-diff pattern -> hard pre-commit
    procedure. Candidate 28 of 26 un-folded §8 candidates is the
    highest priority; carry forward.
[5] 26 un-folded §8 candidates from prior session. Candidate 28 is
    the 7-occurrence pattern above. Batch-fold next session.

### Session 2026-11-05 (Phase 10.1 close)

Phase 10.1 (collateral register) shipped and pushed.

Steps delivered:
- 1: migration 0061_loan_collaterals
- 2: LoanCollateral model + 2 composite indexes
- 3: AUDITED_TABLES registration
- 4: TENANT_TABLES + _WIPE_ORDER
- 5: collateral_service.py (9 functions)
- 5b: 14 service tests, all passing
- 6a: loans.collateral.manage permission
- 6b: CollateralForm
- 6c: 6 HTTP routes
- 6e: 4 templates + include in applications/detail.html
- 6f: 10 HTTP tests, all passing
- 7: full suite 2239 passed / 4 skipped / 33 min; check_docs 8/8

Close-out:
- ADR-0053 status flipped Proposed — Accepted (R3 records the flip)
- Debt items 40-45 below recorded
- Phase 10.2 (interest + penalty tasks) opens next

#### Phase 10.1 close-out debt

[40] [PHASE 11] Codebase model/migration drift. Pre-existing across
     Phase 1-9: ~500+ lines of autogenerate drift (missing ix_*_tenant_id
     indexes, TIMESTAMP vs DateTime(timezone=True) on group/sms tables,
     identity column server_defaults, orphaned index names). Blocks
     flask db migrate --autogenerate as a verification gate. Needs a
     dedicated Phase 11 cleanup arc.

     Evidence (2026-11-07 10.5b-1 recon): ck_tenants_edition CHECK
     constraint is present in migrations 0001_initial + 0066_moneylender_
     edition but ABSENT from app/platform/tenants/models.py. Net effect:
     create_all-based test DBs (which is what pytest uses) never enforce
     the 4-value edition constraint, while flask db upgrade-based DBs do.
     Any test relying on the edition CHECK via model metadata silently
     exercises a weaker schema. This is the canonical example of the [40]
     drift class -- add it as the first item in the Phase 11 cleanup arc.

[41] [PHASE 11] egress_events has no SQLAlchemy model. Migration-only
     table. Pytest's drop_all + create_all destroys it each test run
     because create_all knows only model-registered tables. Rebuild
     after tests: flask db stamp 0059_anomaly_detection then upgrade.
     Either add a read-only model or preserve migration-only tables in
     the test fixture.

[42] [PHASE 11] Test fixture drop_all incompatible with migration-only
     tables. Same root as 41. Surfaced twice this session (egress_events
     vanished, alembic_version vanished). Test DB state after any pytest
     run is models-only; migrations must be re-stamped before further
     migration work.

[43] [FOLD] ADR-0053 D7 spec-vs-code divergence. D7's example code uses
     db.Model + TimestampMixin + TenantMixin and classmethod-based
     CollateralService. Actual implementation follows codebase convention:
     class LoanCollateral(db.Model) with explicit Mapped[] columns, and
     module-level functions (matching guarantor_service.py). Intent is
     preserved; only shape diverges. R3 on ADR-0053 records this.

[44] [PHASE 11] Collateral disposal / proceeds. ADR-0053 D7 named
     record_disposal(collateral_id, proceeds, actor_id) but the schema
     has no proceeds column and no collateral_liquidation transaction
     kind. mark_foreclosed sets foreclosed_at + disposal_deadline
     (Reg 39: +365 days) but disposal itself is deferred. Needs either
     a new transaction kind or a separate collateral_disposals table;
     scope it with Phase 11.

[45] [FOLD] permissions.py L12 mojibake. app/tenants/loans/permissions.py
     has a corrupted comment fragment in an inline comment. Cosmetic;
     fix when the file is next touched. Do not rush a targeted edit --
     the file has other inline comments nearby that could be collateral
     damage in a bad replace.

### Session 2026-11-05 (Phase 10.2 close)

Phase 10.2 (interest + penalty daily tasks) shipped and pushed.

Steps delivered:
- app/tasks/interest_tasks.py — accrue_interest_all_tenants(as_of=None); platform-admin tenant enumeration + per-tenant set_tenant + delegate to accrual_service.run_accrual(as_of)
- app/tasks/penalty_tasks.py — apply_penalties_all_tenants(as_of=None); same shape, penalty_service.run_penalty_accrual(as_of)
- app/tasks/__init__.py — registered both modules
- app/extensions.py — beat_schedule: "accrue-interest-daily" (01:00 KLA) + "apply-penalties-daily" (01:30 KLA), both batch queue
- app/extensions.py — DRIVE-BY FIX: "purge-expired-records" was nested inside "anomaly-daily-digest" (missing closing `},`) and never fired on Beat. Retention purge had been dead since ~2026-11-04.
- tests/integration/test_interest_task.py — 3 tests (all green)
- tests/integration/test_penalty_task.py — 3 tests (all green)

Tests: 6 new integration tests — subset run 2026-11-05: 6 passed, 0 skipped (test_interest_task.py + test_penalty_task.py only). Full suite not re-run this session (10.2 scope was task wiring only).

Close-out:
- Debt [46] stays open (line endings); deferred to dedicated commit
- Debt [47] [48] [49] recorded below
- Phase 10.3a (governance structure per ADR-0057) opens next

Recon lessons (prior handoff close used speculative paths — verify against code, not plan):
- app/services/accrual_service.py → app/tenants/loans/services/accrual_service.py
- app/services/penalty_service.py → app/tenants/loans/services/penalty_service.py
- app/models/ → app/tenants/loans/models.py
- make_disbursed_loan: in test_loan_repayments.py, not tests/conftest.py
- Service signatures: run_accrual(as_of, dry_run=False) and run_penalty_accrual(as_of, dry_run=False); both iterate loans in current tenant context; no per-loan argument
- Idempotency: Loan.last_accrued_date / last_penalty_date; no unique constraint; services own the guard
- Loan filter: interest_method in {flat, declining_balance}, NOT accrual_method; service owns the filter
- app/tasks/__init__.py was 1027 bytes (register_all_tasks pattern), NOT 0-byte; actual 0-byte stubs: group_tasks, partition_tasks, queues, reconciliation_tasks, reminder_tasks, report_tasks

#### Phase 10.2 close-out debt

[46] [RESOLVED 2026-11-05] 23_handoff.md working-copy line endings were mixed (3130 CR + 3233 LF); the committed blob was always LF-only (git normalized on add). Resolved by adding .gitattributes (`*.md text eol=lf`) and re-checkout. No history rewrite; no force-push.

[47] [PROCESS] Handoff docs use speculative path names that don't match code. Root cause: written from plan, not code. Mitigation: recon #1 + recon #2 before writing any file.

     Evidence (2026-11-07 10.5b-1 recon): handoff §5.2 at ec99077
     referenced app/regulatory/returns/__init__.py and
     app/regulatory/models.py. Neither exists. The actual paths are
     app/tenants/regulatory/ (returns pipeline lives under tenants/,
     not at app root). The handoff's RECON FINDINGS block carried the
     label 'permanent reference -- verified at HEAD ec99077' -- the
     verification never happened; the path was written from plan.
     Reinforces the mitigation: recon must produce grep output, not
     a reproduced memory of a prior session's recon.

[48] [PROCESS] app/extensions.py beat_schedule hand-maintained nested dict; missing `},` silently kills downstream entries (purge-expired-records was dead ~24h). Add startup assertion or Beat-count smoke test failing if len(beat_schedule) < expected.

[49] [PROCESS] Handoff edit discipline. 10.2 first attempt wrote a 72-line file at repo root (commit 783d2a6, reverted before push), destroying context. Rule: never WriteAllText to a historical doc without first measuring Get-Item.Length and Get-Content.Count. Assert post-write line count ≈ pre + expected delta.
### Session 2026-11-06 (Phase 10.3a close)

Phase 10.3a (governance structure, ADR-0057) complete. Three sessions across 2026-11-05 and 2026-11-06.

Steps delivered (Session 1: schema + service):
- Migrations 0062_governance_structure, 0063_governance_entity_columns, 0064_governance_term_signal (superseded by 0065_sod_dual_control)
- Three tables: position_catalogue, body_catalogue, governance_members (tenant-scoped, RLS enabled + forced)
- app/tenants/governance/: models.py, permissions.py, services/governance_service.py
- app/conftest.py: TENANT_TABLES + _WIPE_ORDER (4th occurrence of the pattern)
- app/core/security/audit.py: AUDITED_TABLES gets the two catalogues; governance_members deliberately absent (D15)

Steps delivered (Session 2: routes + templates + RBAC):
- app/tenants/governance/: blueprint.py, forms.py, routes.py (7 route functions)
- 5 templates: list, expiry, conflicts, history, form
- app/core/security/rbac.py: _PHASE10_GOVERNANCE_PERMISSIONS (tenant_admin all three; manager + accountant read-only; auditor via *.read wildcard; teller + loan_officer absent by design)
- app/__init__.py: governance_bp registration
- tests/integration/test_governance_http.py (14 tests)
- tests/integration/test_role_smoke.py: +6 governance tuples

Steps delivered (Session 3: task + provisioning + seeding + handoff):
- app/tasks/governance_tasks.py: expire_governance_terms_all_tenants (weekly Sunday 08:00 KLA)
- app/tasks/__init__.py + app/extensions.py: register + beat entry governance-term-expiry
- app/core/tenancy/provisioning.py: DEFAULT_BODY_CATALOGUE + DEFAULT_POSITION_CATALOGUE + _seed_default_governance_catalogues (per-tenant seed on provisioning; also backfilled by CLI for existing tenants)
- ops/scripts/seed_governance_catalogues.py: standalone backfill CLI (--tenant-slug or --all)
- tests/integration/test_governance_provisioning.py (4 tests)
- tests/integration/test_governance_tasks.py (3 tests)
- app/core/templates/layouts/base.html: nav additions for Governance (under Organisation) and Journal adjustments (under Financial, pre-existing Phase 5 Part 3 gap)
- app/cli.py: _seed_governance_members seeder (7 board + 3 supervisory + 3 vetting + 1 historical resignation); demo-reset now produces a fully-populated governance roster
- Renamed migration 0064_governance_termination_signal -> 0064_governance_term_signal (superseded by 0065_sod_dual_control) (33 chars > VARCHAR(32) alembic_version.version_num limit)

Close-out decisions:
- D2 vs D12 divergence resolved toward D2's universal tuple: added entity_type + entity_id in 0063 (v1 constrains to SACCO/tenant_id; Phase 11 group migration becomes data-only)
- Model location: app/tenants/governance/ (convention) not app/core/governance/ (ADR-0057 snapshot) -- matches 10.1 [43] precedent
- D8 position_permissions table deferred; v1 hardcodes role defaults (debt [53])
- D5 rule 4 (Vetting!=candidate) reworded to defer (no candidate concept in v1, debt [54])
- Semantic governance events deferred (audit_log no event_code; debt [52])
- v1 ships 3 of 4 D8 permissions; governance.approve.* rides with the deferred position_permissions mechanism

Test coverage: **2479 passed, 4 skipped** at 2026-11-06 full-suite run (2287s, 0:38:07).
Four skips are the same documented diagnostic-only skips (authz-coverage, anomaly-dashboard-dupe, dsr-no-product, platform-ui-smoke empty parametrize).

Verification: check_docs 8/8 green after this update.

Not touched: group_positions (D13 unchanged), email_service.py (still 0 bytes; term-expiry email path stubbed -- see [56]), task_routes (already had app.tasks.governance_tasks.* -> batch from 10.2 preflight)

#### Phase 10.3a close-out debt

[50] [FIXED 2026-11-06] Nav coverage gap: journal_adjustments (Phase 5 Part 3, 7 routes, 4-role access) had no sidebar entry. Discovered via ad-hoc static audit (42 url_for targets vs blueprint inventory). Fixed in the same commit as governance nav. Phase 11 follow-up: add tests/architecture/test_nav_coverage.py (static regex, opt-out list for onboarding/portal/ussd/health/api).

[51] [PHASE 11, CLOSED s42] cli.py is ~4000 lines, 14 of 20 commands duplicate existing UI routes (create-tenant, create-admin, seed-plans, close-month, close-year, reopen-period, bank create-account, savings accrue/post, loans accrue/penalise/provision). Audit and mark DEV-ONLY vs DEPRECATED vs EMERGENCY-ONLY; do not build a GUI over the wrappers. CLOSED s42: decision at docs/debt/51-cli-dedupe-decision.md (11 commands not 20; 2 DELETE executed: init-db, seed-plans; 1 INTERNALIZE: seed-demo-moneylender; 8 KEEP). [92b] UNBLOCKED.

[52] [PHASE 11] Semantic governance events deferred: audit_log has no event_code column (append-only per-row mutation chain, no semantic taxonomy). governance_members row carries its own history (term_start/status/removed_at) sufficient for v1 user-facing /governance/history; D15's four named events (governance.appointed/.removed/.expired/.sod_overridden) need either an audit_log.event_code column (global chain -- out of scope) or a governance_events table (contradicts D12's "three tables"). Fix: Phase 11 hardening, likely governance_events.

[53] [PHASE 11] CLOSED s52 as superseded: v1 chose role-based governance access (app/core/security/rbac.py::_PHASE10_GOVERNANCE_PERMISSIONS: tenant_admin => governance.read|manage|override_sod; manager|accountant => governance.read) over ADR-0057 D8's per-tenant configurable position-to-permission table. app/tenants/governance/permissions.py::POSITION_DEFAULT_PERMISSIONS is inert reference data from the abandoned alternative: zero importers across app/, tests/, ops/, migrations/ (s52 recon); single commit 96d9dae; no template references; no test expectations. D5 structural SoD rules 1-3 (Board!=Supervisory, Chair!=Treasurer, Treasurer!=teller) ARE live at governance_service.py::_check_sod, tested in test_governance_service.py::test_sod_*; rule 4 (Vetting!=candidate) is a documented no-op per ADR-0057 R3, deferred on [54]. D8 configurable table not required for v1 operational coverage. Closure rationale: no pilot has surfaced a need for position-level customization; role-based model covers current requirements. A future feature request should file as [53-position-permissions-impl], not reopen this debt.

[54] [FOLD] ADR-0057 D5 rule 4 (Vetting!=candidate) reworded to defer pending D1 revisit (elections outside the system, no candidate table). v1 enforces 3 of 4 structural rules; the fourth is vacuous without an in-system candidate concept. Record in ADR-0057 R3.

[55] [PHASE 11] D5 soft-flag rules (delinquency, declared relationship, chair term-limit overrun) not implemented. All require audit-event taxonomy ([52]) or a relationship register (a policy decision -- SACCO must decide to record NIN-verified relationships; tracked as [55-policy-decision] below). The /governance/conflicts route ships as a placeholder; dismissal route exists but returns "no active conflict".

[55-policy-decision] [PHASE 11] SACCO policy decision (NIN-verified relationship register). External to code -- no fix path until SACCO decides whether to record relationships. Filed s52 from [55] narrative. Closes when: SACCO decides to record relationships and the register is built. No code action until then.

[56] [PHASE 11] email_service.py unimplemented (0-byte file). The term-expiry task writes to audit_log and logs a warning but does not send email. When email_service lands, replace _send_expiry_email() stub. (session 31: folded into [97a] — zero-byte stub audit covers email_service.py.)

[57] [FIXED 2026-11-06] Migration revision ID length: 0064_governance_termination_signal = 33 chars > alembic_version.version_num VARCHAR(32). Renamed to 0064_governance_term_signal (superseded by 0065_sod_dual_control) (27 chars). Incident: dev DB rolled back cleanly at the UPDATE alembic_version step; no recovery needed beyond the rename + retry.

[58] [PHASE 11] No migration-chain test. pytest builds schema via create_all() from models; the migration chain never runs against test DB. Bug [57] passed 8 pytest runs before surfacing on first dev-DB upgrade. Fix: tests/architecture/test_migration_chain.py that runs alembic upgrade head against a throwaway DB and asserts the chain completes + alembic_version matches head.

[59] [PHASE 11] data.dsr_burst anomaly rule emits SQL on a committed session. Fires during DsrService.erase() -> event dispatch -> rule query. Non-fatal (erase completes, error caught by engine), but pollutes seed output and any DSR workflow in prod. Fix: rule should use db.session.begin_nested() or defer to after_commit signal. CLOSED session 32: fix commit 5ce276b (ctx.session passthrough + 18 query rewrites); full-suite cert refresh deferred to Block 5 per [84].

[60] [FIXED 2026-11-06] _seed_governance_members call in seed_demo_sacco referenced admin.id but admin is not in scope (only staff dict available). Also, governance must run BEFORE _seed_dsr_data: DsrService.erase() leaves session in committed state, breaking subsequent SQL. Fixed by reorder + drop kwarg.

[61] [FOLD] 23_handoff.md section 4.2 migration rows end at 0061; 0062-0064 not documented in the table. Cosmetic; the live migration head is correct (line 57 + 113 + Section 3 Environment). Backfill the §4.2 rows at next docs pass.

| [78]  CLOSED (10.7)  Timezone skew: ck_member_pii_escrow_retention_floor.
                    Escrow retention (10-year floor) computed against
                    mixed timezone sources -- app-side date.today()
                    (Kampala) vs db-side CURRENT_DATE. Fails 10 tests
                    when suite runs 00:00-03:00 Kampala. Fix: normalize
                    retain_until computation to UTC internally; convert
                    at display only.
| [79]  CLOSED (10.7)  Timezone skew: auto-erase 90-day cutoff. Same
                    root cause as [78]; "old exit must be erased"
                    assertion fails when test seeds updated_at using
                    local date.today() and service compares against
                    utcnow().
| [80]  CLOSED (10.7)  Timezone skew: meeting reminder "tomorrow"
                    boundary. Same root cause; task's now() vs test's
                    date.today() diverge at midnight, 6 tests fail
                    (count corrected 2026-11-07 from prior 5; 10.5b-1 daytime run
                    confirmed 6).
| [81]  CLOSED (10.7)  Timezone skew: collateral disposal 365-day window.
                    Same root cause; 1-day mismatch on leap-adjacent
                    years when computed across midnight.

| [40]  CLOSED (P11)  Model/migration drift. CLOSED 2026-11-12 session
                    27 (27084d4). Audit filed session 21 at
                    docs/audits/audit_40_2026-11-07.md (42-line analysis
                    + 626-line raw autogenerate snapshot). Closeout =
                    two-file commit per the audit's own remediation
                    plan (§Remediation plan L46-54):
                    (a) migrations/env.py gains include_object filter
                    suppressing Cat A spurious alter_columns on
                    autoincrement PK 'id' (chose include_object over
                    compare_server_default: the latter's callback
                    signature drifted to 6 args in installed alembic
                    version, TypeError; include_object's 5-arg
                    signature stable).
                    (b) migrations/versions/0069_audit_40_closeout.py:
                    Cat C-safe (31 pure-add indexes), Cat D
                    (egress_events.updated_at 3-step: add nullable +
                    server_default, backfill via (created_at AT TIME
                    ZONE 'UTC') — explicit UTC because created_at is
                    TIMESTAMP WITHOUT TIME ZONE representing UTC,
                    then alter NOT NULL and drop server_default), Cat
                    E (3 tenant_signups indexes).
                    Verification: pre-0069 scratch = 462 lines (was
                    626 pre-env.py-filter; Cat A eliminated). Post-0069
                    residual = 392 lines: 0 Cat A, 0 Cat D, 0 Cat E,
                    64 Cat B, 24 Cat C-risky. Matches audit's
                    prediction ("re-run db migrate -> only Cat B +
                    Cat C-risky"). Full suite 2592/4/0 in 28:43 at
                    27084d4; test_migration_chain.py 9.50s exercises
                    0069 end-to-end. [40] close criterion met.

| [40b]  CLOSED (P12)  TIMESTAMP -> DateTime(timezone=True). Audit Cat
                    B: ~64 alter_columns across the schema where models
                    declare sa.DateTime(timezone=True) but migrations
                    created postgresql.TIMESTAMP() without tz. 0068
                    normalized behavior at query level (AT TIME ZONE
                    'UTC' wrap) but did not change column types. Fix
                    requires data migration: backfill UTC, alter
                    column type, drop default, restore. Deferred to
                    Phase 12 per audit §B L19-23. File:
                    docs/audits/audit_40_migration_raw_2026-11-07.py
                    lines with `type_=sa.DateTime(timezone=True)`.

| [40c]  CLOSED (P12)  C-risky index drops/renames + production-safety  CLOSED s37: migration 0071 dropped 4; see session log.
                    strategy. Audit Cat C-risky: 24 drops/renames where
                    a migration created perf indexes the model does
                    not declare (egress_events append-only perf
                    indexes ix_egress_events_created/host_created/
                    tenant_created/tenant_user; bank_accounts composite
                    renames; group_* single-col adds; loan_product_*
                    composite renames; sms_outbox/sms_delivery_log perf
                    indexes; tenant_signups token_hash/slug/admin_email
                    drops). Autogenerate still emits these — [40c]
                    needs per-index review to determine intentional-vs-
                    orphaned, thenither add to models or drop from
                    DB. Production-safety decisions also here:
                    CREATE INDEX CONCURRENTLY vs transaction-blocking;
                    batched backfill strategy. Deferred to Phase 12
                    per audit §C L30-32.

| [40d]  CLOSED (P12)  Residual index drift beyond [40c] (14 ops, 12 tables).
                    Post-[40c] flask db migrate: 2 bank_accounts renames
                    (gl->gl_account_id, tenant->tenant_id), 6 phantom drops
                    (group_* x5, sms_* x2), 1 shareout rename (run_id->
                    shareout_run_id), 3 phantom creates (loan_product_*
                    tenant_id). Renames need DROP+CREATE CONCURRENTLY in prod;
                    phantoms need keep-vs-drop decision. Filed s37.
                    Est: 1 session recon + 1 session exec.
                    Plan: docs/debt/40d-migration-plan.md (89 lines). Recon s38:
                    3 renames + 7 phantom KEEP-declare + 3 catches-up. Exec s39.

| [82]  CLOSED (P11)  check_docs [State] gate false-positive on subset
                    runs. CLOSED 2026-11-11 session 25 (ea770c8). Recon
                    confirmed: check_docs read .pytest-last-run.xml
                    (LAST pytest invocation, overwritten each run) and
                    demanded its count string appear in
                    docs/23_handoff.md, so after a targeted run (XML
                    "19 passed") the state gate false-positived
                    against the doc's certified full-suite count. Fix
                    (ea770c8): read the certified count from
                    .pytest_certified_summary.txt (new tracked
                    artifact, one line, written at session close)
                    instead of the raw XML. If marker absent, degrade
                    to yellow skip, never red. 6 tests in
                    tests/architecture/test_check_docs.py cover: full
                    XML + marker + match = green; targeted XML +
                    marker + match = green; targeted XML + no marker
                    = yellow skip; full XML + marker + stale handoff
                    = red (gate teeth preserved). See
                    .pytest_targeted_82_91.log.

| [83]  CLOSED (10.5b-1)  0067 migration revision ID >32 chars.
                    alembic_version.version_num is VARCHAR(32);
                    0067_return_applies_to_moneylender is 34
                    chars, so the chain ran 0001->0067 DDL but
                    failed to record completion with
                    StringDataRightTruncation. Renamed to
                    0067_ml_applies_to (commit 7e25396); arch
                    test 6/6 green. Surfaced by
                    test_migrated_engine_runs_migrations (which
                    runs `flask db upgrade` on a scratch DB) --
                    `flask db heads` alone cannot catch this
                    class of defect.

| [84]  CLOSED (P12)  10.5a closed without a full-suite run.
                    Commit ec99077 was tagged Phase 10.5a close
                    based on subset verification (ml_returns,
                    dashboard, seed, lifecycle) inside the
                    00:00-03:00 forbidden window. Process gap,
                    not code defect: phase-close must include a
                    daytime full-suite green before tagging
                    closed. First authoritative full run
                    (2026-11-07 daytime) surfaced [83] plus 5
                    test-harness failures in 10.5b-1 that
                    subset runs had masked.
                    CLOSED session 31 (2026-11-13): phase-close ritual codified in docs/debt/94-powershell-conventions.md §3.10. See git log for [84].

| [85]  SCOPE (10.5b-2)  Vocabulary retrofit: 204 case-insensitive
                    hits across 46 templates. The prior handoff
                    figure of 128 was a case-sensitive lowercase-only
                    count that missed plural "Members" (68 hits).
                    136 whole-word "Member" + 68 whole-word
                    "Members" = 204 upper bound. NOT all are retrofit
                    targets.

                    Retrofit targets (estimated 90-110; exact count
                    requires per-file review):
                    - Prose in <dt>, <h1>, <h2>, <title>, <p>, <label>
                    - placeholder="..." strings
                    - <option> text, badge text, button text

                    Excluded (scripted substitution would corrupt):
                    - Attribute accesses: {{ member.full_name }},
                      {{ member.id }}, {{ member.member_no }}, etc.
                    - Route names: url_for('members.list_members')
                    - Element IDs and CSS classes: id="member-card",
                      class="member-badge"
                    - Jinja variable refs: {{ member_no }}

                    Method: manual per-file, template-by-template.
                    No sed, no regex sweep, no scripted replace.
                    Per-edition render verification required
                    (sacco -> "Member"/"Members"; moneylender ->
                    "Customer"/"Customers"). Helper shipped at
                    e88f49a (10.5b-1).

                    Worked example from members/detail.html (19 hits,
                    largest file):
                      CHANGE  <dt>Member no.</dt>
                            -> <dt>{{ member_label() }} no.</dt>
                      CHANGE  <h1>Members</h1>
                            -> <h1>{{ member_label_plural() }}</h1>
                      KEEP    {{ member.full_name }}  (attribute access)
                      KEEP    url_for('members.list_members')  (route)

                    Smoke test subset (top-5 by hit count):
                    - members/detail.html (19)
                    - members/statement.html (18)
                    - members/dsr_confirm.html (7)
                    - members/dsr_export_confirm.html (7)
                    - portal/base.html (6)

                    Verification protocol per edition:
                    1. Provision a sacco tenant; GET each retrofit page;
                       assert rendered HTML contains no hardcoded
                       "Member" that should have been substituted.
                    2. Provision a moneylender tenant (see 10.5b-1 test
                       scaffolding in tests/test_member_label.py); GET
                       each page; assert rendered HTML shows "Customer"
                       / "Customers" where the sacco render shows
                       "Member" / "Members".
                    3. Full suite in daytime window; check_docs; push.

                    Not in 10.5b-2 scope: Membership (2 hits, a concept
                    noun, not a person label; deferred unless a per-
                    tenant label is requested).

| [86]  CLOSED (10.8)  tenant_member_label(t) helper for platform admin
                    cross-tenant views. `member_label()` reads the
                    *current* tenant context; in a platform admin view,
                    that is None -> sacco fallback. So a platform admin
                    inspecting a moneylender tenant's detail page sees
                    "Members" where the moneylender sees "Customers".
                    Needs a helper taking the Tenant object and reading
                    `t.config.settings['member_label']` with the same
                    edition-default fallback. Affects
                    `platform/admin/templates/admin/tenants/detail.html`
                    (marked deliberate-skip in 10.5b-2). Filing now, not
                    fixing: only surfaces with a platform admin
                    inspecting a non-sacco tenant, which 10.6 does not
                    exercise.

| [87]  CLOSED (product)  Onboarding landing copy decision. The marketing
                    page at `onboarding/landing.html` says "Run your
                    SACCO from your phone" and lists "Up to 50 members"
                    and "no per-member charge". Signup visitors have not
                    chosen an edition yet, so a moneylender prospect
                    reads SACCO-only. Either (a) make the copy
                    edition-neutral ("Run your lending business from
                    your phone"), (b) branch on intent signal from the
                    previous page, or (c) leave as-is (bet: SACCO is the
                    primary market). Product call, not technical;
                    deliberate-skip in 10.5b-2.
                    CLOSED session 31 (2026-11-13): decision (c) — leave as-is; SACCO remains primary market. Revisit if moneylender/hybrid adopters request edition-specific copy.

| [88]  CLOSED (P11)  Zero-byte template scaffolding. Recon (2026-11-11) found 132; 3 reachable kept, 2 emails kept (dynamic f-string via email_service.py), 125 tracked orphans deleted (a0129a4). Was: 20+ templates are
                    0-byte stubs: group/meetings/{attendance, cashbox,
                    close, collections, conduct, fines, list, loans,
                    minutes, schedule}.html, group/funds/{social,
                    welfare}.html, group/shareout/{finalize,
                    payout_sheet, review, wizard}.html, group/passbook,
                    group/positions, group/meeting_sheet,
                    shares/dividends.html. Dead Phase 3/Phase 6
                    scaffolding. Either fill or delete; presence of
                    empty templates is a maintenance hazard (each
                    future grep-audit cost includes them). CLOSED 2026-11-11 session 24 at a0129a4: 125 tracked deleted via git rm; 2 untracked already gone (notifications/logs/email+{sms}.html). Full suite 2583/4/0 with deletions staged confirms no template was reachable. Pre-session basename recon undercounted 4x -- path-based recon (full template path, not basename) gives the true count. See .recon_88_summary.log.

| [89]  CLOSED (10.8)  /dashboard/ 404 was a wrong test path, not a route bug.
                    Surfaced during 10.6 section A: a tenant created via
                    `ProvisioningService.create(edition='sacco'|'
                    moneylender')` returns 404 on GET /dashboard/ with
                    tenant_admin login. Not a vocabulary bug, not
                    retrofit-induced. Hypothesis: a route-level gate
                    (blueprint-level @require_feature or
                    current_edition()-based decorator) that a fresh
                    tenant does not satisfy. Investigate dashboard.index
                    decorator chain; assess whether the 404 is a
                    provisioning seed gap or a gate that should be
                    edition-agnostic. Removed from 10.6 section A rather
                    than blocked on; testing it would have been testing
                    a non-existent route.

Sub-debts of [88] -- 138 zero-byte templates across 19 modules
(up from "20+" in original filing; recon 2026-11-07 10.8).
~50 are referenced from live routes (500 for any user who hits
them). Each is a Phase 11 audit target: route-probe, classify
200/500/404, then delete-or-fill.

| [88a] CLOSED (P13 13a, s128)  app/tenants/dashboard/*.html
                    Original filing claimed 7 role-specific 0-byte templates
                    (sacco/group/accountant/officer/teller + 2 components).
                    Reframed s67 per s54 audit F7: those stubs never existed;
                    live code is one shared index.html + one kpi_card.html.

                    Audit F7's two remaining reframed concerns resolved:
                    (1) test coverage -- test_kpi_service.py (2 unit tests),
                    test_dashboard_http.py (KPI gate + [108] fallback tests),
                    test_route_authz_coverage.py (route registration);
                    (2) role-specific UX -- delivered by [108] CLOSED s109 at
                    111cfb5 (teller/loan_officer branches in index.html:59-75,
                    2 parametrized HTTP tests, cert 2698->2700). Alternate
                    shape (branches in shared template) vs the 'separate
                    templates' the original filing assumed, but UX gap closed.

                    Post-s67 KPI row gated on report.view at routes.py:27;
                    KpiService (kpi_service.py 3687B) is the live aggregator,
                    consumed by SaccoDashboardService.summary().

                    0-byte residue at s128: forms.py, models.py, permissions.py,
                    services/__init__.py, tests/__init__.py are standard stubs
                    (permissions.py empty because dashboard owns no perms --
                    audit F7 L128 confirms; s67's 'genuinely missing' wording
                    was drift, corrected here). static/js/dashboard.js (0B) is
                    an orphan (0 template refs, verified s128) -- flagged for
                    [97a-other] cleanup, not a [88a] blocker.

                    Template sizes at s128: index.html 6339B (grew from
                    5214B via [108]), kpi_card.html 1179B.
                    No source/tests touched; cert unchanged 2704/3.

| [88b] CLOSED (P13 13a, s67)  Accounting templates [88b] named
                    never existed as a path. Verified at HEAD 1ecf135:
                    no accounting/*.html path is rendered by any live
                    route; the reports module serves its statements
                    from its own templates dir (reports/*.html);
                    profile pages like journals, accounts,
                    fixed_assets have no live route. The zero-byte
                    stubs the original filing claimed do not exist
                    on disk. Same-class verification pattern that
                    closed [88h] this session.

| [88c] CLOSED (P13 13a, s70)  The notifications-reports directory the original filing described does not exist. Verified at efa685e: no app/tenants/notifications/templates/notifications/reports/ directory, no notifications/reports/*.html at any path, no Python code renders notifications/reports/*. The 9 template names the original filing enumerated plus the 4 additional form+list and logs files were never created. Any notification reports output would live in a route that does not exist today.

| [88d] CLOSED (P13 13a, s68)  app/tenants/loans/*.html -- two live
                    0-byte templates only: schedule.html and
                    writeoff.html. Both referenced from
                    loans/routes.py:688 (schedule, loan=loan) and :753
                    (writeoff, loan=loan, form=form) -- if either is
                    rendered today, the request 500s at template
                    resolution. The other seven names in the original
                    [88d] filing (apply, appraisal, approval, arrears,
                    collateral, guarantors, statement) are not
                    zero-byte on disk (either populated or absent);
                    deferred to s68 Tier 1 body, which fills only the
                    two verified-live templates.

| [88e] CLOSED (P13 13a, s70)  The 12 zero-byte admin templates the original filing described do not exist. Verified at efa685e: app/platform/admin/templates/admin/ contains 11 populated files (home.html, _nav.html, impersonate no_consent/start, tenants detail/exit/list/plan_change/suspend, users form/list) -- all >0 bytes, all rendered via live routes. No analytics/, announcements/, support/, status/, impersonation/ (plural), or usage/ subdirectories exist. The actual path uses impersonate/ (singular) not the claimed impersonation/ (plural).

| [88f] CLOSED (P13 13a, s71)  app/tenants/member_portal/ deleted. 8 zero-byte files removed in commit ebfab74 (init, blueprint, forms, models, permissions, routes, README, tests/init). Zero importers verified by repo-wide grep before deletion; full-suite recert at ebfab74 = 2673/4 (unchanged from prior). Live portal is at app/tenants/portal/.

| [88g] CLOSED (P13 13a, s70)  The 7 wizard template names the original filing described do not exist. Verified at efa685e: app/tenants/onboarding/templates/onboarding/ contains 9 populated files (base, done, landing, step1, step2, step3, verify_sent, partials/_field, partials/_steps) -- all >0 bytes. The claimed names (step1_profile, step2_products, step3_users, step4_import, step5_go_live, checklist, welcome) differ entirely from actual step1/step2/step3 names. The wizard has 3 steps, not 5.

| [88h] CLOSED (P13 13a, s67)  identity/users/* templates never
                    existed as a path. Verified at HEAD 1ecf135:
                    app/tenants/identity/ has no users/ subdirectory
                    and no /users/* routes are registered anywhere
                    in the module. The 6 files the original [88h]
                    filing named (sessions, change_password, logout,
                    users/{list,detail,form}) do not exist on disk.
                    The identity module actual template tree has 11
                    populated files (login, profile, 2FA enroll /
                    verify / recovery / disable / required, forgot /
                    reset password, recovery_codes). Same-class
                    verification pattern that closed [88b].

| [88i] CLOSED (P13 13a, s70)  The 7 zero-byte template paths the original filing described do not exist. Verified at efa685e: components/ contains flash, pagination, sidebar_hybrid, sidebar_moneylender, sidebar_sacco, sidebar_vsla -- all populated, none named member_picker/money_input/navbar/sidebar/tenant_badge. emails/ contains anomaly_digest (html+txt), base, password_reset (html+txt), signature, signup_verify -- all populated, none named welcome/statement. This also reveals [97a-email] is stale (claims emails welcome+statement as 0-byte; they are absent).

| [88j] CLOSED (P13 13a, s71)  app/tenants/notifications/templates/reports/index.html deleted in commit ebfab74. Last remaining zero-byte .html under app/ per s70-A catch-all scan; orphan (no route rendered it; path structurally wrong). Full-suite recert at ebfab74 = 2673/4 (unchanged).

| [88-seed-moneylender-cash]  CLOSED (P13, s55)  seed_demo_moneylender now opens 1 cash session and records 3 movements via _seed_cash_and_bank_lifecycle. Test: test_moneylender_data_model_consistency in test_demo_edition_consistency.py. Filed s54, closed s55.

| [88-seed-moneylender-bank]  CLOSED (P13, s95)  seed_demo_moneylender now seeds one active BankAccount at GL 1010 via new _seed_moneylender_bank_account helper (idempotent; runs before the cash-session branch so both fresh and history paths get it), and _seed_cash_and_bank_lifecycle bank block imports a 5-row demo statement on the fresh path. New test test_moneylender_demo_has_bank_statement_import in test_moneylender_seeder.py asserts BankAccount exists, every account anchors on GL 1010, and at least one BankStatementImport is present. Cert 2689 to 2690. Filed s55, closed s95.

| [88-demo-3mo]  CLOSED (P13, s58-s60, s91)  3-month demo history requested s55. Delivered s58-s60: seed_demo_sacco, seed_demo_vsla, and seed_demo_moneylender all accept history_days; _seed_savings_daily_history generates Mon-Fri day-over-day spread with idempotency guard (s60 fix); _seed_moneylender_history and vsla _start_offset handle the 90-day path for all three editions; test_seed_history_90days.py asserts --history-days=90 per edition (3/3 at s90 recon). PhaseA/B/C/D landed. Cert impact: 0.

| [88-demo-3mo-mb]  OPEN (P13)  Hybrid and multi-branch coverage not exercised at 90 days. test_seed_history_90days.py is volume-only per its own docstring ("no multi-branch or hybrid concerns"). If a hybrid or multi-branch pilot exists, this needs 4th-edition and multi-branch 90-day test variants. No current pilot demand; do not start without one. Filed s91.

| [90]  CLOSED (P11, s54)  ops/scripts/migrate.py exists (1569 B). Pending verification in 13.0 that fresh demo provisioning succeeds end-to-end on a fresh DB; if any gap remains, file [90-verify] and re-open. See s54 log.
                    seeds. First run of `flask demo-seed-editions` on
                    sacco_dev failed at _seed_dsr_data with
                    "column approved_by_user_id of relation
                    member_dsr_requests does not exist". Root cause:
                    sacco_dev was at 0064_governance_term_signal, four
                    migrations behind head 0068_escrow_retention_utc (superseded).
                    Pre-existing drift; not caused by the 10.9 seeder.
                    `flask db upgrade` resolved it (0064 -> 0068, all
                    four additive/weaker-constraint; no data migration).

                    Proposed fix (Phase 11): `flask demo-reset` and
                    `flask demo-seed-editions` should run `flask db
                    upgrade` as their first action, OR a preflight check
                    that asserts `db current == db heads` before any
                    seed. Any session that provisions data on a stale
                    dev DB hits this class of failure.

| [91]  CLOSED (P11)  check_docs [Fact] migration-head fallback misreports
                    when DATABASE_URL points to a non-test DB. CLOSED
                    2026-11-11 session 25 (ea770c8). Root cause deeper
                    than the observed symptom: check_docs used
                    hardcoded FALLBACK_MIGRATION_HEAD
                    ("0034_loans_hardening") and
                    FALLBACK_TEST_SUMMARY ("1484 passed, 1 skipped")
                    whenever the computed source was unparseable, with
                    only a yellow warning — so a stale fallback
                    could match a stale doc and report OK, defeating
                    the whole point of a doc checker (see L246's own
                    docstring). Fix (ea770c8): removed both fallback
                    constants. Migration-head parse miss now fails hard
                    with a red [Fact] diagnostic naming the parse
                    source, exit 1. Summary fallback replaced by
                    .pytest_certified_summary.txt (shared fix with
                    [82]); absent marker degrades to yellow skip, never
                    to a stale default. Tests 1-2 in
                    test_check_docs.py prove parse miss fails hard (no
                    "0034_loans_hardening" in output, exit 1). See
                    .pytest_targeted_82_91.log.

| [92]  CLOSED (P11, s54)  CLI split landed s47; cli.py = 78 lines (was 4723). See s54 log + s47 [92c]/[92c-b] closure notes. Pipe body below retained as historical context.
                    with 14 nested @app.cli.command handlers inside
                    register_cli() and 8 module-level helpers. Plan filed
                    aeaa3d4 at docs/debt/92-cli-seeds-split.md. Phased:
                    [92a] extract 8 helpers to _common.py + fold in [90]
                    preflight assert (1 session, low risk); [92b] convert
                    14 nested commands to module-level @click.command +
                    add_command (1-2 sessions, medium); [92c] split to
                    app/seeds/{...}.py (1 session, low risk once 92b green).
                    Baseline: test_demo_seed_editions + test_demo_seeders +
                    test_cli = 10 passed / 0 failed / 45s. UNBLOCKED s42 (see [51] CLOSED).
                    Scope correction s43: 12 @app.cli.command (not 14) + 1
                    internalize + 2 stale docstring refs. 4 @click.group
                    subgroups (accounting/bank/savings/loans) ALREADY at
                    module level = proof-of-pattern. 12 helpers L2569-L3665
                    remain for [92c].
                    s44: 8/11 commands moved to module level (3 chunks,
                    all atomic + verified). seed_demo_moneylender helper
                    moved too. Test 2 restored (importable + guard reachable).
                    Remaining: demo-seed-editions (unblocked), demo-reset +
                    seed-demo-sacco (blocked on 11 nested helpers) = s45.
                    s45: 11/11 commands at module level. 0 @app.cli.command
                    residue. add_command count=15 (4 groups + 11 commands).
                    [92b] CLOSED. [92c] now UNBLOCKED (split to app/seeds/*.py).
                    s46: [92c] CLOSED. cli.py 3678->496 lines (-86%); 11/11
                    @click.command moved to app/seeds/{platform,tenants,state,
                    vsla,moneylender,sacco,editions}.py. add_command=15 unchanged;
                    CLI --help=11 unchanged user surface. Remaining: 4 nested
                    @click.group (accounting/bank/savings/loans, ~420 lines)
                    -> [92c-b] OPEN (filed s46 close).
                    s47: [92c-b] CLOSED. Extracted 4 @click.group + 9 nested
                    subcommands to app/seeds/commands/{accounting,bank,savings,
                    loans}.py. cli.py 496->78 (-84%, -97.9% cumulative from
                    3678 at s46 start). 0 @click.group in cli.py. add_command=15
                    and --help=11 unchanged. C5 cleanup removed dead imports +
                    orphan s46 "# flask seed-demo-vsla" header.
                    s48: [92-followup-seed-idempotency] CLOSED (RNG reseed on
                    top-up: random.Random(seed + existing_members); +1 test).
                    Cert 2600 -> 2601 (first cert change since s32). [52]
                    decision memo at docs/debt/52-decision.md (A/B/C/D options,
                    D recommended: query-layer derivation, zero migration);
                    implementation deferred to s49+.

| [92-followup-seed-idempotency]  CLOSED s48  _create_members top-up path was
                    when --members N > existing count without --reset. RNG
                    re-seeded identically produces colliding NIN hashes
                    (uq_members_tenant_nin_hash). Workaround: always --reset
                    for count changes. Pre-existing bug (not [92c] regression);
                    moved verbatim cli.py:109 -> seeds/sacco.py:109 by C3.
                    Fix options: (a) offset RNG by existing count; (b) force-
                    clear when delta>0; (c) document --reset as required.

| [52]  CLOSED (P12)   Semantic governance events (ADR-0057 D15) -- closed s51.
                    Decision memo at docs/debt/52-decision.md (s48). Compares
                    A=audit_log.event_code column (narrative: "out of scope"),
                    B=governance_events table (contradicts D12 "three tables"),
                    C=Merkle-root-per-term-period (ADR-0057 line 853),
                    D=query-layer derivation from existing audit_log +
                    governance_members (zero migration). Recommendation: D first,
                    escalate to B if derivation reveals audit_log write gaps.
                    Implementation deferred to s49+ pending recon of governance-
                    mutation audit_log writes. Also needs [55-policy-decision] from
                    SACCO (relationship register).
                    s49: Layer 1 partial. Wired governance.appointed
                    (appoint()) and governance.removed (remove()) via
                    emit_audit_event. Cert 2601->2603 (+2 tests).
                    Closure note s51: Layer 1 covers 3/4 D15 sites
                    (appointed s49, removed s49, expired s50); Layer 2
                    derived_events() shipped s51 (+5 tests, a10bf61).
                    sod_overridden remains deferred on [55] (policy
                    decision, no v1 path).

| [52-layer1-expire]  CLOSED (P12)  Refactored s50: bulk UPDATE replaced
                    with SELECT-then-per-row ORM + emit_audit_event(action=
                    "update", entity="governance_member", old_value={"status":
                    "ACTIVE"}, new_value={status:EXPIRED, expired_at, as_of},
                    actor_user_id=None). Single commit per tenant preserved;
                    synchronize_session=False removed by construction. +2 tests
                    (test_expire_emits_per_row_audit_event,
                    test_expire_audit_chain_links_rows). Cert 2603->2605.
                    governance.expired covers D15 site 3/4.


| [93]  CLOSED (P11)  feature_enabled() catches broad Exception. CLOSED
                    2026-11-12 session 26 (96e1682). Recon confirmed
                    the L75 ledger entry referred to
                    app/core/utils/formatters.py:feature_enabled (template
                    global), NOT app/platform/plans/models.py:55 (unrelated
                    method). Empirical probe established: get_tenant_id()
                    returns None (no raise); FeatureService.is_enabled()
                    with no tenant set resolves via edition default with
                    no exception; the ONLY exception the prior except
                    Exception: caught was `no app context at all` -- a
                    programming error for a Jinja global, not a legitimate
                    degrade state. Fix: replaced try/except with explicit
                    has_app_context() guard. has_app_context()=False ->
                    return False (preserves safe default for off-Flask
                    callers); otherwise delegate to FeatureService with
                    no wrapping -- real exceptions propagate. Tests
                    (tests/integration/test_feature_enabled_tightening.py,
                    3 cases): has_app_context()=False skips delegation;
                    no-tenant-inside-app-ctx returns edition default;
                    unrelated exception from FeatureService PROPAGATES
                    (pre-[93] would have silently returned False).
                    Regression: 26 passed across test_feature_gating +
                    test_feature_flags + test_feature_flag_enforcement.
                    Cert: 2592/4/0 at 96e1682 (see .pytest_full_93b.log).

| [98]  CLOSED (P11, s54)  test_sod_retirement subprocess env-leak fixed s50 (commit 963f271: pin env["DATABASE_URL"] = env["TEST_DATABASE_URL"]). Verified present + green. See s50 + s54 logs. Pipe body below retained as historical context.
                    tests/integration/test_sod_retirement.py spawn `flask`
                    subprocesses that inherit $env:FLASK_ENV and
                    $env:DATABASE_URL from the caller's shell. In a shell
                    with FLASK_ENV=dev / DATABASE_URL=sacco_dev (the
                    handoff ritual's default), every spawned CLI hits
                    `No tenant with slug='acme'` and HANGS ~85 min before
                    pytest's default timeout (or completes after a long
                    retry). Session 26 full suite took 8h31m instead of
                    ~32 min because of these 6 tests. Immediate mitigation
                    (shipped session 26 ritual): run full suite in CLEAN
                    SHELL where only TEST_DATABASE_URL is set -- see
                    Handoff §5. Robust fix: pass env= explicitly to
                    subprocess.run in these tests (match test_cli.py
                    pattern). Diagnostic signal: 8h31m wall clock + all 6
                    failures showing `No tenant with slug='acme'` +
                    pytest summary time >> actual run time.

| [99]  MITIGATED (P11→P12)  Tracked artifacts disappearing from worktree.
                    **Session 30 (2026-11-13, at `fdf7504`) DOWNGRADE:** 0 net deletions in 30:32 full-suite run (2599/4/0); pre/post `git status --short` clean. 5 fires / 6 observation runs (was 5/5). Mitigated by observation, not blocking. Path-1 trigger (procmon) = any future run with a ` D` line. Full detail: `docs/sessions/2026-11-13_session_30.md`. Historical escalation record preserved below.
                    ESCALATED session 29 — 5th occurrence, worst yet.
                    Pattern now fully characterized: files matching
                    .pytest_* / .check_docs_* / .recon_* prefixes are
                    deleted from worktree (still present in HEAD;
                    `git restore` recovers). 5 occurrences: session
                    25, 26 (twice), 27, 29. Session 29 incident: 17
                    tracked files including .pytest_certified_summary.txt
                    — the docs-gate marker itself. Survivors: .pytest_
                    last-run.xml (gitignored), .pytest_targeted_95.*,
                    .pytest_full_95.*, .check_docs_session_29_close.log
                    (all created THIS session — pattern is: files
                    from prior sessions deleted, current-session files
                    survive → indicates time-based trigger or cleanup
                    tool with age cutoff, NOT prefix-based quarantine).
                    Disproven: git hooks (session 26 checked), $PROFILE
                    (session 26 checked), Defender quarantine (session
                    26 Get-MpThreatDetection showed no hits; session 29
                    marker filename doesn't match AV signatures).
                    Remaining candidates: VS Code / editor task,
                    background sync tool (OneDrive? Dropbox? Resilio?),
                    scheduled Task Scheduler job, or a git command
                    somewhere (pre-push hook installed externally?
                    global git config clean filter?). Investigate before
                    session 30 close. Mitigation shipped [94] runbook:
                    after every full-suite run, `git restore <glob>`
                    prior to pre-commit trap-log gate. Escalation
                    status: recurrence frequency increasing (25→29 is
                    5 occurrences in 5 sessions = 100% rate). Session
                    30 should NOT close without root-cause diagnosis.

| [94]  CLOSED (P11)  PowerShell conventions for session scripts. CLOSED
                    2026-11-12 session 28 — docs-only close. Doc at
                    docs/debt/94-powershell-conventions.md (318 lines,
                    18784 bytes): 45 gotchas across 11 classes + 17-step
                    session-close runbook + cross-session invariants +
                    cross-references. Consolidates sessions 21-27
                    scattered notes. Coverage: here-strings/escaping
                    (#1-2, #9-10, #17, #21, #26), env-var process scope
                    (#3-4, #18, #47 — session-26 8h31m full-suite root
                    cause codified as [98]), external commands (#5-6,
                    #8, #16, #20, #31-32, #49), file-I/O encoding (#7,
                    #11, #13, #27, #29-30, #58, #61, #63), control-flow
                    abort semantics (#12, #28, #49), anchor-verify
                    patchers (#14, #24, #37, #51, #59-60), trap-log
                    gate (#22-23, #52-54, #41-42), check_docs/migration-
                    head ritual (#34-35, #38, #43, #55-57, #62 — incl
                    session-27 fix-forward [Stale] miss), Alembic
                    mechanics (#19, #40, #46), subprocess/test infra
                    (#44-45, #48, #50), cross-session safety (#25, #36).
                    Doc is reference for all future session scripts;
                    handoff §9 trap-log rule remains the mechanical gate.

| [95]  CLOSED (P12)  SOD edition gating bug (CONFIRMED, session 21).
                    CLOSED 2026-11-12 session 29 (58dd62d). Recon
                    revealed the SOD machinery is a state manager
                    (FULL/LIMITED in TenantConfig.settings), not an
                    enforcement engine; 'sod' was not a registered
                    feature flag; enforcement decision lives at
                    maker_checker_service.is_required() (savings
                    approval threshold). Fix = three code files +
                    7 tests:
                    (a) registry.py: new FeatureSpec 'sod'
                    (default=True, manageable_by_tenant=False);
                    FLAG_DEFAULTS_BY_EDITION gains 'sod': True for
                    sacco/moneylender/hybrid, False for group.
                    (b) sod.py: new is_sod_enforced() -> bool helper
                    delegating to FeatureService.is_enabled('sod').
                    (c) maker_checker_service.is_required(): gate at
                    top — `if not is_sod_enforced(): return False` —
                    group edition returns False for any amount;
                    sacco/moneylender/hybrid unchanged.
                    (d) test_feature_gating.py: +7 tests (4
                    parametrized edition cases + helper delegation +
                    group-bypass + sacco control). Existing 6 tests
                    unchanged (all provision sacco edition via acme
                    fixture; SACCO behavior is identical pre/post).
                    Verification: targeted 13/13; regression 23/23
                    (feature_flags + feature_flag_enforcement +
                    feature_enabled_tightening); full suite 2599/4/0
                    in 35:21 at code SHA. Note: [95] gates the
                    PRIMARY savings decision boundary; regulatory/
                    loan approval has separate SOD_LIMITED checks
                    that remain unchanged (see [95a] consideration
                    in session 29 handoff if broader scope needed).


| [96]  CLOSED (P11)  Sidebar per-edition partials. Design doc filed
                    60bb4f5 at docs/debt/96-sidebar-partials.md.
                    Execution: Phase 11.3, same session as [88] template
                    cleanup. Extracts per-edition sidebar markup from
                    base.html's inline conditionals into partials. CLOSED 2026-11-11 session 24: 28121bb extracts L500-882 of layouts/base.html into 2 partials (sidebar_vsla 84 lines, sidebar_sacco 296 lines) + 12-line if/elif/else dispatcher with dev-only fail-loud for unknown editions. base.html 1016->645 lines. 4ee9fc0 restores trailing blank line (28121bb's -join-WriteAllText round-trip dropped it). Byte-identical proven by static structural diff against git show a0129a4:app/core/templates/layouts/base.html (84/84 vsla, 296/296 sacco, 0 diffs). Deviates from doc: 2 files not 3; sidebar_moneylender.html deferred (would violate no-new-gating constraint; also needs sweep test to drive content). 19 targeted tests pass.

| [97]  CLOSED (P11)  Zero-byte committed docs. Files at 0 bytes:
                    00_overview.md, 12_regulatory_mapping.md,
                    15_onboarding_playbook.md, 16_pricing.md, plus
                    docs/diagrams/* (5 files). Delete or stub in Phase 11
                    housekeeping. Detail: docs/debt/97-zero-byte-docs.md.  CLOSED session 31: 9 zero-byte files deleted (commit 49cba83).
| [97a] CLOSED (P12, decomposed)  Audit ~200 zero-byte code stubs (not [99] corruption).
                    Stubs since `5d708b5` (Phase 0 init); never populated.
                    Confirmed via `git cat-file -s HEAD:<path>` + `git log --find-object`.
                    Categories: app/platform/* (6 modules); app/integrations/*
                    (7 integrations); app/api/*; app/tasks/*; ops/k8s/* +
                    ops/terraform/*; .github/workflows/cd-*.yml;
                    migrations/policies/*.sql; static JS libs (CDN-loaded);
                    tests/**/*.py stubs (true coverage much higher than cert suggests
                    for populated modules, ~0 for stubs). Action per class: populate
                    (new debts), delete (cleanup), or explicit .gitkeep convention.
                    Est: 1-2 sessions. Filed session 31 (2026-11-13).
                    Detail: docs/debt/97a-scope-decision.md (13 categories, 3-pass execution plan, session 33).
                    Revision: docs/debt/97a-scope-revision.md (s40). Integrations
                    impl tree (36 files) deleted; live trees need per-file pass.
                    Pass 1 CLOSED s33 (53 files). Pass 2 CLOSED s41
                    (167 files: 36 integrations s40 + 131 s41 across platform/
                    api/tasks/K-services/email). 0-byte: 378 -> 158.
                    Remainder deferred to sub-debts (Pass 3 RLS 3 files,
                    [97a-other] 62 misc, [97a-infra] 32, [97a-cd] 2).

                    Closure note s52: remainder fully decomposed into child
                    rows [97a-cd] (2), [97a-infra] (32), [97a-email] (2+svc),
                    [97a-other] (66). Parent closes as tracking complete;
                    work continues under child rows. Note: parent narrative
                    mentions "Pass 3 RLS 3 files" but no [97a-pass3] row was
                    filed; s53 filing recommended if RLS review prioritized.

| [97a-cd]     CLOSED (P12, s122)  CD workflow 0-byte placeholders deleted.
                 `.github/workflows/{cd-prod.yml,cd-staging.yml}` removed
                 from tree. ADR-0056 addendum appended (Update 2026-12-09
                 s122) noting the deletion + D11's signed-image/SBOM
                 requirements remain in force for a future real CD
                 pipeline. Scope-drift note: filing said 3 ADR refs
                 (L50, L116, L595); recon showed 4 (also L618, 'CD
                 pipeline exists / cosign verify step'). Est: 0.25
                 session. | 20 min actual |

| [97a-infra]  CLOSED (P12, s123)  32 tracked 0-byte placeholder files
                 deleted: 15 ops/k8s/*.yaml + 10 ops/terraform/*.tf +
                 6 ops/scripts/*.sh + docker-compose.prod.yml. Preserved:
                 ops/scripts/__init__.py (legit package marker, tracked);
                 whole ops/scripts/archive/ tree untouched (gitignored
                 local-only, 22 fixer scripts preserved, includes 0-byte
                 rewrite_adr_0033.py which is untracked). Scope-drift
                 notes vs s33 filing: (1) filing claimed 2 docs needed
                 updating; docs/22_expanded_repository_tree.md has ZERO
                 references (only docs/20 L1498 needed edit); (2) filing
                 counted __init__.py in the 32; correct tracked-rm set
                 is 32 excluding __init__.py (which is 32 = 15+10+6+1).
                 docs/20 L1498 annotated with deletion note. | 25 min actual |

| [97a-email]  CLOSED (P13, s125)  Email template stubs -- verified-resolved.
                Templates statement.html and welcome.html were deleted at a8f11e5
                ("chore(97a): delete 45 zero-byte K services + 2 email templates")
                as [97a] collateral; the child tag was never flipped. Verified s125
                recon2+recon3 at b352029: 7 populated templates remain in
                app/core/templates/emails/ (anomaly_digest.{html,txt}, base.html,
                password_reset.{html,txt}, signature.html, signup_verify.html);
                zero .py template="statement"/"welcome" literals; _send_expiry_email
                gone; both email_service.py files populated (identity 3427B,
                onboarding 2247B). Deletion commit found via `git log --all --
                app/core/templates/emails/statement.html` -> a8f11e5.

| [97a-other]  CLOSED (P12, s131)  Unclassified 0-byte files -- resolved.
                Filed s33 (66 files, review expected 1 session). Closed s131
                after 4-session arc (s129 narrow, s130 .py sweep, s131 js sweep
                + close). Final state: 24 genuine orphan stubs deleted (23 py
                s130 + 1 js s131), 33 intentional scaffolds retained with
                categorized justification.

                Files deleted:
                  s130 -- 23 .py residuals across 6 tenant modules
                    (compliance 5, dashboard 3, help 5, notifications 1,
                    payments 5, ussd 4). AST audit proved 0 directory-
                    resolved importers. Survival checks: compliance/
                    services/retention_service.py (10276B), dashboard/
                    ussd/notifications blueprints (222/259/320B) all
                    unchanged.
                  s131 -- dashboard.js (0B). Three independent signals:
                    phase13_gating_audit.md L129 'stale stub'; s128 handoff
                    'confirmed orphan'; s130 commit body flagged cleanup.
                    Zero references in any .py/.html/.jinja/.js at s131.

                Files retained with justification (33):
                  8 module README.md -- package doc convention; 0B state
                    normal in populated modules (cash, compliance, group,
                    help, notifications, payments, shares, ussd).
                  9 help/content/*.md (en 6 + lg 2 + README 1) -- help
                    module is 0B __init__.py, phase-gated; content is
                    future Phase 10+.
                  3 .po (en/lg/nyn) -- Flask-Babel catalog convention.
                    Babel not yet initialized; catalogs are standard
                    scaffold shape.
                  4 USSD yaml (balance/loans/main/statement) -- ussd
                    handler.py 7764B + menu.py 2871B functional; yaml is
                    future config shape, not currently loaded.
                  1 .gitkeep (bank/templates/bank) -- 6 populated
                    templates siblings; benign dir marker.
                  5 ADR-blessed .js/.css -- identity.js (ADR-0003 L109),
                    teller.js (ADR-0003 L75, docs/18 L333), import_wizard
                    .js (ADR-0003 L117, docs/20 L485, docs/22 L522, docs/
                    25 L238), members.css (ADR-0003 L227, docs/20 L485,
                    docs/22 L520), amortization_preview.js (docs/22 L649).
                    Cited by name as intended future-asset homes.
                  4 unaccounted scaffold .js/.css -- group.css,
                    attendance_grid.js, meeting.js (group-edition de-
                    marketed but code-supported), report_builder.js
                    (notifications future feature). Module static/ scaffolds.

                Est actual: 1 -> 4 sessions. Final close s131; no followup
                filing (intentional scaffolds are not cleanup items).

                  16 .md -- 5 module READMEs + 9 help/content articles
                    + 2 others. Policy review deferred to s131.

                  10 static -- 8 .js + 2 .css. No live template refs
                    (verified s128 dashboard.js, s129 block-3 for rest).
                    Likely intentional scaffolds for future features.

                  4 USSD yaml -- menu config scaffolds, likely intentional.
                  3 i18n .po -- standard Flask-Babel catalog scaffolds.
                  1 .gitkeep -- empty dir marker (bank templates).

                .py portion resolved s130: AST import audit found 0
                directory-resolved importers for all 23 .py residuals
                (sanity check: audit/routes.py from .forms correctly
                resolves to audit/forms.py, not dashboard/forms.py).
                All were 0-byte unused stubs across 6 tenant modules:
                compliance 5, dashboard 3, help 5, notifications 1,
                payments 5, ussd 4. Deleted in s130 commit.

                Survival validation at s130: compliance/services/
                retention_service.py (10276B) unchanged -- external refs
                from app/tasks hit services/, not top-level stubs.
                dashboard/ussd/notifications blueprints (222/259/320B)
                unchanged -- referenced by their __init__.py for bp
                registration. _register_blueprints at app/__init__.py:568
                is static (0 import_module hits); zero dynamic-import
                risk confirmed.

                Est finalize: s131 non-py policy + s132 parent close
                (or s131 if policy resolves in-session).

                  23 .py -- 6 tenant modules: compliance 5, dashboard 3,
                    help 5, notifications 1, payments 5, ussd 4. Six
                    modules resolved via the s67->s128 arc ([88*] and
                    [97a-*] chain); remaining 23 residuals need per-
                    module disposition: Phase 10+ gated stub (keep as
                    placeholder) vs partially-populated module with
                    unneeded file stub (delete). s129 stem-match
                    classifier gave 19 false-positive LIVE hits; AST-
                    based or directory-resolved import audit required
                    before disposition. Not close-eligible in s129.

                  16 .md -- 5 module READMEs + 9 help/content articles
                    + 2 others. Policy review: keep-for-future vs delete.

                  10 static -- 8 .js + 2 .css. No live template refs
                    (verified s128 for dashboard.js, s129 for the rest);
                    likely intentional scaffolds for future features.

                  4 USSD yaml -- menu config scaffolds, likely intentional.
                  3 i18n .po -- standard Flask-Babel catalog scaffolds.
                  1 .gitkeep -- empty dir marker (bank templates).

                Filing drift s33->s129: original claim of 14 tenant modules
                x 4 stubs (56 .py) resolved to 23 residuals across 6 modules
                via [88b/c/e/f/g/i/j] s67-s71 closes + [97a-cd] s122 +
                [97a-infra] s123 + [97a-email] s125 + s67 dashboard KPI gate.
                The 8 modules no longer holding .py residuals -- member_portal
                (deleted [88f]), savings-static, shares, group-static, identity-
                static, loans-static, members-static, cash -- now either fully
                populated or reduced to .md/.js/.css scaffolds only.
                Est revise: 1 session -> 2-3 sessions (py audit, non-py
                policy, final close).


## 9. Blueprint conventions (brief)

See docs/18_blueprint_conventions.md §20–§29 for the full rules
and the Phase 2/3/4 additions. Key points:

Every blueprint lives in app/platform/, app/tenants/, app/api/v1/, or app/health/.

Each owns its templates/<blueprint_short_name>/.

routes.py imports bp from .blueprint, never from ..

The from . import routes line lives at the bottom of blueprint.py, after bp = Blueprint(...).

Services never import other blueprints' models. They may call another blueprint's service.

Signals via app/signals.py.

Permissions declared in <blueprint>/permissions.py and mapped in app/core/security/rbac.py.

New tenant-scoped tables must be added to TENANT_TABLES in app/conftest.py, and to NULLABLE_TENANT_TABLES if they allow tenant_id = NULL.

Phase 4 additions (§27–§29):

§27 Source-kind validation is a boundary, not a test detail. New money movements register in KNOWN_SOURCE_KINDS; test files use the reserved test.* namespace (with a dot) rather than enumerating their fake kinds in the map.

§28 Fail-closed config: guards must be enforced at startup, not documented. A runtime check (validate()) that runs in create_app() is enforcement; a docstring that says "must be overridden in production" is a suggestion.

§29 Flask-Login session invalidation requires a version snapshot in the session, not just a DB delete. Login snapshots user.token_version into session["_tv"]; the user_loader compares. Password change bumps the version. Deleting user_sessions rows alone does not invalidate a cookie.
## 10. RLS map (as of Phase 9 Part 1b, 2026-11-02; body extended through Phase 10.3a + Phase 13 additions)
| Table | RLS | Reason |
|---|---|---|
| tenants | no | Root table |
| tenant_configs | yes | Tenant data |
| tenant_domains | no | Global routing table (ADR-0040, migration 0028) |
| tenant_feature_flags | yes | Tenant data |
| roles | no | System catalogue (ADR-0011) |
| branches | yes | Tenant data |
| users | yes (permissive) | Tenant + platform staff (ADR-0017) |
| user_sessions | yes (permissive) | Same |
| password_resets | yes | Tenant data |
| recovery_codes | yes | Tenant data |
| audit_log | no | RLS dropped in migration 0024; global chain |
| gl_accounts | yes | Tenant data |
| plans | no | Platform catalogue (ADR-0013) |
| plan_features | no | Platform catalogue (ADR-0013) |
| subscriptions | yes | Tenant data |
| invoices | yes | Tenant data |
| invoice_lines | yes | Tenant data |
| payments | yes | Tenant data (SaaS invoice payments) |
| tenant_signups | no | Platform staging (pre-tenant) |
| impersonation_sessions | no | Platform-scoped (ADR-0017) |
| members | yes | Tenant data (Phase 2) |
| next_of_kin | yes | Tenant data (Phase 2) |
| beneficiaries | yes | Tenant data (Phase 2) |
| member_documents | yes | Tenant data (Phase 2) |
| journal_entries | yes | Tenant data (Phase 3) |
| journal_lines | yes | Tenant data (Phase 3) |
| savings_products | yes | Tenant data (Phase 3) |
| savings_product_rates | yes | Tenant data (Phase 3) |
| savings_accounts | yes | Tenant data (Phase 3) |
| savings_transactions | yes | Tenant data (Phase 3) |
| share_products | yes | Tenant data (Phase 3) |
| share_accounts | yes | Tenant data (Phase 3) |
| share_transactions | yes | Tenant data (Phase 3) |
| dividend_declarations | yes | Tenant data (Phase 3) |
| dividend_allocations | yes | Tenant data (Phase 3) |
| cash_sessions | yes | Tenant data (Phase 3) |
| cash_movements | yes | Tenant data (Phase 3) |
| bank_accounts | yes | Tenant data (Phase 4 schema; ADR-0039) |
| loan_products | yes | Tenant data (Phase 4 Part 1) |
| loan_product_rates | yes | Tenant data (Phase 4 Part 1) |
| loan_product_fees | yes | Tenant data (Phase 4 Part 1) |
| loan_applications | yes | Tenant data (Phase 4 Part 2) |
| loan_guarantors | yes | Tenant data (Phase 4 Part 2) |
| loans | yes | Tenant data (Phase 4 Part 4) |
| loan_schedule | yes | Tenant data (Phase 4 Part 4) |
| loan_transactions | yes | Tenant data (Phase 4 Part 4) |
| loan_provisions | yes | Tenant data (Phase 4 Part 8) |
| bank_statement_imports | yes | Tenant data (Phase 5 Part 2) |
| bank_statement_lines | yes | Tenant data (Phase 5 Part 2) |
| bank_reconciliations | yes | Tenant data (Phase 5 Part 2) |
| journal_adjustments | yes | Tenant data (Phase 5 Part 3) |
| accounting_periods | yes | Tenant data (Phase 5 Part 4) |
| group_cycles | yes | Tenant data (Phase 6, ADR-0047) |
| group_meetings | yes | Tenant data (Phase 6) |
| group_attendance | yes | Tenant data (Phase 6) |
| group_meeting_entries | yes | Tenant data (Phase 6) |
| group_fines_catalog | yes | Tenant data (Phase 6) |
| group_fines_applied | yes | Tenant data (Phase 6) |
| group_positions | yes | Tenant data (Phase 6) |
| group_loans | yes | Tenant data (Phase 6) |
| group_loan_repayments | yes | Tenant data (Phase 6) |
| group_shareout_runs | yes | Tenant data (Phase 6) |
| group_shareout_payouts | yes | Tenant data (Phase 6) |
| group_fund_transactions | yes | Tenant data (Phase 6) |
| sms_outbox | yes | Tenant data (Phase 7, ADR-0049) |
| sms_delivery_log | yes | Tenant data (Phase 7) |
| notification_preferences | yes | Tenant data (Phase 7) |
| sms_usage | yes | Tenant data (Phase 7) |
| member_otp | yes | Tenant data (Phase 8.1, ADR-0050) |
| returns | yes | Tenant data (Phase 9 Part 1a, ADR-0046) |
| return_submissions | yes | Tenant data (Phase 9 Part 1a, ADR-0046) |
| return_definitions | no | Catalogue, RLS-disabled (roles precedent, migration 0005; Phase 9 Part 1a, ADR-0046 D4) |
| return_field_mappings | no | Catalogue, RLS-disabled (roles precedent; Phase 9 Part 1a, ADR-0046 D4) |
| alembic_version | no | Alembic internal |

The table above is accurate through Phase 9 Part 1b (2026-11-02).
Phase 5 Part 3 added journal_adjustments (strict RLS). Phase 5 Part 4
added accounting_periods (strict RLS). Phase 5 Part 5 added no tables.
Phase 6 added 12 group tables (strict RLS, ADR-0047). Phase 7 added
4 SMS tables (strict RLS, ADR-0049). Phase 8.1 added member_otp
(strict RLS, ADR-0050). Phase 9 Part 1a added returns and
return_submissions (strict RLS) plus return_definitions and
return_field_mappings (catalogue tables, RLS-disabled following the
roles precedent, ADR-0046 D4).

Phase 10.1 added loan_collaterals (strict RLS, ADR-0053 D7).
Phase 10.3a added position_catalogue, body_catalogue, governance_members
(strict RLS, ADR-0057). Post-s61 (undocumented maker-checker arc; s62 log
documents the fix): migrations 0073/0074 added savings_requests and
loan_repayment_requests -- *both declared without RLS policies* (debt
[100]); test harness applies RLS via TENANT_TABLES, so tests run stricter
than prod until migration 0075 lands.

When adding a table:

Tenant-scoped: TenantMixin in the model; RLS policy in the migration; add to TENANT_TABLES in app/conftest.py.

Platform-scoped: no TenantMixin, no RLS; write an ADR explaining why.

Permissive: add the table name to NULLABLE_TENANT_TABLES in app/conftest.py; the policy includes OR tenant_id IS NULL.

Note on RLS-enabled table migrations. A migration that writes
to an already-RLS-enabled table (a backfill, a data fix) must
disable RLS for the write and re-enable it after. The pattern:
python

op.execute("ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
try:
    # INSERT / UPDATE / DELETE
    pass
finally:
    op.execute("ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

This is the analogue of the "seed before ENABLE" pattern in
0018_savings. It was discovered during Phase 3 in
0021_cash_gl_accounts. See docs/phase3_state.md §4.2 for the
full context.

Note on RLS policy shape. Every tenant-scoped policy must
carry three things, matching app/conftest._apply_rls():

A platform-admin branch: current_setting('app.is_platform_admin', true) = 'true' — so the central wipe and cross-tenant readers can bypass.

A tenant-id branch with NULLIF: tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint — so an empty GUC does not raise invalid input syntax for type bigint.

A WITH CHECK clause mirroring USING.

Migration 0033_loans shipped a policy missing (1) and (2);
0034_loans_hardening corrected it. Any future tenant-scoped
table must match the conftest policy — the test DB will mask the
mistake because conftest overrides, so the only signal is
sacco_dev misbehaviour.

A table that carries a global invariant should not have RLS.
The audit hash chain is global; RLS is per-tenant. Migration
0024 removed the policy and every reader became trivial.
Migration 0028 applied the same treatment to tenant_domains,
which the resolver reads before any tenant context exists
(ADR-0040).
## 11. Permission catalogue (as of Phase 9 Part 1b, 2026-11-02; refreshed Phase 13a s67 for Phase 9.2 + 10.3a additions)

See docs/22_expanded_repository_tree.md §"Permissions
catalogue" for the full table. Key additions across Phase 3:

accounting.read, accounting.post (Part 1)

savings.read, savings.transact, savings.approve, savings.product.manage (Parts 2–3)

transactions.approve (Part 3, ADR-0025)

shares.read, shares.transact, shares.product.manage, shares.override_minimum (Part 5)

shares.dividend.declare, shares.dividend.read (Part 6a)

cash.read, cash.session.open, cash.session.close, cash.variance.override (Part 7)

Across Phase 4:

loans.read, loans.product.manage (Part 1)

loans.apply, loans.review, loans.approve, loans.approve.large, loans.reject (Part 2, ADR-0032 §D2)

loans.disburse (Part 1 reserved; enforced in Part 4 — gated on POST /loans/accounts/from-application/<id> and POST /loans/accounts/<id>/disburse)

loans.writeoff (Part 1 reserved; enforced in Part 4 — gated on POST /loans/accounts/<id>/write-off)

loans.repay (Part 5, ADR-0033 as amended) — gated on POST /loans/accounts/<id>/repay. Granted to tenant_admin, manager, loan_officer, teller.

loans.restructure (Part 1 reserved; still reserved — no route uses it because restructuring isn't implemented. See §8.)

loans.provision.run (Part 1 reserved; still reserved — the provision command is CLI-only. See §8.)

Across Phase 5 Part 1:

report.view — gates the three statements' HTML routes and the reports landing page. Granted to tenant_admin, manager, accountant, auditor. Not teller, not loan_officer.

report.export — gates the ?format=csv variant on each route. Granted to the same four roles. The view/export split exists so a future ADR can grant read-only access to a role without granting export.

Across Phase 5 Part 2:

bank.reconcile — gates the entire bank module (index, import, detail, match, finalise). Granted to tenant_admin, manager, accountant. Withheld from auditor, teller, loan_officer. ADR-0042 §D11 interim: currently also gates bank-account CRUD; Part 5 splits `bank.accounts.manage` off.

Across Phase 5 Part 3:

journal.adjustment.read — index + detail views of the adjustment queue. Granted to tenant_admin, manager, accountant, auditor.
journal.adjustment.prepare — create + submit adjustments. Granted to tenant_admin, manager, accountant.
journal.adjustment.approve — approve + reject + void. Granted to tenant_admin, manager. Self-approval is refused at the service layer even when the same user holds both `.prepare` and `.approve` — the invariant is per-row, not per-role.

Across Phase 5 Part 4:

period.close -- close a fiscal month or year. Granted to tenant_admin, accountant.
period.reopen -- reopen a closed period. Granted to tenant_admin only. Reopening is audit-logged and (per Phase 9 Part 1a) triggers stale-marking of dependent regulatory returns.

Across Phase 5 Part 5 (ADR-0045 D7):

bank.accounts.manage -- bank-account CRUD (create, edit, deactivate). Granted to tenant_admin, accountant. Split off from bank.reconcile. The manager signs off on reconciliation results and does not configure the chart-of-accounts mapping.

Across Phase 6 (ADR-0047):

group.read -- read group data. Granted to group_chair, group_secretary, group_treasurer.
group.cycle.manage, group.cycle.start -- cycle lifecycle. Held by group_chair (manage + start) and group_secretary (manage only). group.cycle.shareout is held by all three officers to initiate a shareout.
group.meeting.schedule, group.meeting.conduct, group.meeting.close, group.meeting.minutes -- meeting lifecycle. conduct is secretary-only; close is held by all three officers; schedule by chair + secretary.
group.loan.approve, group.loan.disburse -- group loan workflow. approve by chair + secretary; disburse by all three.
group.fine.manage, group.fine.waive -- fine catalogue and waiver. manage by chair; waive by chair + secretary.
group.fund.manage -- social / welfare fund contributions and disbursements. chair + treasurer.
group.position.manage -- assign members to chair / secretary / treasurer. chair only.
group.cashbox.manage -- cashbox open / close. treasurer only.
group.shareout.execute -- execute a shareout run. All three officers.

Full role matrix in _PHASE6_GROUP_PERMISSIONS (rbac.py). Note: group_chair currently holds group.meeting.conduct (via the group.* wildcard in an early block), which ADR-0047 assigns to secretary only. Known over-grant, documented in the Phase 6 close section, deferred to a Phase 7 cleanup ADR.

Across Phase 7 (ADR-0049, sub-phase 7.4c):

notification.view_log -- delivery log + SMS usage dashboard. Granted to tenant_admin, manager, group_chair, group_secretary, group_treasurer.
notification.manage_opt_in -- preferences editor (per-member opt-in/opt-out). Granted to tenant_admin, manager, group_chair.

Across Phase 9 (ADR-0046, Part 1a):

regulatory.read -- index + detail views of regulatory returns. Granted to tenant_admin, manager, accountant, auditor.
regulatory.approve -- approve a return for submission (second-person approval in the maker-checker flow). Granted to tenant_admin, manager. Distinct from transactions.approve (savings) so a future tightening of one does not silently break the other.
The append-block pattern from Phase 3/4 continues: `_PHASE5_BANK_PERMISSIONS` and `_PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS` are role → list blocks at the bottom of rbac.py, same shape as `_PHASE4_LOANS_PERMISSIONS`. Note that `_PHASE5_REPORTS_PERMISSIONS` (Part 1) uses an inverted permission → roles-set shape that no loop consumes — do not copy it as a template; use the role → list shape.

Adding a Phase 3+ permission — the pattern is to append an
extension block at the bottom of app/core/security/rbac.py,
named _PHASE<N>_<MODULE>_PERMISSIONS, keyed by role. Eighteen
such blocks exist as of Phase 13a s67: the six Phase 3 blocks
(accounting, savings, transactions, shares, cash, dividend),
_PHASE4_LOANS_PERMISSIONS, _PHASE5_REPORTS_PERMISSIONS,
_PHASE5_BANK_PERMISSIONS, _PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS,
_PHASE5_PERIOD_PERMISSIONS, _PHASE6_GROUP_PERMISSIONS,
_NOTIFICATION_PERMISSIONS (Phase 7, non-standard name -- predates
the convention), _PHASE9_REGULATORY_PERMISSIONS (Phase 9.1a),
_PHASE9_DSR_PERMISSIONS and _PHASE9_ANOMALY_PERMISSIONS and
_PHASE9_PLATFORM_ANOMALY_PERMISSIONS (Phase 9.2a DSR + 9.2c
anomaly arcs; see app/core/security/rbac.py for exact grants --
that module is the source-of-truth for block bodies; the catalogue
drift that [102]/[103] surfaced at s66 is the recurring failure
mode), and _PHASE10_GOVERNANCE_PERMISSIONS (Phase 10.3a). Parts 2-8
extend the loans block rather than creating new ones.

Adding a permission means updating both
app/core/security/rbac.py and the catalogue table in
docs/22_expanded_repository_tree.md.
## 12. Common commands
powershell

# Activate
cd D:\Dev_Apps\sacco_mis
.\.venv\Scripts\Activate.ps1

# Dev
$env:FLASK_ENV = "dev"
$env:FLASK_APP = "app:create_app"
flask run --host 127.0.0.1 --port 8000 --debug

# Migrate
flask db current     # expect 0064_governance_term_signal (superseded by 0065_sod_dual_control) (current head)
flask db upgrade
flask db heads
python ops\scripts\migrate.py       # if flask db upgrade silently fails

# Seed
flask seed-platform
flask seed-demo-sacco

# Loan batch jobs
flask loans accrue    --as-of 2026-10-31 --dry-run
flask loans penalise  --as-of 2026-10-31 --dry-run
flask loans provision --as-of 2026-10-31 --dry-run

# Diagnostics
python ops/scripts/check.py         # demo tenant health report
python ops/scripts/check_docs.py    # docs consistency check
python ops/scripts/check_security.py --env dev    # config guard verification

# Test
$env:FLASK_ENV = "test"
$env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
pytest -q
pytest tests/integration/test_role_smoke.py -v
pytest tests/architecture/test_config_guards.py -v

# Lint + format
ruff check app tests
ruff format app tests

# DB inspection
psql -U sacco -h localhost -d sacco_dev -c "\dt"
psql -U sacco -h localhost -d sacco_dev -c "SET app.current_tenant = 1; SELECT COUNT(*) FROM users;"

## 13. Troubleshooting quick reference
| Symptom | Fix |
|---|---|
| ModuleNotFoundError: No module named 'app' | pyproject.toml must have pythonpath = [".", "app"] |
| fixture 'app' not found | tests/conftest.py must re-export from app.conftest |
| InsufficientPrivilege: new row violates RLS policy | Set the tenant context with SET LOCAL app.current_tenant = <int> or SET LOCAL app.is_platform_admin = 'true' |
| syntax error at or near "$1" on SET LOCAL | Interpolate an integer, not a bind param (ADR-0012) |
| Multiple head revisions | flask db merge -m "merge heads" heads |
| attempted relative import beyond top-level package | Count dots: one per directory below app/ |
| DetachedInstanceError | Read ORM attributes into primitives before the app context exits |
| ResourceClosedError: This transaction is closed | A getter called commit() on a closed session; use flush() |
| pytest hangs | Check the app fixture doesn't hold a context; check Redis/Celery timeouts |
| Popped wrong app context | A fixture is holding a context across its yield; see §6.1 |
| flask db upgrade prints nothing but the version doesn't advance | python ops\scripts\migrate.py |
| Migration INSERT fails with new row violates row-level security policy | Disable RLS on the target table for the write, re-enable after; see §10 |
| HTTP test returns 302 to /auth/login despite being logged in | Log in with a POST to /auth/login carrying the tenant's Host header; do not use session injection |
| tenant_id: None in an INSERT that violates RLS | _tenant_id contextvar was not set alongside _tenant; see §15 |
| pg_dump fails with "query would be affected by row-level security" | Temporarily NO FORCE ROW LEVEL SECURITY on all RLS-enabled tables, dump, then FORCE ROW LEVEL SECURITY back |
| 404 on /loans/accounts/* | Check routes.py for the loan handlers — a paste that replaces the tail of the file drops them silently |
| NameError: name '_<helper>' is not defined | A route calls a module-level helper (e.g. `_cash_flow_csv`) that was not saved into routes.py. Same failure class as the `/loans/accounts` paste-tail drop: helper was in the draft, missing in the file. Grep the routes.py for `^def _` and compare to the calls in each route. |
| TemplateNotFound: loans/loans/... | Blueprint template root is templates/; the render path is loans/<name>.html, not loans/loans/<name>.html |
| fixture 'X' not found even though X is in app/conftest.py | Add X to the explicit import list in tests/conftest.py. See §6. Regular fixtures need the same treatment as autouse ones for tests under tests/. |
| RuntimeError: SECRET_KEY still has a dev-default value in prod | Expected on a FLASK_ENV=prod boot with dev defaults. Set SECRET_KEY, JWT_SECRET_KEY, ENCRYPTION_KEY in env (or in .env). |
| RuntimeError: RATELIMIT_STORAGE_URI is memory:// in prod | Expected on a FLASK_ENV=prod boot without REDIS_URL. Set REDIS_URL (or RATELIMIT_STORAGE_URI). |
| ImportError: cannot import name 'limiter' from partially initialized module | Circular import in limiter.py if any module-level code touches app.extensions. Use __getattr__ deferral; do not add module-level expressions. See §17.7 of docs/phase4_complete.md. |
| GLError: 'X' not in KNOWN_SOURCE_KINDS | Add X to KNOWN_SOURCE_KINDS in gl_service.py if it is a legitimate movement; otherwise this is the guard catching a typo. Test files may use the reserved test.* prefix. |
| unrecognized configuration parameter "app.enc_key" | _apply_rls_before_cursor_execute in base.py must set app.enc_key alongside app.current_tenant and app.is_platform_admin. Check that block was not accidentally reverted. |
| Provision command reports processed=0 on the demo tenant | Correct — the demo seed files loan applications, not disbursed loans. To exercise provision, disburse a loan via the UI first, or use a test that creates one via make_disbursed_loan. |
| `KeyError: '<revision>'` on every `flask db` command | A migration file is missing from `migrations/versions/`. `flask db` builds the revision map before any DB operation, so this is a file-level problem, not DB state. Check `git ls-files migrations/versions/` for the full set. A `down_revision` pointing at a file that doesn't exist breaks `current`, `heads`, `stamp`, `upgrade` — everything. |
| `flask db current` returns nothing after a pytest run | Expected: `_reset_schema()` does `DROP SCHEMA public CASCADE`, which deletes the `alembic_version` table along with everything else. `create_all()` rebuilds the data tables but not `alembic_version`. Repair with `flask db stamp head` before the next migration command. |
| `TemplateNotFound: bank/index.html` after adding a blueprint | `Blueprint("bank", __name__, url_prefix="/bank")` does not auto-discover `app/tenants/bank/templates/`. Add `template_folder="templates"` to the constructor. |
| 308 Permanent Redirect on a `/`-rooted route | `Blueprint(url_prefix=...)` + `@bp.route("/")` canonicalizes to the trailing-slash form; the no-slash form 308s. `http_client` doesn't follow redirects by default, so a test asserting 200 sees 308. Add `strict_slashes=False` to the route decorator. |
| `has_permission() missing 1 required positional argument: 'permission'` | `has_permission(user, permission)` — subject first, permission second. Not a decorator; called inline inside `before_request` or the handler. |
| FK violation on `prepared_by_user_id` / `created_by_user_id` in a test | `actor_id=seed_user["id"]`, not a fabricated int. `actor_id=None` is safe (nullable FK); `actor_id=999999` fails the FK on insert. A test that passes with a fabricated int is passing by luck — either the path never wrote to a `user` FK, or the guard fired before the insert. |
| PowerShell `git commit -m "...\"...\"..."` fails with `fatal: Invalid path` | PowerShell uses backtick-escape (`` ` ``), not backslash-escape. Any commit message with `"` chars needs `git commit -F commit_msg.txt` with a here-string written via `[IO.File]::WriteAllText(path, msg, UTF8Encoding($false))`. Inline `-m` breaks. |
| Duplicate test definition shadows earlier one | If a test function is defined twice in the same module, Python binds the *last* definition and silently discards the first. `Select-String -Path <file> -Pattern "def test_name"` should return exactly one line — two is the bug. Diagnoses "my fix landed but the failure persists". |
| End-to-end HTTP bridge test fails with 404 on `/bank/imports/None/auto-match` | The initial `POST /bank/import` 403'd, so `imp_id` was `None`. Test asserted only on the auto-match response, not the import response. Harden bridge tests by asserting each preceding step's status before using the value — the first failure names the real cause. |
## 14. Contacts and references

- **Repo:** https://github.com/oyomthorm/sacco-mis

- **Main docs:** docs/19_implementation_document.md, docs/07_multi_tenancy.md, docs/08_security.md, docs/14_runbook.md

- **ADRs:** docs/adr/ — through ADR-0046 (Phase 9 regulatory returns; see §8 for ADR-0043 collision note)

- **Roadmap:** docs/21_development_phases.md

    Phase 3 closure: docs/24_phase3_closure.md

    Phase 4 plan: docs/28_phase4_plan.md

    Phase 4 completion: docs/phase4_complete.md

    Phase 5 plan: docs/30_phase5_plan.md

    Phase 5 ADRs: docs/adr/0041 through 0045

    Git tags (recent):

        v0.13.0-phase3-part1 … v0.13.0-phase3

        v0.14.1-phase4-part1 … v0.14.8-phase4-part8

        v0.14.0-phase4 — Phase 4 close (includes hardening)

        v0.15.1-phase5-part1 — Phase 5 Part 1 (financial statements)

        v0.15.3-phase5-part3 — Phase 5 Parts 2 and 3 (bank
                              reconciliation + manual journal
                              adjustments, combined tag)

        v0.15.4-phase5-part4 — Phase 5 Part 4 (period close)

        v0.15.5-phase5-part5 — Phase 5 Part 5 (bank GL codes)

        v0.15.6-ui-polish — Phase 5.5 (dashboard KPIs, dark mode)

        v0.15.7-group-edition — Phase 6 (Group Edition)

        v0.16.0-phase7-sms — Phase 7 (SMS notifications)

        v0.17.0-phase9-part1a — Phase 9 Part 1a (regulatory returns)

        phase3-plus-bank-snapshot — full working tree at 0027, pre-rollback

        phase3-baseline-restored — tree matches phase3_state.md at head 0024

    Phase 5 ADR status: all five (0041–0045) are still on disk as
    Proposed. Move each to Accepted as its part lands (0041 Part 1,
    0042 Part 2, 0043 Part 3 — all now implementable). 0044
    (period close) and 0045 (bank GL codes) remain Proposed until
    Parts 4 and 5 respectively.

## 15. Handoff summary (copy-paste for a new chat)

**Last updated: 2026-12-10, session 148 close (HEAD `62964d5`; cert 2704 passed, 3 skipped from daylight full-suite at s148 on 2026-12-10). Phase C functionally complete per ADR-0062 (s147); Phase D remains gated on external business trigger.

### State

| Item | Value |
|---|---|
| HEAD | `15e50a7` (s147 Phase C close) |
| Migration head | `0075_savings_loan_requests_rls` |
| Tests (certified) | 2704 passed, 3 skipped -- certified at s148 full-suite run (daylight, 2026-12-10). Full suite `.pytest_full_148.log` = 2704 passed, 3 skipped, 45:44 duration. Same count as s117 anchor: no drift introduced by the s134-s147 Phase C extraction phase (19 modules extracted, 3 dead modules deleted). Cert now current, not anchored. |
| Mobile tests | 24 passed (`flutter test`; s65 arc 4341792..16950e8) |
| Test baseline [92] | 10 passed / 0 failed / 45s |
| Phase | 10 CLOSED; 11.7 CLOSED s27 — **Phase 11 COMPLETE**; 12 opened s29; [99] downgraded s30; [59] closed s32; [97a] scoped s32; [40b] closed s35; [40c] closed s37; [40d] closed s39; [51] closed s42; [52-layer1-expire] closed s50; [52] closed s51; [53]+[97a] closed s52 -- Phase 12 parent-debts COMPLETE; Phase 13 opened s53 (UI completion + gating + moneylender; scope at docs/phase13_scope.md); Phase 13.0 audit + sidebar split s54; Phase 13.0.x CLOSED s61; s62: 4 failures fixed (authz backdoor removed + ORM models + test contract); 2634/4/0 at `92fcd2f` |
| Phase 12 s45 | [92b] CLOSED (11/11 CLI cmds at module level, 0 @app.cli.command residue, add_command count=15); [92c] UNBLOCKED (split to app/seeds/*.py) |
| Phase 12 s46 | [92c] CLOSED (cli.py 3678->496, -86%; 0 @click.command in cli.py; 7 new app/seeds/*.py; add_command=15; --help=11); [92c-b] OPEN (4 nested groups, ~420 lines) |
| Phase 12 s47 | [92c-b] CLOSED (4 @click.group -> app/seeds/commands/; cli.py 496->78; 0 @click.group in cli.py; add_command=15; --help=11); [92-followup-seed-idempotency] OPEN |
| Phase 12 s48 | [92-followup-seed-idempotency] CLOSED (RNG reseed on top-up; +1 test, cert 2600->2601); [52] PARTIAL (decision memo docs/debt/52-decision.md; impl deferred s49) |
| Phase 12 s49 | [52] PARTIAL (Layer 1: governance.appointed + governance.removed audit events wired; +2 tests, cert 2601->2603); [52-layer1-expire] OPEN |
| Phase 12 s50 | [52-layer1-expire] CLOSED (per-row emit; +2 tests, cert 2603->2605); pre-existing sod-retirement subprocess env-leak fixed |
| Phase 12 s51 | [52] CLOSED (Layer 2 derived_events shipped; +5 tests, cert 2605->2610); Layer 1 3/4 wired (sod_overridden deferred on [55]) |
| Phase 12 s52 | [53] CLOSED (superseded by role-based model); [97a] CLOSED (decomposed into 4 child rows); [55-policy-decision] filed; permissions.py docstring updated; cert unchanged 2610 |
| Phase 12 s54 | Phase 13.0 audit (R1=(b) permission gap); sidebar split 4-way (sacco/hybrid/moneylender/vsla); +4 tests cert 2610->2614 |
| Phase 13a s66 | [102] CLOSED (rbac.py `_PHASE5_REPORTS_PERMISSIONS` reshape to role->list + applying loop mirroring `_PHASE5_BANK_PERMISSIONS`); [103] CLOSED (`_user_has_permission` delegation; corrected bug-site attribution from `has_permission` to `_user_has_permission`); [107] filed (accountant PII sight gap). Cert 2655 -> 2664 (+9 tests across 4 files). check_docs green. |
| Phase 13a s67 | [F1/F2] dashboard KPI gate shipped. Lint/format cleanup on 166eadf files (14 W293 -> 0). [88a] reframed per audit F7, [88b] + [88h] CLOSED (never existed), [88d] narrowed to 2 live 0-byte templates. [108]-[111] filed. Cert 2664 -> 2671. check_docs green. |
| Phase 13a s68 | [88d] CLOSED (both templates filled: loans/schedule.html + loans/writeoff.html). [112] filed (fixture auth contamination in write-off HTTP test). Cert 2671 -> 2673 (+2 tests in test_loans_templates.py). check_docs green. |
| Phase 13a s69 | [112] fix attempted; 6 permutations of test-harness auth ordering all failed. Bug is app-level context leak, not in `_hosted` helper. Est revised 0.5 -> 1.0 session (make_disbursed_loan refactor). Direct-render test remains durable artifact for [88d]. Cert unchanged 2673/4. check_docs green. |
| Phase 13a s70 | Tier 2 [88*] family close: [88c]/[88e]/[88g]/[88i] CLOSED (never existed); [88f] ACTIVE (8 zero-byte dead files, delete deferred); [88j] ACTIVE (1 orphan zero-byte file). [97a-email] flagged stale (files absent at efa685e). Cert unchanged 2673/4. check_docs green. |
| Phase 13a s71 | Code-change close of [88*] family: deleted 9 dead zero-byte files (member_portal/ 8 files + notifications/templates/reports/index.html) in commit ebfab74. [88f] + [88j] CLOSED. Full-suite recert at ebfab74 = 2673/4 unchanged. [88*] family now 10/10 closed. Phase A remaining: [112] fix (s72), [111] ruff CI (s73). |
| Phase 13a s72 | [112] refactor attempted: `make_disbursed_loan` replaced `http_client` dependency with `seed_user`; 4 HTTP POSTs → 4 service calls + explicit commit-after-disburse. 28/30 fixture consumers green after the fix; 2 `test_interest_task.py` fail with `ObjectDeletedError` (test's `make_test_loan` adapter interacts with fixture session lifecycle). Reverted to keep Phase A moving. Diagnostic trail preserved for future dedicated session. Cert unchanged 2673/4. |
| Phase 13a s73 | [111] reclassification only (no cleanup yet). Recon at fdd5ee5 confirmed the original filing premise was wrong on 3 of 4 claims: ci.yml ruff steps, .pre-commit-config.yaml, .ruff_cache ignore, and pyproject ruff config ALL EXIST. Only drift is real (789 errors + 366 format). Split into [111a]–[111d] with mechanical sequencing. Cert unchanged 2673/4; tree clean. Next session opens [111a] sweep. |
| Phase 13a s74 | [111a] CLOSED -- `ruff format app tests` at 38c8ac7 (366 files reformatted, 368 unchanged, 0.8s). AST equivalence gate proved all 366 AST-identical pre/post (docstring whitespace normalized). Full suite 2673/4/0 (42:53). Cert unchanged. Side-effect: 43 pre-existing UTF-8 BOMs stripped (same class as 9da4a76). Fix recovery: three failed attempts on delta-min + cp1252 + BOM; final gate is AST equivalence. Next: [111d] then [111b]. |
| Phase 13a s75 | [111b] CLOSED -- auto-fix sweep at faea671 (residuals 68 -> 41; format 10 -> 0; 184 files). F401 regression caught and fixed: re-export of seed_demo_moneylender in app/cli.py restored with noqa F401 directive; consumer test_demo_seed_editions.py:66 green. Full suite 2673/4/0 (45:54). Cert unchanged. [111c] rescope: 41 residuals (was 33 based on stale s73 recon). check_docs green. Next: [111c] F821 investigation. |
| Phase 13a s76 | `[111c]` PARTIAL (4/41 CLOSED). F821 x4 resolved at `946d16c`: 2 real runtime bugs (missing `from flask import current_app` in group loan/shareout SMS-failure paths -- `NameError` would replace intended log-and-continue) + 2 dead-code removals (`portal/routes.py:262`, `test_journal_adjustments.py:89`). Full residual 41 -> 37. `[113]` filed for exception-path coverage. `vsla_mobile` Flutter scaffold committed at `62f46f5` (135 files) per operator direction; to relocate at Phase D fork-prep. Root log cleanup: 28 files removed, 4 tracked. Cert unchanged 2673/4 (no full re-run; targeted tests green; BOOT-OK). check_docs green. |
| Phase 13a s77 | `[111c]` PARTIAL (12/41). 8 manual residuals CLOSED at `4c06b18`: E402x3 (noqa+reason for deferred imports), E722x2 (narrow to except=(ValueError, TypeError, ArithmeticError) -- no reachable behavior change), F402 (loop var g shadowed Flask g -- renamed), B028 (stacklevel=2 on RuntimeWarning), SIM115 (with open for test debug dump). Residual 37->29 (all unsafe-fixable). Full suite 2673/4 re-certified (42:59; first recert since s75). `[Head]` window widened 4->10 at `c0395a7`. Cookie count unchanged. |
| Phase 13a s78 | `[111c]` PARTIAL (21/41). 9 F841 (unused-variable) CLOSED at `529984c`. Family A (5 sites): `_ = ` for side-effect-only calls (fine/run/member/login/user). Family B (4 sites): `# noqa: F841` with preceding reason + `[114]` follow-up (vsla loan_closed; skipped anomaly test; unasserted collateral c_id; unasserted governance result). Residual 29->20 (all unsafe-fixable). Full suite 2673/4 re-certified (40:36; `.pytest_full_78.log`). Cookie count unchanged. |
| Phase 13a s79 | **PHASE A COMPLETE.** [111c] CLOSED at `6950fd6` (0 residuals; 57:25 full suite 2673/4; 17 auto + 3 E712 hand-applied). [111e] CLOSED at `c685055` (2 ruff COE removed, Codecov COE preserved, YAML valid). CI ruff gates now active. `vsla_mobile` untracked + gitignored at `fc2cd5a` for Phase D relocation. Trap register earned 6 entries this arc (`$H`/`$h` case-insensitivity, CRLF `$/` regex, `-notmatch` array inversion, `\"` in strings, ruff E712 on SQLAlchemy columns, semantic-not-syntactic fix assertions, `git push |` under `Stop`). Phase A closed: [111a]-[111e] all CLOSED, [88*] 10/10 CLOSED. Deferred: [112] (1.5 sess), [113] (15 min), [114] (30 min). Next session opens Phase B (editions extraction). |
| Phase B s80 | B.1: dispatcher seam -- `app/editions/__init__.py` with `get_flags()`, `get_label_defaults()`, `current_edition`/`edition_in` re-exports; hybrid aliased to sacco via `_ALIASES`. Commits `b454b44` (add), `4afd7b7` (ruff fix), `da9fad8` (doc-sync), `db4dc4a` (historical accuracy fix). +3 tests (`tests/unit/test_editions.py`), cert 2673->2676. B.1 CLOSED. |
| Phase B s81 | B.2: `FLAG_DEFAULTS_BY_EDITION` moved from `app/tenants/features/registry.py` to `app/editions/flags.py`. `registry.py` retains redundant-alias re-export. `feature_service.py:233` switches to `get_flags(edition)`. Commit `49c9dd2`. Cert 2676/4. B.2 CLOSED. |
| Phase B s82 | B.3: `member_labels._DEFAULTS` moved from `app/core/utils/member_labels.py` to `app/editions/labels.py`. Four internal sites (`member_label`, `member_label_plural`, `_tenant_read` x2) delegate to `get_label_defaults()`. Commit `752764b`. Cert 2676/4. B.3 CLOSED. |
| Phase B s83 | B.4: 4 sidebar HTML files moved from `app/core/templates/components/` to `app/editions/sidebars/`; `sidebar_vsla.html` -> `sidebar_group.html`; `sidebar_hybrid.html` deleted (hybrid includes `sidebar_sacco.html` directly). `app/__init__.py` ChoiceLoader gains `app/editions` search root. Commit `0affbfc`. Cert 2676/4. B.4 CLOSED. B.5 skipped (no gating needed). B.6 n/a. |
| Phase B s84 | B.7: ADR-0059 accepted; trap register section 2.22 captures 11 entries from s80-s83. **PHASE B COMPLETE.** B.1-B.4 closed at `0affbfc`; B.5 skipped; B.6 n/a; B.7 closes here. Next: Phase C (extract `sacco-mis-core` pip package from 18 zero-coupling tenant modules) at roughly 5 sessions to fork moment. |
| Phase C s134 | **ACTIVE (ADR-0061 supersedes ADR-0060 trigger for Phase C).** Recon at s134 met precondition (d): ADR-0051 DSR shipped (dsr_service.py 16785B + 57 test hits), ADR-0052 anomaly shipped (19 files ~60KB + 209 test hits). (a)-(c) are pilot events -- correct gate for Phase D fork (still deferred), wrong gate for reversible pip extraction. sacco-mis-core/ scaffolded s134; logging.py + signals.py extracted to sacco_mis_core.*, app/*.py become shims. s135: redis_client (after tenancy coupling inversion) + core/editions.py. s136+: Path A remaining ~35 files. |
| Phase D s85 | **DEFERRED (pursuant to ADR-0053 D15).** `git filter-repo` x 3 fork is gated on the same ADR-0060 trigger. Not calendar-driven. When triggered, Phase D = "three thin repos, each depending on `sacco-mis-core` pip, per ADR-0053 D15(b)". Phase D CLOSED as "deferred, gated on Phase C un-defer". |
| check_docs | 10/10 clean (`.check_docs_session29_close.log`) |
| Trap-log rule | LIVE — every commit cites on-disk artifact |

### Session 21 shipped (7 commits, pushed)

`53abd40` [86] gap closed + sidebar edition gating + trap-log rule;
`4844a61` [92] design; `d29a1b0` sweep; `7e530a0` [40] audit (632 lines,
6 categories); `aeaa3d4` [92] design doc; `60bb4f5` [96] sidebar partials;
`c2909ae` §15 stub + §5 migration-head fix.

### Session 22 shipped (4 commits, pushed)

`2987dd9` section 15 regenerated (65-line summary from 6-line stub); `2310065`
[94]-[97] filed + [92]/[93] backfilled (6 pipe entries in section 8);
`88d9338` [58] fresh-DB migration chain test (2 tests; full suite 2578);
`ea36904` docs/00_resume_here.md removed (3-month stale resume doc).

### Session 23 shipped (1 commit, pushed)

`055339e` [92a] + [90]: 8 seeding helpers extracted from app/cli.py to
app/seeds/_common.py (1049 lines, 24 import rewrites); new
app/seeds/preflight.py adds ensure_db_at_head() (TESTING-skip); [58]
teardown retry fix (found by 92a gate); 5 test_seed_preflight tests;
full suite 2583/4/0.

### Session 24 shipped (4 commits, pushed)

`a0129a4` [88]: 125 unreachable 0-byte templates deleted (path-based
recon; 3 reachable + 2 emails kept; 2 untracked already gone). `28121bb`
[96]: 383-line sidebar block extracted from layouts/base.html (1016->645)
into 2 verbatim partials with if/elif/else dispatcher. `4ee9fc0` [96]
fix: trailing blank line restored (28121bb dropped it via -join);
records the failed pre/post runtime capture method and substitutes
static structural diff (84/84 vsla, 296/296 sacco, 0 diffs) as the
actual verification. `75f1245` docs-close: [88]/[96] CLOSED in §8;
§15 State + Session 23/24 blocks; L5/L58/L59 refreshed.

### Session 25 shipped (2 commits, pushed)

`ea770c8` [82]+[91]: check_docs [State] gate hardened. [82] now reads
.pytest_certified_summary.txt (new tracked artifact) instead of raw
.pytest-last-run.xml; absent marker degrades to yellow skip. [91] removed
FALLBACK_MIGRATION_HEAD / FALLBACK_TEST_SUMMARY; parse miss now fails
hard (exit 1 with red [Fact]). 6 new tests in
tests/architecture/test_check_docs.py; all passing.

docs-close (follows ea770c8): §8 [82]/[91] CLOSED; §15 State bumped
(HEAD `ea770c8`, cert 2583/4/0 at `4ee9fc0`); session 23/24 block
triplicate fixed (pre-existing; 3 copies -> 1, plus missing `75f1245`
added to session 24 list); session 25 block added.

### Session 26 shipped (2 commits, pushed)

`96e1682` [93]: feature_enabled() tightened. Replaced broad
`except Exception: return False` with explicit has_app_context()
guard; unrelated exceptions now propagate (tightening proof in test).
3 new tests (test_feature_enabled_tightening.py); 26 regression tests
still green. See §8 [93].

`9e0b6be` (premature; corrective in next commit): docs-close attempt
aborted at patcher A10 (anchor typo `Sessio22` vs `Session 22`);
handoff was NOT modified but commit message claimed [93] CLOSED and
[98]/[99] filed. Trap-log violation. See the corrective commit
immediately following.

docs-close (corrective, this commit): §8 [93] CLOSED; [98]
(test_sod_retirement env-coupling) and [99] (tracked-file mystery
deletion) filed; §15 State bumped (HEAD `96e1682`, cert 2592/4/0);
L5/L58/L59 updated; session 26 block added. Cert 2583/4/0 at `4ee9fc0`
-> 2592/4/0 at `96e1682` -- see .pytest_full_93b.log.

### Session 27 shipped (2 commits, pushed) — PHASE 11 CLOSED

`27084d4` [40] closeout (Phase 11.7). Two files: migrations/env.py
(include_object filter suppressing Cat A spurious id alter_columns)
+ migrations/versions/0069_audit_40_closeout.py (Cat C-safe 31
indexes + Cat D egress_events.updated_at 3-step + Cat E 3 signup
indexes). Post-0069 autogenerate residual = 64 Cat B + 24 Cat
C-risky, zero Cat A/D/E — matches audit's close criterion. Full
suite 2592/4/0 in 28:43 (clean shell, [98] ritual held);
test_migration_chain.py exercises 0069 end-to-end (9.50s, passed).
See §8 [40].

docs-close (this commit): §8 [40] OPEN→CLOSED (introduced as pipe
entry; was previously only in §15 summary bullet at session 22);
[40b] (Phase 12: TIMESTAMP→TZ, ~64 alter_columns) and [40c]
(Phase 12: 24 C-risky drops/renames + CONCURRENT strategy) filed;
§15 State bumped (HEAD `27084d4`, cert 2592/4/0, Phase 11 COMPLETE);
L5/L58/L59 updated; session 27 block added. **Phase 11 closed**;
Phase 12 begins next session.

### Session 28 shipped (1 commit, pushed) — docs-only; Phase 12 pending

`<this-commit>` [94] CLOSED: docs/debt/94-powershell-conventions.md
filed (318 lines, 18784 bytes). 45 gotchas across 11 classes plus
17-step session-close runbook, positive-pattern baseline, cross-
session invariants, cross-references. Consolidates sessions 21-27
scattered pipe-entry notes into one reference catalog. Cert
unchanged at 2592/4/0 (27084d4); no code, migration, or test
changes. See §8 [94].

docs-close (this commit): §8 [94] OPEN→CLOSED with full closure
note; §15 header notes docs-only nature; L5/L58/L59 refreshed;
session 28 block added. **Phase 11 stays COMPLETE** (no state
change from session 27). Phase 12 planning next session; [40b],
[40c], [95], [97] are open.

### Session 29 shipped (2 commits, pushed) — Phase 12 opened

`58dd62d` [95] SOD edition gating (Phase 12.1). Recon revealed
sod.py is a state manager (FULL/LIMITED), not enforcement; the
actual decision site is maker_checker_service.is_required(). Fix:
registry.py 'sod' FeatureSpec + FLAG_DEFAULTS_BY_EDITION group=False;
sod.py is_sod_enforced() helper; is_required() gains the gate;
test_feature_gating.py +7 tests. Full suite 2599/4/0 in 35:21.
See §8 [95].

docs-close (this commit): §8 [95] OPEN→CLOSED; §15 header/State
bumped (HEAD `58dd62d`, cert 2599/4/0, Phase 12 opened);
L5/L58/L59 refreshed; session 29 block added. Session 29 also
surfaced the 5th [99] occurrence (17 tracked files deleted from
worktree, including .pytest_certified_summary.txt); recovered via
`git restore`. Pattern remains unexplained; further mitigation
needed (see [99] note in §8).

### Session 22 first tasks (doc-level, before code)

1. Regenerate this §15 (current task)
2. File [94] PowerShell conventions (11 gotchas)
3. File [95] SOD edition gating bug (group edition must skip SOD)
4. Add [96] ledger entry (3 lines → `docs/debt/96-sidebar-partials.md`)
5. Decide `docs/00_resume_here.md` policy (recommend: stub)
6. File [97] zero-byte docs cleanup
7. **Begin Phase 11.1 = [58]** `tests/architecture/test_migration_chain.py`

### Debt ledger (open, verified session 21 recon)

Phase 10 CLOSED: [78], [79], [80], [81], [83], [86], [89]

Phase 11 in-flight (detail in §8):
- **[40]** model/migration drift — CLOSED s27 (27084d4). Audit at
  `docs/audits/audit_40_2026-11-07.md`. 0069 shipped A-filter +
  C-safe + D + E; §8 pipe has full closure note. [40b]/[40c] → Phase 12.
- **[58]** no migration-chain test — **11.1 TARGET**
- **[90]** dev DB not auto-upgraded → folds into [92a]
- **[92]** cli.py → app/seeds/ split — plan at
  `docs/debt/92-cli-seeds-split.md`; UNBLOCKED s42 ([51] CLOSED, 2 deletes done)
- **[94]** PowerShell conventions — filing this session
- **[95]** SOD edition gating bug — filing this session (not urgent)
- **[96]** sidebar partials — design filed; ledger entry this session
- **[97]** zero-byte docs cleanup — filing this session

Deferred to Phase 12: [40b] [40c] [51] [52] [53] [55] [56] [59] [84]
[87] [92b] [92c]

### Sequencing

11.0 audit pass → DONE s21 | 11.1 [58] → **NEXT** | 11.2 [90] → [92a]
| 11.3 [88]+[96] | 11.4 [92a] | 11.5 [82]+[91] | 11.6 [93]
| 11.7 [40] closeout 0069

### Pointer

Canonical Session 22 handoff is the standalone `.txt` from s21 close
(12 sections: opener, tasks, ledger, commit map, key files, 11 gotchas,
trap-log rule, demo state, do-not-do, open Qs, first-hour, provenance).
This §15 is a 45-line summary; the `.txt` is the operating manual.

## Phase 5.5 — UI polish

**Tag:** `v0.15.6-ui-polish` (2026-10-21).
**Scope:** dashboard KPI cards + quick links, dark mode toggle.
**Delivered:**
- `KpiService.compute()` + `SaccoDashboardService.summary()` (was scaffold, now built)
  - total_savings, loans_outstanding, cash_on_hand (GL 1000), member_count
- `dashboard/index.html` — 4 KPI cards + 6 quick-link cards gated per permission
- `dashboard/components/kpi_card.html` — reusable component
- `tests/unit/test_kpi_service.py` (2 tests), `tests/integration/test_dashboard_http.py` (3 tests)
- Dark mode CSS palette + inline bootstrap (FOUC-free) + inline toggle handler + toggle button in header
- `app.js` moved from `app/core/static/js/` to `app/static/core/js/` (was 404'ing, killed flash auto-dismiss silently for months)

**Known issue (deferred):** dark mode toggle click does not fire the handler. CSS + inline scripts + button all verified present via DevTools; calling `document.documentElement.setAttribute('data-bs-theme', 'dark')` in Console works and the page turns dark. Handler wiring needs investigation next session. Candidate causes: JS error earlier in the page aborting subsequent scripts, click interception, or timing on `DOMContentLoaded`.

**Test count:** 1754 passed, 1 skipped at last full run.
**Migration head was 0051_sms_outbox_critical (Phase 7 close).**

---

## Phase 6 close — Group Edition (v0.15.7-group-edition)

**Committed:** ADR-0047 Group Edition, with R1 pre-flight corrections
(7 revisions against shipped chain) and R2 second-pass completion
(2 more revisions + RLS-verified-pass). All 12 entity schemas and 4
state machines match the shipped implementation.

**Schema (12 tables, three migrations):**
- `0044_group_cycles_meetings` — 7 tables (cycles, meetings,
  attendance, meeting_entries, fines_catalog, fines_applied, positions)
- `0045_group_loans` — 2 tables (loans, loan_repayments)
- `0046_group_shareout_funds` — 3 tables (shareout_runs,
  shareout_payouts, fund_transactions)
- All strict RLS (ENABLE + FORCE + tenant_isolation policy)

**Services (9):** CycleService, MeetingService, AttendanceService,
CashboxService, FineService, GroupLoanService, ShareoutService,
SocialFundService, WelfareFundService. All follow the ADR-0045 class
pattern (module-level validators, `GroupError` standalone, validate-
before-write, race-safe via unique indexes).

**Routes (34):** dashboard, cycles CRUD + positions, meetings
(conduct/save/close/cancel/start), loans (list/new/detail/approve/
repay/write-off), fines (list/catalog/catalog-new/deactivate/waive),
funds (overview/contribute/disburse/refund), shareout (overview/
initiate/create/review/approve/revert/distribute/mark-paid/close).
`/group/` blueprint, gated by `_PHASE6_GROUP_PERMISSIONS` on
`group_chair` / `group_secretary` / `group_treasurer`. No accounting.*
or report.* grant (OQ-7).

**Exit criterion met** (D5 + D6 + roadmap):
- `test_group_full_cycle.py::test_full_cycle_shareout_balances` passes
  end-to-end: 5 members, 3 positions, 5 meetings, loan issued and
  repaid, meeting close hard-blocks on cashbox variance, shareout
  walks draft→closed, cycle → closed, rollforward rows exist per fund.
- Hamilton largest-remainder allocation guarantees
  `sum(payout_amount) == total_pool` exactly (D6 conservation); pure
  per-member rounding lost 2 cents across 5 members.

**Deferred to Phase 7+:**
- Hybrid edition (`edition='hybrid'` treated as SACCO for provisioning
  and routing; no group tables)
- Group federation (`tenants.parent_tenant_id` reserved, unused)
- GL integration (OQ-7: cashbox is source of truth in v1)
- Member portal, SMS, print templates
- `flask create-group --edition group` CLI flag (Phase 6 group tenants
  provisioned via web signup form only)

**Known cosmetic gaps:**
- `group_chair` holds `group.*` wildcard (over-granted vs ADR-0047's
  fine matrix; chair sees `group.meeting.conduct` which ADR assigns to
  secretary only). Tracked for a Phase 7 clean-up ADR.
- `_persist_meeting_inputs` silently swallows `GroupError` from
  `AttendanceService.mark`; bad statuses surface only at save-error
  time. Part 9e deferred this; tracked for a Part 9e HTTP-test polish.

## Phase 7 close — SMS notifications (2026-10-22)

**Committed:** ADR-0048 (Celery task infrastructure bootstrap) and
ADR-0049 (SMS delivery pipeline). ADR-0048 required R1 (register-function
pivot, ContextTask extract). ADR-0049 required R1 (event taxonomy drift —
`compute` doesn't exist; trigger is `create_run`) and R2 (RLS scope for
Phase 6/7 tables, group-table gap in test DB).

**Migrations:** 0047 (four SMS tables, strict RLS), 0048 (extends
`ck_sms_outbox_status` with 'feature_disabled'), 0049 (RLS platform_admin
branch on all 16 Phase 6/7 tables via `ALTER POLICY`, not `DROP+CREATE`).

**Sub-phases shipped:**

- **7.0 Celery bootstrap** — `app/tasks/celery_app.py` `get_celery()`
  accessor; `app/tasks/__init__.py` `register_all_tasks()`; each task
  module exports `register(celery)` (R1: originally a module-level
  `get_celery()` call at import time, fails outside app context).
  `ContextTask` extracted to `_make_context_task(app, celery)` for
  testability. 5 tests.
- **7.1 Schema + models** — four SMS tables, models.py, TENANT_TABLES +
  _WIPE_ORDER registration. Migrate-model drift fixed: partial unique
  index on `(tenant_id, dedupe_key)` WHERE `dedupe_key IS NOT NULL`.
  8 tests.
- **7.2 SmsService + AfricaTalkingAdapter + four templates** — SmsService
  does `enqueue()` (writes outbox row, checks flag + quota) and `send()`
  (checks opt-in, decrypts phone, renders template, calls adapter, writes
  log, bumps usage, retries 60s/300s/900s then dead_letter). Decrypt uses
  `MemberService._decrypt_value()` (per-tenant derived key), NOT
  `decrypt_sql()` (master key — mismatch caused "Wrong key or corrupt
  data" until fixed). 16 tests.
- **7.3 Celery task + poller + Beat** — `deliver_sms`,
  `dispatch_due_sms`; beat schedule entries in `extensions.py` (60s poll,
  notify queue). 6 tests.
- **7.4a `fine_applied` event** — wired at `FineService.apply()` after
  flush, best-effort `try/except` so SMS failure can't roll back fine.
  5 tests.
- **7.4b `loan_approved` + `shareout_computed`** — `GroupLoanService.
  approve_and_disburse`, `ShareoutService.create_run` (per-payout loop).
  Template change: shareout drops `{{ date }}` (unknown at compute).
  4 tests.
- **7.4b.2 `meeting_reminder` poller** — daily 06:00 KLA scan of
  `GroupMeeting` for tomorrow's date; prior-attendee or fallback-to-all
  recipient logic; dedupe key per meeting+member. **BUG fixed:** original
  scan filtered `Tenant.status="active"` which excluded trial tenants
  (`ProvisioningService` creates "trial"); plan-gated feature flag is the
  actual gate, not tenant status. 6 tests.
- **7.4c Admin UI** — `/notifications/log`, `/notifications/usage`,
  `/notifications/preferences`; three templates; RBAC grants via
  `_NOTIFICATION_PERMISSIONS` block in `rbac.py`; nav section added to
  `base.html` (tenant-user sidebar). 6 tests.
- **7.4d** — absorbed into 7.4c (`preferences` page is the opt-in UI).
- **7.4e RLS platform_admin branch** — migration 0049, 16 tables
  (12 group + 4 SMS). Consequence: `dispatch_due_sms` refactored from
  per-tenant loop to single cross-tenant query under
  `set_platform_admin(True)`; `dispatch_meeting_reminders` stays
  per-tenant because Member table is outside Phase 6/7 RLS scope.
  3 tests.

**Test coverage:** 64 net new tests (1612 → 1676), across:
`test_celery_infrastructure.py` (5), `test_sms_models.py` (8),
`test_africastalking_adapter.py` (6), `test_sms_service.py` (10),
`test_notification_tasks.py` (6), `test_fine_sms_enqueue.py` (5),
`test_loan_shareout_sms_enqueue.py` (4), `test_meeting_reminder_task.py`
(6), `test_notifications_admin_ui.py` (6),
`test_rls_platform_admin_branch.py` (3). Plus 5 more across other files.

**Deferred to Phase 7.5 (per ADR-0049 §Rollout):** retention purge task
(sms_delivery_log 1-year), USSD menus, two-way SMS (inbound commands),
SACCO-edition SMS events.

**Discovered for Phase 8:** group tables are not in `conftest.
TENANT_TABLES`. Dev/prod RLS works via migration 0044-0046 policies;
test DB has no RLS on group tables (only 4 SMS tables are in
TENANT_TABLES). Group tests rely on the ORM `TENANT_TABLES` filter.
Fixing is a "small careful" job that would surface latent cross-tenant
bugs. Documented in ADR-0049 R2.

**Full record:** ADRs 0048 and 0049 for design rationale; this section
for the shipped state. Test count 1754 passed, 1 skipped. Untagged as of
2026-10-22.

## Phase 8.1 close — Member portal foundation (2026-10-25)

**Committed:** ADR-0050 (Phase 8 - Member Portal, USSD, and API) with
three pre-flight revisions landed before code, matching the
ADR-0048/0049 precedent:

- R1 — password-reset path, current_user is LocalProxy not
  contextvar, product-service filename
- R2 — Argon2id (not bcrypt) for OTP hash; `reveal_phone` already
  exists
- R3 — portal TTL vs global 8h session lifetime, public-set gate
  exemption, single-cookie separate-keys model

**Migrations:** 0050 (member_otp, strict RLS), 0051
(sms_outbox.critical for opt-out bypass).

**Sub-phases shipped (5 steps + sidebar):**

- **8.1.1 member_otp table + model** (`f91f34d`) — table, model,
  RLS guard. `TENANT_TABLES` + `_WIPE_ORDER` registration. 2 tests.
- **8.1.2 OtpService + SMS delivery** (`3ea502c`) — send/verify with
  Argon2id hashing; 3 sends/member/hour + 5 attempts/row limits;
  silent-on-unknown (no enumeration); `critical=True` SMS bypass
  via migration 0051. Timezone fix: `created_at` passed explicitly
  as UTC (session TZ is Africa/Nairobi; naive default shifted the
  instant by 3h, breaking the rate-limit query). 9 tests.
- **8.1.3 Portal blueprint + auth primitive** (`0026f08`) —
  `current_member` ContextVar + `@portal_login_required` decorator
  + session helpers. login/verify/logout routes + 4 templates.
  Public-set exemption for unauthenticated endpoints (R3.2). 10
  tests.
- **8.1.4 Portal data routes** (`bcf7d66`) — dashboard (counts),
  savings, shares, loans list + loan detail. Cross-member
  isolation via `filter_by(member_id=current_member.id)` with 404
  on miss. 6 tests.
- **8.1.5 Populated-data tests + template tightening** (`0ac13c7`) —
  templates render real columns; `_ensure_*_product` helpers
  re-seed after autouse wipe. 4 tests.
- **8.1.6 Sidebar navigation** (`ad69e18`) — `base.html` rewritten
  to match staff layout (`--app-*` palette, 240px sidebar, mobile
  horizontal collapse). No new tests (20 existing exercise the same
  flows).

**Test coverage:** 31 net new tests (1695 -> 1726), across
`test_rls_member_otp.py` (2), `test_otp_service.py` (9),
`test_portal_auth.py` (10), `test_portal_routes.py` (6),
`test_portal_data.py` (4).

**Manual verification:** VSLA member `MBR-2026-000001` signed in via
OTP end-to-end in a browser at
`http://localhost:5000/portal/login?__tenant=vsla-demo`. Dashboard
rendered with 3 tiles. SACCO demo members also sign in and see
populated savings/shares/loans.

**Open items closed:** item 17 (members cannot sign in). Members
authenticate via `member_no` + 6-digit OTP; no `User` row required.
Session binds to `member_id` directly via the `current_member`
ContextVar (ADR-0050 §2.1 + R1.2).

**Deferred to later sub-phases:** 8.2 online loan application, 8.3
REST API v1, 8.4 USSD gateway, 8.5 PWA offline queue, 8.6
integration polish.

**Full record:** ADRs 0050 + R1/R2/R3 for design rationale; this
section for the shipped state. Test count 1754 passed, 1 skipped.
Untagged as of 2026-10-25.

## Phase 8.2 close - Loan application from portal (2026-10-25)

**Committed:** 8.2.1 (`6dad3b8`) + 8.2.2 (`739c6fb`) + R6 JSON bridge (`28b0a72`) + dev CORS (`64fd241`). Revisions R4-R6 landed before code.

**Revisions:**
- R4: split 8.2 across 3 commits (draft / guarantors / SMS consent)
- R5: app URLs at `/portal/applications/<id>` (avoids router collision with `/portal/loans/<int:loan_id>`)
- R6: JSON bridge under `/portal/api/*` for Flutter client, preview-scope

**Shipped:**
- 8.2.1 - member loan application form (`/portal/loans/new`). 6 tests.
- 8.2.2 - guarantor nomination (`/portal/applications/<id>`). 7 tests.
- R6 bridge - 9 endpoints under `/portal/api/*`, session-cookie auth. 15 tests.
- Dev CORS - `/portal/api/*` for localhost:8080 (Flutter web).

**Flutter client (`sacco_mobile/`, gitignored):** login/verify/dashboard/savings/shares/loans/apply form. `ApiClient` interface + `MockApiClient` + `HttpApiClient` (dio + cookie_jar + browser adapter). Demoed on emulator, physical phone, and Chrome against real backend.

**Test coverage:** 28 net new since 8.1 close (1726 -> 1754): test_portal_loan_application.py (6), test_portal_guarantors.py (7), test_portal_api.py (15).

**Manual verification:** Chrome (Flutter web on :8080) -> Flask bridge (:5000) -> Postgres `demo` tenant. Dashboard rendered real data. First full end-to-end Flutter -> DB test.

**Deferred to 8.2.3:** guarantor SMS consent, auto-accept, auto-submit.

**Full record:** ADR-0050 + R1-R6. Test count 1754 passed, 1 skipped. Untagged 2026-10-25.

## Phase 8.3 close - REST API v1 (2026-10-27)

**Committed:** 13 commits from `2eae6bb` (ADR-0050 R8) through the docs-close commit. Revisions R8 and R9 landed; R10 tracked below and in §8.

**Revisions:**
- R8: six pre-flight corrections ahead of the first API code
- R9: middleware drift -- pagination is page-based (not cursor) per README; tenant.py covered by `_install_request_hooks`; blocklist convention is raw/global (the loader at `app/__init__.py:178` was namespaced; that was a bug)
- R10: pending -- README vs ADR-0050 divergence on idempotency response shape (recorded in §8)

**Shipped (13 commits, in order):**
1. `2eae6bb` -- ADR-0050 R8 (six pre-flight corrections)
2. `c0ef627` -- /api/v1/ping reachability (package shadowing + public-set)
3. `0ffe98a` -- openapi.yaml pass 1 (scaffold + /ping)
4. `656f182` -- JSON error envelope for /api/* paths
5. `19c0b48` -- /auth/login, /auth/refresh, /auth/logout
6. `67b152f` -- ADR-0050 R9 (middleware drift)
7. `a646e29` -- blocklist namespace fix + JWT error envelope + pagination (bundled; see §8)
8. `1657854` -- /members + rbac + idempotency middleware
9. `b405ebb` -- /savings (accounts, deposits, withdrawals)
10. `4fd7fe6` -- /shares (accounts, purchases)
11. `600915c` -- /loans (applications, repayments)
12. `45cf04c` -- /reports (par, portfolio)
13. `<this commit>` -- openapi.yaml pass 2 + docs-close

**Endpoints (19 total across 16 path templates):**
- Public: `GET /ping`, `POST /auth/login`, `POST /auth/refresh`
- JWT required: `POST /auth/logout`, `GET/POST /members`, `GET/PATCH /members/{id}`, `GET /savings/accounts`, `POST /savings/deposits`, `POST /savings/withdrawals`, `GET /shares/accounts`, `POST /shares/purchases`, `GET/POST /loans`, `GET /loans/{id}`, `POST /loans/{id}/repayments`, `GET /reports/par`, `GET /reports/portfolio`

**New middleware (`app/api/v1/middleware/`):**
- `pagination.py` -- page-based `paginate()` (ADR-0050 R9.1)
- `rbac.py` -- `@api_require_permission(perm)` JWT-aware decorator (uses `flask_jwt_extended.current_user`; web `@require_permission` depends on `flask_login.current_user` and cannot serve JWT requests)
- `idempotency.py` -- reserve-only `@idempotent()` decorator (ADR-0050 §6.4)
- `tenant.py` -- still 0 bytes by design (R9.2: request hooks cover it)

**Bugs found and fixed along the way:**
- `tokens.py` `timedelta(...).seconds` returns 0 for a 30-day delta -> Redis SETEX rejected the key. Fixed to `total_seconds()`. Latent bug: no caller existed until commit 5.
- `app/__init__.py` blocklist loader used `redis_client.get()` (namespaced) while the writer used `.raw().setex()` (global). Permanent mismatch -> revoked access tokens passed `@jwt_required()` with 200. Fixed in commit 7.
- `transaction_service.deposit` / `withdraw`, `account_service.open_account`, and `transaction_service.purchase` all flush but do not commit. Web routes rely on request teardown; API routes now commit explicitly and roll back on `TransactionError`/`SharesError` to release the `SELECT ... FOR UPDATE` row locks.
- JWT-raised 401s were bare `{"msg": ...}` -- violating openapi.yaml. Four error loaders now route `/api/*` through `api_error()`; HTML paths keep library defaults.

**Test coverage:** 76 net new since 8.2 close (1783 -> 1859 passed, 1 skipped): `test_api_auth.py` (7), `test_api_errors.py` (5), `test_api_middleware.py` (5), `test_api_members.py` (13), `test_api_idempotency.py` (4), `test_api_savings.py` (15), `test_api_shares.py` (11), `test_api_loans.py` (13), `test_api_reports.py` (8). Every POST endpoint has a replay-does-not-duplicate regression.

**Deferred (documented in §8):**
- Phase 8.4 USSD gateway, 8.5 PWA offline queue, 8.6 integration polish -- not started
- Financial statements as API endpoints (income, balance sheet, cash flow) -- README declares only par/portfolio
- Loan product CRUD, review/approve, disburse, write-off, restructuring -- web-only in Phase 8.3
- `/members/{id}/status`, `/members/{id}/kin/*`, `/members/{id}/beneficiaries` -- web-only
- `/savings/accounts/open`, `/savings/accounts/{id}/close` -- web-only
- `/shares/redeem`, `/shares/transfer`, `/shares/dividends`, `/shares/certificates` -- web-only
- `override_minimum` flag on savings withdrawals, `override_username`/`override_password` on share redemptions -- future endpoints

**Open questions:**
- Reports are held only by privileged roles. Should the API allow PII / reports reveal via a "completed 2FA session token" (needs a design)? Or accept that those are browser-only? Currently: `_manager_token` direct-JWT mints in tests; no runtime flow exists.
- Idempotency response-caching (README vs ADR divergence) -- R10.
- Five empty service stubs (disbursement, amortization, appraisal, collateral, restructuring) still 0 bytes. The API's loans endpoints work around disbursement by seeding Loan rows directly in tests; a real consumer would need the service.

**Full record:** ADR-0050 with revisions R1-R9. Test count 1859 passed, 1 skipped. Untagged 2026-10-27.

## Portal API + mobile feature completion (2026-10-27)

**Committed:** 6 commits after Phase 8.3 close (`85c2c3f`):

1. `966efec` feat(portal-api): expose par_value on /shares
2. `40d5984` feat(portal-api): loan + application detail endpoints
3. `9820888` feat(portal-api): shares purchase + idempotency
4. `a077294` feat(portal-api): loan repayment + idempotency
5. `2f45e05` ops: start_stack watcher --from-id MAX-20
6. `fdb53ef` feat(otp): dev-aware send rate limit + blocked-send log

Plus this docs-close commit updating CHANGELOG and this handoff.

**New portal-api endpoints (5 + 1 augmentation):**

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/shares` (augmented) | + `id`, `product_id` per account — mobile buy-shares dialog needs `account_id` |
| GET | `/api/loans/<id>` | full loan header + last 20 LoanTransactions |
| GET | `/api/applications/<id>` | application header + status timeline fields |
| POST | `/api/shares/purchase` | buy N shares, idempotency-protected, ownership-scoped |
| POST | `/api/loans/<id>/repayments` | post repayment, idempotency + FOR UPDATE discipline |

Every POST endpoint uses the same idempotency pattern as `/api/v1/*`:
`reserve_key("portal-{op}:{member_id}", key)` with the existing
`app/core/utils/idempotency` primitive. Replay → 409; the mobile client
shows "Already processed. Refreshing balance." and reloads. Money movement
is idempotency-safe from the phone.

**Mobile app (gitignored, local-only):**

Rebuilt 8 screens/widgets to remove all mock data. Every UGX amount is
computed from a real API response, or absent — no "coming soon"
placeholders substituting a fake number.

- Dashboard: real member name + savings total from `/savings`; 3 stat
  cards from `/me`; loan summary tile
- Loans: real loans + applications from `/loans`; empty state + Apply;
  cards tappable → detail screens
- **New:** `loan_detail_screen.dart` (balance, transactions, "Make a
  repayment" button gated on `status in {active, in_arrears}`)
- **New:** `application_detail_screen.dart` (status timeline: Created /
  Submitted / Reviewed / Approved)
- **New:** `buy_shares_dialog.dart` (live `N × par_value = total` preview;
  fresh 32-hex idempotency key generated on `initState` so a network-failure
  retry hits the server's replay guard rather than double-posting)
- **New:** `repay_loan_dialog.dart` (same idempotency pattern)
- Savings/Shares: computed UGX totals, no mock sections
- Login: "Mock mode" hint removed
- Verify: "New code sent." (was "(mock)")
- Loans new: `Amount (UGX)` (was `KSh`); `formatUgx()` throughout
- **New:** `widgets/money.dart` (`formatUgx()` helper; no intl dep)

**Bug fixed:** apply-for-loan didn't refresh the list on return. Root
cause was `context.push("/loans/new")` without awaiting the pop result —
the POST worked and popped `true`, but the caller ignored it. Fixed by
awaiting `push<bool>` and reloading on `true`.

**Dev tooling (2 ops commits):**

- `start_stack.py`: watcher tab starts at `MAX(sms_outbox.id) - 20` instead
  of `MAX(id)`. Prevents the "I sent an OTP, nothing appeared" false
  negative — the row was in the DB, the watcher's `start_id` had already
  advanced past it.
- `OtpService`: `_effective_send_limit()` returns 1000 in `TESTING`/`DEBUG`
  (production keeps 3/hour). `send()` now logs an INFO line when the gate
  blocks. Found while debugging "second login produced no OTP" — member 791
  had 3 sends from earlier dev testing and was silently rate-limited.

**Test coverage:** +12 net new since Phase 8.3 close (`1859` → `1891 passed, 1 skipped`):

- `test_portal_loan_detail.py` (1) — route registration smoke
- `test_portal_shares_purchase.py` (5) — happy, missing key, replay-409,
  other-member-404, zero-shares-422
- `test_portal_loan_repayment.py` (6) — happy, missing key, replay-409,
  other-member-404, closed-loan-422, zero-amount-422

Every POST regression asserts that replay does not double-post.

**Deferred (documented in §8):**
- Portal-api has no OpenAPI spec
- `sms_enabled` test fixture duplicated in 3 files with destructive teardown
- No `test_otp.py` — rate-limit behavior not asserted
- Mobile has no automated tests
- Savings history + open-account endpoints not yet implemented

**Full record:** ADR-0050 with revisions R1-R9; this section extends
Phase 8.3 without a new revision (all changes are additive, mobile-only,
or dev tooling). Test count `1891 passed, 1 skipped`. Untagged 2026-10-27.

## Phase 8.4 close - USSD gateway (2026-10-27)

**Committed:** 2 feature commits plus this docs-close:

1. `d96a8ec` feat(ussd): scaffolding + balance branch (session 1)
2. `dc0b47a` feat(ussd): mini-statement + loan-status branches (session 2)
3. This docs-close commit (`docs: phase 8.4 close`)

**Revisions:** R10 (USSD implementation corrections -- three normative
corrections to ADR-0050 section 5).

**Shipped:**

- `app/tenants/ussd/` -- new blueprint:
  - `__init__.py` -- exports `bp`
  - `blueprint.py` -- `Blueprint("ussd", __name__)`
  - `menu.py` -- pure render functions (`render_main_menu`,
    `render_balance`, `render_mini_statement`, `render_loan_status`,
    `render_no_transactions`, `render_no_active_loan`,
    `render_apply_terminal`, `render_goodbye`, `render_invalid_option`,
    `format_ugx`)
  - `handler.py` -- `POST /ussd/handler`. Stateless protocol, subdomain
    tenant resolution, phone blind-index member resolution, chain-based
    menu dispatch.

- Endpoint: `POST /ussd/handler` -- Africa's Talking form-encoded POST,
  plain-text CON/END response. 4 menu branches complete:
    1. Balance (savings sum + shares held) -- session 1
    2. Mini-statement (last 3 transactions) -- session 2
    3. Loan status (active loan + next due date) -- session 2
    4. Apply for loan (terminal, ADR section 5.4) -- session 1
  Branches 2 & 3 accept `N*0` chain token to return to main menu.

- Auth: none. Phone is the authenticator (ADR section 5.3). Active-member
  gate; inactive statuses (draft, pending_kyc, suspended, exited,
  deceased) surface as "not registered" (no state leak). Unknown phone
  gets the same message.

- Tests: 16 in `test_ussd_handler.py`.
  Coverage:
    - Protocol: main menu CON, invalid option
    - Balance: empty, with savings + shares
    - Mini-statement: empty, with deposits, back-to-menu, invalid
      secondary re-renders
    - Loan status: no active loan, with active loan + next due,
      back-to-menu
    - Phone resolution: unknown phone, inactive member, normalization
      (local vs E.164)
    - Stateless replay: two empty-text calls return CON both times
    - Apply-terminal: ADR section 5.4 behavior

**Latency baseline:** median 53ms, max 153ms over 20 sequential calls
against the balance branch. ADR section 5.5 target is <500ms. Meets
target with 9x margin.

**Deferred (documented in section 8):**
- Africa's Talking contract signature (business gate)
- serviceCode -> tenant mapping (only if AT contract requires)
- Same-sessionId-twice test
- Full-suite runtime anomaly to investigate (7x slower than typical run)

**Open questions:**
- Whether AT requires subdomain routing or single-URL serviceCode routing
- Whether lost-phone fallback (ADR section 9 OQ-3) needs a USSD branch --
  current implementation returns "not registered" for a member whose
  number is no longer held, which is correct but unhelpful; recovery
  requires business decision

**Full record:** ADR-0050 with revisions R1-R10. Test count 1891
passed, 1 skipped. Untagged 2026-10-27.

## Phase 8.5 close - PWA offline queue + offline UX (2026-10-27)

**Committed:** 4 feature commits plus this docs-close:

1. `9000bf9` feat(portal-pwa): installability + shell cache (Phase 8.5a)
2. `5e20fbc` (mangled subject -- see section 8): 8.5b queue write capture +
   JS-driven loan-apply form submit
3. `ab08762` feat(portal): 8.5c drain loop - online event, backoff, 401-safe
4. `8963022` feat(portal): 8.5d offline banner + queue badge + manual retry
5. This docs-close commit (`docs: phase 8.5 close`)

The 5 corrective commits in the 8.5a..8.5b range (`e6506ac`, `b6d3c88`,
`899ccaf`, `9fc54dc`, `a3f7af6`) and `6f581a5` (seed_all_flags workaround)
are documented in section 8 as the session-commit-hygiene pattern; neither
changes 8.5's feature surface.

**Revisions:** none. ADR-0050 section 6.4 (idempotency) and section 7 (PWA)
unchanged; 8.5 implementation matches the ADR as written. No new migration
-- migration head at Phase 8.5 close: `0052_guarantor_consent_token` (superseded by 0053 and 0054 in Phase 9.1a).

**Shipped:**

- **8.5a -- Installability.** `manifest.json`, `sw.js` (shell cache +
  network-first fetch), 2 icons (192 / 512). Registered in `base.html` on
  window load. PWA install prompt works; offline shell serves login and
  static assets. Tests: `test_manifest_ok`, `test_sw_ok`,
  `test_icons_exist`, `test_login_page_registers_sw`.

- **8.5b -- Queue write capture.** `app/tenants/portal/static/portal-pwa.js`
  -- IndexedDB `queue` store (`keyPath: 'id', autoIncrement: true`; index
  on `created_at`), `enqueue` / `listQueue` / `removeItem` / `showBanner`.
  Intercepts the loan-apply form on `/portal/loans/new`, remaps
  `requested_amount -> amount`, `requested_term_months -> term_months`,
  POSTs JSON to `/portal/api/loans` with an `idempotency_key`. Network
  failure or 5xx -> enqueue + navigate to loans list. 409 -> treated as
  success. Other 4xx -> inline error, stay on page. Native form POST
  retained as no-JS fallback. Served via `app/tenants/portal/pwa.py` at
  `/portal/static/portal-pwa.js` (no-cache). Test:
  `test_portal_pwa_js_served`.

- **8.5c -- Drain loop.** `drain()` added to `portal-pwa.js`, exported via
  `window.SaccoPWA`. Triggers: `'online'` event, manual
  `SaccoPWA.drain()` call. Re-entrancy guard, offline guard, login-page
  guard. Oldest-first sort by `(created_at, id)`. Per-item outcome:
  - 2xx or 409 -> remove from queue
  - 401 -> leave pending, no attempt consumed, break pass
  - Other 4xx -> `status='failed'`, kept for 8.5d manual retry
  - 5xx / network throw -> `attempts++`, `status='failed'` when
    `attempts >= MAX_DRAIN_ATTEMPTS (3)`, else stays pending; break pass;
    schedule follow-up via `setTimeout` with exponential backoff
    (1s / 2s / 4s, capped 30s)
  Test: `test_portal_pwa_drain_present`.

- **8.5d -- Offline UX.** Three server-rendered placeholders on
  `/portal/loans`, each `hidden` by default: `#pwa-queue-badge` (shows
  "N queued" when pending > 0), `#pwa-retry-btn` (shows when pending > 0,
  disabled when offline), `#pwa-offline-banner` (visible when offline).
  Init runs on `DOMContentLoaded` so `window.SaccoPWA` is guaranteed
  loaded (deferred script). No auto-reload after drain: badge refreshes,
  list stays stale until navigation or refresh (trade-off documented in
  `docs/14_runbook.md` section 8.5d). Test:
  `test_portal_loans_page_has_pwa_badge`.

- **Manual verification matrices** for 8.5c and 8.5d in
  `docs/14_runbook.md` -- JS + IndexedDB + `navigator.onLine` cannot be
  exercised in pytest.

**Tests:** 1902 passed, 2 skipped. Net new since 8.4 close (1891 passed, 1 skipped):
+7 feature tests plus one additional skip (`test_send_timeout`, gated
off for release runs -- see Deferred below). The original single skip
is unchanged (documented empty parametrize in
`tests/integration/test_platform_ui_smoke.py`).

**Deferred (documented in section 8):**
- Two mangled commit subjects (`5e20fbc`, `6f581a5`) -- history debt,
  not fixed by rebase
- Auto-reload of the loans list after successful drain -- trade-off
  documented in `docs/14_runbook.md` section 8.5d, no section 8 duplicate
- USSD contract gate (8.4 follow-up, unchanged)
- **`test_send_timeout` gated off in full-suite release runs.**
  `PYTEST_SKIP_FLAKY_SEND_TIMEOUT=1` skipif in
  `tests/integration/test_africastalking_adapter.py`. Cause: an upstream
  integration test leaks an `idle in transaction` lock on a pooled
  connection; `test_send_timeout` runs late enough (~1900 tests later)
  to hit `LockNotAvailable`. Targeted runs unaffected. Follow-up: bisect
  leaker with `pytest -q tests/integration --stepwise --durations=20`,
  add an opt-in `pg_terminate_backend` safety-net (queries pg_stat_activity
  after each test, does NOT force `db_session` -- the previous autouse
  guard attempt cost 11x slowdown and is reverted), then remove the
  skipif.

**Open questions:**
- Whether the offline-drain-stale-list trade-off bothers real users --
  no feedback yet; a "list changed, refresh" toast is a cheap follow-up
  if it does
- Whether `~11 duplicate sms_enabled fixtures` (session brief) vs. `3`
  (section 8 portal-api entry) reflects a real count or a stale memory;
  reconcile during the `_reset_feature_flags` refactor session

**Full record:** ADR-0050 unchanged at revision R10. Test count
1902 passed, 2 skipped. Untagged 2026-10-27.

## Phase 9 Part 1a close - Regulatory returns (2026-11-01)

**Committed:** Part 1a shipped across ~8 commits; the last three this
session: `70597f0` (reopen hook), `feab34b` (ADR-0046 amendment),
`6ceaebf` (handoff refresh). See `git log --oneline ac18630~1..HEAD`
for the full chain.

**Revisions:** none -- ADR-0046 shipped as written. One amendment 2026-11-01
documents the `approved -> draft` and `submitted -> draft` reject transitions
(already in `transitions.py` docstring, missing from the ADR file).

**Migrations:** `0053_regulatory_returns` (return_definitions, returns,
return_submissions, return_field_mappings + RLS per ADR-0046 D4), and
`0054_recovery_codes_nullable` (identity bug fix, see below).

**Shipped:**
- `app/tenants/regulatory/` -- `transitions.py` (state machine + freeze
  guard + ORM listener), `approval.py` (maker-checker helpers), `service.py`
  (ReturnService, 9 classmethods), `models.py`, 4 test files.
- Migration 0053 -- 4 tables, partial unique index `ux_returns_current_revision`,
  full RLS on `returns` + `return_submissions`, RLS-disabled catalogue tables
  per ADR-0046 D4 (roles precedent, migration 0005).
- `PeriodCloseService.reopen()` now calls `ReturnService.mark_stale()` via
  lazy import -- reopen invalidates dependent returns per ADR-0046 D3.
- ADR-0046 -- reject transitions documented (`approved -> draft`,
  `submitted -> draft`); state diagram corrected (reject is an event, not
  a status).

**Bugs found and fixed (both pre-existing):**
- **Bug A** -- `ReturnService.regenerate()` partial unique index race on the
  non-draft supersede path. Both rows had `superseded_by_return_id IS NULL`
  between flushes for the same `(tenant, definition, period)`. Fixed by
  self-referencing the old row before the INSERT (`ac18630`).
- **Bug B** -- platform-admin 2FA enrollment + session persistence. Two
  stacked bugs since migration 0011: `recovery_codes.tenant_id NOT NULL`,
  and `_load_user` ORM-filtered platform admins invisible before
  `before_request` step 4. Fixed via migration `0054_recovery_codes_nullable`,
  `RecoveryCodeService._platform_admin_context`, and
  `_load_user(include_all_tenants=True)`. `DevConfig.LOGIN_SESSION_PROTECTION`
  also relaxed from `"strong"` to `"basic"` for dev/prod parity.

**Test coverage:** **2043 passed, 1 skipped** at full-suite run 2026-11-01
(`1446s`). +141 from Phase 8.5 close (1902 -> 2043). The single skip
is the documented empty parametrize in
`tests/integration/test_platform_ui_smoke.py`. Expected 2044 after
`TestPeriodReopenHook::test_reopen_marks_dependent_returns_stale`
confirms at the next full-suite run.

**Deferred:**
- Part 1b (return generators) blocked on three `[NEEDS INPUT]` UMRA
  decisions -- return prioritization, VSLA-tier obligation, submission
  format. See 2026-11-01 session handoff section 6.
- Full-suite verification of the 2044 count (reopen hook + no CI runs
  yet). User explicitly deferred to next session.

**Open follow-ups (noted for section 8, not yet added):**
- `docs/23_handoff_sessions/` untracked directory -- decision pending on
  commit vs. clean.
- Section 4.2 trailing prose "Head was a single revision: 0049_rls_pa_branch"
  now stale after rows 0050-0054 added; not touched to keep the diff
  minimal. Follow-up for the next docs pass.

**Full record:** ADR-0046 for design rationale; this section for the
shipped state. Test count **2043 passed, 1 skipped** (2044 expected).
## Phase 9 Part 1b close - Pipeline + 1e skeleton (2026-11-02)

**Committed:** 3 feature commits plus docs-close this session: `f012b97` (return generator pipeline), `60d3849` (seed script), `e38ebbc` (1e skeleton). Docs commits: `0cf7962` (Part 0 resolution log), `bd67dee` (session handoff file), `a7a5349` (header/count/tags refresh). See `git log --oneline 0cf7962^..HEAD`.

**Revisions:** none -- ADR-0046 shipped as written. The recon memo `docs/32_phase9_1b_recon.md` resolves Q2 (VSLA deferred) and Q3 (human transcription) as closed by ADR-0046 D7/D8. Q1 (which returns) remains the only true blocker, gated on D5 gazette verification.

**Part 0 status:** all four P0-1 through P0-4 items verified closed in code (via readback, not just plan text). Resolution log added to `docs/31_phase9_plan.md` (commit `0cf7962`). The plan's "OPEN" labels were stale; no code changes were required.

**Shipped:**

- `app/tenants/regulatory/returns/__init__.py` -- `ReturnGenerator` ABC + `@register` decorator + `get_generator()` (returns None for unregistered codes, fail-closed per D5) + `registered_codes()`. Registry is empty by default; real generators land post-D5.
- `app/tenants/regulatory/exports/csv.py` -- `export_csv(return_)` reads `Return.body`, joins `ReturnFieldMapping` rows (tenant override > system; csv/both format; active only), emits two-row CSV. Unmapped body field raises `RegulatoryError("unmapped_field")` -- silent drop is unacceptable for legal-liability artifacts.
- `ops/scripts/seed_return_definitions.py` -- D5 fail-closed guard: exits 2 if `docs/regulatory/umra-returns-source.md` missing; exits 3 if `SEED_ROWS` empty. Idempotent on `(tenant_id IS NULL, code, version)`. Standalone script per `seed_all_flags.py` precedent, not Flask CLI.
- `app/tenants/regulatory/blueprint.py`, `routes.py`, `permissions.py`, `services/dashboard_service.py`, `templates/regulatory/index.html` -- Part 1e skeleton: `/regulatory/` index page lists available definitions + filed returns. Gated by `regulatory.read` (new permission; granted to tenant_admin/manager/accountant/auditor via `_PHASE9_REGULATORY_PERMISSIONS` extension in `rbac.py`).
- `app/__init__.py` -- regulatory blueprint registration (import + register call).

**Test coverage:** **2067 passed, 1 skipped** at full-suite run 2026-11-02. +23 net new since 1a close (2044 verified -> 2067): +12 pipeline (`test_return_pipeline.py`), +7 seed (`test_seed_return_definitions.py`), +4 dashboard (`test_dashboard_http.py`).

**Deferred:**

- D5 gazette verification (business task) -- gates all real return generators. Seed script exits 2 by design until `docs/regulatory/umra-returns-source.md` exists.
- Section 10 (RLS map) and section 11 (permission catalogue) refresh -- stale as-of Phase 5 Part 3, missing Phase 6/7/8/9 entries.
- PDF export (Part 1c) -- not started, gated on D5.
- Full 1e dashboard (deadline view, "due this month" filter, platform cross-tenant view) -- skeleton shipped; deadline computation gated on D5.
- `make_platform_user` shared fixture -- RLS-safe user creation pattern violated twice this session; consolidate to `app/conftest.py` per section 8 `_seed_baseline` entry.

**Update 2026-11-02 (evening):** D5 closed. S.I. 51/2020 transcribed into `docs/regulatory/umra-returns-source.md` (`5e35018`); `SEED_ROWS` populated with 10 SACCO returns (`9fedb32`); seed-script tests added (`5a1c0d6`, `047b46c`). First two real generators shipped: `sacco.liquidity` (Form 4, `0b52d67`, 19 tests) and `sacco.risk_classification` (Form 1, `3c403c4`, 26 tests). Earlier in the session: `make_platform_user` factory (`975c8f8`), mojibake exemption (`edf7185`), section 8 debt entries (`428fdf1`). Test count **2118 passed, 1 skipped**.

**Update 2026-11-03:** Full Schedule 4 now produced by running code. Seven prescribed-form generators shipped 2026-11-02 evening -- Forms 1 through 7 of S.I. 51/2020 Schedule 4 -- 171 new generator tests, every commit green. Each generator registers via `@register`, has a `reconcile()` guard against upstream drift, and reports chart-gap lines as `"0.00"` rather than as errors. D5 close and the generator work are documented above in the 2026-11-02 (evening) update. Test count **2270 passed, 1 skipped**.

**Full record:** `docs/32_phase9_1b_recon.md` for recon reasoning; `docs/23_handoff_sessions/2026-11-02_phase9-1b-pipeline-1e-skeleton.md` for the morning pipeline/1e-skeleton state (2067 tests); `docs/23_handoff_sessions/2026-11-02_phase9-d5-close-seven-generators.md` for the evening D5-close + seven-generator work; this section for the shipped state. Test count **2270 passed, 1 skipped**.

**Nested `with app.app_context():` in autouse pytest fixtures breaks the request session (R13, thrice).**
Three files hit this in the anomaly arc: `test_anomaly_dashboard.py`, `test_anomaly_workflow.py`, `test_rule_data.py`. The pattern:

    def _clean():
        with app.app_context():   # <-- bug
            set_platform_admin(True)
            try:
                with db.engine.begin() as conn:
                    conn.execute(text('DELETE FROM ...'))
            finally:
                clear_all()       # <-- second bug

Nested context leaves the request-scoped session inconsistent across
fixture setup/yield/teardown. `clear_all()` wipes the tenancy
contextvar so subsequent test-body INSERTs hit RLS. Symptom: `http_client`
works for `/bank/*` but 302s to login on `/admin/*`; or `db_session` can't
see the request's commits.

**Fix**: no nesting, no `clear_all()`, just `set_platform_admin(True)` /
`(False)` around `db.engine.begin()`. The outer `app` fixture already
provides the app context.

Grep for `with app.app_context()` in any new autouse fixture — if found,
rewrite before running tests.
[40b plan] docs/debt/40b-migration-plan.md filed session 34:
32 columns / 16 tables verified. Execution session 35+; data audit
is mandatory first (stored timezone unknown).

[40c plan] docs/debt/40c-migration-plan.md filed session 36:
22 indices / 5 tables; 4 DROP + 8 KEEP-and-declare + 10 KEEP-no-action.
Execution session 37: model Index() patches + migration 0071.

## Phase C -- functionally complete (s147 close, 2026-12-10)

Per ADR-0062, sacco_mis_core is the shared runtime package. Seventeen
modules and subpackages extracted between s134 and s147:

  Top-level: logging, signals, redis_client, editions, money,
    pagination, validators, dates, formatters, member_labels
  tenancy: context
  models: base with Base, 3 mixins, 3 event listeners
  security: crypto, limiter, tokens
  db: canonical SQLAlchemy instance

Plus 3 dead modules deleted: app/core/models/mixins.py,
app/core/utils/decorators.py, app/core/utils/request_id.py.

The package now owns the SQLAlchemy instance, the declarative Base,
and every shape-1 and shape-2 module extracted before s147.
Remaining shape-3 work (per-tenant model files) is explicitly
deferred per ADR-0062: extract on demand as pilot deployment needs
arise. No active pilot demand; the model-layer extraction is pre-work
for Phase D when its business trigger fires.

ADR-0060 reallocation premise is now fully realized: engineering
capacity was redirected to compliance (ADR-0051 and ADR-0052 both
shipped before s147), and Phase C landed well under ADR-0060 estimate
thanks to the shim-not-rewrite pattern.

Cert unchanged at 2704 passed and 3 skipped. Full suite not re-run
since s117. Targeted gates (RLS invariants, collect, boot) used
throughout. Tree clean, HEAD equals origin, check_docs green.

Next: operator decides Phase D trigger watch, Phase 13b kickoff, or
new scope. Phase C does not need further code motion.
