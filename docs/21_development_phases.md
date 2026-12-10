# Development Phases

The SACCO MIS is built in twelve phases. Each phase ends with a concrete
deliverable and explicit exit criteria. Later phases depend on the ones
before them.

**Phase status at a glance:**

| Phase | Focus | Weeks | Status |
|---|---|---|---|
| 0 | Foundations: tenancy, auth, RLS, audit | 2 | Complete |
| 1 | Tenant lifecycle, platform admin, 2FA, features, branches, audit viewer | 4 | Complete |
| 2 | Members + KYC | 2 | Complete |
| 3 | Savings + shares + teller cash | 3 | Complete |
| 4 | Loans | 3–4 | Complete |
| 5 | Financial statements + bank reconciliation | 4–6 | Complete (v0.15.1–v0.15.5) |
| 6 | Group Edition | 2 | Complete (v0.15.7-group-edition) |
| 7 | Payments + notifications | 2 | Complete (SMS notifications only; payments moved to Phase 8) |

| 7.5 | Optional SMS polish (retention, USSD, two-way, SACCO events) | — | Deferred per ADR-0049 §Rollout |
| 8 | Member portal + USSD + API | 2 | Complete (8.1-8.5) |
| 9 | Regulatory returns + compliance + hardening + pen test | 1+2 | In progress (9.1 complete on unblocked scope; 9.2a in progress; 9.2b external-pending) |
| 10 | Pilot | 4 | Pending |
| 11 | GA launch | 1 | Pending |
| 12 | Post-GA roadmap | ongoing | Pending |

MVP = Phases 0-6. Full launch = Phases 0-11.

**Current position:** Phases 0 through 8 complete. Phase 5 (financial
statements, bank reconciliation, journal adjustments, period close,
bank GL codes) tagged v0.15.1 through v0.15.5. Phase 5.5 (UI polish)
tagged v0.15.6-ui-polish. Phase 6 (Group Edition) tagged
v0.15.7-group-edition. Phase 7 (SMS notifications) complete 2026-10-22:
ADR-0048 (Celery infrastructure) + ADR-0049 (SMS delivery pipeline),
migrations 0047-0049. Phase 8 complete: 8.1 (member portal foundation,
migrations 0050-0052), 8.2 (loan application), 8.2.3 (guarantor SMS
consent), 8.3 (REST API v1), 8.4 (USSD gateway), 8.5 (PWA offline
queue); see Phase 8 close sections in docs/23_handoff.md.

Phase 9 (regulatory returns + compliance) in progress. Part 9.1
(UMRA regulatory returns, ADR-0046) complete on unblocked scope:
1a (schema + service, tagged v0.17.0-phase9-part1a), 1b (pipeline +
seed + 1e skeleton), Forms 1-7 generators (S.I. 51/2020 Schedule 4
complete), CSV export adapter + HTTP route, Return 8 (savings
statement, per ADR-0046 amendment 2026-11-03), 1d (lifecycle routes +
detail page), 1e (full dashboard -- deadlines, cross-tenant view).
Open: PDF adapter (blocked on UMRA submission-format answer). Returns
9 (equity) and 10 (annual) deferred with reasons recorded in ADR-0046
amendment 2026-11-03. Part 9.2a (in-repo hardening) in progress;
Part 9.2b (external compliance close) blocked on external
penetration-test procurement.

Migration head 0056_return_defn_filing_window. Test suite 2312 passed, 2 skipped
(verified 2026-11-03; includes Part 1d/1e and T10/T13 tests).

---

## Phase 0 - Foundations - Complete

**Duration:** 2 weeks

**Goal:** Repo, tenancy, auth, RLS, audit log, CI, working demo tenant.

### Delivered

**Repository and tooling**

- GitHub-ready repo layout with app/, migrations/, tests/, ops/, docs/,
  requirements/, .github/workflows/.
- .env.example, .gitignore, .dockerignore, .editorconfig,
  .pre-commit-config.yaml.
- pyproject.toml with ruff, pytest, coverage, and bandit config.
- Makefile with install/dev/test/lint/migrate/seed targets.
- README.md, CONTRIBUTING.md, SECURITY.md, CODE_OF_CONDUCT.md, LICENSE.

**Application factory**

- app/__init__.py with create_app(config_name) and
  _register_blueprints / _register_errors.
- DevConfig, TestConfig, StagingConfig, ProdConfig in app/config.py.
- Extensions wired in app/extensions.py.
- Structured JSON logging with request_id in app/logging.py.
- Blinker signals namespace in app/signals.py.
- Namespaced Redis wrapper in app/redis_client.py.

**Multi-tenancy**

- TenantMixin + SQLAlchemy events in app/core/models/base.py.
- Contextvars in app/core/tenancy/context.py.
- Resolver in app/core/tenancy/resolver.py.
- RLS-aware provisioner in app/core/tenancy/provisioning.py.

**Security**

- Argon2id hashing in app/core/security/passwords.py.
- JWT issue/revoke + token version in app/core/security/tokens.py.
- RBAC with permission strings and decorators in
  app/core/security/rbac.py.
- TOTP scaffolding in app/core/security/totp.py.
- pgcrypto + blind index in app/core/security/crypto.py.
- Vault / AWS SM loader in app/core/security/secrets.py.
- CSP + HSTS + COOP/COEP in app/core/security/headers.py.
- Per-tenant/per-IP limiter in app/core/security/limiter.py.
- Login anomaly scoring in app/core/security/anomaly.py.
- Hash-chained audit log in app/core/security/audit.py.

**Platform and tenant blueprints**

- app/platform/tenants/
- app/platform/status/
- app/tenants/identity/
- app/tenants/dashboard/
- app/tenants/audit/
- app/tenants/accounting/ (schema only)
- app/health/
- app/api/v1/ (placeholder)

**Migrations**

- 0001_initial
- 0002_rls_policies
- 0003_audit_log
- 0004_gl_accounts
- 0005_roles_no_rls

**Tests**

- 135 tests passing on PostgreSQL.
- Multi-tenant isolation, RLS enforcement, audit hash chain,
  field encryption, provisioning.
- Test fixtures in app/conftest.py, re-exported from tests/conftest.py.

**Documentation**

- 25 docs, 12 ADRs.

### Exit criteria - verified

- create_app("dev") returns a working app.
- Migrations apply cleanly, single head.
- flask seed-demo-tenant provisions a full tenant.
- 135 tests pass on PostgreSQL.
- RLS verified.
- Login works end-to-end.

