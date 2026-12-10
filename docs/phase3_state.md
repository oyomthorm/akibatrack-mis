# Working State — SACCO MIS

Handoff document for resuming SACCO MIS from any point. Phases 0-4
are closed; Phase 5 is in progress with Part 1 (financial
statements) complete (2026-10-19) and Part 2 (bank reconciliation)
next. This file records what each phase delivered, what was
deferred, and how to verify disk state.

Originally named `phase3_state.md`, this file has been continuously
updated since Phase 3 close and remains the canonical "what's on
disk" reference. The auditor-facing closure narratives live in
`docs/24_phase3_closure.md` and `docs/phase4_complete.md`.

**Last updated:** Phase 5 Part 1 complete (2026-10-19).
**Migration head:** `0038_fix_gl_account_types`.

---

## 1. State snapshot

| Field | Value |
|---|---|
| Phases complete | 0, 1, 2, 3, 4 |
| Phase in progress | Phase 5 — Part 1 complete, Part 2 next |
| Phase 3 Parts complete | 1, 2, 3, 4, 5, 6a, 6b, 7, 8, 9, 10 |
| Phase 4 Parts complete | 1, 2, 3, 4, 5, 6, 7, 8 |
| Phase 5 Parts complete | 1 |
| Migration head | `0038_fix_gl_account_types` |
| Applied to `sacco_dev` | Yes, up to `0038_fix_gl_account_types` |
| Test suite | **1424 passed, 1 skipped** |
| Failing test | none |
| Test DB | Rebuilt by fixtures from models; migrations are **not** run against it |
| Repo path | `D:\Dev_Apps\sacco_mis` |
| Demo login | `http://127.0.0.1:8000/auth/login?__tenant=demo`, users `admin` / `manager1` / `teller1` / `accountant1` / `auditor1` / `platadmin`, password `demo-password-1` |

### 1.1 Phase 3 exit criteria — all four verified

| # | Criterion | Verified by |
|---|---|---|
| 1 | Interest accrual exact to the cent across month boundaries | `tests/integration/test_interest_posting.py::test_interest_accrual_exact_to_the_cent` |
| 2 | Concurrent deposits safe (row locks) | `tests/integration/test_savings_transactions.py::test_concurrent_deposits_do_not_lose_writes` |
| 3 | Trial balance balances after every test | `tests/integration/test_trial_balance.py::test_balanced_after_every_operation` |
| 4 | Cash session closes with zero variance on happy path | `tests/integration/test_cash_session.py::test_session_closes_with_zero_variance` |

All four are green as of Phase 3 close (2026-10-16) and have not
regressed.

### 1.2 Phase 4 exit criteria — all seven verified

| # | Criterion | Verified by |
|---|---|---|
| 1 | Schedule closes to zero across the full term | `tests/unit/test_schedule_service.py` (Part 1) |
| 2 | Allocation sums to the payment exactly | `tests/unit/test_loan_allocation.py` (Part 5) |
| 3 | Interest accrual exact to the cent across month boundaries | `tests/integration/test_loan_accrual.py::test_accrual_loop_declining_equals_monthly_rate` |
| 4 | Trial balance balances after every loan operation | `tests/integration/test_loan_lifecycle.py::test_balanced_after_every_loan_operation` |
| 5 | Penalty does not compound | `tests/integration/test_loan_penalty.py::test_penalty_base_excludes_prior_penalty` |
| 6 | Provision run idempotent within a run date | `tests/integration/test_loan_provision.py::test_second_run_same_date_is_noop` |
| 7 | A fully-repaid loan nets 1110 to zero | `tests/integration/test_loan_lifecycle.py::test_balanced_after_accrual_and_repayment` and `test_penalty_repayment_clears_1110_not_4020` |

All seven are green as of Phase 4 close (2026-10-19).

### 1.3 Phase 5 Part 1 exit criteria — all three verified

Part 1 delivers three of Phase 5's seven exit criteria (per
`docs/30_phase5_plan.md` §5). The other four land in Parts 2–5.

| # | Criterion | Verified by |
|---|---|---|
| 1 | Income statement math correct against hand-computed values | `tests/unit/test_income_statement_service.py::test_income_statement_with_typical_activity` |
| 2 | Balance sheet balances after every operation | `tests/integration/test_reports_balance.py::test_balance_sheet_balances_after_every_operation` |
| 3 | Cash flow reconciles to change in cash | `tests/unit/test_cash_flow_service.py::test_reconciliation_holds_across_full_activity` |

All three are green as of Phase 5 Part 1 close (2026-10-19). The
balance sheet criterion is the phase's headline assertion — 12
money movements (savings deposit / withdrawal / interest, share
purchase, loan disbursement / interest / repayment / provision /
write-off, dividend, cash variance short / over) run and the
balance sheet is re-computed after each, asserting
`total_assets == total_liabilities + total_equity`.
---

## 2. What Phase 3 produced

### 2.1 ADRs

| ADR | Title | Status |
|---|---|---|
| ADR-0024 | Savings interest accrual algorithm | Accepted, implemented in Part 4 |
| ADR-0025 | Maker-checker thresholds and approval flow | Accepted, implemented in Part 3 |
| ADR-0026 | Share minimum enforcement | Accepted, implemented in Part 5 |
| ADR-0027 | Cash session variance handling | Accepted, implemented in Part 7 |
| ADR-0028 | General ledger posting timing and schema placement | Accepted, implemented in Part 1 |
| ADR-0029 | Dividend declaration and allocation | Accepted, implemented in Part 6a |
| ADR-0030 | Share certificate format and issuance | Accepted, implemented in Part 6b |

Files: `docs/adr/0024-*.md` through `docs/adr/0030-*.md`.

**Phase 5 ADRs** (all Proposed; promote to Accepted as their parts
land):

| ADR | Title | Status |
|---|---|---|
| ADR-0041 | Financial statement formats | Proposed; implementation complete (Part 1) |
| ADR-0042 | Bank reconciliation workflow | Proposed; not started (Part 2) |
| ADR-0043 | Manual journal entries | Proposed; not started (Part 3) |
| ADR-0044 | Period close and fiscal year locks | Proposed; not started (Part 4) |
| ADR-0045 | Bank account GL codes | Proposed; not started (Part 5) |

Files: `docs/adr/0041-*.md` through `docs/adr/0045-*.md`.

### 2.2 Plan and state documents

- `docs/26_phase3_plan.md` — Phase 3 working plan (complete).
- `docs/phase3_state.md` — this file.
- `docs/24_phase3_closure.md` — auditor-facing closure summary.
- `docs/27_lender_edition_note.md` — consideration note, no work
  scheduled.
- `docs/28_phase4_plan.md` — Phase 4 working plan (complete).
- `docs/29_phase4_scope_amendments.md` — Phase 4 and Phase 5
  scope amendments.
- `docs/phase4_complete.md` — Phase 4 closure narrative (auditor
  facing; mirrors `24_phase3_closure.md`).
- `docs/30_phase5_plan.md` — Phase 5 working plan (Part 1
  complete; Parts 2–5 documented).

### 2.3 Migrations

