# Repository Structure

The tree on disk at the current migration head. Only files that
exist are marked; later phases add more but the conventions here do
not change.

**Last updated:** 2026-10-24. Phase 6 (v0.15.7) and Phase 7 (v0.16.0) shipped; Phase 8 sub-phase 8.1 is next. This tree is annotated through Phase 5 in detail; Phases 6-7 summarize at directory level with pointers to ADR-0047 and ADR-0049.

---

## 1. Top-level layout

```
sacco_mis/
├── app/                    Application package
├── migrations/             Alembic migration history
├── tests/                  Top-level tests + factories
├── ops/                    Docker, K8s, Terraform, scripts
├── docs/                   Design docs + ADRs
├── requirements/           Pinned dependencies
├── .github/                CI/CD workflows
├── .env.example            Template for local .env
├── .gitignore
├── .dockerignore
├── .editorconfig
├── .pre-commit-config.yaml
├── pyproject.toml          Ruff, pytest, coverage, bandit config
├── alembic.ini             Alembic config (at repo root)
├── gunicorn.conf.py
├── docker-compose.yml
├── Makefile
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── CODE_OF_CONDUCT.md
├── LICENSE
├── check_admin.py          Dev RBAC diagnostic (RLS-aware)
├── start.ps1               One-shot local setup & run script
├── trace_hang.py           Diagnostic script for pytest hangs
└── wsgi.py                 WSGI entry point (used by Gunicorn)
```

---

## 2. `app/` — Application package


**Recent additions (Phases 6-9, not fully tree-annotated below):**
- `app/tasks/` - Celery task infrastructure (Phase 7.0). Contents:
  `celery_app.py`, `__init__.py` (register_all_tasks), `notification_tasks.py`
  (deliver_sms, dispatch_due_sms, dispatch_meeting_reminders), `audit_verifier.py`
  (verify_audit_chain, Phase 9.2a T13), `queues.py` (queue name constants).
- `app/tenants/notifications/
app/tenants/portal/
app/tenants/ussd/` - Phase 7 SMS pipeline. Contents: `models.py`
  (four SMS tables), `services/sms_service.py`, `services/africastalking_adapter.py`,
  `templates/sms/*.txt`, `routes.py`, three admin templates. Follows the same
  module shape as the tenants/ submodules below.
- `app/tenants/group/` - Phase 6 Group Edition (12 tables, 9 services,
  34 routes). Design in ADR-0047; shipped summary in docs/23_handoff.md
  "Phase 6 close" section. Not duplicated in this tree.

```
app/
├── __init__.py             create_app() factory
├── config.py               Dev / Test / Staging / Prod configs
├── extensions.py           db, migrate, login, csrf, jwt, mail, limiter,
│                           celery_init_app
├── cli.py                  Flask CLI commands
├── logging.py              Structured JSON logs + request id
├── signals.py              blinker signals namespace
├── redis_client.py         NamespacedRedis wrapper with socket timeouts
├── dev_sqlite.py           Optional SQLite dev shim (kept for reference)
├── conftest.py             Shared pytest fixtures
│
├── core/                   Cross-cutting foundation (see §2.1)
├── platform/               SaaS operator modules (see §2.2)
├── tenants/                Tenant-scoped business modules (see §2.3)
├── api/                    REST API + webhooks (see §2.4)
├── health/                 Liveness + readiness (see §2.5)
│
├── i18n/                   (Phase 2+) translations
├── static/                 Global static (Bootstrap, app.css, app.js)
└── templates/              (unused; see core/templates/)
```

---

### 2.1 `app/core/` — Cross-cutting foundation

```
app/core/
├── __init__.py
├── models/
│   ├── __init__.py
│   ├── base.py             Base, TimestampMixin, SoftDeleteMixin,
│   │                       TenantMixin
│   │                       - before_flush: stamps tenant_id
│   │                       - do_orm_execute: filters SELECTs
│   │                       - Engine.before_cursor_execute:
│   │                         applies SET LOCAL for app.current_tenant,
│   │                         app.is_platform_admin, and app.enc_key
│   │                         (Phase 4 added app.enc_key)
│   │                       - PoolEvents.checkout:
│   │                         resets RLS session variables on checkout
│   │                       - honors `include_all_tenants` execution opt
│   └── mixins.py
├── tenancy/
│   ├── __init__.py
│   ├── context.py          contextvars:
│   │                       - tenant (set/get/clear)
│   │                       - is_platform_admin (set/get/clear)
│   ├── resolver.py         JWT → header → subdomain → domain → dev
│   ├── mixins.py
│   └── provisioning.py     provision_tenant() — RLS-aware
├── security/
│   ├── __init__.py
│   ├── passwords.py        Argon2id hash / verify / needs_rehash
│   ├── tokens.py           JWT issue / revoke, token_version
│   ├── rbac.py             ROLE_PERMISSIONS + decorators
│   │                       - platform_admin role and platform.* perms
│   │                       - default-role fallback ("member")
│   │                       - trailing wildcard (resource.*)
│   │                       - leading wildcard (*.read)
│   ├── totp.py             2FA helpers
│   ├── features.py         @require_feature decorator (Phase 1 Part 8)
│   ├── crypto.py           pgcrypto + blind index
│   ├── secrets.py          Vault / AWS SM loader
│   ├── headers.py          CSP, HSTS, COOP/COEP
│   ├── limiter.py          Key function for the rate limiter
│   ├── anomaly.py          Login anomaly scoring
│   ├── session_guard.py    invalidate_all_sessions_for_user()       (Phase 4 hardening)
│   ├── startup_checks.py   run_startup_checks(app)                   (Phase 4 hardening)
│   └── audit.py            Hash-chained audit via SQLAlchemy events
│                           - global chain
│                           - two-phase capture (before_flush /
│                             after_flush)
│                           - impersonation context via `_impersonation`
│                             reserved key
├── repositories/
│   ├── __init__.py
│   └── base.py             BaseRepository[Model]
├── services/
│   ├── __init__.py
│   └── base.py             BaseService
├── forms/
│   ├── __init__.py
│   └── base.py             BaseForm
├── utils/
│   ├── __init__.py
│   ├── decorators.py
│   ├── validators.py       NIN, phone, slug
│   ├── formatters.py       ugx(), money(); Jinja filters
│   ├── money.py            Decimal helpers
│   ├── dates.py            UTC / local helpers
│   ├── pagination.py
│   ├── idempotency.py
│   └── request_id.py
└── templates/
    ├── layouts/
    │   ├── base.html       Root layout (Bootstrap)
    │   ├── auth_layout.html
    │   ├── group_layout.html
    │   └── print_layout.html
    ├── components/
    │   ├── flash.html
    │   └── pagination.html
    ├── errors/
    │   ├── 400.html
    │   ├── 401.html
    │   ├── 403.html
    │   ├── 404.html
    │   ├── 429.html
    │   └── 500.html
    └── emails/
        ├── base.html
        ├── signature.html
        └── password_reset.html  + password_reset.txt
```

---

### 2.2 `app/platform/` — SaaS operator modules