---

## Phase 1 - Tenant lifecycle, platform admin, 2FA, features, branches, audit viewer - Complete

**Duration:** 4 weeks (originally planned as 2; expanded as scope grew)

**Split into 11 parts:**

| # | Part | Status |
|---|---|---|
| 1 | Plans module | Complete |
| 2 | Billing module | Complete |
| 3 | Tenant signup wizard | Complete |
| 4 | Platform admin console | Complete |
| 5 | Impersonation | Complete (merged into Part 4) |
| 6 | Password reset | Complete |
| 7 | 2FA enrolment + recovery codes | Complete |
| 8 | Feature flags | Complete |
| 9 | Branches CRUD | Complete |
| 10 | Audit viewer | Complete |
| 11 | Tests + docs closing sweep | Complete |

### Part 1 - Plans module - Complete

**Goal:** Define subscription tiers and provide admin UI for managing
them. Lay the foundation for SaaS billing.

**Delivered:**

- app/platform/plans/ module.
- Models: Plan, PlanFeature, Subscription.
  - Plan and PlanFeature are platform-scoped (no RLS, ADR-0013).
  - Subscription is tenant-scoped (RLS strict, inherits TenantMixin).
- PlanService (including seed_defaults() for the CLI),
  SubscriptionService.
- Admin UI at /platform/plans/.
- Permissions: plans.read, plans.write.
- Templates: list.html, detail.html, form.html.
- Migration 0006_plans with seeded 4 default plans and 5 features.

### Part 2 - Billing module - Complete

**Goal:** Issue invoices to tenants for their subscription, record
payments against them, provide the invoice and receipt UI.

**Delivered:**

- app/platform/billing/ module.
- Models: Invoice, InvoiceLine, Payment (all tenant-scoped, RLS strict,
  inherit TenantMixin).
- Invoice.invoice_number: INV-YYYY-NNNNNN, unique per tenant.
- Payment.provider_ref: globally unique for idempotency.
- InvoiceService:
  - _next_invoice_number() - sequential per tenant, per year.
  - generate_for_subscription() - with prorated line.
  - mark_paid() - idempotent on provider_ref.
  - void(), list_for_tenant(), get(), overdue_count().
- MomoBillingService - stub for MTN Collections.
- Routes at /platform/billing/:
  - GET  / - list.
  - GET  /<id> - detail.
  - GET  /<id>/receipt - printable receipt.
  - POST /<id>/mark-paid - record a payment.
  - POST /<id>/void - void an invoice.
  - POST /<id>/pay-momo - initiate a MoMo collection.
- Templates: list.html, detail.html, receipt.html.
- Permissions: billing.read, billing.write.
- Migration 0007_billing.
- Tests: tests/integration/test_billing_flow.py (4 tests).

### Part 3 - Tenant signup wizard - Complete

**Goal:** Public, mobile-first, multi-step signup flow that provisions
a new tenant end-to-end.

**Delivered:**

- app/tenants/onboarding/ module.
- Model: TenantSignup (staging table, platform-scoped, no RLS).
- Services:
  - WizardService - session-backed state between steps.
  - VerificationService - Cloudflare Turnstile + email verification
    tokens.
  - VerificationEmailService - sends or logs verification links.
- Routes at /signup/:
  - GET  / - landing page.
  - GET/POST /start - Step 1: organisation details.
  - GET/POST /admin - Step 2: admin account.
  - GET/POST /confirm - Step 3: review + create.
  - GET  /done - success page.
  - GET  /verify-sent - check your email page.
  - GET  /verify/<token> - email verification + provisioning.
- SignupService extended with:
  - create_pending_signup() - stages the signup, sends email.
  - verify_and_provision() - provisions on link click.
  - find_pending_by_token() - lookup helper.
- Mobile-first responsive templates.
- Migration 0008_tenant_signups.
- Tests: tests/integration/test_signup_wizard.py (6 tests).

**Consolidation:**

- Moved TenantSignup from app/platform/tenants/models.py to
  app/tenants/onboarding/models.py (single source of truth).

### Part 4 - Platform admin console - Complete

**Goal:** Split the platform_admin role from tenant_admin, provide a
console for tenant lifecycle and platform staff management, implement
consent-based impersonation with full audit.

**Delivered:**

**Role split (ADR-0017):**

- platform_admin added to app/core/security/rbac.py with an explicit
  permission list.
- plans.* and billing.* moved off tenant_admin.
- ASSIGNABLE_ROLES excludes platform_admin.
- PRIVILEGED_ROLES includes platform_admin.

**Platform admin module (app/platform/admin/):**

- Models: ImpersonationSession (platform-scoped).
- Services:
  - admin_service - platform_metrics(), list_tenants(),
    get_tenant_detail(), suspend_tenant(), activate_tenant(),
    exit_tenant(), change_tenant_plan().
  - impersonation_service - can_impersonate(), start(), current(),
    stop(), is_impersonating(), require_no_impersonation(),
    tenant_consented().
  - platform_user_service - list_staff(), get(), create(), update(),
    deactivate(), reactivate(), count_active() with the
    last-active-admin guard.
- Routes at /platform/admin/:
  - GET  / - landing with metrics.
  - GET  /tenants/ - filterable list.
  - GET  /tenants/<id> - detail.
  - GET/POST /tenants/<id>/suspend.
  - GET/POST /tenants/<id>/exit.
  - GET/POST /tenants/<id>/plan.
  - GET/POST /impersonate/<tenant_id> - start.
  - GET/POST /impersonate/exit - stop.
  - GET  /users/ - staff list.
  - GET/POST /users/new.
  - GET/POST /users/<id>/edit.
  - POST /users/<id>/deactivate.
  - POST /users/<id>/reactivate.
- Templates: 11 files.

**Schema changes (migration 0010_platform_admin):**

- users.tenant_id - now nullable.
- user_sessions.tenant_id - now nullable.
- users and user_sessions RLS policies updated to permit
  tenant_id IS NULL.
- impersonation_sessions created.
- platform_admin role seeded.

**RLS mechanism change (app/core/models/base.py):**

- Replaced the after_begin listener with before_cursor_execute on
  Engine.
- Removed the _rls_applied caching flag. SET LOCAL is now issued
  before every statement.

**Login changes:**

