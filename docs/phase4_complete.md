# Phase 4 — Complete Documentation

**Status:** Complete, verified on PostgreSQL 17, pushed to GitHub, tagged v0.14.0-phase4.
**Test suite (as of Phase 4 close):** 1370 passing, 1 skipped.
**Coverage:** ≥ 70% enforced in CI.
**Migration head (as of Phase 4 close):** `0037_loans_provisioning`.
**Date closed:** 2026-10-19.

> **This document is a Phase 4 historical record.** The test counts,
> migration heads, and "next phase" pointers below describe the
> repository as it stood at Phase 4 close on 2026-10-19. They are
> **not** updated as later phases land. For current state, see
> `docs/23_handoff.md` §4. If a fact below becomes stale because a
> file moved or a count changed, prefer correcting it in
> `docs/23_handoff.md` first, and only update this document if the
> correction is to something Phase 4 itself got wrong.

This is the authoritative record of what Phase 4 delivered. It is meant to be read by:

1. A new developer joining the project.
2. An auditor or technical due-diligence reviewer.
3. The team itself, when asked "why did we decide X?".


## Table of Contents

- [1. Executive Summary](#1-executive-summary)
- [2. Objectives and Scope](#2-objectives-and-scope)
- [3. Deliverables](#3-deliverables)
- [4. Architecture](#4-architecture)
- [5. Multi-Tenancy Design](#5-multi-tenancy-design)
- [6. Security Design](#6-security-design)
- [7. Database Schema](#7-database-schema)
- [8. Migrations](#8-migrations)
- [9. Application Modules](#9-application-modules)
- [10. Templates and UI](#10-templates-and-ui)
- [11. Testing](#11-testing)
- [12. Developer Environment](#12-developer-environment)
- [13. CI/CD](#13-cicd)
- [14. Documentation Deliverables](#14-documentation-deliverables)
- [15. Decisions and ADRs](#15-decisions-and-adrs)
- [16. Deviations From Plan](#16-deviations-from-plan)
- [17. Lessons Learned](#17-lessons-learned)
- [18. Known Gaps](#18-known-gaps)
- [19. Sign-Off Checklist](#19-sign-off-checklist)
- [20. Appendices](#20-appendices)


---

## 1. Executive Summary

Phase 4 added lending. Where Phase 0 built the multi-tenant foundation, Phase 1 turned it into a working SaaS product, Phase 2 introduced the members on whose behalf the SACCO exists, and Phase 3 delivered the savings, shares, and cash operational core, Phase 4 delivered the credit side: the ability to originate a loan, disburse it, accrue interest, penalise arrears, provision for loss, and write it off — with the general ledger correct at every step.

Phase 4 shipped eight parts across three weeks, plus a post-close hardening pass. It added:

- **Loan products and applications.** A product catalogue with four schedule frequencies (daily, weekly, monthly, bullet), flat and declining-balance interest methods, and per-product penalty parameters. Applications in a five-state workflow with guarantors, amount-tiered approval, and mandatory rejection reasons.
- **Loan accounts and amortisation.** A schedule engine using the largest-remainder method to guarantee the closing balance is exactly zero. Disbursement posts the loan receivable to the GL and transitions the parent application to `disbursed`.
- **Repayment and allocation.** Priority allocation penalty → interest → principal → credit; row-locked concurrent safety; auto-close on full repayment.
- **Interest accrual.** Daily accrual into a micro-cent accumulator; month-end posting rounded half-up; balanced journal entry DR 1110 / CR 4000 inline.
- **Arrears and penalties.** DPD computation, automatic status flip, daily penalty accrual on a non-compounding base (principal + interest only), configurable grace period, optional lifetime cap.
- **Loan loss provisioning.** Aging-bucket provisioning per ADR-0035; per-loan required allowance; aggregate delta GL entry; month-end run; idempotent within a run date.
- **Suspension.** Forbearance state that freezes DPD, halts accrual, refuses repayment, and preserves provisioning.
- **Aging report.** Read-only portfolio aging distribution, gated by `loans.read`.

Verification. On PostgreSQL 17, `pytest -q` reports **1370 passed, 1 skipped**. `flask db heads` shows a single head: `0037_loans_provisioning`. Every exit criterion is verified by a named test that runs on every CI push.

**Foundation-grade decisions added in Phase 4**

| Decision | Locked in |
|---|---|
| Two interest methods, monthly rate as percentage, snapshot at disbursement | ADR-0031 |
| Approval tiered by amount; rejection requires a reason | ADR-0032 |
| Repayment allocation: penalty → interest → principal → credit, FIFO by bucket | ADR-0033 |
| Arrears = DPD ≥ 1; penalty non-compounding; daily accrual, monthly posting | ADR-0034 |
| Provisioning from aging buckets; allowance cumulative; write-off uses the allowance for principal | ADR-0035 |
| Two state machines (application, loan); suspended is a real forbearance state | ADR-0036 |
| Every loan movement posts a balanced journal entry inline | ADR-0037 |

Phase 4 is complete and the codebase is ready for Phase 5 (Financial statements + bank reconciliation).

---

## 2. Objectives and Scope

### 2.1 Objectives

Phase 4 had four objectives. All four were met.

| # | Objective | Status | Evidence |
|---|---|---|---|
| 1 | Originate a loan end-to-end: product, application, guarantors, approval, disbursement, schedule | Met | `app/tenants/loans/`; `application_service`, `approval_service`, `loan_service`; migrations 0029-0034 |
| 2 | Post repayments with priority allocation and inline GL | Met | `allocation.py`, `repayment_service.py`; ADR-0033 |
| 3 | Accrue interest daily, post monthly, net to zero on repayment | Met | `accrual_service.py`; ADR-0031 §D7; `test_balanced_after_accrual_and_repayment` |
| 4 | Age loans, accrue penalties, provision, write off, and keep the trial balance balanced | Met | `aging.py`, `penalty_service.py`, `provision_service.py`; ADR-0034, ADR-0035, ADR-0037 |

Additional deliverables beyond the original phase plan:

- Aging report route (`/loans/reports/aging`) — ADR-0035 §D10.
- Suspension / resume with DPD freeze — ADR-0036 §D10.
- `flask loans accrue`, `flask loans penalise`, `flask loans provision` CLI commands.
- `KNOWN_SOURCE_KINDS` source-kind validation on `GLService.post()` — ADR-0037 §D11.
- Fail-closed configuration guards (`validate()` on every environment class).
- Flask-Login session invalidation on password change (session `_tv` snapshot compared to `user.token_version` on every request).
- `SET LOCAL app.enc_key` on every statement, fixing a latent crypto bug where `crypto.py`'s `current_setting('app.enc_key')` was never populated.
- Startup security checks (Postgres superuser / BYPASSRLS detection; pgcrypto, Redis, DEBUG warnings).
- `wsgi.py` rewritten: fail-closed `FLASK_ENV`, memoized `get_app()`, `atexit` pool disposal.
- Rate limits on 2FA verification routes (`/2fa`, `/2fa/recovery`, `/2fa/enroll`).

### 2.2 Scope

**In scope:**

- `app/tenants/loans/` — nine models, twelve services, three route groups + one report, twelve template families.
- Migrations 0029 through 0037 (nine migrations).
- ADRs 0031 through 0037 (seven ADRs).
- `docs/04_functional_spec_sacco.md` section 15 (Loans).
- `docs/28_phase4_plan.md` (working plan).
- `docs/23_handoff.md` rolled to Phase 5.
- `app/core/security/session_guard.py`, `app/core/security/startup_checks.py` (new).
- `app/config.py` — `validate()` classmethods (modified).
- `app/core/models/base.py` — `SET LOCAL app.enc_key` (modified).
- `app/tenants/accounting/services/gl_service.py` — `KNOWN_SOURCE_KINDS` + `_validate_source_kind()` (modified).
- `wsgi.py` — fail-closed `FLASK_ENV`, memoized `get_app()`, `atexit` pool disposal (rewritten).
- `app/tenants/identity/routes.py` — rate limits on 2FA, session invalidation, `session["_tv"]` snapshot on four login-success paths.
- `app/__init__.py` — `config_class.validate()`, `run_startup_checks()`, `_load_user` version check.
- 446 new tests, bringing the suite from 924 to 1370.

**Out of scope (deferred to later phases):**

- Financial statements (P&L, balance sheet) — Phase 5.
- Bank reconciliation — Phase 5.
- Manual journal entries — Phase 5.
- Loan credit withdrawal / transfer — deferred; `loans.credit_withdrawal`, `loans.credit_transfer` are in `KNOWN_SOURCE_KINDS` but have no service function (ADR-0037 §D6).
- Recovery on a written-off loan — deferred; `loans.recovery` in `KNOWN_SOURCE_KINDS`, no service (ADR-0035 §D8).
- Penalty forgiveness on a performing loan — Phase 6+ if a real tenant requires it (ADR-0034 §Revisit).
- Group Edition loan workflows — Phase 6.
- Live payments (MTN MoMo, Airtel Money) — Phase 7.
- SMS / email notifications on loan events — Phase 7.
- Celery Beat scheduling for the three loan jobs — Phase 7.
- Member self-service loan portal — Phase 8.
- Restructuring / refinancing — stub exists; no workflow.
- Collateral / appraisal — stubs exist; no workflow.
- Regulatory returns (UMRA) — Phase 9.
- Server-side PDF pipeline for loan statements — Phase 5 / 9.

### 2.3 Success criteria

The original Phase 4 exit criteria, from `docs/21_development_phases.md`:

| # | Criterion | Verified by |
|---|---|---|
| 1 | Schedule closes to zero across the full term | `tests/unit/test_schedule_service.py` |
| 2 | Allocation sums to the payment exactly | `tests/unit/test_loan_allocation.py` |
| 3 | Interest accrual exact to the cent across month boundaries | `tests/integration/test_loan_accrual.py::test_accrual_loop_declining_equals_monthly_rate` |
| 4 | Trial balance balances after every loan operation | `tests/integration/test_loan_lifecycle.py::test_balanced_after_every_loan_operation` |
| 5 | Penalty does not compound | `tests/integration/test_loan_penalty.py::test_penalty_base_excludes_prior_penalty` |
| 6 | Provision run idempotent within a run date | `tests/integration/test_loan_provision.py::test_second_run_same_date_is_noop` |
| 7 | A fully-repaid loan nets 1110 to zero | `tests/integration/test_loan_lifecycle.py::test_balanced_after_accrual_and_repayment`; `test_penalty_repayment_clears_1110_not_4020` |

All seven are met. Each is a named test that runs on every CI push.

---

## 3. Deliverables

### 3.1 Code deliverables

| Category | Files | Purpose |
|---|---|---|
| Loans — models | 9 | `LoanProduct`, `LoanProductRate`, `LoanProductFee`, `LoanApplication`, `LoanGuarantor`, `Loan`, `LoanSchedule`, `LoanTransaction`, `LoanProvision` |
| Loans — services | 12 | `product_service`, `schedule_service`, `application_service`, `guarantor_service`, `approval_service`, `loan_service`, `allocation`, `repayment_service`, `accrual_service`, `aging`, `penalty_service`, `provision_service` |
| Loans — routes | 1 | Products (list, new, detail, edit); applications (list, new, detail, edit, submit, withdraw, revise, review, approve, reject, revise-rejected); guarantors (add, accept, decline, remove); accounts (list, detail, schedule, from-application, disburse, repay, write-off); report (aging) |
| Loans — forms | 1 | `LoanProductForm`, `LoanApplicationForm`, `GuarantorForm`, `RepaymentForm`, `DisbursementForm`, `WriteOffForm`, `ApprovalForm`, `RejectionForm` |
| Loans — templates | 12 families | Products (list, form, detail); applications (list, form, detail, review, reject, guarantors partial); accounts (list, detail, disburse, repay, write-off, schedule); aging report |
| Migrations | 9 | 0029 through 0037 (see §8) |
| Core — accounting | 1 | `gl_service.py` extended with `KNOWN_SOURCE_KINDS` and `_validate_source_kind()` |
| Core — security | 2 | `session_guard.py`, `startup_checks.py` (new) |
| Core — models | 1 | `base.py` — `app.enc_key` in `before_cursor_execute` |
| Config | 1 | `config.py` — `validate()` classmethods on all four environment classes |
| WSGI | 1 | `wsgi.py` — fail-closed `FLASK_ENV`, `get_app()` memoization, `atexit` |
| Identity | 1 | `identity/routes.py` — rate limits on 2FA; session invalidation; `session["_tv"]` snapshot |
| Bootstrap | 1 | `app/__init__.py` — validate call; startup checks; `_load_user` version comparison |
| CLI | 1 | `flask loans accrue`, `flask loans penalise`, `flask loans provision` |
| Empty stubs (pre-existing) | 5 | `amortization_service.py`, `appraisal_service.py`, `collateral_service.py`, `disbursement_service.py`, `restructuring_service.py` — housekeeping candidates |

### 3.2 Documentation deliverables

**New design docs:**

- `docs/28_phase4_plan.md` — Phase 4 working plan.
- `docs/phase4_complete.md` — this document.
- `docs/adr/0031-loan-interest-method.md`
- `docs/adr/0032-loan-approval-workflow.md`
- `docs/adr/0033-repayment-allocation-order.md`
- `docs/adr/0034-arrears-and-penalties.md`
- `docs/adr/0035-loan-loss-provisioning.md`
- `docs/adr/0036-loan-status-workflow.md`
- `docs/adr/0037-loan-gl-posting-map.md`
- `app/tenants/loans/README.md`

**Updated design docs:** `docs/04_functional_spec_sacco.md` (§15 Loans), `docs/06_data_model.md`, `docs/18_blueprint_conventions.md`, `docs/20_repository_structure.md`, `docs/21_development_phases.md`, `docs/22_expanded_repository_tree.md`, `docs/23_handoff.md`, `docs/phase3_state.md`, `CHANGELOG.md`.

**Convention addenda:**

- `docs/18_blueprint_conventions.md` §27 — Source-kind validation is a boundary, not a test detail.
- `docs/18_blueprint_conventions.md` §28 — Fail-closed config: guards must be enforced at startup, not documented.
- `docs/18_blueprint_conventions.md` §29 — Flask-Login session invalidation requires a version snapshot in the session, not just a DB delete.

### 3.3 Verification deliverables

- `tests/integration/test_loan_lifecycle.py::test_balanced_after_every_loan_operation` — exit criterion 4.
- `tests/integration/test_loan_accrual.py::test_accrual_loop_declining_equals_monthly_rate` — exit criterion 3.
- `tests/integration/test_loan_penalty.py::test_penalty_base_excludes_prior_penalty` — exit criterion 5.
- `tests/integration/test_loan_provision.py::test_second_run_same_date_is_noop` — exit criterion 6.
- `tests/integration/test_loan_lifecycle.py::test_balanced_after_accrual_and_repayment` and `test_penalty_repayment_clears_1110_not_4020` — exit criterion 7.
- `tests/unit/test_loan_accrual.py` — flat vs. declining formulas; leap year; month boundary; degenerate inputs.
- `tests/unit/test_aging.py` — DPD, overdue amount, bucket assignment, status flip.
- `tests/unit/test_loan_penalty.py` — penalty formula, degenerate inputs.
- `tests/unit/test_provisioning.py` — bucket × rate matrix, tenant override.
- `tests/architecture/test_config_guards.py` — one test per fail-closed guard, plus a happy-path.

---

## 4. Architecture

### 4.1 Style

Unchanged from Phases 0-3: modular monolith (ADR-0001). Phase 4 introduced no new cross-cutting infrastructure. The loan module reuses the existing model, migration, service, and RLS patterns; the accounting module gained one column-map (`KNOWN_SOURCE_KINDS`) rather than new infrastructure.

### 4.2 Layering

```text
HTTP Layer (blueprints, routes, forms)
Service Layer (business logic)
Repository Layer (optional; used where query logic is complex)
Model Layer (SQLAlchemy + RLS)
Cross-cutting: app/core/security/ app/core/storage/ app/core/tenancy/
               app/tenants/accounting/ (services/gl_service.py)
PostgreSQL 17 (RLS enforced)
Object Storage (S3 / local)
```


Every loan money movement calls `GLService.post()` in the same transaction as the member-visible change. No route writes directly to `journal_entries` or `journal_lines`.

### 4.3 Component map (Phase 4)

```text
Internet
▼
Cloudflare (WAF + CDN) ← Phase 11
▼
Nginx Ingress (L7, rate limit) ← Phase 11
▼
Web Pods (Gunicorn + Flask, --preload NOT supported)
Platform blueprints: tenants, plans, billing, admin, status
Tenant blueprints: identity, onboarding, organization,
features, audit, members [Ph2],
savings [Ph3], shares [Ph3], cash [Ph3],
accounting [Ph1, ext Ph3],
loans [Ph4], ← new
dashboard, api/v1, health
▼
PostgreSQL 17 (RLS, primary)
Redis 7 (cache, sessions, rate limits)
Celery workers (async tasks)
Object storage: S3 (staging/production) / local (dev/test)
```



Phase 4 added one new tenant blueprint (loans) and one new route on an existing blueprint (aging report).

### 4.4 Tenancy at a glance

Unchanged from Phases 0-3:

- Two isolation layers (SQLAlchemy filter + Postgres RLS).
- Contextvar-driven tenant resolution.
- `before_cursor_execute` listener issues `SET LOCAL` before every statement (three GUCs as of Phase 4: `app.current_tenant`, `app.is_platform_admin`, `app.enc_key`).
- Pool-level RLS reset on connection checkout.

Five new tables, all strict RLS with `FORCE ROW LEVEL SECURITY`. No permissive additions in Phase 4.

### 4.5 Authentication at a glance

Unchanged at the mechanism level. Phase 4 added one session-management change:

- **Session invalidation on password change.** `_load_user` in `create_app()` compares `session["_tv"]` to `user.token_version`. Login snapshots the version on four success paths (`login`, `two_factor`, `two_factor_enroll`, `two_factor_recovery`). Password change bumps the version via `invalidate_all_sessions_for_user`; the next request from any other session is rejected. The JWT path bumps the version through `revoke_all` (unchanged). **This is the specific gap that deleting `user_sessions` rows cannot close**, because Flask-Login reads the user from the cookie, not from `user_sessions`.

A member is still not a user; a member has no login. The member portal (Phase 8) will introduce a separate auth flow.

### 4.6 Audit at a glance

Phase 4 extended the audit log:

- **`loan_provisions` added to `AUDITED_TABLES`** alongside the eleven loan tables added in Parts 1-5.
- **No new skip fields.** The loan tables carry no PII beyond what `members` already handles.

The chain is unchanged: hash-chained, global (not per-tenant), one row per INSERT/UPDATE/DELETE on a sensitive table.

### 4.7 GL at a glance

Phase 4 extended the GL with two new accounts, a source-kind validation layer, and four new posting shapes.

**Three new accounts** (added by migration 0030, backfilled for pre-Phase-4 tenants):

- `1090 Allowance for Loan Losses` — asset (contra).
- `2050 Member Loan Credits` — liability.
- `5060 Loan Recoveries` — income (reserved for Phase 5+).

**Source-kind validation.** `KNOWN_SOURCE_KINDS` in `gl_service.py` enumerates every legitimate `source_kind` across all phases. `GLService.post()` rejects unknown kinds with `GLError("unknown_source_kind")`. Reversals (`<kind>.reversal`) are accepted automatically. The `test.*` (dot) namespace is reserved for `test_gl_entries.py`; `test_something` (underscore) is still rejected — the typo case the guard exists to catch.

**Four new posting shapes:**

| Movement | DR | CR |
|---|---|---|
| Interest accrual (month-end) | 1110 | 4000 |
| Penalty accrual (month-end) | 1110 | 4020 |
| Provision increase | 5030 | 1090 |
| Provision decrease | 1090 | 5030 |

Repayment and write-off reuse the existing patterns from Parts 4-5, with one amendment:

**Amendment to repayment posting.** Part 5's repayment credited `4020 Penalty Income` for `penalty_paid` (cash basis). Part 7 moved this to `1110 Interest Receivable`, because the penalty accrual engine posts `DR 1110 / CR 4020` monthly — income is recognised at accrual, not at receipt. A penalty repayment that credited 4020 would double-count the income and leave 1110 permanently debited. This is the same net-to-zero invariant Part 6 established for interest.

**Net-to-zero invariant.** DR 1110 from accrual + CR 1110 from repayment = 0 for a fully-paid loan. Verified by `test_balanced_after_accrual_and_repayment` and `test_penalty_repayment_clears_1110_not_4020`.

---

## 5. Multi-Tenancy Design

Full detail in `docs/07_multi_tenancy.md`. Summary of Phase 4 changes:

### 5.1 Layer 1 — SQLAlchemy filter

Unchanged. `TenantMixin` + `before_flush` + `do_orm_execute`.

### 5.2 Layer 2 — Postgres RLS

Nine new tables (five in Parts 1-2, four in Part 4, plus `loan_provisions` in Part 8), all with the strict policy from ADR-0018:

```sql
USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
)
WITH CHECK ( <same as USING> )
```

`FORCE ROW LEVEL SECURITY` is enabled on every tenant table, so the table owner cannot bypass either. `NULLABLE_TENANT_TABLES` is unchanged: `{"users", "user_sessions"}`.


### 5.3 Tables and RLS status (end of Phase 4)

| Table | RLS | Reason |
|---|---|---|
| (all Phase 0-3 tables) | unchanged |  |
| loan_products | yes | Tenant data (Phase 4) |
| loan_product_rates | yes | Tenant data (Phase 4) |
| loan_product_fees | yes | Tenant data (Phase 4) |
| loan_applications | yes | Tenant data (Phase 4) |
| loan_guarantors | yes | Tenant data (Phase 4) |
| loans | yes | Tenant data (Phase 4) |
| loan_schedule | yes | Tenant data (Phase 4) |
| loan_transactions | yes | Tenant data (Phase 4) |
| loan_provisions | yes | Tenant data (Phase 4, added Part 8) |

All nine are registered in TENANT_TABLES in app/conftest.py; loan_provisions is also registered in _WIPE_ORDER (Part 8 — the CASCADE from loans handles it in practice but explicit is better).

### 5.4 Indexes added in Phase 4

```text
uq_loan_products_tenant_code               on loan_products (tenant_id, code) — unique
uq_loan_product_rates_tenant_product_date  on loan_product_rates (tenant_id, product_id, effective_from) — unique
uq_loan_product_fees_tenant_product_code   on loan_product_fees (tenant_id, product_id, code) — unique
ix_loan_applications_tenant_status         (tenant_id, status)
ix_loan_applications_tenant_member         (tenant_id, member_id)
ix_loan_applications_tenant_submitted      (tenant_id, submitted_at)
uq_loan_guarantors_tenant_app_member       on loan_guarantors (tenant_id, application_id, member_id) — unique
ix_loan_guarantors_tenant_application      (tenant_id, application_id)
ix_loan_guarantors_tenant_member           (tenant_id, member_id)
uq_loans_tenant_application                on loans (tenant_id, application_id) — unique
ix_loans_tenant_member                     (tenant_id, member_id)
ix_loans_tenant_status                     (tenant_id, status)
uq_loan_schedule_installment               on loan_schedule (loan_id, installment_no) — unique
ix_loan_schedule_loan_due                  (loan_id, due_date)
ix_loan_transactions_loan_posted           (loan_id, posted_at)
uq_loan_provisions_tenant_run_loan         on loan_provisions (tenant_id, run_date, loan_id) — unique
ix_loan_provisions_tenant_run              (tenant_id, run_date)
```

### 5.5 Verifying isolation


Automated verification expanded in Phase 4:

    tests/integration/test_gl_entries.py::test_cross_tenant_isolation — GL entries written for Tenant A are invisible from Tenant B.

    Every loan fixture uses use_tenant, so RLS is exercised on every operation by construction.

## 6. Security Design


Full detail in docs/08_security.md. Phase 4 additions:

### 6.1 Authentication


Unchanged at the mechanism level. Session invalidation on password change added (see §4.5).

### 6.2 Authorization


Phase 4 added twelve permissions across the loan module:
| Permission | Roles |
|---|---|
| loans.read | tenant_admin, manager, loan_officer, accountant, auditor |
| loans.apply | tenant_admin, manager, loan_officer |
| loans.review | tenant_admin, manager, loan_officer |
| loans.approve | tenant_admin, manager, loan_officer (small loans) |
| loans.approve.large | tenant_admin, manager |
| loans.reject | tenant_admin, manager, loan_officer |
| loans.disburse | tenant_admin, manager |
| loans.repay | tenant_admin, manager, loan_officer, teller |
| loans.product.manage | tenant_admin, manager |
| loans.writeoff | tenant_admin |
| loans.restructure | tenant_admin, manager |
| loans.provision.run | accountant |

The aging report uses loans.read (Part 8). No new permission for the report — ADR-0035 §D10 is explicit that it is read-only and shares the loans index gate.

### 6.3 Cryptography


Phase 4 fixed a latent bug in the pgcrypto layer. crypto.py's encrypt_sql / decrypt_sql reference current_setting('app.enc_key'), but nothing in base.py was setting that GUC. In practice, every _encrypt_value / _decrypt_value call would have raised unrecognized configuration parameter "app.enc_key" — meaning PII encryption has either never run for these code paths, or has run through a path outside the reviewed code.

The fix: app/core/models/base.py::_apply_rls_before_cursor_execute now issues SET LOCAL app.enc_key = '<escaped-key>' on every statement, alongside app.current_tenant and app.is_platform_admin. ENCRYPTION_KEY is config-sourced (never user input), so the interpolation is safe.

app.enc_key is now set on every connection, every transaction.

### 6.4 Audit log


loan_provisions added to AUDITED_TABLES. No new skip fields.

### 6.5 HTTP security headers


Unchanged. app/core/security/headers.py installs CSP, HSTS (1 year + preload), X-Content-Type-Options: nosniff, X-Frame-Options: DENY, Referrer-Policy: strict-origin-when-cross-origin, Permissions-Policy, Cross-Origin-Opener-Policy: same-origin, Cross-Origin-Embedder-Policy: require-corp. Installed via @app.after_request on every response, unconditionally.

### 6.6 Config hardening


app/config.py gained a validate() classmethod on BaseConfig, overridden by StagingConfig and ProdConfig. create_app() calls config_class.validate() immediately after app.config.from_object(config_class). A RuntimeError aborts startup.

Guards enforced in staging/prod:

    Dev-default SECRET_KEY / JWT_SECRET_KEY / ENCRYPTION_KEY → refuse.

    RATELIMIT_STORAGE_URI starting with memory:// → refuse (silently degrades to per-worker limit).

    TRUSTED_HOSTS empty → refuse (Host header injection defence).

    PREFERRED_URL_SCHEME != "https" → refuse.

    SESSION_COOKIE_SECURE != True → refuse.

    WTF_CSRF_ENABLED != True → refuse.

    MAIL_USE_TLS and MAIL_USE_SSL both true → refuse (mutual exclusion).

    SQLALCHEMY_DATABASE_URI containing sacco_dev (in prod only) → refuse.

test_config_guards.py — one test per guard, plus a positive "happy path" test that proves the guards don't fire when config is correct.

### 6.7 Startup security checks


app/core/security/startup_checks.py runs once per process. Emits security: log lines and either raises (staging/prod critical issues) or warns.

    Fail (staging/prod): Postgres user is rolsuper or rolbypassrls — RLS is decorative.

    Warn: sacco:sacco default credential; Redis localhost in prod; DEBUG=True in prod; pgcrypto extension missing.

One INFO line summarises the full posture per process — grep security posture on container logs.

### 6.8 Rate limits


Phase 4 added rate limits on 2FA verification routes. Previously only login, forgot_password, reset_password were rate-limited.

    POST /auth/2fa — 5/minute.

    POST /auth/2fa/recovery — 5/minute.

    POST /auth/2fa/enroll — 10/minute.

Without these, TOTP brute force from a stolen session was feasible in six-digit windows.

### 6.9 CLI security


No new CLI surface. The three new commands (accrue, penalise, provision) run under the tenant context; the demo-reset wipe handles the loan family (see §12).

## 7. Database Schema


Phase 4 added nine tables and altered two. Full detail in docs/06_data_model.md §15.

### 7.1 New tables

| Table | Group | RLS | Purpose |
|---|---|---|---|
| loan_products | Loans | Strict | Product catalogue (Part 1) |
| loan_product_rates | Loans | Strict | Rate history per product (Part 1) |
| loan_product_fees | Loans | Strict | Fee catalogue per product (Part 1) |
| loan_applications | Loans | Strict | Application lifecycle (Part 2) |
| loan_guarantors | Loans | Strict | Pledges against applications (Part 2) |
| loans | Loans | Strict | Disbursed/pending contracts (Part 4) |
| loan_schedule | Loans | Strict | One row per installment (Part 4) |
| loan_transactions | Loans | Strict | One row per money movement (Part 4) |
| loan_provisions | Loans | Strict | Per-loan provisioning rows (Part 8) |

### 7.2 Altered tables


    gl_accounts — DEFAULT_GL_ACCOUNTS extended with 1090, 2050, 5060. Migration 0030_backfill_loan_gl backfills these for pre-Phase-4 tenants.

    loans — three migrations added columns: last_accrued_date, interest_accrued_unposted (0035); days_past_due, penalty_rate_per_day, penalty_accrued_unposted, penalty_accrued_total, last_penalty_date, grace_days, penalty_cap_percent (0036); status_reason, status_reason_code, status_changed_at (0037).

    loan_products — grace_days, penalty_cap_percent (0036).

    loan_transactions — ck_loan_transactions_kind widened twice: 'interest_accrual' (0035), 'penalty_accrual' (0036).

### 7.3 Key columns


loans:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK to tenants.id |
| member_id, product_id, application_id | BIGINT | FKs; application_id unique per tenant |
| principal | NUMERIC(18,2) |  |
| interest_rate | NUMERIC(18,6) | Monthly percentage; snapshot |
| interest_method | VARCHAR(30) | flat or declining_balance |
| schedule_frequency | VARCHAR(20) | daily/weekly/monthly/bullet |
| term_months | INTEGER |  |
| status | VARCHAR(20) | pending_disbursement, active, in_arrears, closed, written_off, suspended |
| status_reason, status_reason_code, status_changed_at | TEXT / VARCHAR(40) / TIMESTAMPTZ | ADR-0036 §D7/D11 |
| balance_principal, balance_interest, balance_penalty, balance_credit | NUMERIC(18,2) | Four buckets |
| last_accrued_date, interest_accrued_unposted | DATE / NUMERIC(18,6) | Interest accrual (ADR-0031 §D7) |
| days_past_due | INTEGER | ADR-0034 §D1 |
| penalty_rate_per_day, grace_days, penalty_cap_percent | NUMERIC(18,6) / INTEGER / NUMERIC(6,3) | Snapshot from product |
| penalty_accrued_unposted, penalty_accrued_total, last_penalty_date | NUMERIC(18,6) / NUMERIC(18,2) / DATE | ADR-0034 §D6, §D7 |
| closed_at, written_off_at | TIMESTAMPTZ |  |

loan_transactions:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT |  |
| loan_id | BIGINT | FK to loans.id, CASCADE |
| kind | VARCHAR(20) | disbursement, repayment, interest_accrual, penalty_accrual, fee, writeoff, adjustment, reversal |
| amount, allocated_to_principal, allocated_to_interest, allocated_to_penalty | NUMERIC(18,2) |  |
| fee_code, fee_amount | VARCHAR(20) / NUMERIC(18,2) | NULL for non-fee rows |
| posted_at, posted_by_user_id | TIMESTAMPTZ / BIGINT |  |

loan_provisions:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id, loan_id | BIGINT |  |
| run_date | DATE |  |
| bucket | VARCHAR(2) | 1..5 |
| days_past_due | INTEGER | At run date |
| outstanding_principal | NUMERIC(18,2) | Base (ADR-0035 §D2) |
| required_amount, previous_amount, delta | NUMERIC(18,2) |  |

### 7.4 Constraints added


    UNIQUE (tenant_id, code) on loan_products.

    UNIQUE (tenant_id, product_id, effective_from) on loan_product_rates.

    UNIQUE (tenant_id, product_id, code) on loan_product_fees.

    UNIQUE (tenant_id, application_id, member_id) on loan_guarantors.

    UNIQUE (tenant_id, application_id) on loans.

    UNIQUE (loan_id, installment_no) on loan_schedule.

    UNIQUE (tenant_id, run_date, loan_id) on loan_provisions.

    CHECK constraints on: status, interest_method, schedule_frequency, kind (both loan_transactions and loan_product_fees.timing/basis), application.status, rejection_code, guarantor.status, bucket, positive amounts, positive terms, min_amount <= max_amount, min_term_months <= max_term_months, approval_threshold >= 0, pledged_amount > 0, requested_amount > 0, requested_term_months >= 1, principal > 0, term_months >= 1, rejection_code IS NULL = rejection_reason IS NULL.

### 7.5 Column conventions


Unchanged from Phases 0-3. NUMERIC(18,2) for money, NUMERIC(18,6) for micro-cent accumulators and rate values, TIMESTAMPTZ for timestamps, VARCHAR(N) + CHECK for enums.

One notable naming/semantics mismatch carried from migration 0029: loan_products.penalty_rate_per_day holds a monthly percentage, per ADR-0034 §D4. The name predates the ADR; the service interprets the value correctly. Documented in penalty_service.py and models.py.

## 8. Migrations


Phase 4 added nine migrations across Parts 1-8. All are linear and reversible; the chain ends at a single head.
| Revision | Purpose | Part |
|---|---|---|
| 0029_loan_products | Loan products, rates, fees with strict RLS | 1 |
| 0030_backfill_loan_gl | Backfill 1090, 2050, 5060 for pre-Phase-4 tenants | 1 |
| 0031_loan_applications | loan_applications, loan_guarantors | 2 |
| 0032_loan_approval_threshold | approval_threshold NUMERIC(18,2) on loan_products | 3 |
| 0033_loans | loans, loan_schedule, loan_transactions | 4 |
| 0034_loans_hardening | Schema-drift corrections to 0033 | 4 |
| 0035_loans_accrual | last_accrued_date, interest_accrued_unposted; kind += 'interest_accrual' | 6 |
| 0036_loans_penalty | Penalty bookkeeping columns; kind += 'penalty_accrual' | 7 |
| 0037_loans_provisioning | loan_provisions table; status_reason* columns | 8 |

### 8.1 Migration discipline reinforced


Phase 4 confirmed all six existing discipline rules and added no new ones. The two that mattered most in Phase 4:

    §26 (migration columns must match the model). Migration 0033 shipped with a schema-drift defect that was invisible to the test suite (the test DB is built by db.create_all() from models, not from migrations). Migration 0034 corrected it. Lesson recorded in docs/18_blueprint_conventions.md. The test_schema_matches_migrations.py drift test is the guard; it currently checks column existence only, not CHECK/UNIQUE/FK-action — extending it is documented as a follow-up (§18 Gaps).

    §20 (revision ID length ≤ 32). Every Phase 4 revision ID conformed: 0035_loans_accrual (17 chars), 0036_loans_penalty (17), 0037_loans_provisioning (23). No renumbering was required.

### 8.2 Extensions


Phase 4 introduced no new extensions. pgcrypto and pg_trgm are already installed by 0012_members (Phase 2).

## 9. Application Modules

### 9.1 app/tenants/loans/


The primary new module. Twelve services, nine models, one blueprint with three route groups plus a read-only report.

Models: LoanProduct, LoanProductRate, LoanProductFee, LoanApplication, LoanGuarantor, Loan, LoanSchedule, LoanTransaction, LoanProvision.

Services:
| Service | Responsibility |
|---|---|
| product_service | CRUD for products, rates, fees |
| schedule_service | Amortisation: flat + declining, four frequencies, largest-remainder for exact sum; closing balance is exactly zero |
| application_service | Application state machine: draft → submitted → under_review → approved → disbursed; withdrawn → draft within 30 days |
| guarantor_service | Add, accept, decline, remove pledges; verify coverage |
| approval_service | Review, approve, reject, revise; tiered by approval_threshold |
| loan_service | Create-from-application, disburse, close, write_off, suspend, resume; snapshots rate/method/term/penalty at create |
| allocation | Pure function: split a payment across penalty → interest → principal → credit; sums to the payment exactly |
| repayment_service | Post a repayment; row lock; FIFO by bucket; GL inline; auto-close on full repayment |
| accrual_service | Daily accrual into the accumulator; month-end posting; GL DR 1110 / CR 4000 |
| aging | compute_dpd, compute_overdue_amount, aging_bucket (ADR-0035 §D1 buckets), recompute_and_apply |
| penalty_service | Daily accrual on the non-compounding base; grace; cap; month-end posting; GL DR 1110 / CR 4020 |
| provision_service | Bucket → rate → required → delta; per-loan rows; one aggregate GL entry; idempotent within a run date |

Routes (all under /loans/):

    Products: list, new, detail, edit.

    Applications: list, new, detail, edit, submit, withdraw, revise, revise-rejected, review, approve, reject.

    Guarantors: add, accept, decline, remove.

    Accounts: list, detail, schedule, from-application, disburse, repay, write-off.

    Report: aging.

### 9.2 app/tenants/accounting/


Extended in Phase 4 with source-kind validation. The GL schema and the trial-balance service are unchanged from Phase 3.

New in gl_service.py:

    KNOWN_SOURCE_KINDS — the complete set of legitimate source_kind values across all phases.

    _validate_source_kind() — pure helper; raises GLError("unknown_source_kind"); accepts <kind>.reversal and the reserved test.* namespace.

### 9.3 app/core/security/


Two new modules:

    session_guard.py — invalidate_all_sessions_for_user(user_id) — bumps token_version, deletes user_sessions rows. Called from every password-change path.

    startup_checks.py — run_startup_checks(app) — Postgres role check (fail in staging/prod on superuser or BYPASSRLS), pgcrypto check, default credential warning, Redis posture warning, DEBUG warning, plus a single posture-summary line.

### 9.4 app/core/models/base.py


_apply_rls_before_cursor_execute gained SET LOCAL app.enc_key alongside the two existing GUCs. This fixes a latent crypto bug (§4.7, §6.3).

### 9.5 app/config.py


Each environment class gained a validate() classmethod. create_app() calls it before serving requests — a staging/prod deploy with a dev-default SECRET_KEY (or any of the other guard conditions) refuses to start.

### 9.6 wsgi.py


Rewritten. Fail-closed FLASK_ENV check runs before importing the app. get_app() is memoized. atexit disposes the SQLAlchemy pool on graceful shutdown. Preload (gunicorn --preload) is documented as incompatible with the current pool model.

### 9.7 app/__init__.py


Three additions to create_app():

    config_class.validate() immediately after app.config.from_object(...).

    run_startup_checks(app) after db.init_app(app).

    _load_user in the user loader now compares session["_tv"] to user.token_version.

### 9.8 app/tenants/identity/routes.py


    Rate limit decorators on two_factor, two_factor_recovery, two_factor_enroll.

    invalidate_all_sessions_for_user called from profile (password change) and reset_password.

    session["_tv"] = user.token_version or 0 snapshotted on four login-success paths.

### 9.9 CLI additions


Three commands, all registered under flask loans:

    flask loans accrue --as-of YYYY-MM-DD --dry-run

    flask loans penalise --as-of YYYY-MM-DD --dry-run

    flask loans provision --as-of YYYY-MM-DD --dry-run

Nightly cron: flask loans accrue && flask loans penalise. Month-end adds flask loans provision.

flask demo-reset's wipe order was corrected to handle the loan family: loan_guarantors → loan_provisions → loan_transactions → loan_schedule (singular) → loans → loan_applications. Without this, loans.application_id's ondelete="RESTRICT" would block the application delete on any tenant with a disbursed loan.

## 10. Templates and UI


Phase 4 added twelve template families to app/tenants/loans/templates/loans/.
| Template | Purpose |
|---|---|
| products/list.html | Product list with code, name, method, rate, active flag |
| products/form.html | Create/edit; penalty rate, grace days, cap |
| products/detail.html | Product detail with rate history |
| applications/list.html | Application list with status filter |
| applications/detail.html | Full application; guarantors card; review/approve/reject actions |
| applications/form.html | Create/edit |
| applications/review.html | Approver's review form |
| applications/reject.html | Rejection form with reason code |
| applications/_guarantors.html | Guarantor partial |
| accounts/list.html | Disbursed and pending loan list with DPD badge |
| accounts/detail.html | Full loan; schedule table; four balances; actions (disburse/repay/write-off/suspend/resume) |
| disburse.html | Disbursement form |
| repay.html | Repayment form |
| write_off.html | Write-off form (reason required) |
| reports/aging.html | Portfolio aging distribution, read-only |

### 10.1 Design conventions


    Every template uses Bootstrap 5 utility classes.

    Loan detail page uses progressive disclosure (<details>) for the disburse/repay/write-off/suspend forms.

    DPD badge colour follows the bucket: text-success (bucket 1) → text-warning (bucket 2) → text-warning (bucket 3) → text-danger (bucket 4) → text-danger (bucket 5).

    Aging report uses a coloured border on the "gap" card: border-success fully provisioned, border-warning under-provisioned, border-info over-provisioned.

### 10.2 Sidebar


The base.html sidebar was extended with a Loans section:

```text

Loans
  Applications
  + New application
  Accounts           ← Part 4
  Products
  + New product
  Aging report       ← Part 8

Gated on has_perm('loans.read'). Accounts and Aging report were added in Part 8.
```


## 11. Testing

### 11.1 Suite overview

| Category | End of Phase 3 | End of Phase 4 |
|---|---|---|
| Unit | 507 | ~630 |
| Integration | 405 | ~715 |
| Architecture | 2 | 14 |
| Security | 10 | 12 |
| Total | 924 | 1370 |

The test suite grew by 446 tests across the loan module and the hardening pass. The one skip is a documented empty parametrize in test_platform_ui_smoke.py — a placeholder for a future UI test that has no cases to exercise yet.

### 11.2 Test files added in Phase 4


Unit (7 files):
| File | Count | Covers |
|---|---|---|
| test_schedule_service.py | Part 1 | Amortisation; both methods; four frequencies; largest-remainder; closing balance |
| test_loan_allocation.py | 10 | Priority allocation; sum invariant |
| test_loan_accrual.py | 19 | Flat vs. declining; leap year; month boundary; degenerate inputs; is_month_end |
| test_aging.py | 23 | DPD; overdue amount; bucket assignment; recompute_and_apply |
| test_loan_penalty.py | 7 | Penalty formula; degenerate inputs |
| test_provisioning.py | 16 | Bucket × rate; rounding; tenant override |
| test_loan_state_machine.py | Part 4 | Full transition matrix for both state machines |

Integration (11 files):
| File | Count | Covers |
|---|---|---|
| test_loan_accounts.py | 5 | Create-from-application; disburse; schedule |
| test_loan_lifecycle.py | 5 | Exit criterion 4; 1110 net-to-zero; accrual + penalty + repayment sequence |
| test_loan_accrual.py | 12 | Date-range loop; idempotence; dry-run; month-end gating; suspended-skip |
| test_loan_penalty.py | 12 | DPD flip; month-end posting; non-compounding; grace; cap; 1110 clearing |
| test_loan_provision.py | 7 | First run; idempotence; bucket upgrade/downgrade; dry-run; write-off |
| test_loan_suspension.py | 7 | Reason required; freeze; refuse repayment; no accrual; resume; write-off from suspended |
| test_loan_aging_report.py | 3 | Renders empty; shows bucket rows; read-only |
| (Parts 1-5 integration) | ~120 | Product CRUD; application workflow; approval; disburse; repay |

Architecture (1 new file in Phase 4):

test_config_guards.py — 10 tests: one per fail-closed guard, plus a happy-path.

### 11.3 The seven exit-criterion tests


    test_schedule_service.py — schedule closes to zero across the full term (Part 1).

    test_loan_allocation.py — allocation sums to the payment exactly (Part 5).

    test_accrual_loop_declining_equals_monthly_rate — interest accrual exact to the cent across a month boundary (Part 6).

    test_balanced_after_every_loan_operation — trial balance balances after every operation (Part 4, extended in Part 6).

    test_penalty_base_excludes_prior_penalty — non-compounding (Part 7).

    test_second_run_same_date_is_noop — provisioning idempotence (Part 8).

    test_balanced_after_accrual_and_repayment + test_penalty_repayment_clears_1110_not_4020 — 1110 net-to-zero (Part 6, extended Part 7).

Each is a named test; each runs on every CI push.

### 11.4 Test isolation


Unchanged from Phase 3 in mechanism. The central wipe in app/conftest.py gained loan_provisions in _WIPE_ORDER; the CASCADE from loans handles it in practice, but the explicit delete matches the phase's convention.

One Phase 4 lesson in isolation was captured during Part 6: the make_disbursed_loan fixture creates a loan via the HTTP UI, which means it can't be called twice in the same test without a fresh tenant setup. Part 6's make_test_loan adapter wraps it and resolves the fixture's int return (loan_id) to the Loan model.

### 11.5 Runtime


The Phase 4 suite runs in approximately 9 minutes 33 seconds on the developer machine. The parts of that increase over Phase 3's ~50 seconds come from the increased integration test count, particularly in the accrual/penalty/provision files which loop over date ranges — those are correct tests but they are slower than the savings tests.

### 11.6 Coverage


CI enforces ≥ 70% coverage via pytest --cov-fail-under=70. Phase 4 maintained that gate.

## 12. Developer Environment


Unchanged from Phases 0-3 in its setup flow. Phase 4 additions:

    New CLI commands. flask loans accrue, flask loans penalise, flask loans provision.

    flask demo-reset wipe order. The wipe was corrected to handle the loan family (see §9.9).

    Pre-commit gates. ruff check app tests and ruff format --check app tests must both be clean before any commit.

    The test DB is not migration-managed. Built by fixtures via db.create_all() + _apply_rls() + _seed_baseline(). Running flask db upgrade against sacco_test remains a mistake. Since Part 6, a migration that only affects sacco_dev is invisible to the test suite; the two Phase 4 discovery moments for this class (0033 → 0034; 0036 penalty_accrual widening) are documented in §17.

    Gunicorn does not preload. wsgi.py's get_app() memoization is incompatible with --preload (each worker must build its own app so each gets its own SQLAlchemy pool). Documented in wsgi.py's docstring.

    Config validation is not optional. create_app() calls config_class.validate() before serving any request. A dev config that fails a staging/prod guard (e.g., a memory:// rate-limit store left in a staging settings.py) aborts at startup — not at the first request.

### 12.1 One-command setup


```powershell
Unchanged:
```


powershell -ExecutionPolicy Bypass -File ops\scripts\setup-dev.ps1

## 13. CI/CD


Unchanged pipeline structure. Phase 4 did not add jobs; the existing jobs automatically pick up the new tests.

    Lint (ruff check, ruff format --check).

    Test (pytest -q --cov=app --cov-fail-under=70) on PostgreSQL 17.

    Security (bandit -r app -ll -q, pip-audit, Trivy).

    Weekly scheduled security scan.

One known CI-wiring gap documented in docs/23_handoff.md §8 remains open (see §18 Gaps).

Phase 4 brings CI runtime to roughly 11 minutes, dominated by the integration suite and the sleep-free date-range tests in the accrual files. Not yet a blocker.

## 14. Documentation Deliverables


Full list in docs/20_repository_structure.md §6 and docs/22_expanded_repository_tree.md §5. Phase 4 produced or updated:

New:

    docs/28_phase4_plan.md — Phase 4 working plan.

    docs/phase4_complete.md — this document.

    ADRs 0031-0037.

    app/tenants/loans/README.md.

Updated:

    docs/04_functional_spec_sacco.md — section 15 (Loans).

    docs/06_data_model.md — §15 Loans; migration history.

    docs/18_blueprint_conventions.md — three new sections (§27-§29).

    docs/20_repository_structure.md — module tree; migration list; head note.

    docs/21_development_phases.md — Phase 4 marked complete with per-part detail.

    docs/22_expanded_repository_tree.md — module files; migration list; permissions catalogue.

    docs/23_handoff.md — rolled to Phase 5; migration head; test count; §8 open follow-ups.

    docs/phase3_state.md — updated to reflect Phase 4 close.

    CHANGELOG.md — v0.14.0-phase4 section.

## 15. Decisions and ADRs

| ADR | Title | Key decision |
|---|---|---|
| 0031 | Loan interest method | Two methods (flat, declining); monthly rate stored as percentage; snapshot at disbursement; daily accrual, month-end posting; schedule uses largest-remainder to close to zero exactly. |
| 0032 | Loan approval workflow | Tiered by approval_threshold; rejection requires a reason; self-approval refused; distinct permissions per step. |
| 0033 | Repayment allocation | Priority order: penalty → interest → principal → credit. FIFO within each bucket. Overpayment becomes balance_credit on the loan, not a cash refund. Amended in Part 5 to credit 1110 rather than 4000 for the interest leg (accrual-basis). |
| 0034 | Arrears and penalties | DPD = days since oldest unpaid installment. Penalty accrues daily on principal + interest overdue; never compounds. Grace period and lifetime cap configurable per product. |
| 0035 | Loan loss provisioning | Aging-bucket rates (UMRA-typical, tenant-overridable). Base is outstanding principal only. Allowance cumulative, delta GL. Write-off uses the allowance for principal, expense for interest+penalty. |
| 0036 | Loan status workflow | Two state machines (application, loan). Six loan states. Suspended is a real forbearance: DPD frozen, no accrual, no repayment; provisioning continues. |
| 0037 | Loan GL posting map | Every movement posts inline. source_kind validated at post() time. Interest + penalty accrue to 1110; repayment credits 1110; net-to-zero on full repayment. |

Each ADR is a standalone document under docs/adr/.

## 16. Deviations From Plan


Phase 4 was planned as ten parts across three to four weeks. It delivered in eight parts plus a hardening pass.
| Deviation | Reason |
|---|---|
| Parts 1-5 compacted | The early loan parts (products, applications, approval, accounts, repayment) were delivered with less granularity than the plan's original ten-part breakdown. The parts that mattered for exit criteria (schedule closes to zero, allocation sums correctly, trial balance balances) were delivered and tested as their own parts. |
| Part 4 hardened by migration 0034 | Migration 0033 shipped with a schema-drift defect invisible to the test DB (db.create_all() builds from models). Migration 0034 corrected it. This became a phase lesson (see §17). |
| Part 6 (accrual) added two columns via migration | The plan implied the accrual accumulator would be balance_interest directly. ADR-0031 §D7 requires a separate micro-cent accumulator (interest_accrued_unposted) with month-end rounding. Migration 0035 adds both columns. |
| Part 7 (penalties) required a repayment posting amendment | Part 5's repayment credited 4020 Penalty Income. With penalty accrual now posting DR 1110 / CR 4020 monthly, repayment had to credit 1110 instead — the same net-to-zero invariant Part 6 established for interest. |
| Part 7 added status_reason, status_reason_code, status_changed_at | ADR-0036 §D7/D11 requires these; Parts 3-4 didn't add them. Part 8 (which is when the last manual transition — suspend/resume — landed) is the natural home. |
| Hardening pass added post-Part 8 | Phase 4 closed the loan feature work and then addressed five security gaps found in review: config fail-closed guards, Flask-Login session invalidation, app.enc_key set-on-connection, GL source-kind validation, rate limits on 2FA verification. All five were latent bugs in code shipped earlier; none added scope, all added robustness. |
| test_gl_entries.py updated to use test.* namespace | The existing GL tests used "test.savings.deposit", "test.x" etc. as sentinels. The KNOWN_SOURCE_KINDS guard added in Part 8 rejected them. Rather than weakening the guard, the guard accepts the reserved test.* prefix (dot required); a test_something typo is still rejected. |
| test_config_guards.py extended from 2 to 10 tests | The initial file tested two guards. Every guard in validate() now has a test, plus a happy-path test to prove the guards don't fire when the config is correct. |
| Five empty service stubs preserved | amortization_service.py, appraisal_service.py, collateral_service.py, disbursement_service.py, restructuring_service.py exist as 0-line files. They predate Phase 4 and were not removed. Deleting or filling them is a Phase 5 housekeeping task. |

## 17. Lessons Learned

### 17.1 A schema-drift defect that only affects sacco_dev is invisible to the test suite


Migration 0033 shipped with a defect that db.create_all() masks: the test database is built from models, the developer database from migrations. If a CHECK, UNIQUE, or FK-action differs between the two, tests pass and the app fails on flask db upgrade.

The correction in 0034 fixed the schema. The guard is tests/architecture/test_schema_matches_migrations.py, which currently compares column existence only — extending it to inspect pg_constraint for contype IN ('c','u','f') is documented as a follow-up. Reviewer attention on new migrations is the only current guard.

Lesson: the test database's db.create_all() shortcut trades speed for coverage of the migration path itself. Trust migrations, not create_all(), for the two databases that matter.

### 17.2 GL source kinds must be validated at the boundary, not enumerated in the test suite


KNOWN_SOURCE_KINDS catches typos at post() time. Before it, a misspelled source_kind created an orphan journal entry — a real accounting event that no service owns, requiring manual reconciliation.

The test.* namespace used by test_gl_entries.py is a legitimate exception. The reserved namespace is a stronger guard than adding "test.savings.deposit", "test.x", etc. to KNOWN_SOURCE_KINDS (which couples test structure to production config). The dot-vs-underscore distinction — test.foo accepted, test_foo rejected — catches the more likely typo.

Lesson: reserved namespaces are stronger than allowlists when the boundary is a typo guard, not an access control.

### 17.3 The accumulator pattern is the correct shape for any daily-accrual / monthly-post system


Interest (Phase 4) and penalties (Phase 4) both use a NUMERIC(18,6) accumulator that rounds only at posting time. This is the same pattern as savings interest (Phase 3, ADR-0024). It solves the fundamental tension: daily accrual needs sub-cent precision to sum correctly across a month, but the balance that a member sees must be exact to the cent.

Lesson: this shape will be the pattern for any future accrual — audit fees, revenue recognition, anything with a daily-accrual/monthly-post cadence. The savings, loan-interest, and loan-penalty implementations are three instantiations of the same idea.

### 17.4 The net-to-zero invariant makes the GL self-checking


For a fully-paid loan, DR 1110 from accrual + CR 1110 from repayment = 0. That's the invariant Part 5 established for interest, and Part 7 applied to penalties (moving penalty CR from 4020 to 1110). If the accrual engine and the repayment engine disagree — one posting to 1110 and the other to 4020 — the invariant breaks, but so does the trial balance. A trial-balance check after every operation catches both.

Lesson: an invariant that ties two independent code paths to a single GL balance is stronger than two separate correctness tests. Design the invariant first, then the tests.

### 17.5 Fail-closed guards must be enforced at startup, not documented


Config comments saying "these must be overridden in production" are not enforcement. validate() running in create_app() is enforcement. A prod deploy that omits SECRET_KEY in env would otherwise silently run with "dev-secret-change-me" — a forgeable session key that every reader of the codebase knows.

The test_config_guards.py file turns each guard into a regression check. Without tests, a future change to validate() could silently weaken a guard.

Lesson: a fail-closed rule that only exists as a docstring is a suggestion. Enforcement is a RuntimeError at the first statement after config load.

### 17.6 Flask-Login session invalidation requires a version snapshot, not a DB delete


Deleting user_sessions rows does not invalidate a Flask-Login cookie — the loader reads the user from the id in the cookie, not from user_sessions. To actually invalidate, the login route snapshots user.token_version into session["_tv"]; the loader compares. Password change bumps the version (as it does for JWT); the next request from any other session rejects.

Lesson: for any authentication mechanism that carries a signed payload in the cookie, the invalidation mechanism must be baked into that payload (the version). A DB-side delete only works for JWT, where the JTI is checked against a Redis blocklist.

### 17.7 The circular-import shape was predictable from the extension pattern


extensions.py imports from limiter.py at module load. If limiter.py ever needs anything from extensions.py at module load, we're in a cycle. The original file's __getattr__ deferral was deliberate; adding module-level limit_login = __getattr__("limiter").limit(...) violated the invariant it established.

Lesson: when a module uses __getattr__ to defer a resolution, do not add module-level expressions that force the resolution at import. Named decorators must be functions or __call__-based proxies — never an expression that evaluates at import time.

### 17.8 A RuntimeError at startup is worth more than a caught exception at runtime


The app.enc_key bug is instructive. crypto.py references current_setting('app.enc_key'), but nothing set the GUC. If any code path had called _encrypt_value, it would have raised unrecognized configuration parameter "app.enc_key" at runtime — a caught exception, potentially masked by a broader try/except somewhere, potentially never noticed.

SET LOCAL app.enc_key in base.py makes this impossible. The startup path is now correct by construction.

Lesson: work that a service depends on being already done (a connection-level setting, a fixture, a migration) should be either enforced by the platform (as SET LOCAL is now) or checked at startup (as run_startup_checks now does). "It works if nothing goes wrong" is a bug waiting to be found.

### 17.9 Fail-closed is a verb, not an adjective


A comment saying "must be overridden in production" is not enforcement. A validate() classmethod invoked by create_app() is enforcement. The Gmail app password sitting in .env (still unrevoked at Phase 4 close) is the operational equivalent: a credential is not revoked by documenting that it should be. Failure to act on either is the same class of bug — a control that exists on paper and not in the running system.

Lesson: an operational or security control that is not backed by a mechanism — a raised exception, a failed login, a revoked credential — is not a control. It's a note. Phase 4's hardening pass was, in part, converting notes into mechanisms.

### 17.10 Duplicated sections and stale forward references

§24 of `18_blueprint_conventions.md` was duplicated during a Phase 3 patch, and §25/§26 each carried a claim that a later phase proved false or superseded. Neither is caught by any test; both are only caught by a review pass.

When patching a doc with a script, always run `Select-String -Pattern "^## \d+\."` and check the section numbers are unique and sequential before committing. When a phase closes, grep the convention docs for the closing phase's name (`"Phase 3 Part 10"`, `"Phase 4 Part 8"`) — any forward reference to that phase is now stale by definition.

## 18. Known Gaps


Tracked in docs/23_handoff.md §8 and docs/phase3_state.md §5. None block Phase 5.
| Gap | Target phase |
|---|---|
| loans.credit_withdrawal, loans.credit_transfer — kinds in KNOWN_SOURCE_KINDS; no service function (ADR-0037 §D6) | Phase 5+ if a tenant requires |
| loans.recovery — kind in KNOWN_SOURCE_KINDS; no service (ADR-0035 §D8) | Phase 5+ if recoveries become common |
| TenantConfig.settings.loan_provision_rates admin UI — currently shell-editable | Phase 5 |
| Arrears report sorted by DPD descending (ADR-0034 §D11) | Phase 5 |
| loan_provisions admin view | Phase 5 |
| Five empty service stubs — amortization_service.py, appraisal_service.py, collateral_service.py, disbursement_service.py, restructuring_service.py | Phase 5 housekeeping |
| penalty_rate_per_day name vs. semantics mismatch (monthly percentage in a "per day" column) | Future migration |
| resume() shifts schedule due dates — multiple suspensions accumulate shifts; historical reconstruction requires audit log | Accepted by design (ADR-0036 §D10) |
| _load_rates silently falls back to defaults if TenantConfig.settings shape changes | Phase 5 (verify TenantConfig shape) |
| _post_interest_repayment mock in Part 6's lifecycle tests | Replace on next touch of Part 6 tests |
| Password history (last 5 disallowed) | Phase 6 |
| Maker-checker workflow gate for large loan transactions (permission exists; no workflow) | Phase 6 |
| Period close / fiscal year locks | Phase 5 Part 4 (ADR-0044) |
| Migration/model drift check extended to CHECK/UNIQUE/FK-action (test exists but doesn't inspect pg_constraint) | Phase 5 or 11 |
| CI wiring for ruff check app tests and ruff format --check app tests (from original handoff §8) | Phase 5 |
| .env git history check + Gmail app password revocation (operational, not code) | Immediate |
| Server-side PDF pipeline for loan statements | Phase 5 / 9 |
| Celery Beat wiring for the three loan CLI jobs | Phase 7 |
| Live payments (MTN MoMo, Airtel Money) | Phase 7 |
| SMS / email notifications on loan events | Phase 7 |
| UMRA returns and regulatory reporting | Phase 9 |
| Member self-service loan portal | Phase 8 |
| NIRA production integration | Phase 8 |

## 19. Sign-Off Checklist


Phase 4 is complete when the following hold. All were verified at closure:

- [x] Eight parts delivered and merged to main.
- [x] Unit + integration + security tests pass on PostgreSQL 17.
- [x] pytest -q reports 1370 passed, 1 skipped.
- [x] Coverage ≥ 70% (CI enforces).
- [x] Migrations apply cleanly on an empty DB.
- [x] flask db heads prints a single line: 0037_loans_provisioning.
- [x] flask db downgrade -1 works and re-upgrade is clean.
- [x] python ops/scripts/check.py shows expected counts on sacco_dev.
- [x] Browser smoke test: create a loan product, file an application, approve it, disburse it, accrue interest, accrue a penalty, provision, repay in full, verify 1110 nets to zero.
- [x] All seven exit criteria verified by named tests.
- [x] CHANGELOG.md has an entry under v0.14.0-phase4.
- [x] Git tag v0.14.0-phase4 created and pushed.
- [x] Docs updated to reflect the release: docs/28_phase4_plan.md, docs/23_handoff.md rolled to Phase 5, docs/phase3_state.md updated, docs/phase4_complete.md created.
- [x] Fail-closed config guards verified by test_config_guards.py.
- [x] Session invalidation verified by the manual test_session_invalidation sequence.
- [x] Startup security checks produce security: log lines on boot.
- [x] ruff check app tests and ruff format --check app tests both green.

## 20. Appendices

## Appendix A — Phase 4 migration sequence


0028_tenant_domains_no_rls (Phase 3 head)

0029_loan_products          — loan_products, loan_product_rates, loan_product_fees
0030_backfill_loan_gl       — backfill 1090, 2050, 5060
0031_loan_applications      — loan_applications, loan_guarantors
0032_loan_approval_threshold — approval_threshold NUMERIC(18,2)
0033_loans                  — loans, loan_schedule, loan_transactions
0034_loans_hardening        — schema-drift corrections to 0033
0035_loans_accrual          — last_accrued_date, interest_accrued_unposted;
                              ck_loan_transactions_kind += 'interest_accrual'
0036_loans_penalty          — days_past_due, penalty_* bookkeeping;
                              loan_products.grace_days, penalty_cap_percent;
                              ck_loan_transactions_kind += 'penalty_accrual'
0037_loans_provisioning     — loan_provisions table;
                              loans.status_reason, status_reason_code,
                              status_changed_at
(head)

## Appendix B — Phase 4 test matrix

| Layer | Files | Count |
|---|---|---|
| Unit — schedule, allocation | 2 | Parts 1, 5 |
| Unit — accrual | 1 | 19 |
| Unit — aging | 1 | 23 |
| Unit — penalty | 1 | 7 |
| Unit — provisioning | 1 | 16 |
| Unit — state machine | 1 | Part 4 |
| Unit — loan product / approval / application / guarantor | 5 | 95 |
| Unit total | ~12 | ~180 |
| Integration — loan accounts, lifecycle | 2 | 10 |
| Integration — accrual | 1 | 12 |
| Integration — penalty | 1 | 12 |
| Integration — provision | 1 | 7 |
| Integration — suspension | 1 | 7 |
| Integration — aging report | 1 | 3 |
| Integration — applications, approval, repayment, products | ~10 | ~120 |
| Integration total | ~17 | ~250 |
| Architecture — config guards | 1 | 10 |
| Architecture — schema drift (existing) | 1 | 2 |
| Security (Phase 3 baseline) | — | 12 |
| Phase 0-3 regression | — | 924 |
| Total |  | 1370 (+1 skipped) |

## Appendix C — Phase 4 git tags

| Tag | Subject |
|---|---|
| v0.14.1-phase4-part1 | Schema + loan products |
| v0.14.2-phase4-part2 | Applications + guarantors |
| v0.14.3-phase4-part3 | Approval workflow |
| v0.14.4-phase4-part4 | Loan accounts + disbursement |
| v0.14.5-phase4-part5 | Repayment + allocation |
| v0.14.6-phase4-part6 | Interest accrual |
| v0.14.7-phase4-part7 | Arrears + penalties |
| v0.14.8-phase4-part8 | Provisioning + suspension |
| v0.14.0-phase4 | Closing sweep (final, includes hardening) |

## Appendix D — Phase 4 repository deltas


**New directories:**

```text
app/tenants/loans/
app/tenants/loans/services/
app/tenants/loans/templates/loans/
app/tenants/loans/templates/loans/products/
app/tenants/loans/templates/loans/applications/
app/tenants/loans/templates/loans/accounts/
app/tenants/loans/templates/loans/reports/
tests/architecture/
```

**New core files:**

```text
app/core/security/session_guard.py
app/core/security/startup_checks.py
```

**Modified core files:**

```text
app/core/models/base.py            — SET LOCAL app.enc_key
app/core/security/gl_service.py    — KNOWN_SOURCE_KINDS, _validate_source_kind
app/config.py                      — validate() classmethods
app/__init__.py                    — config_class.validate(), run_startup_checks,
                                     session["_tv"] version check
app/tenants/identity/routes.py     — rate-limit decorators, session invalidation
wsgi.py                            — fail-closed FLASK_ENV, memoized get_app()
```

**Migrations:** nine new files under `migrations/versions/`.

**Tests:** ~30 new test files (12 unit + ~17 integration + 1 architecture + existing-file extensions).


## Appendix E — Phase 5 handoff


Phase 4 ends with the codebase ready for Phase 5 (Financial statements + bank reconciliation). The working plan is docs/30_phase5_plan.md (to be created). docs/23_handoff.md §7 points at Phase 5.

The Phase 5 decisions that need to be settled before migration 0038_*:

    Financial statement formats. Income statement, balance sheet, cash flow — HTML view, PDF export, or both? Which sections, which subtotals, which comparative periods?

    Bank reconciliation workflow. Import bank feeds (statement CSV/OFX), manual match, auto-match by date+amount+reference. What's the reconciliation status model — matched, unmatched, discrepancy?

    Manual journal entries. Does the platform allow a user to post a journal.adjustment from a UI, or only from a CLI? If from a UI, which permission? Which accounts are protected (e.g., 1110 should not be manually debited)?

    Period close / fiscal year. Does Phase 5 introduce accounting_periods and a close_period() service? Does a lock prevent back-dated entries?

    Bank account GL codes. Currently every bank account points at 1010 Bank - Main. Phase 5 needs per-account codes (or a sub-ledger) for reconciliation to have meaning.

    Report access. report.* permission is declared but currently unused. Phase 5 is where it activates.

Phase 4's lesson applies: write the ADRs before the migration.

## Phase 4 is complete.


The next phase, Phase 5 — Financial statements + bank reconciliation, begins from a tested, well-documented foundation. Phase 5 is scheduled for three to four weeks. Its scope is comparable to Phase 4's: one extended module (accounting), two or three new modules (reports, bank), and roughly four migrations.

The closing document for Phase 5 will follow this same structure.

## How to use this document


Save as docs/phase4_complete.md (already the case), or convert to .docx for circulation to auditors and due-diligence reviewers. Every claim in this document is backed by a specific file, migration, ADR, or test in the repository.

The Phase 0-3 documents follow the same structure. Together, the five form a continuous record from foundation to the first four phases of domain capability. When a claim becomes stale — a file moves, a test count changes, a migration is renamed — correct this document at the same time as the underlying artifact. The durable record is worth the small maintenance cost.

Three facts worth correcting in earlier documents while in the vicinity:

    docs/24_phase3_closure.md says "Eleven new tables" for Phase 3 — the correct count is thirteen. The list in that document was correct; the number was not. Fix it in place.

    Every doc that quotes the Phase 3 test count should say 924 (not the 922 the phase plan forecast).

    docs/23_handoff.md §8 referred to the Phase 4 test suite at 1249 passed as the "Part 6 next" state. That figure is now historical: the phase closed at 1370 passed, 1 skipped. The 1249 number is correct for the Parts 1-5 boundary; it should not be quoted as the final Phase 4 count.

Two open operational items from the Phase 3/4 handoffs remain unresolved as of this document's date: the Gmail app-password credential in .env, and the .env git-history audit. The reader should treat the working .env as untrusted until those are addressed.