```
app/platform/
├── __init__.py
│
├── admin/                  Phase 1 Part 4
│   ├── __init__.py         exports bp
│   ├── blueprint.py        name="platform_admin"
│   ├── routes.py           all /platform/admin/* routes
│   ├── forms.py            SuspendForm, ExitForm, PlanChangeForm,
│   │                       ImpersonateForm, PlatformUserForm
│   ├── permissions.py      platform.* constants
│   ├── models.py           ImpersonationSession
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── admin_service.py        tenant list/metrics/lifecycle
│   │   ├── impersonation_service.py consent-based impersonation
│   │   └── platform_user_service.py platform staff CRUD
│   ├── templates/admin/
│   │   ├── _nav.html
│   │   ├── home.html
│   │   ├── tenants/
│   │   │   ├── list.html
│   │   │   ├── detail.html
│   │   │   ├── suspend.html
│   │   │   ├── exit.html
│   │   │   └── plan_change.html
│   │   ├── impersonate/
│   │   │   ├── start.html
│   │   │   └── no_consent.html
│   │   └── users/
│   │       ├── list.html
│   │       └── form.html
│   ├── static/             (empty; reserved)
│   └── tests/              (route tests live in tests/integration/)
│
├── tenants/
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           list / signup / view / suspend
│   ├── forms.py            TenantSignupForm, TenantSuspendForm
│   ├── permissions.py
│   ├── models.py           Tenant, TenantConfig, TenantDomain,
│   │                       TenantFeatureFlag (moved out), Branch (moved out)
│   │                       (TenantSignup moved to app/tenants/onboarding/)
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── tenant_service.py
│   │   ├── provisioning_service.py
│   │   ├── signup_service.py     quick path + wizard path
│   │   └── plan_service.py       re-export
│   ├── templates/tenants/
│   │   ├── list.html
│   │   ├── signup.html
│   │   ├── detail.html
│   │   └── suspend.html
│   └── tests/
│       └── test_provisioning.py
│
├── plans/                  Phase 1 Part 1
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py
│   ├── forms.py
│   ├── permissions.py      plans.read, plans.write
│   ├── models.py           Plan, PlanFeature, Subscription
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   └── plan_service.py PlanService, SubscriptionService
│   ├── templates/plans/
│   │   ├── list.html
│   │   ├── detail.html
│   │   ├── form.html
│   │   └── index.html      (placeholder)
│   └── tests/
│
├── billing/                Phase 1 Part 2
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           list, detail, receipt, mark-paid, void,
│   │                       pay-momo
│   ├── forms.py            MarkPaidForm, VoidForm, MomoForm
│   ├── permissions.py      billing.read, billing.write
│   ├── models.py           Invoice, InvoiceLine, Payment
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── invoice_service.py     InvoiceService
│   │   └── momo_billing_service.py MomoBillingService (stub)
│   ├── templates/billing/
│   │   ├── list.html
│   │   ├── detail.html
│   │   └── receipt.html
│   └── tests/
│       └── __init__.py
│
├── status/
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py
│   └── templates/status/
│       └── public.html
│
├── impersonation/          superseded — lives in admin/
├── usage/                  Phase 1
├── support/                Phase 1
├── announcements/          Phase 11
└── analytics/              Phase 11
```

---

### 2.3 `app/tenants/` — Tenant-scoped business modules