- Login accepts tenant_id=None for platform staff.
- AuthService.authenticate() filters tenant_id IS NULL for platform
  staff.
- Login redirects platform admins to platform_admin.home.
- Logout ends any active impersonation session first.

**Audit changes:**

- tenants and impersonation_sessions added to AUDITED_TABLES.
- _impersonation_context() - every write during impersonation is
  annotated with _impersonation in new_value.

**Jinja global:**

- impersonation_banner() - data for the yellow Impersonating X bar.

**Config:**

- LOGIN_SESSION_PROTECTION is basic in TestConfig.

**Tests:**

- tests/integration/test_platform_admin.py - 18 tests.
- tests/security/test_rls_platform_admin.py - 12 tests.

### Part 5 - Impersonation - Complete

Merged into Part 4. The impersonation flow was tightly coupled to the
tenant detail page and lives in the same blueprint.

### Part 6 - Password reset - Complete

**Goal:** Replace the stubbed password reset flow with a working one.

**Delivered:**

- app/tenants/identity/services/password_reset_service.py:
  - request() - create a reset token for the user.
  - validate() - check the token is valid, unexpired, unused.
  - consume() - update the password, mark used, revoke sessions,
    bump token_version.
  - hash_token() - SHA-256 hex digest.
- app/tenants/identity/services/email_service.py:
  - send() - render template (html + text) and send.
  - send_password_reset() - convenience wrapper.
  - Never raises on SMTP failure. Logs in dev.
- app/tenants/identity/routes.py:
  - GET/POST /auth/forgot-password (rate-limited 5/min).
  - GET/POST /auth/reset-password/<token>.
- app/core/templates/emails/password_reset.html and .txt.
- app/tenants/identity/templates/identity/forgot_password.html.
- app/tenants/identity/templates/identity/reset_password.html.
- Tests: tests/integration/test_password_reset.py (9 tests).

**Security properties:**

- SHA-256 token hash; plaintext exists only in the URL.
- 1-hour expiry.
- Single-use.
- No enumeration (same response for known/unknown email).
- Revokes all sessions on success.

### Part 7 - 2FA enrolment + recovery codes - Complete

**Goal:** Complete the 2FA enrolment workflow. Enforce enrolment for
privileged roles.

**Delivered:**

- app/tenants/identity/models.py: RecoveryCode model.
- migrations/versions/0011_recovery_codes.py.
- app/tenants/identity/services/recovery_code_service.py:
  - generate(user, count=10) - returns plaintext codes.
  - verify(user, code) - single-use consumption.
  - remaining(user) - count of unused codes.
  - revoke_all(user) - delete all.
- app/tenants/identity/routes.py:
  - /auth/2fa/required - enrolment-required page.
  - /auth/2fa/enroll - QR + verify + issue recovery codes.
  - /auth/2fa/recovery-codes - one-time display.
  - /auth/2fa/regenerate-codes - rotate codes.
  - /auth/2fa/disable - requires password.
  - /auth/2fa/recovery - recovery-code login.
- app/tenants/identity/forms.py: TwoFactorEnrollForm,
  RecoveryCodeForm, TwoFactorDisableForm.
- Templates: two_factor_required, two_factor_enroll, recovery_codes,
  two_factor_disable, two_factor_recovery.
- app/config.py: ENFORCE_2FA_FOR_PRIVILEGED (True in prod, False in
  TestConfig).
- Tests: tests/integration/test_two_factor_enrollment.py (9 tests).

### Part 8 - Feature flags - Complete

**Goal:** A per-tenant feature-flag system with enforcement, tenant
self-service, plan reconciliation.

**Delivered:**

- app/tenants/features/ module.
- app/tenants/features/registry.py - 7 flags declared:
  api_access, custom_domain, sms_notifications (plan-gated);
  enforce_2fa (tenant-manageable); bulk_sms, donor_tracking, agm_pack
  (plan-gated, deferred).
- app/tenants/features/models.py: TenantFeatureFlag (moved from
  platform/tenants).
- app/tenants/features/services/feature_service.py:
  - is_enabled(flag).
  - list_for_tenant().
  - set_flag(flag, enabled).
  - reconcile_with_plan(plan, tenant_id=None).
  - Per-request, tenant-keyed cache cleared by teardown_request.
- app/core/security/features.py: @require_feature decorator.
- app/tenants/features/routes.py:
  - GET /features/ - list.
  - POST /features/<flag>/toggle.
  - register_test_routes(app) for test-only routes.
- Templates: list.html, _table.html.
- Permissions: features.read, features.write.
- Tests: tests/integration/test_feature_flags.py (14 tests).

### Part 9 - Branches CRUD - Complete

**Goal:** Full CRUD for tenant branches.

**Delivered:**

- app/tenants/organization/ module.
- Branch model moved from app/platform/tenants/models.py to
  app/tenants/organization/models.py.
- app/tenants/organization/services/branch_service.py - create,
  update, activate, deactivate, delete, ensure_default.
- Routes at /organization/branches/:
  - GET  / - list.
  - GET  /new - create form.
  - POST /new - create.
  - GET  /<id> - detail.
  - GET  /<id>/edit - edit form.
  - POST /<id>/edit - update.
  - POST /<id>/activate.
  - POST /<id>/deactivate.
  - GET  /<id>/delete - delete confirmation.
  - POST /<id>/delete - delete.
- Templates: list.html, _table.html, detail.html, form.html,
  delete.html.
- Permissions: branches.read, branches.write.
- Tests: tests/integration/test_branches_crud.py (16 tests).

**Business rules:**

- code unique per tenant, uppercase, 2-20 chars.
- Cannot deactivate the last active branch.
- Cannot delete a branch with users assigned.
- Every new tenant gets a default HQ branch (via
  BranchService.ensure_default() called from provision_tenant).

### Part 10 - Audit viewer - Complete

**Goal:** Tenant admins and auditors can browse the audit log for
their tenant and verify the hash chain.

**Delivered:**

- app/tenants/audit/permissions.py: audit.read, audit.verify.
- app/tenants/audit/forms.py: AuditFilterForm.
- app/tenants/audit/services/audit_service.py:
  - list_entries() with date/entity/action/user filters.
  - distinct_entities() for the entity dropdown.
  - verify_chain() walks tenant rows, reports hash breaks.
- Routes at /audit/:
  - GET  / - filterable list.
  - GET  /<id> - detail with before/after diff.
  - GET  /verify - hash-chain verification.