| Revision | Purpose | Applied |
|---|---|---|
| `0016_branch_columns` | Phase 2 fix | yes |
| `0017_gl_core` | `journal_entries`, `journal_lines` | yes |
| `0018_savings` | Four savings tables; seeds four products per tenant | yes |
| `0019_shares` | Three shares tables | yes |
| `0020_cash` | `cash_sessions`, `cash_movements` | yes |
| `0021_cash_gl_accounts` | Backfill `4030`, `5050` | yes |
| `0022_cash_variance_check` | Relax variance CHECK | yes |
| `0023_dividends` | `dividend_declarations`, `dividend_allocations` | yes |
| `0024_audit_log_no_rls` | Drop RLS on `audit_log` (global chain, not per-tenant) | yes |
| `0025_tenant_columns` | Reserve `country_code`, `entity_type`, `parent_tenant_id` on `tenants` (ADR-0038) | yes |
| `0026_bank_accounts` | Reserve `bank_accounts` (ADR-0039) | yes |
| `0027_backfill_bank_gl` | Backfill `1050 Bank - In Transit`, `5051 Bank Charges` for existing tenants | yes |
| `0028_tenant_domains_no_rls` | Disable RLS on `tenant_domains` (ADR-0040) | yes |
| `0029_loan_products` | `loan_products`, `loan_product_rates`, `loan_product_fees`; RLS on all three (Phase 4 Part 1) | yes |
| `0030_backfill_loan_gl` | Backfill `1090`, `2050`, `5060` for existing tenants (Phase 4 Part 1) | yes |
| `0031_loan_applications` | `loan_applications`, `loan_guarantors`; RLS on both (Phase 4 Part 2) | yes |
| `0032_loan_approval_threshold` | `approval_threshold NUMERIC(18,2)` on `loan_products` (Phase 4 Part 3) | yes |
| `0033_loans` | `loans`, `loan_schedule`, `loan_transactions`; RLS on all three (Phase 4 Part 4) | yes |
| `0034_loans_hardening` | CHECK constraints, `UNIQUE (tenant_id, application_id)`, FK `ON DELETE SET NULL`, RLS policy fix (platform-admin branch + NULLIF guard) on the three loan tables (Phase 4 Part 4) | yes |
| `0035_loans_accrual` | `loans.last_accrued_date`, `loans.interest_accrued_unposted`; `ck_loan_transactions_kind += 'interest_accrual'` (Phase 4 Part 6) | yes |
| `0036_loans_penalty` | `loans.days_past_due`, `penalty_rate_per_day`, `penalty_accrued_unposted`, `penalty_accrued_total`, `last_penalty_date`, `grace_days`, `penalty_cap_percent`; `loan_products.grace_days`, `penalty_cap_percent`; `ck_loan_transactions_kind += 'penalty_accrual'` (Phase 4 Part 7) | yes |
| `0037_loans_provisioning` | `loan_provisions` table; `loans.status_reason`, `status_reason_code`, `status_changed_at` (Phase 4 Part 8) | yes |
| `0038_fix_gl_account_types` | Correct `gl_accounts.type` for `1090` (`ASSET`→`asset`), `2050` (`LIABILITY`→`liability`), `5060` (`EXPENSE`→`income`) — Phase 4 seed bug surfaced by Phase 5 Part 1's balance sheet guard. `5060`'s `EXPENSE` type had also silently excluded Loan Recoveries from the income statement's `type IN ('income', 'expense')` filter (Phase 5 Part 1) | yes |

**Head:** `0038_fix_gl_account_types`.

### 2.4 Code landed

**Accounting:**
- `app/tenants/accounting/models.py` — `GLAccount`, `JournalEntry`,
  `JournalLine`.
- `app/tenants/accounting/services/gl_service.py` — `post()`,
  `reverse()`; plus (Phase 4 Part 8) `KNOWN_SOURCE_KINDS` and
  `_validate_source_kind()`. The `test.*` (dot) prefix is reserved
  for `test_gl_entries.py`; `test_*` (underscore) is still
  rejected — the typo case the guard catches.
- `app/tenants/accounting/services/trial_balance_service.py` —
  `compute()`.
- `app/tenants/accounting/routes.py` — trial-balance viewer.
- `app/tenants/accounting/permissions.py` — `accounting.read`,
  `accounting.post`.

**Savings:**
- `models.py` — four tables.
- `permissions.py`, `blueprint.py`, `forms.py`, `routes.py`.
- Services: `product_service`, `account_service`,
  `transaction_service`, `maker_checker_service`, `interest_service`,
  `passbook_service`.
- Templates: `products/{list,form,detail}.html`,
  `accounts/{list,form,detail,deposit,withdraw}.html`,
  `accounts_list.html`, `passbook.html`.
- CLI: `flask savings accrue`, `flask savings post`.
- `account_service.settle_and_close()` implements ADR-0024 §D11.

**Shares:**
- `models.py` — five tables.
- `permissions.py` — six permissions.
- `blueprint.py`, `forms.py`, `routes.py`.
- Services: `product_service`, `account_service`,
  `transaction_service`, `dividend_service`, `certificate_service`,
  `statement_service`.
- Templates: `products/{list,form}.html`,
  `accounts/{list,detail}.html`, `buy.html`, `redeem.html`,
  `transfer.html`, `register.html`,
  `dividends/{list,new,detail}.html`, `certificate.html`,
  `statement.html`.
- Routes: 17.

**Cash:**
- `models.py` — `CashSession`, `CashMovement`.
- `permissions.py`, `blueprint.py`, `forms.py`, `routes.py`.
- Services: `movement_service`, `session_service`.
- Templates: `sessions.html`, `session_detail.html`,
  `session_open.html`, `movements.html`, `denominations.html`.
- Routes: 7.

**Loans (Phase 4 Parts 1–8):**
- `app/tenants/loans/models.py` — `LoanProduct`,
  `LoanProductRate`, `LoanProductFee`, `LoanApplication`,
  `LoanGuarantor`, `Loan`, `LoanSchedule`, `LoanTransaction`,
  `LoanProvision`.
- `app/tenants/loans/permissions.py` — `loans.read`, `loans.apply`,
  `loans.review`, `loans.approve`, `loans.approve.large`,
  `loans.reject`, `loans.repay`, `loans.product.manage`,
  `loans.disburse`, `loans.writeoff`, `loans.provision.run`,
  `loans.restructure`.
- `app/tenants/loans/blueprint.py`, `forms.py`, `routes.py`.
- Services:
  - `product_service` — CRUD (Part 1)
  - `schedule_service` — `build_schedule` (Part 1; largest-remainder
    allocation, flat + declining, four frequencies)
  - `application_service` — create, submit, withdraw, review,
    approve, reject, revise transitions (Parts 2–3)
  - `guarantor_service` — add, remove, accept, decline (Part 2)
  - `approval_service` — tier decision, self-approval refusal,
    rejection-code validation (Part 3)
  - `loan_service` — `create_from_application`, `disburse`,
    `close`, `write_off`, `suspend`, `resume`, `assert_repayable`
    (Parts 4, 8)
  - `allocation` — pure `allocate()` function (Part 5, ADR-0033 §D8)
  - `repayment_service` — `post()` per ADR-0033 (Part 5)
  - `accrual_service` — daily interest accrual, month-end posting,
    inline GL (Part 6, ADR-0031 §D7, ADR-0037 §D3)
  - `aging` — `compute_dpd`, `compute_overdue_amount`,
    `aging_bucket`, `recompute_and_apply` (Part 7)
  - `penalty_service` — daily penalty accrual, non-compounding,
    grace, cap, month-end posting (Part 7, ADR-0034)
  - `provision_service` — `compute_required`, `run_provision`,
    aggregate GL delta (Part 8, ADR-0035)
  - Empty stubs (0 lines, pre-existing): `amortization_service.py`,
    `appraisal_service.py`, `collateral_service.py`,
    `disbursement_service.py`, `restructuring_service.py`.
    Housekeeping candidates — see §5.
- Templates:
  - `products/{list,form,detail}.html`
  - `applications/{list,form,detail,review,reject,_guarantors}.html`
  - `{list,detail,schedule,disburse,repay,writeoff,statement,arrears}.html`
  - `apply.html`, `appraisal.html`, `approval.html`,
    `collateral.html`, `form.html`, `guarantors.html`
  - `reports/aging.html` (Part 8)
- Tests under `app/tenants/loans/tests/`: `test_amortization.py`,
  `test_ifrs9.py`, `test_loan_lifecycle.py`, `test_penalty.py`,
  `test_repayment_allocation.py`.

**Reports (Phase 5 Part 1):**
- `app/tenants/reports/` — read-only module; no models.
- `blueprint.py`, `routes.py`, `forms.py`, `permissions.py`,
  `classification.py` (`CASH_ACCOUNTS`, `CASH_FLOW_CATEGORY`,
  `CASH_FLOW_LABELS`, `INCOME_STATEMENT_SECTIONS`,
  `BALANCE_SHEET_SECTIONS`; `ReportError`).
- Services: `period.py` (`ReportPeriod`, `prior_period`,
  `prior_fiscal_year_end`), `income_statement_service.py`,
  `balance_sheet_service.py`, `cash_flow_service.py`.
- Routes at `/reports/`, `/reports/income-statement`,
  `/reports/balance-sheet`, `/reports/cash-flow` — each with
  `?format=csv`.
- Templates: `index.html`, `income_statement.html`,
  `balance_sheet.html`, `cash_flow.html`, `_period_picker.html`.
- Permissions: `report.view`, `report.export` (ADR-0041 §D9) —
  held by `tenant_admin`, `manager`, `accountant`, `auditor`.
- No CLI commands; no new tables (reads `journal_lines` and
  `gl_accounts`).

**Provisioning:**
- `_seed_default_savings_products()` for new tenants.
- `DEFAULT_GL_ACCOUNTS` — 26 entries. Phase 4 Part 1 added
  `1090 Allowance for Loan Losses`, `2050 Member Loan Credits`,
  `5060 Loan Recoveries`, taking the chart from 23 to 26; see
  §2.3. Phase 5 Part 1's `0038_fix_gl_account_types` corrected
  three account types without changing the count.