```
app/tenants/
├── __init__.py
│
├── identity/               Phase 0 + Parts 4, 6, 7
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           login (tenant + platform admin),
│   │                       2FA, logout, profile, password reset,
│   │                       2FA enrolment, recovery codes
│   ├── forms.py            LoginForm, TwoFactorForm,
│   │                       ChangePasswordForm, ForgotPasswordForm,
│   │                       ResetPasswordForm, TwoFactorEnrollForm,
│   │                       RecoveryCodeForm, TwoFactorDisableForm
│   ├── permissions.py
│   ├── models.py           Role, User, UserSession, PasswordReset,
│   │                       RecoveryCode
│   │                       - User.tenant_id nullable
│   │                       - UserSession.tenant_id nullable
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── auth_service.py       authenticate(tenant_id=None)
│   │   ├── session_service.py
│   │   ├── role_service.py
│   │   ├── totp_service.py
│   │   ├── otp_service.py        OtpService (portal OTP)
│   │   ├── email_service.py      EmailService (password reset email)
│   │   ├── password_reset_service.py PasswordResetService
│   │   └── recovery_code_service.py RecoveryCodeService
│   ├── templates/identity/
│   │   ├── login.html
│   │   ├── two_factor.html
│   │   ├── two_factor_setup.html
│   │   ├── two_factor_enroll.html
│   │   ├── two_factor_disable.html
│   │   ├── two_factor_recovery.html
│   │   ├── two_factor_required.html
│   │   ├── recovery_codes.html
│   │   ├── profile.html
│   │   ├── forgot_password.html
│   │   └── reset_password.html
│   └── tests/
│       ├── test_login.py
│       └── test_auth_service.py
│
├── dashboard/
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py
│   └── templates/dashboard/
│       └── index.html
│
├── audit/                  Phase 0 + Part 10
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           list / detail / verify
│   ├── forms.py            AuditFilterForm
│   ├── permissions.py      audit.read, audit.verify
│   ├── models.py           AuditLog
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── audit_service.py list_entries, verify_chain (tenant-scoped)
│   │   └── audit_verifier.py verify_global_chain (global, Phase 9.2a T13)
│   └── templates/audit/
│       ├── list.html
│       ├── detail.html
│       └── verify.html
│
├── accounting/             Phase 3 Part 1; Part 4 adds periods
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           /accounting/ (redirect),
│   │                       /accounting/trial-balance,
│   │                       /accounting/periods (list, close, detail, reopen)
│   ├── permissions.py      accounting.read, accounting.post,
│   │                       period.close, period.reopen (Part 4)
│   ├── models.py           GLAccount, JournalEntry, JournalLine,
│   │                       AccountingPeriod (Part 4)
│   ├── forms.py            ClosePeriodForm, ReopenPeriodForm (Part 4)
│   ├── services/
│   │   ├── __init__.py
│   │   ├── gl_service.py            post(), reverse();
│   │   │                             KNOWN_SOURCE_KINDS + _validate_source_kind()
│   │   │                             (Phase 4 Part 8, ADR-0037 §D11);
│   │   │                             `period.close` (Part 4)
│   │   ├── trial_balance_service.py compute()
│   │   └── period_close_service.py  close_month, close_year, reopen,
│   │                             is_locked; PeriodError (Part 4, ADR-0044)
│   └── templates/accounting/
│       ├── trial_balance.html
│       ├── periods_list.html
│       ├── period_close.html
│       ├── period_detail.html
│       └── period_reopen.html
│
├── onboarding/             Phase 1 Part 3
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           landing, step1, step2, step3,
│   │                       verify_sent, verify, done
│   ├── forms.py            Step1Form, Step2Form, Step3Form
│   ├── permissions.py      (none — public module)
│   ├── models.py           TenantSignup
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── wizard_service.py       WizardService
│   │   ├── verification_service.py VerificationService
│   │   └── email_service.py        VerificationEmailService
│   └── templates/onboarding/
│       ├── base.html
│       ├── landing.html
│       ├── step1.html
│       ├── step2.html
│       ├── step3.html
│       ├── done.html
│       ├── verify_sent.html
│       └── partials/
│           ├── _steps.html
│           └── _field.html
│
├── organization/           Phase 1 Part 9
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           10 routes for branches CRUD
│   ├── forms.py            BranchForm, DeleteBranchForm
│   ├── permissions.py      branches.read, branches.write
│   ├── models.py           Branch (moved from platform/tenants)
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   └── branch_service.py BranchService, BranchError
│   └── templates/organization/
│       ├── list.html
│       ├── _table.html
│       ├── detail.html
│       ├── form.html
│       └── delete.html
│
├── features/               Phase 1 Part 8
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           list, toggle, register_test_routes
│   ├── forms.py            ToggleFeatureForm
│   ├── permissions.py      features.read, features.write
│   ├── models.py           TenantFeatureFlag (moved from platform/tenants)
│   ├── registry.py         FLAGS, FeatureSpec
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   └── feature_service.py FeatureService, FeatureError
│   ├── templates/features/
│   │   ├── list.html
│   │   └── _table.html
│   └── tests/
│
├── members/                Phase 2 complete
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           list, detail, create, edit, status,
│   │                       delete, statement, card, import,
│   │                       search
│   ├── forms.py            MemberForm, StatusChangeForm,
│   │                       NextOfKinForm, BeneficiaryForm,
│   │                       ImportUploadForm
│   ├── permissions.py      members.read, members.write,
│   │                       members.delete, members.import,
│   │                       members.pii.read
│   ├── models.py           Member, NextOfKin, Beneficiary,
│   │                       MemberDocument
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── member_number_service.py  ADR-0020
│   │   ├── kyc_service.py            ADR-0021
│   │   ├── member_service.py         ADR-0023
│   │   ├── document_service.py       ADR-0022
│   │   ├── import_service.py
│   │   ├── search_service.py
│   │   └── statement_service.py
│   ├── templates/members/  list, detail, form, import,
│   │                       import_preview, statement, card
│   ├── static/members/     members.css, import_wizard.js,
│   │                       upload.js
│   └── tests/
├── savings/                Phase 3
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           15 routes: products, accounts,
│   │                       deposit, withdraw, close
│   ├── forms.py            ProductForm, RateForm, OpenAccountForm,
│   │                       CloseAccountForm, DepositForm,
│   │                       WithdrawForm
│   ├── permissions.py      savings.read, savings.transact,
│   │                       savings.approve,
│   │                       savings.product.manage
│   ├── models.py           SavingsProduct, SavingsProductRate,
│   │                       SavingsAccount, SavingsTransaction
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── product_service.py
│   │   ├── account_service.py
│   │   ├── transaction_service.py
│   │   ├── maker_checker_service.py
│   │   └── interest_service.py
│   └── templates/savings/
│       ├── products/
│       │   ├── list.html
│       │   ├── form.html
│       │   └── detail.html
│       └── accounts/
│           ├── list.html
│           ├── form.html
│           ├── detail.html
│           ├── deposit.html
│           └── withdraw.html
├── shares/                 Phase 3
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           12 routes: products, accounts,
│   │                       purchase, redeem, transfer, register
│   ├── forms.py            ShareProductForm, PurchaseForm,
│   │                       RedeemForm, TransferForm
│   ├── permissions.py      shares.read, shares.transact,
│   │                       shares.product.manage,
│   │                       shares.override_minimum
│   ├── models.py           ShareProduct, ShareAccount,
│   │                       ShareTransaction
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── product_service.py
│   │   ├── account_service.py
│   │   ├── transaction_service.py
│   │   ├── dividend_service.py        (Part 6a)
│   │   ├── certificate_service.py     (Part 6b)
│   │   └── statement_service.py       (Part 9)
│   └── templates/shares/
│       ├── products/
│       │   ├── list.html
│       │   └── form.html
│       ├── accounts/
│       │   ├── list.html
│       │   └── detail.html
│       ├── buy.html
│       ├── redeem.html
│       ├── transfer.html
│       └── register.html
├── cash/                   Phase 3
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           7 routes: sessions, open, close,
│   │                       force-close, movements
│   ├── forms.py            OpenSessionForm, CloseSessionForm,
│   │                       ForceCloseForm, MovementForm;
│   │                       _DenominationsMixin
│   ├── permissions.py      cash.read, cash.session.open,
│   │                       cash.session.close,
│   │                       cash.variance.override
│   ├── models.py           CashSession, CashMovement
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── movement_service.py
│   │   └── session_service.py
│   └── templates/cash/
│       ├── sessions.html
│       ├── session_detail.html
│       ├── session_open.html
│       ├── movements.html
│       └── denominations.html
├── loans/                  Phase 4 (Parts 1–8 complete)
│   ├── __init__.py
│   ├── blueprint.py
│   ├── routes.py           27 routes: products (4),
│   │                       applications (11), guarantors (4),
│   │                       loan accounts (7), aging report (1)
│   ├── forms.py            LoanProductForm, LoanApplicationForm,
│   │                       GuarantorForm, ReviewForm, RejectionForm,
│   │                       DisbursementForm, RepaymentForm, WriteOffForm
│   ├── permissions.py      loans.read, loans.apply, loans.review,
│   │                       loans.approve, loans.approve.large,
│   │                       loans.reject, loans.product.manage,
│   │                       loans.disburse, loans.writeoff, loans.repay,
│   │                       loans.restructure, loans.provision.run
│   ├── models.py           LoanProduct, LoanProductRate,
│   │                       LoanProductFee, LoanApplication,
│   │                       LoanGuarantor, Loan, LoanSchedule,
│   │                       LoanTransaction, LoanProvision
│   ├── README.md
│   ├── services/
│   │   ├── __init__.py
│   │   ├── product_service.py
│   │   ├── schedule_service.py       build_schedule + largest-remainder (Part 1)
│   │   ├── application_service.py    _VALID_TRANSITIONS table +
│   │   │                             full state machine per ADR-0036
│   │   ├── guarantor_service.py
│   │   ├── approval_service.py       tiered approval per ADR-0032
│   │   ├── loan_service.py           create_from_application, disburse,
│   │   │                             close, write_off, suspend, resume (Parts 4,8)
│   │   ├── allocation.py             pure allocate() (Part 5, ADR-0033 §D8)
│   │   ├── repayment_service.py      post() (Part 5)
│   │   ├── accrual_service.py        daily interest accrual (Part 6, ADR-0031 §D7)
│   │   ├── aging.py                  compute_dpd, aging_bucket, recompute_and_apply (Part 7)
│   │   ├── penalty_service.py        daily penalty accrual (Part 7, ADR-0034)
│   │   ├── provision_service.py      compute_required, run_provision (Part 8, ADR-0035)
│   │   ├── amortization_service.py   ── pre-existing (0 lines)
│   │   ├── appraisal_service.py      ── pre-existing (0 lines)
│   │   ├── collateral_service.py     ── pre-existing (0 lines)
│   │   ├── disbursement_service.py   ── pre-existing (0 lines; logic in loan_service)
│   │   └── restructuring_service.py  ── pre-existing (0 lines)
│   └── templates/loans/
│       ├── products/
│       │   ├── list.html
│       │   ├── form.html
│       │   └── detail.html
│       ├── applications/
│       │   ├── list.html
│       │   ├── form.html
│       │   ├── detail.html
│       │   ├── _guarantors.html
│       │   ├── review.html
│       │   └── reject.html
│       ├── accounts/
│       │   ├── list.html
│       │   ├── detail.html
│       │   ├── disburse.html
│       │   ├── repay.html
│       │   └── write_off.html
│       ├── schedule.html
│       └── reports/
│           └── aging.html            (Part 8, ADR-0035 §D10)
├── bank/                   Phase 5 Parts 2 and 5 complete
│   ├── __init__.py
│   ├── blueprint.py        name="bank", url_prefix="/bank"
│   ├── routes.py           index, import, detail, auto-match,
│   │                       match-manual, unmatch, finalise,
│   │                       prepare-adjustment bridge
│   ├── forms.py            ImportForm, MatchForm
│   ├── permissions.py      bank.reconcile
│   ├── classification.py   BankError, ImportStatus, LineStatus,
│   │                       ReconciliationStatus, labels, badges
│   ├── models.py           BankStatementImport, BankStatementLine,
│   │                       BankReconciliation
│   ├── services/
│   │   ├── __init__.py
│   │   ├── importer_service.py       CSV import + header aliasing +
│   │   │                             balance continuity + sha256 dedup
│   │   ├── reconciliation_service.py auto_match, match_manually,
│   │   │                             unmatch, finalise; also sets
│   │   │                             bank_accounts.current_balance
│   │   │                             on finalise (R1.15)
│   │   └── bank_account_service.py   create, update, deactivate,
│   │                               reactivate; BankAccountError
│   └── templates/bank/
│       ├── index.html
│       ├── import.html
│       ├── detail.html
│       ├── accounts_list.html
│       ├── accounts_form.html
│       └── accounts_detail.html
├── journal_adjustments/    Phase 5 Part 3 complete
│   ├── __init__.py
│   ├── blueprint.py        name="journal_adjustments",
│   │                       url_prefix="/accounting/journal-adjustments"
│   ├── routes.py           index, new (prefill-aware), detail,
│   │                       submit, approve, reject, void
│   ├── forms.py            AdjustmentForm
│   ├── permissions.py      JOURNAL_READ / JOURNAL_PREPARE /
│   │                       JOURNAL_APPROVE
│   ├── classification.py   JournalAdjustmentError, status enums,
│   │                       labels, badges
│   ├── models.py           JournalAdjustment (lines JSONB from 0041)
│   ├── services/
│   │   ├── __init__.py
│   │   └── adjustment_service.py   prepare, submit, approve,
│   │                               reject, void; state machine
│   │                               draft → pending_approval →
│   │                               posted | rejected → voided
│   └── templates/journal_adjustments/
│       ├── index.html
│       ├── new.html
│       └── detail.html
├── group/                  Phase 6 complete v0.15.7 (12 tables, 9 services, 34 routes; schema in ADR-0047)
├── payments/               deferred to post-GA (roadmap v1.1); scaffold only
├── notifications/          Phase 7 complete v0.16.0 (5 tables; schema in ADR-0049)
├── reports/                Phase 5 Part 1 complete
│   ├── __init__.py         Module docstring (read-only; no models)
│   ├── blueprint.py        name="reports", url_prefix="/reports"
│   ├── routes.py           /reports/ (index), /income-statement,
│   │                       /balance-sheet, /cash-flow (each + ?format=csv)
│   ├── forms.py            ReportPeriodForm, ReportAsOfForm
│   ├── permissions.py      report.view, report.export
│   ├── classification.py   CASH_ACCOUNTS, CASH_FLOW_CATEGORY,
│   │                       CASH_FLOW_LABELS,
│   │                       INCOME_STATEMENT_SECTIONS,
│   │                       BALANCE_SHEET_SECTIONS;
│   │                       ReportError
│   ├── services/
│   │   ├── __init__.py
│   │   ├── period.py                    ReportPeriod dataclass,
│   │   │                                prior_period(),
│   │   │                                prior_fiscal_year_end()
│   │   ├── income_statement_service.py  IncomeStatementService.compute()
│   │   ├── balance_sheet_service.py     BalanceSheetService.compute()
│   │   └── cash_flow_service.py         CashFlowService.compute()
│   └── templates/reports/
│       ├── index.html
│       ├── income_statement.html
│       ├── balance_sheet.html
│       ├── cash_flow.html
│       └── _period_picker.html
├── compliance/             Phase 9
├── portal/                 Phase 8.1 + 8.2.1 + 8.2.2
│   ├── __init__.py
│   ├── blueprint.py                     blueprint + per-request hooks
│   ├── context.py                       current_member ContextVar +
│   │                                    session helpers
│   ├── decorators.py                    @portal_login_required,
│   │                                    @portal_api_login_required
│   ├── forms.py                         PortalLoginForm,
│   │                                    PortalVerifyForm,
│   │                                    PortalLoanApplicationForm,
│   │                                    PortalGuarantorForm
│   ├── routes.py                        login/verify/logout,
│   │                                    dashboard/savings/shares,
│   │                                    loans list + detail,
│   │                                    loan_apply, guarantor add/remove
│   ├── api.py                           JSON bridge /portal/api/*
│   │                                    (ADR-0050 R6)
│   └── templates/portal/
│       ├── base.html
│       ├── login.html
│       ├── verify.html
│       ├── dashboard.html
│       ├── savings.html
│       ├── shares.html
│       ├── loans.html
│       ├── loan_detail.html             disbursed loans (8.1.4)
│       ├── loan_apply.html              draft application (8.2.1)
│       └── loan_application_detail.html guarantor nomination (8.2.2)
├── ussd/                   Phase 8
└── help/                   Phase 11
```