- Templates: list.html, detail.html, verify.html.
- Permissions added to rbac.py.
- Tests: tests/integration/test_audit_viewer.py (10 tests).

### Part 11 - Tests + docs closing sweep - Complete

**Goal:** Harden the code, close the coverage gap for @require_feature,
fix deprecation warnings, write the phase closure docs.

**Delivered:**

**Code:**

- Deprecation cleanup. All datetime.utcnow() calls in application code
  replaced with datetime.now(UTC).
- Pool-level RLS reset. app/core/models/base.py gained a
  PoolEvents.checkout listener that resets app.is_platform_admin and
  app.current_tenant on every connection retrieved from the pool.
- Migration hardening. migrations/env.py now asserts that the version
  advances to head after run_migrations().
- Migration workaround script. ops/scripts/migrate.py wraps the
  Alembic Python API.
- @require_feature integration test.
  tests/integration/test_feature_flag_enforcement.py.
- Feature service hardening. reconcile_with_plan accepts tenant_id.
- Feature flag cache correctness. Cache keyed by (tenant_id, flag);
  teardown_request hook; defensive _reset_feature_flags fixture.

**Docs:**

- docs/23_handoff.md updated for Part 11.
- docs/24_phase1_closure.md created.

**Test suite:** 261 passed, 0 failed.

### Exit criteria - verified

- New tenant can self-onboard end-to-end in under 10 minutes.
- 2FA enforced for privileged roles (feature-flagged).
- Password reset works end-to-end.
- All 11 parts delivered and tested.

---

## Phase 2 - Members + KYC - Complete

**Duration:** 2 weeks

**Split into 10 parts:**

| # | Part | Status |
|---|---|---|
| 1 | Schema + numbering | Complete |
| 2 | Member CRUD | Complete |
| 3 | KYC gate + status workflow | Complete |
| 4 | Next of kin + beneficiaries | Complete |
| 5 | Document uploads | Complete |
| 6 | NIN/NIRA + phone normalization | Complete |
| 7 | Search | Complete |
| 8 | Bulk import | Complete |
| 9 | Statement + membership card | Complete |
| 10 | Closing sweep | Complete |

See `docs/24_phase2_closure.md` for the full wrap-up.

### Deliverables

- Member CRUD with per-tenant auto member numbering.
- KYC: NIN, photo, signature, next of kin, beneficiaries.
- Document upload to S3 via presigned URLs.
- NIN validation + NIRA API stub.
- Phone normalization.
- Search with Postgres FTS + pg_trgm.
- Bulk import from Excel with dry-run preview.
- Member status workflow.
- Member statement (PDF).
- Membership card (PDF).
- Field encryption applied to nin_enc and phone_enc.

### Exit criteria

- Import 1,000 members in under 30 seconds.
- Statement matches the GL.
- Encrypted fields retrievable only by authorized roles.
- member_no unique per tenant.

---

## Phase 3 - Savings + shares + teller cash - Complete

**Status:** Complete.

**Duration:** 3 weeks

**Migrations applied:** `0016_branch_columns`, `0017_gl_core`,
`0018_savings`, `0019_shares`, `0020_cash`,
`0021_cash_gl_accounts`, `0022_cash_variance_check`,
`0023_dividends`, `0024_audit_log_no_rls`.

See `docs/26_phase3_plan.md` for the detailed working plan and
`docs/phase3_state.md` for the resume point.

### Parts

| # | Part | Status |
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

### Deliverables

- Savings products (Ordinary, Fixed, Target, Children).
- Savings accounts, deposits, withdrawals (maker-checker above
  threshold).
- Interest accrual (flat / average balance / tiered). Celery Beat
  wiring deferred to Phase 7 — see `docs/phase3_state.md` §5.
- Passbook view + print CSS.
- Share products, purchases, transfers, redemptions.
- Minimum share enforcement.
- Dividend declaration + distribution (largest-remainder
  allocation, ADR-0029).
- Share certificates (HTML with print CSS; server-side PDF
  pipeline is Phase 9 — ADR-0030, ADR-0041 §D1).
- Teller cash session open/close with denomination counts.
- GL posting for every money movement (ADR-0028).

**Deferred from the original plan:**

- Standing orders / recurring deposits — depend on automatic
  execution, which is Phase 7 alongside the payment rails.

### Exit criteria - all four verified

- Interest accrual exact to the cent across month boundaries. ✅
- Concurrent deposits safe (row locks). ✅
- Trial balance balances after every test. ✅
- Cash session closes with zero variance on the happy path. ✅

Each is verified by a named test; see `docs/phase3_state.md` §1.1
for the test references.


---

## Phase 4 - Loans - Complete

> **Eight parts delivered, plus a hardening pass.** See
> `docs/phase4_complete.md` for the full narrative and evidence
> table.
>
> - **Part 1 — Loan products catalogue.** Migrations
>   `0029_loan_products`, `0030_backfill_loan_gl`.
> - **Part 2 — Applications + guarantors.** Migration
>   `0031_loan_applications`.
> - **Part 3 — Approval workflow.** Migration
>   `0032_loan_approval_threshold`.
> - **Part 4 — Loan accounts + disbursement + schedule.** Migrations
>   `0033_loans`, `0034_loans_hardening`.
> - **Part 5 — Repayment posting + allocation.**
> - **Part 6 — Interest accrual.** Migration `0035_loans_accrual`.
> - **Part 7 — Arrears + penalties.** Migration `0036_loans_penalty`.
> - **Part 8 — Provisioning + suspension.** Migration
>   `0037_loans_provisioning`.
> - **Hardening pass** (post-close, no migration): config
>   fail-closed, session invalidation, `SET LOCAL app.enc_key`,
>   `KNOWN_SOURCE_KINDS` validation, 2FA rate limits, `wsgi.py`
>   rewrite, startup checks.
>
> Pre-work record (migrations `0025`–`0027`, ADRs `0038`/`0039`,
> integration interfaces, `demo-reset`/`state` CLI) is documented
> in `docs/29_phase4_scope_amendments.md`.

> **Depends on Phase 3.** Loans disburse cash and post to the
> ledger; the `GLService.post()` primitive and the accounting
> schema arrived in Phase 3 Part 1 (ADR-0028). The four Phase 3
> exit criteria are verified. See `docs/phase3_state.md` for the
> state Phase 4 starts from.