- `_seed_default_shares_products()` for new tenants.
- `_seed_default_loan_products()` (Phase 4 Part 1) — four starter
  products (EMERG / BUSINESS / DEVELOP / AGRI) with per-product
  `approval_threshold` values (100k / 500k / 2M / 500k) calibrated
  so the demo exercises both §D1 tiers.

**Integrations (interfaces only):**
- `app/integrations/mobile_money/base.py` — `MobileMoneyProvider`.
- `app/integrations/id_verification/base.py` — `IDVerifier`.
- `app/integrations/bank_statements/base.py` —
  `BankStatementImporter`.
- No implementations. Each is an ABC with frozen dataclasses for
  its return types. Standard library only.

**CLI:**
- `flask demo-reset` — one command from a partial DB to a fully
  seeded demo tenant.
- `flask state` — reports tenant count, entity counts, GL chart
  size, bank accounts, member-to-account consistency, and
  trial-balance status.
- `flask seed-demo-sacco` — extended to seed 50 members, 50
  savings accounts, 50 share accounts, a dividend, a cash
  session, and 2 bank accounts, with consistency checks.
- `flask loans accrue --as-of --dry-run` (Phase 4 Part 6).
- `flask loans penalise --as-of --dry-run` (Phase 4 Part 7).
- `flask loans provision --as-of --dry-run` (Phase 4 Part 8).
- `flask demo-reset` reset helpers extended to wipe
  `loan_transactions`, `loan_provisions`, `loan_schedule`
  (singular), `loans` before `loan_applications` (loans FK is
  `RESTRICT`); `loans_group` registration moved after both
  commands.

**Core edits:**
- `app/core/tenancy/context.py` — snapshot contextvar, and
  `tenant_context` accepts `int | Tenant`.
- `app/core/security/rbac.py` — Phase 3 permission blocks
  (accounting, savings, transactions, shares, cash, dividends)
  plus `_PHASE4_LOANS_PERMISSIONS`.
- `app/core/models/base.py` — RLS listener reads `get_tenant_id()`;
  `_filter_by_tenant` skips for platform admin;
  `_stamp_tenant_id` uses per-object `__dict__` check;
  `_apply_rls_before_cursor_execute` now also issues
  `SET LOCAL app.enc_key` (Phase 4 Part 8 hardening — fixes a
  latent crypto bug where `crypto.py`'s
  `current_setting('app.enc_key')` was never populated).
- `app/core/templates/layouts/base.html` — sidebar sections for
  Savings, Shares, Cash, Loans, Accounting; flash block.
  Loans section gained `Accounts` and `Aging report` entries
  (Part 8).
- `app/__init__.py` — registers the blueprints;
  `config_class.validate()` call after `config_from_object`;
  `run_startup_checks(app)` after `db.init_app`;
  `_load_user` compares `session["_tv"]` to `user.token_version`.
- `app/conftest.py` — central wipe, `http_client` fixture, loan
  tables in `TENANT_TABLES` and `_WIPE_ORDER` (including
  `loan_provisions`, Phase 4 Part 8).
- `app/core/security/audit.py` — `AUDITED_TABLES` extended with
  the loan tables and `loan_provisions`.
- `app/core/security/session_guard.py` — NEW (Phase 4 hardening).
  `invalidate_all_sessions_for_user(user_id)`.
- `app/core/security/startup_checks.py` — NEW (Phase 4
  hardening). `run_startup_checks(app)` — Postgres role check
  (fail in staging/prod on superuser or BYPASSRLS), pgcrypto
  check, default credential warning, Redis posture warning,
  DEBUG warning.
- `app/config.py` — `validate()` classmethods on all four
  environment classes; fail-closed on dev-default secrets in
  staging/prod, `memory://` rate limiting, empty `TRUSTED_HOSTS`,
  non-HTTPS scheme, insecure session cookie, disabled CSRF,
  `MAIL_USE_TLS` and `MAIL_USE_SSL` both true, `sacco_dev` URI
  in prod.
- `app/tenants/identity/routes.py` — `@limiter.limit` on
  `login`, `two_factor`, `two_factor_recovery`, `reset_password`,
  `two_factor_enroll`; `invalidate_all_sessions_for_user` called
  from `profile` and `reset_password`; `session["_tv"]` snapshot
  set on four login-success paths.
- `wsgi.py` — rewritten: fail-closed `FLASK_ENV` check before
  importing app; memoized `get_app()`; `atexit` pool disposal.
  `--preload` documented as incompatible with the pool model.
- `app/core/security/rbac.py` — `platform_admin` does not hold
  `*.read`; `*.read` no longer matches `platform.*`, `plans.*`,
  or `billing.*`.

### 2.5 Tests

| File | Count | Module |
|---|---|---|
| `tests/unit/test_gl_posting.py` | 35 | GL |
| `tests/unit/test_maker_checker_service.py` | 14 | savings |
| `tests/unit/test_savings_product_service.py` | 22 | savings |
| `tests/unit/test_savings_account_service.py` | 16 | savings |
| `tests/unit/test_savings_transaction_service.py` | 12 | savings |
| `tests/unit/test_interest_service.py` | 22 | savings |
| `tests/unit/test_shares_product_service.py` | 21 | shares |
| `tests/unit/test_dividend_allocation.py` | 22 | shares |
| `tests/unit/test_variance_arithmetic.py` | 30 | cash |
| `tests/integration/test_gl_entries.py` | 14 | GL |
| `tests/integration/test_trial_balance.py` | 11 | GL |
| `tests/integration/test_savings_products.py` | 18 | savings |
| `tests/integration/test_savings_accounts.py` | 15 | savings |
| `tests/integration/test_savings_transactions.py` | 21 | savings |
| `tests/integration/test_interest_posting.py` | 13 | savings |
| `tests/integration/test_passbook.py` | 6 | savings |
| `tests/integration/test_shares_products_accounts.py` | 14 | shares |
| `tests/integration/test_shares_transactions.py` | 19 | shares |
| `tests/integration/test_shares_http.py` | 9 | shares |
| `tests/integration/test_dividend_service.py` | 13 | shares |
| `tests/integration/test_dividend_http.py` | 5 | shares |
| `tests/integration/test_certificate_service.py` | 13 | shares |
| `tests/integration/test_certificate_http.py` | 5 | shares |
| `tests/integration/test_share_statement.py` | 7 | shares |
| `tests/integration/test_cash_session.py` | 17 | cash |
| `tests/integration/test_cash_http.py` | 8 | cash |
| `tests/architecture/test_schema_matches_migrations.py` | 2 | all |
| `tests/integration/test_ui_smoke.py` | 9 | UI |
| `tests/integration/test_role_smoke.py` | 82+ | RBAC |
| `tests/architecture/test_integrations_importable.py` | 5 | integrations |
| `tests/integration/test_platform_ui_smoke.py` | 27 + 1 skip | platform console |
| `tests/integration/test_tenant_domains.py` | 4 | tenant_domains |
| `tests/unit/test_loan_product_service.py` | 17 | loans |
| `tests/integration/test_loan_products.py` | 8 | loans |
| `tests/integration/test_loan_product_gl.py` | 5 | loans |
| `tests/unit/test_application_service.py` | 16 | loans |
| `tests/unit/test_guarantor_service.py` | 11 | loans |
| `tests/integration/test_loan_applications.py` | 11 | loans |
| `tests/integration/test_loan_guarantors.py` | 5 | loans |
| `tests/unit/test_approval_service.py` | 25 | loans |
| `tests/integration/test_loan_approval.py` | 9 | loans |
| `tests/integration/test_loan_accounts.py` | 5 | loans |
| `tests/unit/test_loan_allocation.py` | 10 | loans |
| `tests/integration/test_loan_repayments.py` | 8 | loans |
| `tests/unit/test_loan_accrual.py` | 19 | loans |
| `tests/integration/test_loan_accrual.py` | 12 | loans |
| `tests/integration/test_loan_lifecycle.py` | 5 | loans |
| `tests/unit/test_aging.py` | 23 | loans |
| `tests/unit/test_loan_penalty.py` | 7 | loans |
| `tests/integration/test_loan_penalty.py` | 12 | loans |
| `tests/unit/test_provisioning.py` | 16 | loans |
| `tests/integration/test_loan_provision.py` | 7 | loans |
| `tests/integration/test_loan_suspension.py` | 7 | loans |
| `tests/integration/test_loan_aging_report.py` | 3 | loans |
| `tests/architecture/test_config_guards.py` | 10 | hardening |
| `tests/unit/test_reports_classification.py` | 5 | reports |
| `tests/unit/test_report_period.py` | 14 | reports |
| `tests/unit/test_income_statement_service.py` | 6 | reports |
| `tests/unit/test_balance_sheet_service.py` | 6 | reports |
| `tests/unit/test_cash_flow_service.py` | 8 | reports |
| `tests/integration/test_reports_http.py` | 3 | reports |
| `tests/integration/test_reports_income_statement.py` | 4 | reports |
| `tests/integration/test_reports_balance_sheet.py` | 3 | reports |
| `tests/integration/test_reports_balance.py` | 2 | reports |
| `tests/integration/test_reports_cash_flow.py` | 3 | reports |