---

### 2.4 `app/api/` — REST API + webhooks

```
app/api/
├── __init__.py
└── v1/
    ├── __init__.py
    ├── blueprint.py
    ├── routes.py           /ping (Phase 0 placeholder)
    ├── routes/             Phase 8
    ├── schemas/            Phase 8
    ├── middleware/         Phase 8
    └── openapi.yaml        Phase 8
```

---

### 2.5 `app/health/`

```
app/health/
├── __init__.py
├── blueprint.py
├── routes.py               /live, /ready
└── tests/
    ├── __init__.py
    └── test_health.py      8 tests
```

---

## 3. `migrations/`

```
migrations/
├── env.py                  Reads Flask app config; reuses the CLI's
│                           app context if one is already active;
│                           asserts version advances to head after
│                           run_migrations (Phase 1 Part 11)
├── script.py.mako
└── versions/
    ├── 0001_initial.py               Tenancy + identity + audit schema
    ├── 0002_rls_policies.py          RLS on tenant-scoped tables
    ├── 0003_audit_log.py             audit_log + RLS
    ├── 0004_gl_accounts.py           gl_accounts + RLS
    ├── 0005_roles_no_rls.py          Remove RLS from roles (ADR-0011)
    ├── 0006_plans.py                 plans, plan_features, subscriptions
    ├── 0007_billing.py               invoices, invoice_lines, payments
    ├── 0008_tenant_signups.py        tenant_signups staging table
    ├── 0009_billing_hardening.py     invoice_lines.quantity → Integer
    ├── 0010_platform_admin.py        nullable tenant_id on users /
    │                                 user_sessions; RLS relaxation;
    │                                 impersonation_sessions; seed the
    │                                 platform_admin role
    ├── 0011_recovery_codes.py        recovery_codes table + RLS
    ├── 0012_members.py               members, next_of_kin,
    │                                 beneficiaries, member_documents
    │                                 (Phase 2 Part 1)
    ├── 0013_uploaded_by_nullable.py  member_documents.uploaded_by
    │                                 becomes nullable
    ├── 0014_phone_hash_index.py      index on (tenant_id, phone_hash)
    ├── 0015_gender_widen.py          members.gender widened to 20
    ├── 0016_branch_columns.py        branches.address, branches.phone
    ├── 0017_gl_core.py               journal_entries, journal_lines
    ├── 0018_savings.py               savings_products,
    │                                 savings_product_rates,
    │                                 savings_accounts,
    │                                 savings_transactions
    ├── 0019_shares.py                share_products,
    │                                 share_accounts,
    │                                 share_transactions
    ├── 0020_cash.py                  cash_sessions,
    │                                 cash_movements
    ├── 0021_cash_gl_accounts.py      Backfill 4030 / 5050 for
    │                                 pre-Phase-3 tenants
    ├── 0022_cash_variance_check.py   Relax the variance-reason
    │                                 CHECK on cash_sessions
    ├── 0023_dividends.py             dividend_declarations,
    │                                 dividend_allocations
    ├── 0024_audit_log_no_rls.py      Drop RLS on audit_log
    ├── 0025_tenant_columns.py        country_code, entity_type,
    │                                 parent_tenant_id on tenants (ADR-0038)
    ├── 0026_bank_accounts.py         bank_accounts table (ADR-0039)
    ├── 0027_backfill_bank_gl.py      1050 Bank - In Transit,
    │                                 5051 Bank Charges
    ├── 0028_tenant_domains_no_rls.py Disable RLS on tenant_domains
    │                                 (ADR-0040)
    ├── 0029_loan_products.py         loan_products, loan_product_rates,
    │                                 loan_product_fees (Phase 4 Part 1)
    ├── 0030_backfill_loan_gl.py      1090, 2050, 5060 (Phase 4 Part 1)
    ├── 0031_loan_applications.py     loan_applications, loan_guarantors
    │                                 (Phase 4 Part 2)
    ├── 0032_loan_approval_threshold.py  approval_threshold on
    │                                 loan_products (Phase 4 Part 3)
    ├── 0033_loans.py                 loans, loan_schedule,
    │                                 loan_transactions (Phase 4 Part 4)
    ├── 0034_loans_hardening.py       CHECKs, UNIQUE (tenant_id,
    │                                 application_id), FK ON DELETE
    │                                 SET NULL, RLS policy fix (Part 4)
    ├── 0035_loans_accrual.py         last_accrued_date,
    │                                 interest_accrued_unposted;
    │                                 kind += 'interest_accrual' (Part 6)
    ├── 0036_loans_penalty.py         penalty bookkeeping columns;
    │                                 kind += 'penalty_accrual' (Part 7)
    ├── 0037_loans_provisioning.py    loan_provisions table;
    │                                 status_reason, status_reason_code,
    │                                 status_changed_at (Part 8)
    ├── 0038_fix_gl_account_types.py  Correct types on 1090 (ASSET→asset),
    │                                 2050 (LIABILITY→liability),
    │                                 5060 (EXPENSE→income) — Phase 5
    │                                 Part 1 (Phase 4 seed-bug fix)
    ├── 0039_bank_reconciliation.py   bank_statement_imports,
    │                                 bank_statement_lines,
    │                                 bank_reconciliations
    │                                 (all strict RLS) — Phase 5 Part 2
    ├── 0040_journal_adjustments.py   journal_adjustments review queue
    │                                 (strict RLS) — Phase 5 Part 3
    ├── 0041_journal_adjustment_lines.py  journal_adjustments.lines
    │                                  JSONB staging column —
    │                                  Phase 5 Part 3
    ├── 0042_period_close.py             accounting_periods
                                          (strict RLS) —
                                          Phase 5 Part 4
    └── 0043_bank_gl_codes.py            ux_bank_accounts_tenant_gl_active;
                                          4015 Bank Interest Income backfill —
                                          Phase 5 Part 5
```