> **Both-editions note.** Loan products and the amortisation
> engine must be edition-agnostic. A lender tenant and a SACCO
> tenant share the same `loan_products`, `loans`, `loan_schedules`,
> and `loan_repayments` tables; they differ only in product
> configuration. See `docs/27_lender_edition_note.md` before
> designing the schema.
>
> Two decisions to make at this phase's kickoff:
> 1. Loan products carry first-class fee definitions, not just an
>    interest rate.
> 2. The amortisation engine supports daily, weekly, and bullet
>    schedules, not just monthly.

**Duration:** 3–4 weeks

### Deliverables

- Loan products with configurable rules. **Done (Part 1).**
- Full lifecycle: apply, review, approve, disburse, repay, close.
  **Done (Parts 2, 3, 4, 5).**
- Amortisation engine — flat and declining; daily, weekly, monthly,
  and bullet frequencies; largest-remainder rounding closes to
  exactly zero. **Done (Parts 1, 4).**
- Guarantors with savings-lock. **Done (Part 2); savings-lock
  enforcement at disbursement (Part 4).** Collateral registry is
  **not in Phase 4 scope** — stub only.
- Repayment allocation (penalty → interest → principal → credit,
  FIFO by bucket). **Done (Part 5).**
- Interest accrual — daily, month-end posting, DR 1110 / CR 4000
  inline; micro-cent accumulator. **Done (Part 6).**
- Penalty accrual — daily, non-compounding base, configurable grace
  and lifetime cap; DR 1110 / CR 4020. **Done (Part 7).**
- Arrears aging (ADR-0035 §D1 buckets). **Done (Part 7).**
- Write-off. **Done (Part 8).** Restructuring and refinancing —
  **stub only** (no workflow; deferred to a future phase if a real
  tenant requires).
- Loan loss provisioning — aging-bucket based, tenant-configurable
  rates with UMRA-typical defaults (ADR-0035). **Done (Part 8).**
  The strict IFRS 9 three-stage ECL model is out of scope for the
  SACCO edition.
- Suspension / resume with DPD freeze (forbearance). **Done
  (Part 8).**
- Aging report (read-only). **Done (Part 8).**
- ~~SMS reminders~~ — deferred to Phase 7.
- Loan statement / passbook (print-CSS, not PDF). **Deferred** —
  Phase 5's SACCO-wide financial statements (ADR-0041) cover
  institution-level reporting; a per-member loan statement remains
  a future addition. Server-side PDF is Phase 9 (ADR-0041 §D1).
- GL posting for every loan event. **Done (Parts 4–8).**

### Exit criteria — all seven verified at close (2026-10-19)

Four criteria were proposed at Part 1 kickoff; three more were added
during Parts 6–8 as the accrual, penalty, and provisioning engines
landed. Per `docs/phase4_complete.md` §2.3:

1. Schedule closes to zero across the full term.
   `tests/unit/test_schedule_service.py`.
2. Allocation sums to the payment exactly.
   `tests/unit/test_loan_allocation.py`.
3. Interest accrual exact to the cent across month boundaries.
   `tests/integration/test_loan_accrual.py::test_accrual_loop_declining_equals_monthly_rate`.
4. Trial balance balances after every loan operation.
   `tests/integration/test_loan_lifecycle.py::test_balanced_after_every_loan_operation`.
5. Penalty does not compound.
   `tests/integration/test_loan_penalty.py::test_penalty_base_excludes_prior_penalty`.
6. Provision run idempotent within a run date.
   `tests/integration/test_loan_provision.py::test_second_run_same_date_is_noop`.
7. A fully-repaid loan nets 1110 to zero.
   `tests/integration/test_loan_lifecycle.py::test_balanced_after_accrual_and_repayment`
   and `test_penalty_repayment_clears_1110_not_4020`.

Each is a named test that runs on every CI push. The Phase 4 exit
criterion "trial balance balances after every loan operation"
(no. 4) is the loan analogue of Phase 3's savings exit criterion
(no. 3 in that phase), and it holds via the same 1110 net-to-zero
invariant documented in the closure narrative.

---

## Phase 5 - Financial statements + bank reconciliation

**Status:** In progress — Parts 1–3 complete. Part 1 tagged
`v0.15.1-phase5-part1` (2026-10-19); Parts 2 and 3 combined-tagged
`v0.15.3-phase5-part3` (2026-10-20). Parts 4 (period close) and 5
(bank GL codes) next.

**Duration:** 4–6 weeks (revised in `docs/30_phase5_plan.md` §8;
original roadmap estimate was 3 weeks).

> **Scope settled (2026-10-19).** The Phase 5 plan
> (`docs/30_phase5_plan.md`) and its five ADRs (0041–0045) settle
> the phase's six open decisions. Compared to the original roadmap
> scope (accounting service layer, manual journal entries, fixed
> asset register, PDF/Excel exports, monthly partitioning, bank
> integration):
>
> - **PDF / Excel exports** — deferred to Phase 9 alongside UMRA
>   returns.
> - **Monthly partitioning of `journal_lines`** — deferred to
>   Phase 11. Originally forecast as `0038_partitions`; that number
>   was claimed by `0038_fix_gl_account_types`, and the four Phase 5
>   migrations that landed since (`0039_bank_reconciliation`,
>   `0040_journal_adjustments`, `0041_journal_adjustment_lines`,
>   plus the not-yet-written `0042_period_close` and
>   `0043_bank_gl_codes`) push the deferred partitions migration to
>   `0044_partitions`.
> - **Fixed asset register + depreciation** — deferred to a future
>   phase.
> - **Audit trail viewer with hash verification** — already
>   shipped in Phase 1 Part 10.
> - **Bank accounts schema** — already reserved in Phase 4
>   pre-work (migrations `0026`, `0027`); the service layer, import
>   pipeline, and reconciliation UI are Phase 5 work.
>
> The rest is delivered in Parts 1–5 as documented in the plan.

### Deliverables

**Part 1 — Financial statements (complete).**
- `app/tenants/reports/` module: read-only, no models.
- Income statement, balance sheet, cash flow — HTML + CSV per
  ADR-0041.
- `report.view` and `report.export` permissions.
- 54 tests, all green at Part 1 close.

**Part 2 — Bank reconciliation (complete).** Tagged within
`v0.15.3-phase5-part3`.
- Migration `0039_bank_reconciliation`: `bank_statement_imports`,
  `bank_statement_lines`, `bank_reconciliations` (all strict RLS). ✅