**Total suite: 1424 passed, 1 skipped.**

The table itemises `tests/` files only. `app/**/tests/` files —
including `app/tenants/loans/tests/` (`test_amortization.py`,
`test_ifrs9.py`, `test_loan_lifecycle.py`, `test_penalty.py`,
`test_repayment_allocation.py`), plus the health, platform-tenants,
and identity test modules — are covered by the total but not
itemised here. Some counts (e.g. `test_role_smoke.py`) grew
during Phase 4 as new routes were added to the role matrix.

The one skip is a documented empty parametrize in
`test_platform_ui_smoke.py::test_platform_post_commits` — a
placeholder for a future UI test that has no cases to exercise
yet.

### 2.6 Post-close hardening

**Phase 3 post-close (2026-10-16 to 2026-10-17).** After Phase 3
closed, a browser walkthrough and a platform-admin session
surfaced a series of defects. The ones worth remembering:

- `migrations/versions/0024_audit_log_no_rls.py` — dropped RLS on
  `audit_log`. The hash chain is global; RLS is a per-tenant
  boundary; the two were structurally at odds.
- `app/tenants/identity/services/auth_service.py` — two-step user
  lookup: tenant-scoped row first, null-tenant platform admin
  second. The previous `or_` form raised `MultipleResultsFound`
  when a tenant user shared a name with a platform admin.
- `app/core/models/base.py` — `_filter_by_tenant` skips when the
  current context is a platform admin. `_stamp_tenant_id` uses a
  per-object `__dict__` check so explicitly-set `tenant_id=None`
  is preserved (distinguishing "no tenant" from "not set").
- `app/core/security/audit.py` — audit-row tenant attribution
  reads the audited object first, contextvar second.
  `after_rollback` and `after_soft_rollback` clear the cached
  chain head.
- `app/core/security/rbac.py` — `platform_admin` loses `*.read`;
  `*.read` no longer matches `platform.*`, `plans.*`, or
  `billing.*`.
- `app/core/templates/layouts/base.html` — platform-specific
  sidebar; header identity distinguishes platform sessions.
- `app/tenants/identity/routes.py` — 2FA routes load the user
  with `include_all_tenants=True`.
- `app/cli.py` — `flask seed-platform` creates `platadmin`;
  `flask seed-demo-sacco` resets staff passwords on every run and
  seeds a default share product for new tenants.
- `app/conftest.py` — `audit_log` out of `TENANT_TABLES` and
  `NULLABLE_TENANT_TABLES`; `audit_log` in `_WIPE_ORDER`.
- `tests/security/test_audit_hash_chain.py` —
  `test_audit_chain_hashes_link` no longer reads the entire
  global chain. It snapshots the current chain head, runs its
  own audited writes, then verifies (a) the link from the head
  into the first new row and (b) every link within the new
  segment.

The full narrative of the audit-chain debugging session is in
`docs/24_phase3_closure.md` §17. Two things worth calling out
here: the chain test now reads only its own segment (Phase 3
close fix), and the `_purge_planted_audit_rows` autouse fixture
in `tests/integration/test_audit_viewer.py` remains as
belt-and-braces against a future `_WIPE_ORDER` change.

**Phase 4 post-close hardening (2026-10-19).** After Phase 4
Parts 1–8 landed, a review of the security posture surfaced five
gaps. All five were closed in a hardening pass that added no new
features but made existing controls provable. None of them
regressed the feature work.

- **Fail-closed config guards.** `app/config.py` gained a
  `validate()` classmethod on `BaseConfig`, overridden by
  `StagingConfig` and `ProdConfig`. `create_app()` calls
  `config_class.validate()` immediately after
  `app.config.from_object(config_class)` — a `RuntimeError`
  aborts startup. Guards: dev-default secrets in staging/prod,
  `memory://` rate limiting, empty `TRUSTED_HOSTS`, non-HTTPS
  scheme, insecure session cookie, disabled CSRF, `MAIL_USE_TLS`
  and `MAIL_USE_SSL` both true, `sacco_dev` URI in prod.
  `tests/architecture/test_config_guards.py` (10 tests, one per
  guard plus a happy-path).

- **Session invalidation on password change.**
  `app/core/security/session_guard.py` new module.
  `_load_user` in `create_app()` compares `session["_tv"]` to
  `user.token_version`. Login snapshots the version on four
  success paths (`login`, `two_factor`, `two_factor_enroll`,
  `two_factor_recovery`). Password change bumps the version via
  `invalidate_all_sessions_for_user` — kills every other session
  on the next request. **This is the specific gap that deleting
  `user_sessions` rows cannot close, because Flask-Login reads
  the user from the cookie, not from `user_sessions`.** The JWT
  path bumps the version through `revoke_all` (unchanged).

- **`SET LOCAL app.enc_key` on every connection.**
  `app/core/models/base.py::_apply_rls_before_cursor_execute`
  now issues `SET LOCAL app.enc_key` alongside the two existing
  GUCs. This fixes a latent bug: `crypto.py`'s `encrypt_sql` /
  `decrypt_sql` reference `current_setting('app.enc_key')`, but
  nothing was setting it. Every `_encrypt_value` call would have
  raised `unrecognized configuration parameter "app.enc_key"` —
  meaning PII encryption has either never run for these paths or
  has run outside the reviewed code. `ENCRYPTION_KEY` is
  config-sourced (never user input); the interpolation is safe.

- **`KNOWN_SOURCE_KINDS` in `gl_service.py`.**
  `GLService.post()` rejects unknown `source_kind` with
  `GLError("unknown_source_kind")`. Reversals
  (`<kind>.reversal`) are accepted automatically. The `test.*`
  (dot) namespace is reserved for `test_gl_entries.py`;
  `test_something` (underscore) is still rejected — the typo
  case the guard exists to catch.

- **Rate limits on 2FA verification routes.**
  `@limiter.limit("5/minute", methods=["POST"])` on `two_factor`
  and `two_factor_recovery`. Previously only `login`,
  `forgot_password`, `reset_password` were rate-limited. TOTP
  brute force from a stolen session was feasible in six-digit
  windows without this.

- **`wsgi.py` rewritten.** Fail-closed `FLASK_ENV` check before
  importing the app; memoized `get_app()`; `atexit` pool
  disposal. `--preload` documented as incompatible with the pool
  model (each worker must build its own SQLAlchemy pool).

- **Startup security checks.** `app/core/security/startup_checks.py`
  new module. `run_startup_checks(app)` in `create_app()` after
  `db.init_app(app)`. **Fail** (staging/prod): Postgres user is
  `rolsuper` or `rolbypassrls` — RLS is decorative. **Warn**:
  `sacco:sacco` default credential; Redis localhost in prod;
  `DEBUG=True` in prod; `pgcrypto` extension missing. One INFO
  line summarises the posture per process — grep
  `security posture` on container logs.

- **`test_gl_entries.py` updated for the new guard.** The
  existing GL tests used `"test.savings.deposit"`, `"test.x"`,
  etc. as sentinels; the guard rejected them. Rather than weaken
  the guard, the reserved `test.*` prefix was accepted. Two GL
  tests (`test_post_unknown_code_rejected`,
  `test_post_unbalanced_rejected`) also pass through the source
  guard cleanly now, hitting `unknown_account_code` and
  `unbalanced_entry` as their names imply.

### 2.7 Phase 4 pre-work

A reservation pass landed before Phase 4 Part 1 so the loans
module and the Phase 5 bank integration do not require
migrations on tables with live rows. See
`docs/29_phase4_scope_amendments.md` for the scope record.

**Migrations:**

- `0025_tenant_columns` — reserves `country_code`,
  `entity_type`, `parent_tenant_id` on `tenants` (ADR-0038).
  No code reads them; the schema-drift test confirms the model
  matches.