Head is a single revision: `0060_egress_events`. Migrations 0044-0046 add the Phase 6 group tables, 0047-0048 add Phase 7 SMS tables, and 0049 adds the platform_admin RLS branch. Full migration chain is in docs/14_runbook.md §5.
---

## 4. `tests/`

```
tests/
├── conftest.py             Re-exports fixtures from app/conftest.py
├── factories/
│   ├── __init__.py
│   ├── tenant.py           make_tenant()
│   └── user.py             make_user()
├── integration/
│   ├── test_members_crud.py              Phase 2
│   ├── test_member_lifecycle.py          Phase 2
│   ├── test_kin_beneficiaries.py         Phase 2
│   ├── test_document_uploads.py          Phase 2
│   ├── test_member_search.py             Phase 2
│   ├── test_member_import.py             Phase 2
│   ├── test_statement_card.py            Phase 2
│   ├── test_gl_entries.py                Phase 3 Part 1 (14 tests)
│   ├── test_trial_balance.py             Phase 3 Part 1 (11 tests)
│   ├── test_savings_products.py          Phase 3 Part 2 (18 tests)
│   ├── test_savings_accounts.py          Phase 3 Part 2 (15 tests)
│   ├── test_savings_transactions.py      Phase 3 Part 3 (21 tests)
│   ├── test_interest_posting.py          Phase 3 Part 4 (13 tests)
│   ├── test_shares_products_accounts.py  Phase 3 Part 5 (14 tests)
│   ├── test_shares_transactions.py       Phase 3 Part 5 (19 tests)
│   ├── test_shares_http.py               Phase 3 Part 5 (9 tests)
│   ├── test_cash_session.py              Phase 3 Part 7 (17 tests)
│   ├── test_cash_http.py                 Phase 3 Part 7 (8 tests)
│   ├── test_dividend_service.py          Phase 3 Part 6a (13 tests)
│   ├── test_dividend_http.py             Phase 3 Part 6a (5 tests)
│   ├── test_certificate_service.py       Phase 3 Part 6b (13 tests)
│   ├── test_certificate_http.py          Phase 3 Part 6b (5 tests)
│   ├── test_passbook.py                  Phase 3 Part 9 (6 tests)
│   ├── test_share_statement.py           Phase 3 Part 9 (7 tests)
│   ├── test_ui_smoke.py                  Phase 3 post-close + Phase 4 (7)
│   ├── test_role_smoke.py                Phase 3 post-close + Phase 5 (98)
│   ├── test_platform_admin.py            Phase 1 Part 4 + Phase 4 (18)
│   ├── test_platform_ui_smoke.py         Phase 4 pre-condition (27 + 1 skip)
│   ├── test_tenant_domains.py            Phase 4 pre-condition (4)
│   ├── test_loan_products.py             Phase 4 Part 1 (8)
│   ├── test_loan_product_gl.py           Phase 4 Part 1 (5)
│   ├── test_loan_applications.py         Phase 4 Part 2 (8)
│   ├── test_loan_guarantors.py           Phase 4 Part 2 (5)
│   ├── test_loan_approval.py             Phase 4 Part 3 (9)
│   ├── test_loan_accounts.py             Phase 4 Part 4 (5)
│   ├── test_loan_repayments.py           Phase 4 Part 5 (8)
│   ├── test_loan_accrual.py              Phase 4 Part 6 (12)
│   ├── test_loan_lifecycle.py            Phase 4 Parts 6–8 (5)
│   ├── test_loan_penalty.py              Phase 4 Part 7 (12)
│   ├── test_loan_provision.py            Phase 4 Part 8 (7)
│   ├── test_loan_suspension.py           Phase 4 Part 8 (7)
│   ├── test_loan_aging_report.py         Phase 4 Part 8 (3)
│   ├── test_reports_http.py              Phase 5 Part 1 (3)
│   ├── test_reports_income_statement.py  Phase 5 Part 1 (4)
│   ├── test_reports_balance_sheet.py     Phase 5 Part 1 (3)
│   ├── test_reports_balance.py           Phase 5 Part 1 exit criterion (2)
│   └── test_reports_cash_flow.py         Phase 5 Part 1 (3)
│   ├── test_bank_import.py               Phase 5 Part 2 (10)
│   ├── test_bank_http.py                 Phase 5 Part 2 (7)
│   ├── test_bank_adjustment_bridge.py    Phase 5 Part 2.5 (6)
│   ├── test_journal_adjustments.py       Phase 5 Part 3 (6 integration)
│   ├── test_period_close.py            Phase 5 Part 4 (5 integration)
│   ├── test_bank_gl_codes.py            Phase 5 Part 5 (3, exit criterion)
│   └── test_bank_accounts_http.py       Phase 5 Part 5 (14 HTTP)
├── unit/
│   ├── test_dates.py                   8 tests
│   ├── test_money.py                   8 tests
│   ├── test_pagination.py              12 tests
│   ├── test_passwords.py               8 tests
│   ├── test_rbac.py                    49 tests
│   ├── test_validators.py              NIN, phone, slug
│   ├── test_gl_posting.py              Phase 3 Part 1 (35 tests)
│   ├── test_maker_checker_service.py   Phase 3 Part 3 (14 tests)
│   ├── test_savings_product_service.py Phase 3 Part 2 (22 tests)
│   ├── test_savings_account_service.py Phase 3 Part 2 (16 tests)
│   ├── test_savings_transaction_service.py Phase 3 Part 3 (12 tests)
│   ├── test_interest_service.py        Phase 3 Part 4 (22 tests)
│   ├── test_shares_product_service.py  Phase 3 Part 5 (21 tests)
│   ├── test_variance_arithmetic.py     Phase 3 Part 7 (30 tests)
│   ├── test_dividend_allocation.py     Phase 3 Part 6a (22 tests)
│   ├── test_import_parsing.py          Phase 2
│   ├── test_member_state_machine.py    Phase 2
│   ├── test_phone_validation.py        Phase 2
│   ├── test_kyc_service.py             Phase 2
│   ├── test_storage_keys.py            Phase 1
│   ├── test_search_detection.py        Phase 2
│   ├── test_beneficiary_shares.py      Phase 3 Part 6a
│   ├── test_loan_product_service.py    Phase 4 Part 1 (15 tests)
│   ├── test_application_service.py     Phase 4 Part 2 (16 tests)
│   ├── test_guarantor_service.py       Phase 4 Part 2 (11 tests)
│   ├── test_approval_service.py        Phase 4 Part 3 (25 tests)
│   ├── test_loan_allocation.py         Phase 4 Part 5 (10 tests)
│   ├── test_loan_accrual.py            Phase 4 Part 6 (19 tests)
│   ├── test_aging.py                   Phase 4 Part 7 (23 tests)
│   ├── test_loan_penalty.py            Phase 4 Part 7 (7 tests)
│   ├── test_provisioning.py            Phase 4 Part 8 (16 tests)
│   ├── test_reports_classification.py  Phase 5 Part 1 (5 tests)
│   ├── test_report_period.py           Phase 5 Part 1 (14 tests)
│   ├── test_income_statement_service.py Phase 5 Part 1 (6 tests)
│   ├── test_balance_sheet_service.py   Phase 5 Part 1 (6 tests)
│   ├── test_cash_flow_service.py       Phase 5 Part 1 (8 tests)
│   ├── test_journal_adjustment_service.py Phase 5 Part 3 (11 tests)
│   ├── test_period_close_service.py    Phase 5 Part 4 (17 tests)
│   └── test_bank_account_service.py    Phase 5 Part 5 (20 tests)
├── architecture/
│   ├── test_schema_matches_migrations.py  Column drift guard (Phase 3)
│   ├── test_integrations_importable.py    Interface importability (Phase 4 pre-work)
│   └── test_config_guards.py              Fail-closed config guards (Phase 4 hardening)
│
└── security/
    ├── test_audit_hash_chain.py        Verifies the global chain
    ├── test_field_encryption.py        Blind index behavior
    ├── test_rls_enforced.py            Postgres RLS behaviour
    └── test_rls_invariants.py          15 invariant tests
```
**Total: 2400 passed, 4 skipped** as of 2026-11-04. The 2
skips are the diagnostic-only authz-coverage test plus a documented empty parametrize in
`test_platform_ui_smoke.py` (`PLATFORM_POST_ROUTES` is intentionally
empty until per-route form fields are verified).