- Generic CSV importer with header aliasing. Plain callable, not a
  subclass of the Phase 4 `BankStatementImporter` ABC — the ABC was
  a Phase 7 shape; the SACCO edition does not need it. ✅
- Balance-continuity validation at import (ADR-0042 §D2). ✅
- Auto-match by amount + ±1 day window; manual match / unmatch.
  `void` on the statement line was not implemented — it was removed
  from the state machine before shipping (`excluded` covers the
  "should not match" case). ✅
- Finalise writes a `bank_reconciliations` snapshot (frozen GL
  closing, difference, matched/unmatched counts). The
  `bank_accounts.current_balance` cache is not updated on finalise —
  the GL remains the source of truth and `current_balance` is a
  Phase 5 Part 5 concern alongside multi-account support. ✅
- `bank.reconcile` permission only. The plan's `bank.read` split
  did not ship — ADR-0042 §D11 interim gates the whole module on a
  single permission, with Part 5 splitting `bank.accounts.manage`
  off. `bank.read` was dropped. ✅
- Routes: `/bank/`, `/bank/import`, `/bank/imports/<id>`,
  `/bank/imports/<id>/auto-match`,
  `/bank/lines/<id>/match`, `/bank/lines/<id>/unmatch`,
  `/bank/imports/<id>/finalise`. Plus the Part 2.5 bridge
  `/bank/lines/<id>/prepare-adjustment`.
- Tests: 17 bank-specific + 6 bridge = 23 new. ✅

**Part 3 — Manual journal entries (complete).** Tagged within
`v0.15.3-phase5-part3`.
- Migrations `0040_journal_adjustments` (review queue) and
  `0041_journal_adjustment_lines` (`lines` JSONB staging column). ✅
- `journal_adjustments` table at `app/tenants/journal_adjustments/`
  — sibling of `bank/`, `reports/`, not a sub-package of
  `accounting/`. `adjustment_service` implements
  `prepare` / `submit` / `approve` / `reject` / `void` with a
  strict state machine. ✅
- One source kind, `journal.adjustment`, not three subtypes. The
  ADR-0043 §D2 draft proposed `.debit`/`.credit`/`.both` subtypes;
  shipping collapsed them to a single kind because the entry itself
  carries the DR/CR sides and no reporting query needed the split.
  Reintroducing subtypes is trivial if a future ADR requires. ✅
- Permissions: `journal.adjustment.read` / `.prepare` / `.approve`.
  The plan's `journal.post` / `journal.post.protected` names were
  replaced by the three-part split, which expresses maker-checker
  directly. Protected-account override is not in Part 3's shipping
  scope — the line validator accepts any valid GL code, and
  protected-account enforcement (per ADR-0043 §D4) is deferred to
  Part 4 alongside period close, since both concern "should this
  account be touched right now". ✅
- Self-approval refused at the service layer (per-row, not
  per-role) — implemented even though not explicit in the plan.
  `void` reverses at the original `posting_date` so a void nets to
  zero in the same period. ✅
- Manual overrides report — deferred to Part 4 alongside the
  protected-account enforcement.
- Tests: 11 unit + 6 integration + 6 role-smoke = 23 new. ✅

**Part 4 — Period close — Complete** (tagged
`v0.15.4-phase5-part4`, 2026-10-21).
- Migration `0042_period_close`: `accounting_periods` table
  (strict RLS). Renumbered from the plan's `0040`/`0041` —
  `0041_journal_adjustment_lines` claimed the prior slot in Part 3.
  `tenants.fiscal_year_start_month` already existed on
  `tenant_configs` since migration `0001_initial` (ADR-0044 R1).
- `PeriodCloseService.close_month()`, `close_year()`, `reopen()`,
  `is_locked()`, `_build_closing_entry_lines()` (ADR-0044). ✅
- Closing entry per ADR-0044 §D6 (compound DR income / CR expense
  / net to 3000 Retained Earnings). ✅
- `period.close` and `period.reopen` permissions (asymmetric:
  accountant can close, only tenant_admin can reopen). ✅
- CLI: `flask accounting close-month`, `close-year`,
  `reopen-period`. ✅
- UI at `/accounting/periods` — list, close form, detail, reopen
  form; sidebar link gated on `period.close`. ✅
- Adjustments refuse to post into a closed period
  (`AdjustmentService.submit()` and `.approve()` call
  `is_locked()`; raises `period_locked`). ✅
- Provisioning: `provision_tenant(fiscal_year_start_month=1)`
  accepts the parameter; Phase 5 fixes it at 1. ✅
- Tests: 17 unit + 5 integration = 22 new. ✅

**Part 5 — Bank GL codes — Complete** (tagged
`v0.15.5-phase5-part5`, 2026-10-21). Phase 5 closed.
- Migration `0043_bank_gl_codes`: partial unique index on
  `(tenant_id, gl_account_id) WHERE active`; seed one
  `bank_accounts` row per tenant; backfill `4015 Bank Interest
  Income`. Pre-check refuses to proceed if any tenant has
  duplicate active accounts at one GL code (R1.13). ✅
- `BankAccountService` (create, update, deactivate, reactivate)
  with `BankAccountError(BankError)` inheritance, validate-before-
  create ordering, `account_name` default-to-`bank_name`. ✅
- `bank.accounts.manage` permission split from `bank.reconcile`
  (tenant_admin + accountant only; manager reconciles but does not
  configure). ✅
- `/bank/accounts` CRUD: 8 routes, form, 3 templates, sidebar
  section. CLI `flask bank create-account`. ✅
- R1.15 wiring: `reconciliation_service.finalise()` updates
  `bank_accounts.current_balance` from `gl_closing`. ✅
- R1.16: `bank.interest` registered in `KNOWN_SOURCE_KINDS` and
  classified operating. ✅
- R1.14: demo seed corrected — Stanbic @ 1010, Centenary @ 1011
  (distinct GL codes); Part 2 residual fixed (reset deletes
  bank tables before bank_accounts). ✅
- Tests: 20 unit + 3 integration (exit) + 14 HTTP = 37 new.
  Plus targeted regression fixes for cross-test pollution. ✅

### Exit criteria