- `0026_bank_accounts` — reserves the `bank_accounts` table
  (ADR-0039). Schema only; services land in Phase 5.
- `0027_backfill_bank_gl` — adds `1050 Bank - In Transit` and
  `5051 Bank Charges` to the GL chart and backfills existing
  tenants.

**Interfaces:**

- `app/integrations/mobile_money/base.py` — `MobileMoneyProvider`
  (Phase 7).
- `app/integrations/id_verification/base.py` — `IDVerifier`
  (Phase 8).
- `app/integrations/bank_statements/base.py` —
  `BankStatementImporter` (Phase 5).

**CLI:**

- `flask demo-reset` (default `--tenant demo`, `--members 50`).
- `flask state`.
- `flask seed-demo-sacco` extended with bank accounts and
  consistency verification.

**Docs:**

- `docs/29_phase4_scope_amendments.md`.
- `docs/adr/0038-tenant-hierarchy-and-multicountry.md`.
- `docs/adr/0039-bank-accounts-and-integration-interfaces.md`.

### 2.8 Phase 5 Part 1 delivery notes

Phase 5 Part 1 shipped the three financial statements and surfaced
three Phase 4 seed bugs. Tagged `v0.15.1-phase5-part1`
(2026-10-19). 54 Part 1 tests, all green.

**Migrations:**