**IMPORTANT — `tests/conftest.py` imports fixtures BY NAME, not via
`from app.conftest import *`.** Python's star import skips every
name starting with an underscore. Four autouse fixtures in
`app/conftest.py` are underscore-prefixed
(`_reset_tenancy_context`, `_reset_rls_session_vars`,
`_reset_feature_flags`, `_wipe_tenant_tables`) and a star import
silently drops all four for the entire `tests/` directory. Tests
under `app/**/tests/` inherit directly and are unaffected. That
asymmetry caused a multi-hour member-leak debug in Phase 4 Part 2.
When a new autouse fixture lands in `app/conftest.py`, add it to
`tests/conftest.py` by name.

### Fixture design (IMPORTANT)

The `app` fixture **does NOT hold an app context while yielding**. It
enters a short-lived context for setup, exits it, yields the app, and
enters another short-lived context for teardown.

This avoids a deadlock with pytest-flask's autouse
`_configure_application` fixture: if `app` held a context across the
test, pytest-flask would nest its own context and the stack would be
popped in the wrong order.

Rules:

- Tests that need `current_app` or a live DB session **open their own
  context**: `with app.app_context():` inside the test body.
- Fixtures that yield ORM objects (`tenant`, `seed_user`) DO hold an
  app context for the duration of the test, so the object stays bound
  to a session.
- Never nest `app.app_context()` inside another `app.app_context()`.
  Flask allows it, but framework code (pytest-flask, Celery, Alembic)
  can rely on stack position and misbehave.

The `use_tenant` context manager (in `app/conftest.py`) sets the
contextvar and issues `SET LOCAL app.current_tenant`. Integration
tests use it to scope a block to a specific tenant.

### Autouse fixtures

Four test-scoped autouse fixtures reset shared state before and
after every test:

- `_reset_tenancy_context` — clears the tenant and platform-admin
  contextvars.
- `_reset_rls_session_vars` — issues `SET LOCAL` to reset the RLS
  session variables.
- `_reset_feature_flags` — wipes `tenant_feature_flags` across all
  tenants (via the platform-admin branch of RLS) and clears the
  per-request flag cache.
- `_wipe_tenant_tables` — the central wipe. Uses `DELETE` (not
  `TRUNCATE`) with `set_platform_admin(True)` set so the
  `before_cursor_execute` listener issues `SET LOCAL
  app.is_platform_admin = 'true'` before each statement, bypassing
  RLS. `session.remove()` and `engine.dispose()` before the
  `engine.begin()` block release locks the prior test's connection
  was holding. See `docs/23_handoff.md` §8 for why TRUNCATE hangs
  (ACCESS EXCLUSIVE lock contention) and DELETE does not.

`app/conftest.py` maintains `TENANT_TABLES`, the list of tenant-scoped
tables that receive RLS in the test DB:

```python
TENANT_TABLES = [
    "tenant_configs",
    # "tenant_domains" deliberately absent — ADR-0040, migration 0028.
    # The resolver reads it before any tenant context exists; RLS
    # cannot scope it.
    "tenant_feature_flags",
    "branches",
    "users",                # NULLABLE_TENANT_TABLES
    "user_sessions",        # NULLABLE_TENANT_TABLES
    "password_resets",
    "recovery_codes",
    # "audit_log" deliberately absent — migration 0024_audit_log_no_rls
    # dropped RLS on it. The hash chain is global, not per-tenant.
    "gl_accounts",
    "subscriptions",
    "invoices",
    "invoice_lines",
    "payments",
    # Phase 2
    "members",
    "next_of_kin",
    "beneficiaries",
    "member_documents",
    # Phase 3 Part 1
    "journal_entries",
    "journal_lines",
    # Phase 3 Parts 2–4
    "savings_products",
    "savings_product_rates",
    "savings_accounts",
    "savings_transactions",
    # Phase 3 Part 5
    "share_products",
    "share_accounts",
    "share_transactions",
    # Phase 3 Part 6
    "dividend_declarations",
    "dividend_allocations",
    # Phase 3 Part 7
    "cash_sessions",
    "cash_movements",
    # Phase 4 Part 1
    "loan_products",
    "loan_product_rates",
    "loan_product_fees",
    # Phase 4 Part 2
    "loan_applications",
    "loan_guarantors",
    # Phase 4 Part 4
    "loan_transactions",
    "loan_schedule",
    "loans",
    # Phase 4 Part 8
    "loan_provisions",
    # Phase 5 Part 2
    "bank_statement_imports",
    "bank_statement_lines",
    "bank_reconciliations",
    # Phase 5 Part 3
    "journal_adjustments",
    # Phase 5 Part 4
    "accounting_periods",
    # Phase 6 (item 11, commit 26390a6)
    "group_cycles",
    "group_meetings",
    "group_attendance",
    "group_meeting_entries",
    "group_fines_catalog",
    "group_fines_applied",
    "group_positions",
    "group_loans",
    "group_loan_repayments",
    "group_shareout_runs",
    "group_shareout_payouts",
    "group_fund_transactions",
]

NULLABLE_TENANT_TABLES = {"users", "user_sessions"}
```

**Platform-scoped tables are deliberately excluded** from the list,
because they have no RLS policy to reapply: `tenants`, `roles`,
`plans`, `plan_features`, `tenant_signups`, `impersonation_sessions`,
`alembic_version`.

When a new tenant-scoped table is added, it must be appended here.
When it allows `tenant_id = NULL`, add it to `NULLABLE_TENANT_TABLES`
as well.

---

## 5. `ops/`