Seven criteria per `docs/30_phase5_plan.md` §5. Part 1's three are
green at tag `v0.15.1-phase5-part1`. Parts 2 and 3's two are green
at tag `v0.15.3-phase5-part3`. Part 4's one is green at tag
`v0.15.4-phase5-part4`. Part 5's one is green at tag
`v0.15.5-phase5-part5`. **All seven green.**

1. Income statement math correct against hand-computed values.
   `tests/unit/test_income_statement_service.py` — ✅.
2. Balance sheet balances after every operation.
   `tests/integration/test_reports_balance.py::test_balance_sheet_balances_after_every_operation`
   — ✅.
3. Cash flow reconciles to change in cash.
   `tests/unit/test_cash_flow_service.py` — ✅.
4. Bank reconciliation balances to the cent. ✅ Verified by
   `tests/integration/test_bank_import.py::test_import_csv_creates_lines`
   (opening + movements == closing, statement-level continuity)
   and `test_bank_http.py::test_finalise_creates_reconciliation`
   (finalise produces a `bank_reconciliations` row with
   `difference` computed from GL snapshot). The plan's expected
   test name `test_reconciliation_balances_to_the_cent` is not used
   — the guarantee is enforced by the importer's balance-continuity
   check and the finalise's GL snapshot, tested separately.
5. Manual adjustment posts balanced with reason and audit trail. ✅
   Verified by `tests/unit/test_journal_adjustment_service.py`
   (state machine + balancing guard: unbalanced rejected at
   `prepare()`; balanced posted on `approve()`) and
   `test_journal_adjustments.py::test_full_maker_checker_flow`
   (end-to-end prepare → submit → approve → posted JE with
   `source_kind="journal.adjustment"`). The plan's expected test
   name `test_adjustment_posts_and_balances` is not used; the two
   above together enforce the same guarantee.
6. Fiscal year close transfers to retained earnings; reopen
   reverses. ✅ Verified by
   `tests/unit/test_period_close_service.py::test_close_year_posts_closing_entry`
   (compound entry: DR income, CR expense, CR 3000 for the net) and
   `test_reopen_year_reverses_closing_entry` (reopen posts a
   reversal at the original closing-entry posting date). HTTP-level
   twins live in `tests/integration/test_period_close.py`.
7. Two bank accounts reconcile independently. ✅ Verified by
   `tests/integration/test_bank_gl_codes.py::test_two_bank_accounts_reconcile_independently`
   (two accounts at distinct GL codes, each reconciles to its own
   `gl_closing_balance`, each `current_balance` reflects its own
   close). The ADR-0045 §D11 "distinct line on the balance sheet"
   half is deferred to Phase 6+ (R1.15) — `BALANCE_SHEET_SECTIONS`
   is hardcoded, not dynamic over `bank_accounts`.