- `0038_fix_gl_account_types` — the Phase 4 seed-bug fix. Three
  `gl_accounts` rows had wrong `type` values:
  `1090 ASSET` (uppercase, should be `asset`), `2050 LIABILITY`
  (same case bug), and `5060 EXPENSE` (both wrong case and wrong
  semantic type — Loan Recoveries is `income` per ADR-0037 §D10).
  The `5060` bug meant the income statement's `ga.type IN
  ('income', 'expense')` filter silently excluded 5060 activity;
  the bug was invisible in Phase 4 because no test posted 5060
  activity.

**Module:** `app/tenants/reports/` — read-only; no models. See
§2.4 for the file tree.

**Exit criteria met:** three of Phase 5's seven (see §1.3).

**Points worth recording:**

- **The "Current Period Net Income" line on the balance sheet.**
  ADR-0041 §D4 describes it as fiscal-year-to-date. Part 1 ships
  before period close (Part 4), so no tenant has close history and
  all-time IS activity is the only formula that balances. For
  tenants that close annually, all-time IS equals current-FY IS
  (close zeroes prior years), so both formulas agree. The label
  stays per the ADR; a future amendment may rename it "Unclosed
  Net Income".

- **`prior_period` calendar-month detection.** For a
  calendar-month input (start on day 1, end on the last day of
  the same month), returns the prior calendar month. For
  quarters, half-years, and full years, returns a same-length
  prior period. `_is_full_calendar_month` requires start and end
  to be *in the same month* — the previous version only checked
  the day values, which incorrectly matched quarters and years.

- **`prior_fiscal_year_end(as_of, fiscal_year_start_month)`**
  returns the last day of the fiscal year *preceding the one
  that contains `as_of`*. For `as_of` = 2026-10-19 with July FY
  start, the answer is 2026-06-30 (last day of FY2025-26), not
  2025-06-30. The naming is subtle; the docstring carries worked
  examples.

- **Balance sheet guard.** Every non-IS chart account must be in
  exactly one `BALANCE_SHEET_SECTIONS` line. A new account that
  lands without a section raises
  `ReportError("unclassified_account")` at render time, naming
  the missing code. This is why the `1090`/`2050`/`5060` drift
  was caught — the balance sheet is the first place all chart
  accounts are touched.

- **Cash flow classification.** Direct method per ADR-0041 §D5.
  Source kinds map to operating / investing / financing via
  `CASH_FLOW_CATEGORY`. `loans.interest`, `loans.penalty`, and
  share dividend *declarations* do not touch cash accounts —
  they accrue to 1110 / 2010 — so they do not appear in the
  statement. The statement reflects only entries that actually
  touch accounts 1000, 1010, 1020, or 1050.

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
  `CASH_FLOW_CATEGORY` in the same commit.

- **`tenant_context` requires the `Tenant` model, not the id.**
  The disk implementation reads `tenant.__dict__["id"]`; passing
  an int raises `AttributeError: 'int' object has no attribute
  '__dict__'`. Tests that need RLS scope fetch the model via
  `db.session.get(Tenant, id)` before entering the context.
  (This contradicts `phase3_state.md` §4.4's "accepts `int |
  Tenant`" line, which is currently aspirational — the disk
  implementation is `Tenant`-only.)

---

## 3. What comes next

### 3.1 Phase 4 — Loans (complete)

Phase 4 is closed. The working plan is `docs/28_phase4_plan.md`
as amended by `docs/29_phase4_scope_amendments.md`; the ADRs are
`docs/adr/0031`–`0040`, accepted. The closure narrative is
`docs/phase4_complete.md`.

All eight parts delivered:

| Part | Focus | Status |
|---|---|---|
| 1 | Schema + loan products | Complete |
| 2 | Loan applications + guarantors | Complete |
| 3 | Approval workflow | Complete |
| 4 | Loan accounts + disbursement | Complete |
| 5 | Repayment posting + allocation | Complete |
| 6 | Interest accrual | Complete |
| 7 | Arrears + penalties | Complete |
| 8 | Provisioning + suspension | Complete |

Plus the post-close hardening pass (§2.6). No new migration is
expected before Phase 5.

### 3.2 Phase 5 — Financial statements + bank reconciliation (in progress)

Part 1 complete; Parts 2–5 next. The plan is
`docs/30_phase5_plan.md`; the five ADRs are `docs/adr/0041-*.md`
through `docs/adr/0045-*.md`. All six Phase 4-to-5 open
decisions are settled:

| Decision | ADR | Part |
|---|---|---|
| Financial statement formats | ADR-0041 | Part 1 ✅ |
| Bank reconciliation workflow | ADR-0042 | Part 2 |
| Manual journal entries policy | ADR-0043 | Part 3 |
| Period close / fiscal year | ADR-0044 | Part 4 |
| Per-bank-account GL codes | ADR-0045 | Part 5 |
| Report permission activation | ADR-0041 §D9 | Part 1 ✅ |

**Part 2 next.** Migration `0039_bank_reconciliation` (renumbered
from the ADR-0042 draft's `0038` because `0038_fix_gl_account_types`
claimed the slot in Part 1). Three tables with strict RLS:
`bank_statement_imports`, `bank_statement_lines`,
`bank_reconciliations`. Generic CSV importer implementing the
Phase 4 `BankStatementImporter` ABC, balance-continuity
validation at import (ADR-0042 §D2), auto-match by amount + date
window, manual match / unmatch / void, finalize with
`bank_accounts.current_balance` cache update, reconciliation
report. `bank.read` and `bank.reconcile` permissions. Single-
account tenant (the seeded `1010`); multi-account capability is
Part 5's exit criterion.

Phase 4's lesson applies: the ADRs are written before the
migration. The five Phase 5 ADRs are on disk as Proposed status;
they promote to Accepted as their parts land.

### 3.3 Parts of Phase 3 — all complete

| Part | Focus | Status |
|---|---|---|
| 1 | Schema + GL core | Complete |
| 2 | Savings products + accounts | Complete |
| 3 | Savings transactions | Complete |
| 4 | Interest accrual | Complete |
| 5 | Shares | Complete |
| 6a | Dividend declaration and allocation | Complete |
| 6b | Share certificates | Complete |
| 7 | Teller cash | Complete |
| 8 | GL viewer + trial balance | Complete |
| 9 | Passbook + statements | Complete |
| 10 | Closing sweep | Complete |

---

## 4. Conventions

### 4.1 In `docs/18_blueprint_conventions.md` §20–§29

- §20 Migration revision ID length (`<NNNN>_<short_slug>`).
- §21 Services use `get_tenant_id()`, not `g.tenant`.
- §22 Test against reality, not the spec.
- §23 Column width vs. value length.
- §24 Test cleanup for RLS-protected tables.
- §25 Migrations that seed across tenants.
- §26 Migration columns must match the model.
- §27 Source-kind validation is a boundary, not a test detail
  (Phase 4 Part 8 hardening).
- §28 Fail-closed config: guards must be enforced at startup,
  not documented (Phase 4 hardening).
- §29 Flask-Login session invalidation requires a version
  snapshot in the session, not just a DB delete (Phase 4
  hardening).

### 4.2 Migration discipline

Linear, single head. Every `upgrade()` has a matching `downgrade()`.
The test DB is built by `db.create_all()`; migrations are not run
against it. Migrations that write to an RLS-enabled table disable
RLS for the write and re-enable after (pattern in
`0021_cash_gl_accounts`).

### 4.3 GL posting rules

As in `docs/24_phase3_closure.md` §4. `DEFAULT_GL_ACCOUNTS` is the
source of truth. New money movements must be added to
`KNOWN_SOURCE_KINDS` in `gl_service.py` before the first posting —
otherwise `post()` raises `GLError("unknown_source_kind")`.

### 4.4 Context and RLS invariants

- `get_tenant_id()` reads the `_tenant_id` snapshot contextvar.
- Anything that sets `_tenant` must also set `_tenant_id`.
- `tenant_context` accepts `int | Tenant` (Phase 3 Part 10).
- `get_tenant_id()` catches only `DetachedInstanceError`.
- `app/core/models/base.py::_apply_rls_before_cursor_execute`
  issues `SET LOCAL` for `app.current_tenant`,
  `app.is_platform_admin`, **and** `app.enc_key` on every
  statement. The three are set together; any new GUC follows
  the same pattern.
- `app.enc_key` is read from `current_app.config["ENCRYPTION_KEY"]`,
  escaped for single quotes, and never derived from user input.

### 4.5 Permission checks

`has_permission(user, permission)` is the single API. Wildcards
supported. Jinja helper: `has_perm('...')`.

### 4.6 Test writing

- **HTTP tests log in via POST** to `/auth/login` with the tenant
  Host header. The `http_client` fixture does this.
- **`tenant` fixture returns a dict.** A per-file `tenant_model`
  fixture reloads and expunges.
- **Factory fixtures must be get-or-create.** Unique constraints
  on `(tenant_id, username)` and `(tenant_id, code)` mean a
  create-only fixture collides with a leftover row.
- **Fixtures whose return value crosses a context boundary
  return primitives, not ORM objects.** `commit()` expires;
  `expunge` detaches; attribute access on a detached instance
  raises `DetachedInstanceError`.
- **The central wipe in `conftest.py` handles cleanup.** Per-file
  wipes have been removed. A file that needs a narrower wipe
  documents why in a comment.
- **Services that write money tables call `GLService.post()` in
  the same transaction.** Tests assert a balanced journal entry
  exists.
- **UI smoke tests are the guard against a route that flushes
  without committing.** `tests/integration/test_ui_smoke.py` POSTs
  a valid form, follows the redirect, and asserts the resource is
  in the database. This is the test class that catches the "service
  flushes, route forgets to commit, request discards the work"
  bug: the response redirects successfully, the follow-up GET
  404s, and nothing was written.
- **Role boundaries are tested at the HTTP layer.**
  `tests/integration/test_role_smoke.py` is a parametrized matrix
  of (role, path, expected_status). A change to `rbac.py` without
  a corresponding matrix update will fail the suite.
- **An `after_request` hook that commits every 2xx/3xx response
  was tried and rejected.** It expired every ORM object in the
  session, which caused `ObjectDeletedError` on the next request
  in tests where the app context spans requests. Routes commit
  their own transactions; the smoke tests are the safety net for
  the ones that don't.
- **A test file whose scope is "the composed page" belongs next
  to the module it exercises.** `test_ui_smoke.py` and
  `test_role_smoke.py` live under `tests/integration/` and do
  not extend any module's fixtures beyond the shared conftest.
- **Cross-tenant reads need explicit RLS bypass.** The ORM's
  `include_all_tenants=True` skips the SQLAlchemy filter but not
  the Postgres policy. To read across tenants, the read must run
  on a connection whose `app.is_platform_admin` GUC is set to
  `'true'` — either via the `before_cursor_execute` listener
  (preferred) or an explicit `SET LOCAL` inside an open
  transaction. Raw connections need an explicit `BEGIN`; psycopg3
  on a pooled connection is in autocommit mode and `SET LOCAL` is
  a no-op.
- **Attribution comes from the object, not the context.** When
  writing a row that records "who did this to what", read the
  entity's own fields. The request contextvar is a fallback, not
  a source of truth. The audit-log tenant bug and the
  tenant-stamping bug were both this pattern.
- **A table that carries a global invariant should not have RLS.**
  The hash chain is global; RLS is per-tenant. Every reader paid
  the cost of bridging the mismatch. Migration `0024` removed the
  policy and every reader became trivial. Candidate for the same
  treatment: `tenant_domains` (read by the resolver before any
  tenant context exists).
- **The `test.*` (dot) namespace in `KNOWN_SOURCE_KINDS` is
  reserved for `test_gl_entries.py`.** A production `source_kind`
  must never use it. `test_something` (underscore) is still
  rejected by `_validate_source_kind` — the typo case the guard
  exists to catch.
- **Diagnostic prints must be removed at the end of a fix.**
  Grep for `AUTH DEBUG`, `LOGIN DEBUG`, `AUDIT-FRESH`,
  `AUDIT-GENESIS`, `resolver.dev_fallback` before declaring a fix
  complete.
- **Fail-closed config guards are proven by tests, not by
  docstrings.** Every `validate()` rule in `config.py` has a
  matching test in `tests/architecture/test_config_guards.py`.
  A new guard lands with a new test in the same commit.

---

## 5. Known gaps

Deferred to later phases:

| Gap | Target phase |
|---|---|
| Consolidate ad-hoc doc-fixing scripts into `normalise_docs.py` + `new_adr.py` scaffolder | Phase 5+ |
| Dividend payment (moving `2010` to `1000`, setting `paid_at`) | Phase 5+ |
| Dividend reversal route (ADR-0029 §D8) | Phase 5+ |
| Per-product dividend rates | Only if a real tenant requires |
| `share_certificates` table with per-print serial | Only if a regulator requires |
| Next-of-kin and beneficiary import in `ImportService` | Phase 5+ |
| Server-side checksum recomputation for documents | Phase 9 |
| Celery-based document deletion | Phase 7 |
| Celery-based bulk import | Phase 7 |
| Celery Beat wiring for savings interest accrual | Phase 7 |
| Celery Beat wiring for the three loan CLI jobs | Phase 7 |
| Statement generation audit row (delivered best-effort; full path) | Phase 9 |
| Server-side PDF pipeline | Phase 9 (deferred from Phase 5 per ADR-0041 §D1) |
| Fuzzy name matching (trigram) | Phase 5 |
| NIRA production call | Phase 8 |
| Migration/model drift check in CI (test delivered; CI step) | Phase 5 or 11 |
| Migration/model drift check extended to CHECK / UNIQUE / FK-action (currently column existence only) | Phase 5 or 11 |
| CI wiring for `ruff check app tests` and `ruff format --check app tests` in `.github/workflows/ci.yml` | Phase 5 |
| Extend `check_docs.py` mojibake scan to `docs/*.md` (currently `docs/adr/*.md` only) | Phase 5+ |
| `datetime.utcnow()` warnings in SQLAlchemy internals | Upstream release |
| Savings and shares transactions do not write `cash_movements` | Phase 7 |
| `22_expanded_repository_tree.md` CP1251 mojibake (box-drawing, checkmark, emoji) | Phase 5+ |
| `loans.credit_withdrawal`, `loans.credit_transfer` — kinds in `KNOWN_SOURCE_KINDS`; no service function (ADR-0037 §D6) | Phase 5+ if a tenant requires |
| `loans.recovery` — kind in `KNOWN_SOURCE_KINDS`; no service (ADR-0035 §D8) | Phase 5+ if recoveries become common |
| `TenantConfig.settings.loan_provision_rates` admin UI — currently shell-editable | Phase 5 |
| Arrears report sorted by DPD descending (ADR-0034 §D11) | Phase 5 |
| `loan_provisions` admin view | Phase 5 |
| Five empty service stubs — `amortization_service.py`, `appraisal_service.py`, `collateral_service.py`, `disbursement_service.py`, `restructuring_service.py` (all 0 lines, pre-existing) | Phase 5 housekeeping (delete or fill) |
| `penalty_rate_per_day` name vs. semantics mismatch (monthly percentage in a "per day" column) | Future migration |
| `resume()` shifts schedule due dates — multiple suspensions accumulate shifts; historical reconstruction requires audit log | Accepted by design (ADR-0036 §D10) |
| `_load_rates` silently falls back to defaults if `TenantConfig.settings` shape changes | Phase 5 (verify `TenantConfig` shape) |
| `_post_interest_repayment` mock in Part 6's lifecycle tests (Parts 7+ swap to `repayment_service.post`) | Replace on next touch of Part 6 tests |
| Password history (last 5 disallowed) | Phase 6 |
| Maker-checker workflow gate for large loan transactions (permission exists; no workflow) | Phase 6 |
| Period close / fiscal year locks | Phase 6 |
| Live payments (MTN MoMo, Airtel Money) | Phase 7 |
| SMS / email notifications on loan events | Phase 7 |
| UMRA returns and regulatory reporting | Phase 9 |
| Member self-service loan portal | Phase 8 |
| Loan module Parts 9–10 (restructuring, statement) | Phase 4 deferred; no target phase set |
| `.env` git history check + Gmail app password revocation (operational, not code) | Immediate |

---

## 6. How to resume

### Step 1 — Verify disk state

    cd D:\Dev_Apps\sacco_mis
    .\.venv\Scripts\Activate.ps1

    $env:FLASK_ENV = "dev"
    $env:FLASK_APP = "app:create_app"

    flask db heads          # expect: 0038_fix_gl_account_types
    flask db current        # expect: 0038_fix_gl_account_types

    python -c "from app import create_app; create_app('dev'); print('APP OK')"

### Step 2 — Verify the test suite is green

    $env:FLASK_ENV = "test"
    $env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
    pytest -q               # expect: 1370 passed, 1 skipped

### Step 3 — Confirm ADRs and docs are on disk

    Get-ChildItem docs\adr\002*.md
    Get-ChildItem docs\adr\003*.md
    Get-ChildItem docs\adr\004*.md
    Test-Path docs\24_phase3_closure.md
    Test-Path docs\26_phase3_plan.md
    Test-Path docs\28_phase4_plan.md
    Test-Path docs\30_phase5_plan.md
    Test-Path docs\phase3_state.md
    Test-Path docs\phase4_complete.md

### Step 4 — Confirm the GL account count

    python -c "
    from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS
    codes = [c for c, _, _ in DEFAULT_GL_ACCOUNTS]
    print(len(codes),
          '4030' in codes, '5050' in codes,
          '1050' in codes, '5051' in codes,
          '1090' in codes, '2050' in codes, '5060' in codes)
    "

    Expected: `26 True True True True True True True` (26 accounts;
    4030/5050 from Phase 3, 1050/5051 from Phase 4 pre-work,
    1090/2050/5060 from Phase 4 Part 1). If you see 23,
    Phase 4 Part 1 has not been applied; if you see 26 but a
    `False` among 1090/2050/5060, the backfill in
    `0030_backfill_loan_gl` did not run.

### Step 5 — Resume the next milestone

Phase 5 Part 1 (financial statements) is complete and tagged
`v0.15.1-phase5-part1`. Phase 5 Part 2 (bank reconciliation) is
next: migration `0039_bank_reconciliation`, the
`app/tenants/bank/` module, generic CSV importer, matching, the
reconciliation report. See `docs/30_phase5_plan.md` §4 and §3.2
above.

Phase 4's lesson (§9) applies: the ADRs are written before the
migration, and the exit criterion determines when the schema
artifact lands.

---

## 7. The reference documents

| Document | Purpose |
|---|---|
| `docs/21_development_phases.md` | Full roadmap, all 12 phases |
| `docs/23_handoff.md` | Phase 4-to-Phase 5 handoff |
| `docs/24_phase2_closure.md` | Phase 2 closure |
| `docs/24_phase3_closure.md` | Phase 3 closure |
| `docs/25_phase2_plan.md` | Phase 2 working plan (superseded) |
| `docs/26_phase3_plan.md` | Phase 3 working plan |
| `docs/phase3_state.md` | This file |
| `docs/27_lender_edition_note.md` | Consideration note |
| `docs/04_functional_spec_sacco.md` | SACCO Edition functional spec |
| `docs/06_data_model.md` | Schema reference |
| `docs/14_runbook.md` | Dev environment runbook |
| `docs/18_blueprint_conventions.md` | Module and code conventions |
| `docs/adr/0024` through `0030` | Phase 3 decisions |
| `docs/28_phase4_plan.md` | Phase 4 working plan |
| `docs/29_phase4_scope_amendments.md` | Phase 4 and 5 scope amendments |
| `docs/phase4_complete.md` | Phase 4 closure narrative |
| `docs/adr/0031` through `0037` | Phase 4 decisions (accepted) |
| `docs/adr/0038` through `0039` | Tenant hierarchy and bank interface decisions |
| `docs/adr/0040` | RLS applies to tenant data, not global routing tables |
| `docs/30_phase5_plan.md` | Phase 5 working plan |
| `docs/adr/0041` through `0045` | Phase 5 decisions (Proposed; promote as parts land) |

---

## 8. What landed, in order

- **Phase 3 Part 1** — Schema + GL core.
- **Phase 3 Part 2** — Savings products and accounts.
- **Phase 3 Part 3** — Savings transactions.
- **Phase 3 Part 4** — Interest accrual.
- **Phase 3 Part 5** — Shares.
- **Phase 3 Part 6a** — Dividends (declaration and allocation).
- **Phase 3 Part 6b** — Share certificates.
- **Phase 3 Part 7** — Teller cash.
- **Phase 3 Part 8** — GL viewer + trial balance.
- **Phase 3 Part 9** — Passbook + statements.
- **Phase 3 Part 10** — Closing sweep.
- **Phase 3 post-close: UI and role smoke tests.** Following the
  close of Part 10, a browser walkthrough of the Phase 3 modules
  surfaced four UI defects. All four were fixed, and two test
  files were added: `test_ui_smoke.py` and `test_role_smoke.py`.
- **Phase 3 post-close: platform-admin, RLS, and audit-log
  hardening.** See §2.6. Migration `0024` dropped RLS on
  `audit_log`; RBAC narrowed `platform_admin`; auth lookup
  fixed for null-tenant platform staff.
- **Phase 3 post-close: audit-chain test-isolation fix.** The
  chain test now verifies its own segment rather than the whole
  table, and the audit-viewer tests clean up the rows they plant.
- **Phase 4 pre-work.** Three schema reservations (`0025`–`0027`),
  three integration interfaces under `app/integrations/`, a
  `flask demo-reset` command, a `flask state` command, and an
  extended `seed-demo-sacco` demo seed.
- **Phase 4 pre-conditions closed (2026-10-17).**
  `tenant_domains` RLS removed (migration `0028`, ADR-0040, 4
  tests); platform console reachable (`_TENANTLESS_BLUEPRINTS`
  fix in `app/__init__.py`, 27 tests in
  `test_platform_ui_smoke.py`); `audit_log` / `_WIPE_ORDER`
  contradiction resolved in favour of the code (comments-only
  change).
- **Phase 4 Part 1 — Loan products (2026-10-17).** Migrations
  `0029_loan_products` and `0030_backfill_loan_gl`; three new
  tables (`loan_products`, `loan_product_rates`,
  `loan_product_fees`) with RLS; `app/tenants/loans/` module with
  product CRUD routes and three templates; four starter products
  seeded in `provisioning._seed_default_loan_products`; the
  `_PHASE4_LOANS_PERMISSIONS` block in `rbac.py`.
- **Phase 4 Part 2 — Loan applications and guarantors
  (2026-10-18).** Migration `0031_loan_applications`;
  `loan_applications` + `loan_guarantors` tables with RLS;
  `application_service` (create, update, submit, withdraw,
  revise_from_withdrawn) with the state machine per ADR-0036 and
  snapshot-on-submit per ADR-0032 §D9; `guarantor_service` (add,
  remove, accept, decline); 11 new routes; four new templates.
  Test-harness fixes: `tests/conftest.py` explicit import list,
  `DELETE`-based central wipe.
- **Phase 4 Part 3 — Approval workflow (2026-10-18).** Migration
  `0032_loan_approval_threshold`; `approval_threshold` column on
  `loan_products` (default 500,000); `approval_service.py` (tier
  decision, self-approval refusal, rejection codes per ADR-0032
  §D4/§D5); extended `_VALID_TRANSITIONS` in `application_service`
  with submitted → under_review, submitted/under_review → approved,
  submitted/under_review → rejected, rejected → draft; three new
  routes (`/loans/applications/<id>/review`, `/approve`,
  `/reject`); templates `applications/review.html`,
  `applications/reject.html`.
- **Phase 4 Part 4 — Loan accounts and disbursement (2026-10-18).**
  Migrations `0033_loans` (three tables under RLS) and
  `0034_loans_hardening` (CHECK constraints, `UNIQUE (tenant_id,
  application_id)`, FK `ON DELETE SET NULL`, RLS policy fix —
  platform-admin branch + NULLIF guard). `loan_service`:
  `create_from_application`, `disburse`, `close`, `write_off`,
  `assert_repayable`. Six `/loans/accounts/*` routes. Two new
  templates (`disburse.html`); `writeoff.html` renamed to match
  the route.
- **Phase 4 Part 5 — Repayment posting (2026-10-19).**
  `allocation.allocate()` — pure function per ADR-0033 §D8.
  `repayment_service.post()` — row lock (§D9), pure allocation
  (§D8), schedule FIFO (§D10), transaction row (§D7), GL
  posting per amended §D5 (`CR 1110` for interest, not
  `CR 4000`), auto-close on zero balance (ADR-0036 §D4). New
  `/loans/accounts/<id>/repay` route and `repay.html` template;
  `loans.repay` permission in `_PHASE4_LOANS_PERMISSIONS` for
  `tenant_admin`, `manager`, `loan_officer`, `teller`. ADR-0033
  §D5 amended to move interest GL from `4000` to `1110`
  (accrual-basis).
- **Phase 4 Part 6 — Interest accrual (2026-10-19).**
  Migration `0035_loans_accrual` (`loans.last_accrued_date`,
  `loans.interest_accrued_unposted`, `ck_loan_transactions_kind
  += 'interest_accrual'`). `accrual_service` with pure
  `accrue_one()`; calendar-month accrual reconciling with
  `schedule_service` (ADR-0031 §D8); exclusive-start anchor so
  disbursement day itself accrues; month-end posting; inline GL
  `DR 1110 / CR 4000` per ADR-0037 §D3. `flask loans accrue
  --as-of --dry-run` CLI. `loans.interest` added to
  `KNOWN_SOURCE_KINDS`.
- **Phase 4 Part 7 — Arrears and penalties (2026-10-19).**
  Migration `0036_loans_penalty`. `aging.py` (`compute_dpd`,
  `compute_overdue_amount`, `aging_bucket`, `recompute_and_apply`
  — drives `active ↔ in_arrears` status flip per ADR-0034 §D2).
  `penalty_service.py` — daily accrual on the non-compounding
  base (principal + interest only, §D5), grace period (§D3),
  lifetime cap (§D7), month-end posting. Repayment GL change:
  penalty CR moves from 4020 to 1110 to pair with the accrual's
  DR 1110 (ADR-0037 §D4/§D5). `flask loans penalise --as-of
  --dry-run` CLI. `loans.penalty` added to `KNOWN_SOURCE_KINDS`.
- **Phase 4 Part 8 — Provisioning + suspension (2026-10-19).**
  Migration `0037_loans_provisioning` (`loan_provisions` table;
  `loans.status_reason`, `status_reason_code`,
  `status_changed_at`). `provision_service.py` with
  `compute_required`, `run_provision`, per-tenant rate override
  via `TenantConfig.settings.loan_provision_rates` (ADR-0035
  §D11), idempotent within a run date (§D12). `aging_bucket`
  reworked to ADR-0035 §D1 buckets (`'1'`..`'5'`).
  `loan_service.suspend()` / `resume()` with §D10 DPD freeze
  (schedule shift on resume); `write_off` accepts `suspended`;
  `status_reason*` fields recorded on every manual transition.
  Route `/loans/reports/aging` — read-only (ADR-0035 §D10).
  `flask loans provision --as-of --dry-run` CLI.
  `loans.provision` added to `KNOWN_SOURCE_KINDS`.
- **Phase 4 hardening pass (2026-10-19).** See §2.6. Five
  controls made provable: fail-closed config, Flask-Login
  session invalidation, `app.enc_key` on connection,
  `KNOWN_SOURCE_KINDS` at `GLService.post()`, rate limits on
  2FA verification routes. Plus `wsgi.py` rewrite and
  `startup_checks.py`.

- **Phase 5 Part 1 — Financial statements (2026-10-19).**
  Migration `0038_fix_gl_account_types` (Phase 4 seed-bug fix:
  `1090`, `2050`, `5060` types corrected; `5060`'s wrong
  `EXPENSE` type had silently excluded Loan Recoveries from the
  income statement). New `app/tenants/reports/` module —
  read-only, no models — with three statement services
  (income statement, balance sheet, cash flow), period
  arithmetic (`ReportPeriod`, `prior_period`,
  `prior_fiscal_year_end`), four routes
  (`/reports/`, `/reports/income-statement`,
  `/reports/balance-sheet`, `/reports/cash-flow`, each with
  `?format=csv`), five templates. `report.view` and
  `report.export` permissions (ADR-0041 §D9). 54 tests, all
  green.

Suite grew from 510 (end of Phase 2) to **1424 passed, 1
skipped** (end of Phase 5 Part 1). Migration head is
`0038_fix_gl_account_types`.

---

## 9. The one thing worth knowing above all else

**Phase 3 is the phase that reasons about accounting
correctness.** Every money movement posts a balanced journal entry,
in the same transaction as the member-visible change. If the
journal write fails, the movement rolls back. There is no window in
which the SACCO's books and the member's passbook disagree.

**Phase 4 extended that invariant to credit.** Every loan
movement — disbursement, repayment, interest accrual, penalty
accrual, provision delta, write-off — posts a balanced journal
entry inline. The specific Phase 4 invariant is **1110 nets to
zero for a fully-paid loan**: accrual debits 1110, repayment
credits 1110, and the difference is exactly zero. Both engines
must post to 1110 for this to hold; if one posts to 4000 (interest
income) instead, the trial balance stays correct but the 1110
balance drifts, and a subsequent accrual double-counts. This is
why Part 7 moved repayment's penalty leg from 4020 to 1110 —
composing with Part 6's accrual side — and why
`test_penalty_repayment_clears_1110_not_4020` exists.

**Phase 5 Part 1 extended the invariant to reporting.** The
three financial statements read from the same `journal_lines`
source. The reports module's classification constants —
`CASH_FLOW_CATEGORY`, `INCOME_STATEMENT_SECTIONS`,
`BALANCE_SHEET_SECTIONS` — are guard-enforced: a new source-kind
or chart account that is not classified raises `ReportError` at
render time, not silently disappears from the statement. The
drift that this catches is exactly the class of bug that
surfaced as `0038_fix_gl_account_types` — a `5060` account
seeded as `EXPENSE` instead of `income` had been invisible to
the income statement since Phase 4, caught only when Phase 5
Part 1's balance sheet guard touched every chart account.

The Phase 3 exit criteria remain as in §1.1. The Phase 4 exit
criteria are in §1.2. Phase 5 Part 1's three exit criteria are
in §1.3. All fourteen exit criteria across the three phases are
verified by named tests.

A final post-close lesson from the browser walkthrough in Phase 3:
**the suite's coverage had a class of gap that unit and
integration tests by themselves do not close — the composed page
as the user sees it.** The route can commit correctly and the
service can compute correctly, and the button that triggers both
can still be missing from the template. `test_ui_smoke.py` and
`test_role_smoke.py` close that gap for the paths that matter
most. Any Phase 5 module should ship with its own entries in
both files before it is declared done.

A second post-close lesson came from the audit-chain debugging
session: **when a diagnostic is available and cheap to run, run
it before designing the next fix.** Nine fixes were attempted on
the chain test; eight were in the wrong layer. The diagnostic
print that finally identified the actual cause was a three-line
addition. Two rounds of it would have replaced seven rounds of
code changes.

A third lesson came from Phase 4 Part 4: **the migration that
creates an RLS-enabled table must use the same policy shape as
`_apply_rls` in `conftest.py`.** `0033_loans` shipped a policy
without the platform-admin branch or the `NULLIF` guard; the
test suite stayed green because `db.create_all()` builds
`sacco_test` and `conftest._apply_rls` overwrites the policy
with the correct form. The bug only bites on `sacco_dev` — where
the central wipe silently deletes nothing and `app.current_tenant
= ''` raises `invalid-bigint`. Migration `0034_loans_hardening`
fixed it. Any future RLS-enabled table needs a `test_*.py` that
inspects `pg_policy` directly, and the migration and
`conftest._apply_rls` must be reviewed side by side in the same
commit.

A fourth lesson from Phase 4 Part 8 (the hardening pass):
**fail-closed is a verb, not an adjective.** A comment saying
"must be overridden in production" is not enforcement. A
`validate()` classmethod invoked by `create_app()` is
enforcement. The Gmail app password sitting in `.env` (still
unrevoked at Phase 4 close) is the operational equivalent: a
credential is not revoked by documenting that it should be.
Failure to act on either is the same class of bug — a control
that exists on paper and not in the running system.