```
ops/
├── docker/
│   ├── Dockerfile
│   ├── Dockerfile.worker
│   ├── entrypoint.sh
│   └── nginx.conf
├── k8s/                    Phase 11
├── terraform/              Phase 11
└── scripts/
    ├── setup-dev.ps1       One-shot Windows dev bootstrap
    ├── reset-dev-db.ps1
    ├── reset-test-db.ps1
    ├── migrate.py          Alembic Python API workaround for the
    │                       `flask db upgrade` silent failure
    ├── check.py            Demo-tenant health report
    ├── check_docs.py       Docs consistency checker (validates
    │                       migration head, test count, ADR
    │                       cross-references against live state)
    ├── list_routes.py      URL map dump, optionally filtered
    │
    ├── fix_adr_formatting.py        legacy doc fixers
    ├── fix-adr-0029.py              (consolidate to check_docs +
    ├── fix_adr_0035.py               normalise_docs + new_adr
    ├── fix_adr_0039.py               in a later phase; see
    ├── fix_adr_0039_residual.py      docs/23_handoff.md §8)
    ├── fix_23_handoff.py
    ├── fix_escaped_adrs.py
    ├── fix_mojibake.py              CP1251 mojibake repair for docs/*.md
    ├── fix_tree_fences.py
    └── normalise_tree_doc.py
```

---

## 6. `docs/`

```
docs/
├── 00_overview.md                      placeholder
├── 01_vision_scope.md                  done
├── 02_personas_journeys.md             done
├── 03_domain_glossary.md               done
├── 04_functional_spec_sacco.md         Phase 2 sections done; Phase 3 sections pending
├── 05_functional_spec_group.md         Group Edition spec (Phase 6 draft v0.1)
├── 06_data_model.md                    done (Phase 5 Part 3 close)
├── 07_multi_tenancy.md                 done
├── 08_security.md                      done
├── 09_scalability.md                   done
├── 10_api_spec.yaml                    placeholder (Phase 8)
├── 11_integrations.md                  placeholder (Phase 7)
├── 12_regulatory_mapping.md            placeholder (Phase 9)
├── 13_threat_model.md                  placeholder (Phase 9)
├── 14_runbook.md                       done (Phase 3 migration gotchas noted)
├── 15_onboarding_playbook.md           placeholder (Phase 11)
├── 16_pricing.md                       placeholder (Phase 11)
├── 17_roadmap.md                       done
├── 18_blueprint_conventions.md         done
├── 19_implementation_document.md       done (needs Phase 3 as-built sections)
├── 20_repository_structure.md          done (this file)
├── 21_development_phases.md            done (Phase 5 Part 3 close)
├── 22_expanded_repository_tree.md      done (Phase 5 Part 3 close)
├── 23_handoff.md                       done (Phase 5 Part 3 close)
├── 24_phase1_closure.md                done
├── 24_phase2_closure.md                done
├── 25_phase2_plan.md                   done (superseded)
├── 26_phase3_plan.md                   done
├── 27_lender_edition_note.md           done
├── phase3_state.md                     done (Phase 4 close)
├── 24_phase3_closure.md                done
├── 28_phase4_plan.md                   done (Phase 4 close)
├── 29_phase4_scope_amendments.md       done
├── 30_phase5_plan.md                   done (Phase 5 Part 3 close)
├── phase4_complete.md                  done (Phase 4 close; auditor-facing)
└── adr/
    ├── 0001-modular-monolith.md
    ├── 0002-multi-tenancy-rls.md
    ├── 0003-blueprint-template-ownership.md
    ├── 0004-celery-queues.md              placeholder (Phase 7)
    ├── 0005-postgres-partitioning.md      placeholder (Phase 5)
    ├── 0006-pgcrypto-blind-index.md
    ├── 0007-argon2id-passwords.md
    ├── 0008-server-side-sessions.md
    ├── 0009-jinja-htmx-over-spa.md
    ├── 0010-momo-idempotency.md           placeholder (Phase 7)
    ├── 0011-roles-no-rls.md
    ├── 0012-set-local-for-rls.md
    ├── 0013-plans-not-rls.md
    ├── 0014-invoice-numbering.md
    ├── 0015-signup-lifecycle.md
    ├── 0016-rls-after-begin-listener.md   historical; superseded
    ├── 0017-platform-admin-role-split.md
    ├── 0018-platform-admin-rls-context.md
    ├── 0019-flask-login-session-protection.md
    ├── 0020-member-numbering.md
    ├── 0021-nin-validation.md
    ├── 0022-document-storage-layout.md
    ├── 0023-member-status-workflow.md
    ├── 0024-interest-accrual.md           Phase 3
    ├── 0025-maker-checker.md              Phase 3
    ├── 0026-share-minimum-enforcement.md  Phase 3
    ├── 0027-cash-session-variance.md      Phase 3
    ├── 0028-gl-posting-timing.md          Phase 3
    ├── 0029-dividend-declaration-and-allocation.md  Phase 3
    ├── 0030-share-certificate-format.md   Phase 3
    ├── 0031-loan-interest-method.md       Phase 4
    ├── 0032-loan-approval-workflow.md     Phase 4
    ├── 0033-repayment-allocation-order.md Phase 4
    ├── 0034-arrears-and-penalties.md      Phase 4
    ├── 0035-loan-loss-provisioning.md     Phase 4
    ├── 0036-loan-status-workflow.md       Phase 4
    ├── 0037-loan-gl-posting-map.md        Phase 4
    ├── 0038-tenant-hierarchy-and-multicountry.md    Phase 4 pre-work
    ├── 0039-bank-accounts-and-integration-interfaces.md  Phase 4 pre-work
    ├── 0040-rls-applies-to-tenant-data-only.md      Phase 4 pre-condition
    ├── 0041-financial-statement-formats.md          Phase 5
    ├── 0042-bank-reconciliation-workflow.md         Phase 5
    ├── 0043-manual-journal-entries.md               Phase 5
    ├── 0044-period-close-and-fiscal-year-locks.md   Phase 5
    └── 0045-bank-account-gl-codes.md                Phase 5
```

---

## 7. `requirements/`

```
requirements/
├── base.txt                Runtime dependencies
├── dev.txt                 base + pytest, ruff, bandit, pre-commit
├── test.txt                Alias for dev
└── prod.txt                base + gunicorn, boto3, otel, sentry
```

---

## 8. `.github/`

```
.github/
└── workflows/
    ├── ci.yml                  Lint, test, bandit, pip-audit, Trivy
    ├── security-scan.yml       Weekly scheduled security scan
    ├── cd-staging.yml          Phase 11
    └── cd-prod.yml             Phase 11
```

---

## 9. Blueprint conventions in practice

Every blueprint under `app/platform/`, `app/tenants/`, `app/api/v1/`,
and `app/health/` follows the same layout:

```
<blueprint>/
├── __init__.py             from .blueprint import bp
├── blueprint.py            defines bp; imports routes at bottom
├── routes.py               from .blueprint import bp
├── forms.py                optional
├── permissions.py          optional
├── models.py               optional, only if the blueprint owns tables
├── README.md               responsibilities, models, events
├── services/
│   └── <service>.py
├── templates/<blueprint>/  only in the blueprint's template_folder
├── static/                 optional
└── tests/
    └── test_*.py
```

Two rules that prevent the bugs we already hit:

1. `routes.py` imports `bp` from `.blueprint`, **never** from `.`.
2. The `from . import routes` line lives **at the bottom** of
   `blueprint.py`, after `bp = Blueprint(...)`.

See `docs/18_blueprint_conventions.md`.

---

## 10. Where the code lives for common tasks