The Phase 5 exit criteria that appeared in the original roadmap
("hash chain verified on 10k+ rows", "partition creator runs
cleanly for 3 months ahead") moved out: hash-chain verification
shipped in Phase 1 Part 10; partitioning is deferred to Phase 11.

---

## Phase 6 - Group Edition

**Duration:** 2 weeks

### Deliverables

- Cycle CRUD + lifecycle.
- Meetings: schedule, attendance grid, minutes.
- Meeting transaction workflow.
- Cash-box reconciliation at meeting close.
- Fines catalog + recording.
- Social fund + welfare fund.
- Share-out wizard.
- Group roles (chair, secretary, treasurer).
- Print templates: passbook, meeting sheet, share-out sheet.
- Group-specific reports.

### Exit criteria

- A pilot group can complete a full cycle in staging.
- Share-out reconciles: sum(payouts) = closing cash.
- Meeting close blocked on variance.

---

## Phase 7 - Payments + notifications

> **Both-editions note.** Collections (money in) are the SACCO
> priority. Disbursements (money out) are the lender priority.
> If a lender tenant is in the pipeline, outbound MoMo moves into
> this phase alongside collections. See
> `docs/27_lender_edition_note.md`.

**Duration:** 2 weeks

### Deliverables

- MTN MoMo Collections with idempotent callback.
- Airtel Money integration.
- Reconciliation engine.
- SMS via Africa's Talking with per-tenant sender ID.
- Email via SES with DKIM/SPF.
- Notification templates editable per tenant.
- Retry + dead-letter queue.

### Exit criteria

- Sandbox MoMo deposit credits savings + sends SMS.
- Duplicate callback does not double-credit.
- Failed SMS retried with backoff.
- Reconciliation report matches provider statement.

---

## Phase 8 - Member portal + USSD + API

**Duration:** 2 weeks

### Deliverables

- Member portal (login via member number + OTP).
- Balances, statements, loan status, profile, next of kin.
- Online loan application.
- USSD flow.
- Full REST API with OpenAPI 3 spec.
- PWA installable with offline queue base.

### Sub-phases

- [x] 8.1 OTP + portal foundation (2026-10-25)
- [x] 8.2 Online loan application (8.2.1 + 8.2.2 + 8.2.3, 2026-10-25)
- [x] 8.3 REST API v1 (2026-10-27)
- [x] 8.4 USSD gateway (2026-10-27)
- [x] 8.5 PWA offline queue (2026-10-27)
- [ ] 8.6 Integration polish (SMS events, exit criteria) -- partial; see `docs/23_handoff.md` section 8 Phase 8.3-8.5 follow-ups


### Exit criteria

- USSD round-trip in under 3 seconds.
- API covered by integration tests.
- Member can apply for a loan online.
- PWA installs on a phone and queues writes offline.

---

## Phase 9 - Regulatory returns + compliance + hardening

**Duration:** 1+2 weeks (Part 9.1 regulatory returns grew the phase
beyond the original 1-week compliance-only estimate).

### Part 9.1 - Regulatory returns (ADR-0046)

**Status:** Complete on unblocked scope. PDF adapter deferred (blocked on UMRA submission-format answer); Returns 9/10 deferred per ADR-0046.

**Context:** UMRA SACCO regulatory returns per S.I. 51/2020 Schedule 4.
ADR-0046 governs. Source of truth: `docs/regulatory/umra-returns-source.md`.

**Shipped:**

- Part 1a - schema, `ReturnService`, state machine, maker-checker
  approvals. Tagged `v0.17.0-phase9-part1a`.
- Part 1b - generator pipeline (`ReturnGenerator` ABC + `@register`),
  seed script with D5 fail-closed guard, 1e dashboard skeleton.
- D5 gate closed 2026-11-02 - S.I. 51/2020 transcribed, 10 SACCO
  returns seeded, ambiguities A1-A17 documented.
- Seven prescribed Schedule 4 generators (Forms 1-7 of S.I. 51/2020),
  171 tests: risk classification, investment, capital adequacy,
  liquidity, balance sheet, income statement, other disclosures.
- CSV export adapter (tests) + HTTP route + template column.
- Return 8 (savings statement, Reg. 34(5)) generator per ADR-0046
  amendment 2026-11-03.

**Open:**

- Full 1e dashboard - deadline view, "due this month" filter,
  cross-tenant view. Unblocked; ~1 session.
- PDF adapter - blocked on UMRA answer: do they accept PDF
  submissions? If CSV-only or portal-upload, the PDF work is moot.
- Returns 9 (equity) and 10 (annual) - deferred with reasons recorded
  in ADR-0046 amendment 2026-11-03 (Return 9: ambiguous subject per
  source-doc A2; Return 10: needs attachments infrastructure, Phase 10
  scope).

### Part 9.2a - In-repo hardening

**Duration:** ~3-4 days.
**Started:** 2026-11-03 (scoping commit).

**Deliverables (all in-repo, none externally blocked):**

- **[DONE]** Threat model document -- `docs/13_threat_model.md` authored 2026-11-03 (24 threats, 11 accepted risks, 8 open questions in section 8); `docs/08_security.md` section 2 remains the abbreviated summary.
- **[DONE]** Anomaly detection (ADR-0052, `9513b42`).
- **[DONE]** Egress monitoring (ADR-0055, `e3728ea`).
- **[DONE]** Data retention jobs (ADR-0054, `919b537`). Honour `docs/08_security.md` section 6.5 minimums, including the Reg 33(1) 10-year member-account floor.
- **[DONE]** Consent logs + DSR endpoints (ADR-0050, ADR-0051; `ee5bf60`).
- **[DONE]** SBOM + signed container images (ADR-0056, `05464da`).
- **[DONE]** Breach notification runbook (`c638e0c`).
- **[DONE]** Sub-processor list published (`docs/33_subprocessors.md`, `c5e1989`).
- **[DONE]** Compliance checklist document (`docs/34_compliance_checklist.md`, R0 internally signed 2026-11-05; external sign-off pending Phase 9.2b). The per-PR section 12 checklist is not a project sign-off artefact; this document is.

**Shipped 2026-11-03 (session 1 of 9.2a):**

- Threat model v1 (`bedabf1`).
- Route authz coverage architecture test -- T8 code-verified (`0eef308`).
- `_debug_template` removal -- filesystem disclosure fixed (`c73fb6b`).
- T10 Celery tenant isolation -- `ContextTask` clears context on exit (`4776d2d`); ADR-0048 R2.
- T13 audit chain verification -- daily Celery task + 5 tests (`6983396`).
- T9 open redirect closed as no-such-surface (`538e9e8`).

**Exit criteria:**

- All deliverables above present and reviewed.
- `docs/13_threat_model.md` non-stub, accepted-risk register populated.
- Compliance checklist document signed off internally (not by external auditor).

### Part 9.2b - External compliance close

**Duration:** dependent on vendor lead time; not schedulable from the repo alone.
**Blocked by:** external penetration-test procurement (not yet started as of 2026-11-03).

**Deliverables (require external vendor or public publication):**

- External penetration test. Precursor procurement brief at `docs/35_pen_test_procurement.md` (`d649b37`); vendor engagement not yet started.
- Public status page (hosted service, vendor-led).

**Exit criteria:**

- Pen test findings remediated (requires 9.2a hardening + external engagement).
- External compliance checklist signed.
- Runbook dry-run completed (breach notification runbook from 9.2a, exercised end-to-end).

---

## Phase 10 - Pilot

**Duration:** 4 weeks

### Deliverables

- Onboard 3 SACCOs + 5 groups.
- Data migration from Excel / legacy.
- Training sessions.
- In-app guided tours.
- Weekly feedback loop.
- Bug fixes + prioritized enhancements.

### Exit criteria

- 4 consecutive weeks of stable operation.
- Positive feedback.
- No unresolved P1 incidents older than 24 hours.
- NPS above 30.

**Scoped additions (post-pilot, per ADR-0053):**

- **Moneylender edition** -- a third tenant edition alongside SACCO
  and Group, enabling the same underlying accounting and loan engine
  to serve moneylender tenants under the Tier 4 Microfinance
  Institutions and Money Lenders Act, 2016. Scoped in
  `docs/adr/0053-moneylender-edition.md` (Proposed, 2026-11-03).
  Target after 9.2a/9.2b complete and pilot proves the SACCO edition;
  ~3-4 sessions of implementation. Not part of the original Phase 10
  pilot scope -- this section records the scope so the roadmap is
  honest about what comes after pilot.

---

## Phase 11 - GA launch

**Duration:** 1 week

### Deliverables

- Public marketing site + pricing.
- Self-signup live.
- Support tiers active.
- Public status page.
- Onboarding playbook + training materials.
- Changelog + release notes.
- Published roadmap.

### Exit criteria

- First 10 self-serve signups in the first month.
- 99.5% uptime over the pilot month.

---

## Phase 12 - Post-GA roadmap

| Version | Scope | Weeks |
|---|---|---|
| v1.1 | Airtel disbursements, USSD self-service, PWA offline, bank rec UI | 4 |
| v1.2 | NIRA verification, bulk SMS campaigns, mobile app beta | 4 |
| v1.5 | Umbrella/union hierarchy, insurance and welfare module, donor tracking, AGM pack, elections | 8 |
| v2 | Credit scoring, multi-currency, ClickHouse reporting, expansion to KE/TZ | 12 |

---

## How phases work

**Definition of Done for any phase:**

1. All deliverables merged to main with peer review.
2. Unit + integration + security tests pass against Postgres.
3. Migrations apply cleanly on an empty DB and end with a single head.
4. Manual QA checklist passed on staging.
5. Relevant docs updated.
6. Any new ADR written.
7. Staging deploy green; smoke test passed.
8. Exit criteria signed off.

**Phase gates:** no phase starts until the previous one is signed off.
Any exception is documented as an ADR with a mitigation plan.

**Scope discipline:** work not on the phase deliverable list goes to
the backlog. Additions require Product Owner approval and a change to
this document.