| Task | File |
|---|---|
| Add a route to a module | `<blueprint>/routes.py` |
| Add a form | `<blueprint>/forms.py` |
| Add a model | `<blueprint>/models.py` (and a migration) |
| Add business logic | `<blueprint>/services/<service>.py` |
| Add a permission | `<blueprint>/permissions.py` and `app/core/security/rbac.py` |
| Add a template | `<blueprint>/templates/<blueprint>/<name>.html` |
| Add a test | `<blueprint>/tests/test_<thing>.py` |
| Register a blueprint | `app/__init__.py` → `_register_blueprints` |
| Add a CLI command | `app/cli.py` |
| Add a signal | `app/signals.py` |
| Add a config value | `app/config.py` |
| Add a new shared helper | `app/core/utils/` |
| Add a new security primitive | `app/core/security/` |
| Add a new tenancy behaviour | `app/core/tenancy/` |
| Add a new tenant-scoped table | Migration + `TENANT_TABLES` in `app/conftest.py` |
| Add a new platform-scoped table | Migration + ADR explaining why no RLS |
| Add a new public route | Add the endpoint to `public` in `_install_request_hooks` |
| Add a fixture | `app/conftest.py` and — if it is autouse — add it BY NAME to `tests/conftest.py`'s explicit import list (do not use `import *`; see §4 note) |
| Add a tenant-scoped table | Migration + `TENANT_TABLES` in `app/conftest.py` + `_WIPE_ORDER` + `AUDITED_TABLES` |

### Platform admin console workflow

When adding a new platform admin action:

1. **Permission** — declare in `app/platform/admin/permissions.py`
   and add to `platform_admin` in `app/core/security/rbac.py`.
2. **Service** — add a function to `admin_service.py`,
   `impersonation_service.py`, or `platform_user_service.py`. Do not
   put business logic in the route.
3. **Form** — if user input is required, add a WTForms class in
   `forms.py`. Otherwise just accept URL params.
4. **Route** — add to `routes.py` with `@login_required` +
   `@require_permission(...)`. If the action must not be performed
   during impersonation, call `ImpersonationService.require_no_impersonation()`.
5. **Template** — add to `templates/admin/`.
6. **Test** — add to `tests/integration/test_platform_admin.py` with
   the same fixture pattern as the existing tests.
7. **Audit** — nothing to do. The audit listener picks up the write
   automatically. If the action creates a tenant-scoped row, verify
   the `tenant_id` is set.

### Feature flag workflow

When adding a new feature flag:

1. **Registry** — add a `FeatureSpec` entry to `FLAGS` in
   `app/tenants/features/registry.py`.
2. **Plan feature** — if the flag is plan-gated, add the corresponding
   `PlanFeature` to the plans that should enable it (via
   `PlanService.seed_defaults`).
3. **Enforcement** — decorate the route or decorate the check with
   `@require_feature("<flag_name>")` from `app/core/security/features.py`.
4. **Test** — add a test to `tests/integration/test_feature_flags.py`
   and, if the flag gates a route, `tests/integration/test_feature_flag_enforcement.py`.

---

## 11. Directory naming rules

- **snake_case** for Python modules and directories.
- **Plural** for tables and model directories (`members`, `loans`).
- **Singular** for individual modules that represent one concept
  (`dashboard`, `audit`, `onboarding`, `admin`, `organization`,
  `features`).
- **One blueprint per folder** under `app/platform/`, `app/tenants/`,
  `app/api/v1/`, or `app/health/`.
- **Templates subfolder matches blueprint short name**
  (`app/tenants/identity/templates/identity/login.html`,
  `app/platform/plans/templates/plans/list.html`,
  `app/platform/billing/templates/billing/list.html`,
  `app/tenants/onboarding/templates/onboarding/landing.html`,
  `app/platform/admin/templates/admin/home.html`,
  `app/tenants/organization/templates/organization/list.html`,
  `app/tenants/features/templates/features/list.html`).
- **Test files** use the `test_` prefix, and mirror the module they
  cover.

---

## 12. Verifying the layout after changes

```powershell
# Show every .py file under app/, grouped by folder
Get-ChildItem app -Recurse -Filter *.py | Select-Object FullName

# Confirm every blueprint exports bp
Get-ChildItem app -Recurse -Filter __init__.py |
  Where-Object { $_.DirectoryName -match '\\app\\(platform|tenants|api|health)' } |
  ForEach-Object {
    $has = Select-String -Path $_.FullName -Pattern 'from \.blueprint import bp' -Quiet
    "{0}  bp_export={1}" -f $_.FullName, $has
  }

# Confirm blueprint names are unique
python -c "from app import create_app; app=create_app('dev'); names=[bp.name for bp in app.blueprints.values()]; print(names); assert len(names)==len(set(names)), 'duplicate blueprint name'"

# Confirm the head migration is a single line
$env:FLASK_APP = "app:create_app"
flask db heads

# Confirm no duplicate table names
Get-ChildItem app -Recurse -Filter models.py | ForEach-Object {
    $path = $_.FullName
    $matches = Select-String -Path $path -Pattern '__tablename__\s*=\s*"([^"]+)"'
    foreach ($m in $matches) {
        "{0,-20}  {1}" -f $m.Matches[0].Groups[1].Value, $path
    }
} | Group-Object { $_.Split(' ')[0] } | Where-Object Count -gt 1
```
The last check flags any table name defined in more than one file —
exactly the failure mode that broke Phase 1 Part 3.

Additional checks worth running after Phase 3 changes:

```powershell
# Confirm all Phase 3 route prefixes are registered
python -c "
from app import create_app
app = create_app('test')
for prefix in ('/savings', '/shares', '/cash', '/accounting'):
    rules = [r.rule for r in app.url_map.iter_rules()
             if r.rule.startswith(prefix)]
    print(prefix, len(rules))
"

# Confirm no uncommitted migration drift
flask db heads           # expect one line
flask db current         # expect 0060_egress_events
```

---

## 13. Planned additions (later phases)

- `app/platform/usage`, `support`, `impersonation` (superseded by
  `admin`) — Phase 1
- `app/platform/announcements`, `analytics` — Phase 11
- `app/tenants/organization` — Phase 1 Part 9 (done)
- `app/tenants/members` — Phase 2 (done)
- `app/tenants/savings`, `shares`, `cash` — Phase 3 (Parts 1–5, 7 done)
- `app/tenants/loans` — Phase 4 (Parts 1–8 complete; parts 9–10 deferred — no target phase)
- `app/tenants/bank` — Phase 5 (Part 2+: bank reconciliation + account CRUD)
- `app/tenants/reports` — Phase 5 Part 1 complete (three statements + landing)
- `app/tenants/group` — Phase 6
- `app/tenants/payments`, `notifications` — Phase 7
- `app/tenants/portal` — Phase 8.1 complete; `ussd` — Phase 8.4 planned
- `app/tenants/compliance` — Phase 9
- `app/tenants/help` — Phase 11
- `app/integrations/` — interface ABCs only as of Phase 4
  (`mobile_money/base.py`, `id_verification/base.py`,
  `bank_statements/base.py`); provider implementations in
  Phases 5/7/8
- `app/tasks/` — Celery
- `app/api/v1/routes/` — one file per resource
- `app/api/webhooks/` — provider callbacks
- `ops/k8s/`, `ops/terraform/`, `ops/scripts/` _(0-byte placeholders deleted s123 per [[97a-infra]]; live `.py` scripts under `ops/scripts/` preserved; archive is gitignored local-only)_
- Full docs set (`docs/04`, `05`, `10`–`13`, `15`–`17`)
- Tests that have not been added to this tree yet:
  `tests/integration/test_audit_viewer.py`,
  `test_billing_flow.py`, `test_branches_crud.py`,
  `test_feature_flag_enforcement.py`, `test_feature_flags.py`,
  `test_multi_tenant_isolation.py`, `test_password_reset.py`,
  `test_signup_wizard.py`, `test_tenant_provisioning.py`,
  `test_two_factor_enrollment.py`,
  `tests/security/test_field_
