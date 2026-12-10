# Expanded Repository Tree

Complete file-level map, marked by implementation state.

**Last updated:** 2026-10-25. Phase 6 (v0.15.7) and Phase 7 (v0.16.0) shipped; Phase 8.1 + 8.2.1 + 8.2.2 + R6 bridge shipped.

---

## Legend

| Symbol | Meaning |
|---|---|
| ✅ | Implemented and tested |
| 🟡 | Implemented but not yet tested or complete |
| 🔵 | Scheduled for a named phase |
| 📄 | Documentation |
| 🧪 | Test file |

---

## Root


**Recent additions (Phases 6-9, not fully annotated below):**
- `app/tasks/` (Phase 7.0) - Celery task infrastructure:
  `celery_app.py`, `__init__.py` (register_all_tasks), `notification_tasks.py`
  (deliver_sms, dispatch_due_sms, dispatch_meeting_reminders), `audit_verifier.py`
  (verify_audit_chain daily task, Phase 9.2a T13).
- `app/tenants/audit/services/audit_verifier.py` (Phase 9.2a T13) - global
  audit chain verifier: `verify_global_chain()` walks the full chain in id
  order, detects malformed row_hash / broken prev_hash link / non-genesis
  first row, reports id-sequence gaps. Called by the daily Celery task above.
- `app/tenants/notifications/` (Phase 7) - SMS pipeline:
  `models.py` (four SMS tables), `services/sms_service.py`,
  `services/africastalking_adapter.py`, `templates/sms/*.txt`,
  `routes.py`, three admin templates (log, usage, preferences).
- `app/tenants/group/` (Phase 6) - Group Edition: 12 tables,
  9 services, 34 routes. Design in ADR-0047, shipped in the
  Phase 6 close section of `docs/23_handoff.md`.

```text
sacco_mis/
├── app/                 # Application package (see §1)
├── migrations/          # Alembic (see §2)
├── tests/               # Top-level tests (see §3)
├── ops/                 # Docker, K8s, Terraform, scripts (see §4)
├── docs/                # Documentation + ADRs (see §5)
├── requirements/        # Dependencies (see §6)
├── .github/             # CI/CD (see §7)
│
├── ✅ .env.example
├── ✅ .gitignore
├── ✅ .dockerignore
├── ✅ .editorconfig
├── ✅ .pre-commit-config.yaml
├── ✅ pyproject.toml
├── ✅ alembic.ini
├── ✅ gunicorn.conf.py
├── ✅ docker-compose.yml
├── ✅ Makefile
├── ✅ README.md
├── ✅ CONTRIBUTING.md
├── ✅ SECURITY.md
├── ✅ CODE_OF_CONDUCT.md
├── ✅ LICENSE
├── ✅ check_admin.py         # Dev RBAC diagnostic
├── ✅ trace_hang.py          # Dev debugging helper
├── ✅ start.ps1              # One-shot local startup script
├── ✅ wsgi.py                # Fail-closed FLASK_ENV, memoized get_app()
└── ✅ CHANGELOG.md           # Populated each phase

§1 — app/
```text

app/
├── ✅ __init__.py            # create_app() factory
│                             # (Part 8: config_class.validate(),
│                             #  run_startup_checks(), session
│                             #  _tv version check in _load_user)
├── ✅ config.py              # Dev/Test/Staging/Prod
│                             # (Part 8: validate() classmethods on
│                             #  all four env classes)
├── ✅ extensions.py          # db, migrate, login, jwt,
│                             # csrf, mail, limiter,
│                             # celery_init_app
├── ✅ cli.py                 # init-db, seed-platform,
│                             # seed-demo-tenant,
│                             # demo-reset, state,
│                             # create-admin, seed-plans,
│                             # savings accrue, savings post,
│                             # seed-demo-sacco,
│                             # loans accrue, loans penalise,
│                             # loans provision
├── ✅ logging.py             # JSON logs + request id
├── ✅ signals.py             # blinker signals
├── ✅ redis_client.py        # NamespacedRedis
├── ✅ dev_sqlite.py          # Optional SQLite shim
├── ✅ conftest.py            # Shared pytest fixtures
│
├── ✅ core/                  # See §1.1
├── ✅ platform/              # See §1.2
├── ✅ tenants/               # See §1.3
├── ✅ api/                   # See §1.4
├── ✅ health/                # See §1.5
│
├── 🔵 i18n/                  # Phase 2+
├── ✅ static/
│   ├── ✅ css/app.css
│   ├── ✅ js/app.js
│   └── ✅ img/logo.svg
└── 🔵 templates/             # (unused; see core/templates/)


```

§1.1 — app/core/
```text

app/core/
├── ✅ __init__.py
│
├── ✅ models/
│   ├── ✅ __init__.py
│   ├── ✅ base.py            # Base, TimestampMixin,
│   │                         # SoftDeleteMixin,
│   │                         # TenantMixin +
│   │                         # do_orm_execute filter +
│   │                         # Engine.before_cursor_execute
│   │                         # RLS listener (Part 8:
│   │                         #  also SET LOCAL app.enc_key) +
│   │                         # PoolEvents.checkout
│   │                         # RLS reset
│   └── ✅ mixins.py
│
├── ✅ tenancy/
│   ├── ✅ __init__.py
│   ├── ✅ context.py         # contextvars:
│   │                         # set_tenant / get_tenant_id
│   │                         # set_platform_admin /
│   │                         # is_platform_admin
│   ├── ✅ resolver.py        # JWT → header → subdomain
│   │                         # → custom domain → dev
│   ├── ✅ mixins.py
│   └── ✅ provisioning.py    # provision_tenant()
│
├── ✅ security/
│   ├── ✅ __init__.py
│   ├── ✅ passwords.py       # Argon2id
│   ├── ✅ tokens.py          # JWT + token_version
│   ├── ✅ rbac.py            # ROLE_PERMISSIONS + decorators
│   ├── ✅ totp.py            # 2FA
│   ├── ✅ crypto.py          # pgcrypto + blind index
│   ├── ✅ secrets.py         # Vault / AWS SM loader
│   ├── ✅ headers.py         # CSP, HSTS, COOP/COEP
│   ├── ✅ limiter.py         # key_func (per-tenant/IP)
│   ├── ✅ anomaly.py         # Login anomaly scoring
│   ├── ✅ features.py        # @require_feature decorator
│   ├── ✅ audit.py           # Hash-chained audit events
│   ├── ✅ session_guard.py   # Phase 4 Part 8 hardening:
│   │                         #  invalidate_all_sessions_for_user()
│   └── ✅ startup_checks.py  # Phase 4 Part 8 hardening:
│                             #  run_startup_checks() — Postgres
│                             #  role, pgcrypto, Redis, DEBUG
│
├── ✅ repositories/
│   ├── ✅ __init__.py
│   └── ✅ base.py            # BaseRepository[Model]
│
├── ✅ services/
│   ├── ✅ __init__.py
│   └── ✅ base.py            # BaseService
│
├── ✅ forms/
│   ├── ✅ __init__.py
│   └── ✅ base.py            # BaseForm
│
├── ✅ utils/
│   ├── ✅ __init__.py
│   ├── ✅ decorators.py
│   ├── ✅ validators.py
│   ├── ✅ formatters.py
│   ├── ✅ money.py
│   ├── ✅ dates.py
│   ├── ✅ pagination.py
│   ├── ✅ idempotency.py
│   └── ✅ request_id.py
│
└── ✅ templates/
    ├── ✅ layouts/
    │   ├── ✅ base.html
    │   ├── ✅ auth_layout.html
    │   ├── ✅ group_layout.html
    │   └── ✅ print_layout.html
    ├── ✅ components/
    │   ├── ✅ flash.html
    │   └── ✅ pagination.html
    ├── ✅ errors/
    │   ├── ✅ 400.html
    │   ├── ✅ 401.html
    │   ├── ✅ 403.html
    │   ├── ✅ 404.html
    │   ├── ✅ 429.html
    │   └── ✅ 500.html
    └── ✅ emails/
        ├── ✅ base.html
        ├── ✅ signature.html
        └── ✅ password_reset.html


```

§1.1a — app/integrations/
```text

app/integrations/
├── ✅ __init__.py                  # package docstring only
├── ✅ mobile_money/
│   ├── ✅ __init__.py
│   └── ✅ base.py                  # MobileMoneyProvider ABC
├── ✅ id_verification/
│   ├── ✅ __init__.py
│   └── ✅ base.py                  # IDVerifier ABC
└── ✅ bank_statements/
    ├── ✅ __init__.py
    └── ✅ base.py                  # BankStatementImporter ABC


```

§1.2 — app/platform/
```text

app/platform/
├── ✅ blueprint.py           # name="platform_admin"
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # ImpersonationSession
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ admin_service.py
│   │   ├── ✅ impersonation_service.py
│   │   └── ✅ platform_user_service.py
│   ├── ✅ templates/admin/
│   │   ├── ✅ _nav.html
│   │   ├── ✅ home.html
│   │   ├── ✅ tenants/
│   │   │   ├── ✅ list.html
│   │   │   ├── ✅ detail.html
│   │   │   ├── ✅ suspend.html
│   │   │   ├── ✅ exit.html
│   │   │   └── ✅ plan_change.html
│   │   ├── ✅ impersonate/
│   │   │   ├── ✅ start.html
│   │   │   └── ✅ no_consent.html
│   │   └── ✅ users/
│   │       ├── ✅ list.html
│   │       └── ✅ form.html
│   ├── ✅ static/
│   └── 🔵 tests/
│
├── ✅ tenants/
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # Tenant, TenantConfig,
│   │                         # TenantDomain
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ tenant_service.py
│   │   ├── ✅ provisioning_service.py
│   │   ├── ✅ signup_service.py
│   │   └── ✅ plan_service.py     # re-export
│   ├── ✅ templates/tenants/
│   │   ├── ✅ list.html
│   │   ├── ✅ signup.html
│   │   ├── ✅ detail.html
│   │   └── ✅ suspend.html
│   └── ✅ tests/
│       └── ✅ test_provisioning.py
│
├── ✅ plans/                 # Phase 1 Part 1
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py     # plans.read, plans.write
│   ├── ✅ models.py          # Plan, PlanFeature, Subscription
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   └── ✅ plan_service.py    # PlanService, SubscriptionService
│   ├── ✅ templates/plans/
│   │   ├── ✅ list.html
│   │   ├── ✅ form.html
│   │   ├── ✅ detail.html
│   │   └── ✅ index.html
│   └── 🔵 tests/
│
├── ✅ billing/               # Phase 1 Part 2
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py     # billing.read, billing.write
│   ├── ✅ models.py          # Invoice, InvoiceLine, Payment
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ invoice_service.py
│   │   └── ✅ momo_billing_service.py
│   ├── ✅ templates/billing/
│   │   ├── ✅ list.html
│   │   ├── ✅ detail.html
│   │   └── ✅ receipt.html
│   └── ✅ tests/
│       └── ✅ __init__.py
│
├── ✅ status/
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   └── ✅ templates/status/public.html
│
├── 🔵 usage/                 # Phase 1 (deferred)
├── 🔵 support/               # Phase 1 (deferred)
├── 🔵 announcements/         # Phase 11
└── 🔵 analytics/             # Phase 11


```

§1.3 — app/tenants/
```text

app/tenants/
├── ✅ __init__.py
│
├── ✅ identity/              # Phase 0 + Phase 1 Parts 4, 6, 7
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   │                         # (Part 8: rate limits on
│   │                         #  2FA routes; session
│   │                         #  invalidation on password
│   │                         #  change; session["_tv"]
│   │                         #  snapshot on four login
│   │                         #  paths)
│   ├── ✅ forms.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # Role, User, UserSession,
│   │                         # PasswordReset, RecoveryCode
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ auth_service.py
│   │   ├── ✅ session_service.py
│   │   ├── ✅ role_service.py
│   │   ├── ✅ totp_service.py
│   │   ├── ✅ otp_service.py             # Phase 8.1
│   │   ├── ✅ email_service.py             # Phase 1 Part 6
│   │   ├── ✅ password_reset_service.py    # Phase 1 Part 6
│   │   └── ✅ recovery_code_service.py     # Phase 1 Part 7
│   ├── ✅ templates/identity/
│   │   ├── ✅ login.html
│   │   ├── ✅ two_factor.html
│   │   ├── ✅ two_factor_setup.html
│   │   ├── ✅ two_factor_enroll.html       # Phase 1 Part 7
│   │   ├── ✅ two_factor_required.html     # Phase 1 Part 7
│   │   ├── ✅ two_factor_recovery.html     # Phase 1 Part 7
│   │   ├── ✅ two_factor_disable.html      # Phase 1 Part 7
│   │   ├── ✅ recovery_codes.html          # Phase 1 Part 7
│   │   ├── ✅ profile.html
│   │   ├── ✅ forgot_password.html         # Phase 1 Part 6
│   │   └── ✅ reset_password.html          # Phase 1 Part 6
│   └── ✅ tests/
│       ├── ✅ test_login.py
│       └── ✅ test_auth_service.py
│
├── ✅ dashboard/
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   └── ✅ templates/dashboard/index.html
│
├── ✅ audit/                 # Phase 1 Part 10
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # AuditLog
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   └── ✅ audit_service.py
│   └── ✅ templates/audit/
│       ├── ✅ list.html
│       ├── ✅ detail.html
│       └── ✅ verify.html
│
├── ✅ accounting/            # Phase 3 Part 1
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # /accounting/ (redirect),
│   │                         # /accounting/trial-balance
│   ├── ✅ permissions.py     # accounting.read, accounting.post
│   ├── ✅ models.py          # GLAccount, JournalEntry,
│   │                         # JournalLine
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ gl_service.py            # post(), reverse();
│   │   │                               #  Part 8: KNOWN_SOURCE_KINDS
│   │   │                               #  + _validate_source_kind()
│   │   └── ✅ trial_balance_service.py # compute()
│   └── ✅ templates/accounting/
│       └── ✅ trial_balance.html
│
├── ✅ onboarding/            # Phase 1 Part 3
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # TenantSignup
│   ├── ✅ forms.py
│   ├── ✅ routes.py
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ wizard_service.py
│   │   ├── ✅ verification_service.py
│   │   └── ✅ email_service.py
│   ├── ✅ templates/onboarding/
│   │   ├── ✅ base.html
│   │   ├── ✅ landing.html
│   │   ├── ✅ step1.html
│   │   ├── ✅ step2.html
│   │   ├── ✅ step3.html
│   │   ├── ✅ done.html
│   │   ├── ✅ verify_sent.html
│   │   └── ✅ partials/
│   │       ├── ✅ _steps.html
│   │       └── ✅ _field.html
│   └── 🔵 tests/
│
├── ✅ organization/          # Phase 1 Part 9
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py
│   ├── ✅ forms.py
│   ├── ✅ permissions.py
│   ├── ✅ models.py          # Branch
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   └── ✅ branch_service.py
│   ├── ✅ templates/organization/
│   │   ├── ✅ list.html
│   │   ├── ✅ detail.html
│   │   ├── ✅ form.html
│   │   ├── ✅ delete.html
│   │   └── ✅ _table.html
│   └── ✅ tests/
│
├── ✅ features/              # Phase 1 Part 8
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # includes register_test_routes()
│   ├── ✅ forms.py
│   ├── ✅ permissions.py     # features.read, features.write
│   ├── ✅ models.py          # TenantFeatureFlag
│   ├── ✅ registry.py        # Feature flag catalogue
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   └── ✅ feature_service.py
│   ├── ✅ templates/features/
│   │   ├── ✅ list.html
│   │   └── ✅ _table.html
│   └── 🔵 tests/
│
├── ✅ members/               # Phase 2 complete
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # list, detail, create, edit,
│   │                         # status, delete, statement,
│   │                         # card, import, search
│   ├── ✅ forms.py           # MemberForm, StatusChangeForm,
│   │                         # NextOfKinForm, BeneficiaryForm,
│   │                         # ImportUploadForm
│   ├── ✅ permissions.py     # members.read, members.write,
│   │                         # members.delete, members.import,
│   │                         # members.pii.read
│   ├── ✅ models.py          # Member, NextOfKin,
│   │                         # Beneficiary, MemberDocument
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ member_number_service.py   # ADR-0020
│   │   ├── ✅ kyc_service.py             # ADR-0021
│   │   ├── ✅ member_service.py          # ADR-0023
│   │   ├── ✅ document_service.py        # ADR-0022
│   │   ├── ✅ import_service.py
│   │   ├── ✅ search_service.py
│   │   └── ✅ statement_service.py
│   ├── ✅ templates/members/
│   │   ├── ✅ list.html
│   │   ├── ✅ detail.html
│   │   ├── ✅ form.html
│   │   ├── ✅ import.html
│   │   ├── ✅ import_preview.html
│   │   ├── ✅ statement.html
│   │   └── ✅ card.html
│   ├── ✅ templates/partials/
│   │   └── ✅ _documents_table.html
│   ├── ✅ static/css/
│   │   └── ✅ members.css
│   ├── ✅ static/js/
│   │   ├── ✅ import_wizard.js
│   │   └── ✅ upload.js
│   └── ✅ tests/             # Phase 2
│
├── ✅ savings/               # Phase 3
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # 15 routes: products, accounts,
│   │                         # deposit, withdraw, close
│   ├── ✅ forms.py           # ProductForm, RateForm,
│   │                         # OpenAccountForm, CloseAccountForm,
│   │                         # DepositForm, WithdrawForm
│   ├── ✅ permissions.py     # savings.read, savings.transact,
│   │                         # savings.approve,
│   │                         # savings.product.manage
│   ├── ✅ models.py          # SavingsProduct,
│   │                         # SavingsProductRate,
│   │                         # SavingsAccount, SavingsTransaction
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ product_service.py
│   │   ├── ✅ account_service.py
│   │   ├── ✅ transaction_service.py
│   │   ├── ✅ maker_checker_service.py
│   │   ├── ✅ interest_service.py
│   │   └── ✅ passbook_service.py
│   └── ✅ templates/savings/
│       ├── ✅ products/
│       │   ├── ✅ list.html
│       │   ├── ✅ form.html
│       │   └── ✅ detail.html
│       ├── ✅ accounts/
│       │   ├── ✅ list.html
│       │   ├── ✅ form.html
│       │   ├── ✅ detail.html
│       │   ├── ✅ deposit.html
│       │   └── ✅ withdraw.html
│       └── ✅ passbook.html
│
├── ✅ shares/                # Phase 3
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # 12 routes: products, accounts,
│   │                         # purchase, redeem, transfer,
│   │                         # register
│   ├── ✅ forms.py           # ShareProductForm, PurchaseForm,
│   │                         # RedeemForm, TransferForm
│   ├── ✅ permissions.py     # shares.read, shares.transact,
│   │                         # shares.product.manage,
│   │                         # shares.override_minimum
│   ├── ✅ models.py          # ShareProduct, ShareAccount,
│   │                         # ShareTransaction
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ product_service.py
│   │   ├── ✅ account_service.py
│   │   ├── ✅ transaction_service.py
│   │   ├── ✅ dividend_service.py        # Part 6a
│   │   ├── ✅ certificate_service.py     # Part 6b
│   │   └── ✅ statement_service.py       # Part 9
│   └── ✅ templates/shares/
│       ├── ✅ products/
│       │   ├── ✅ list.html
│       │   └── ✅ form.html
│       ├── ✅ accounts/
│       │   ├── ✅ list.html
│       │   └── ✅ detail.html
│       ├── ✅ dividends/
│       │   ├── ✅ list.html
│       │   ├── ✅ new.html
│       │   └── ✅ detail.html
│       ├── ✅ buy.html
│       ├── ✅ redeem.html
│       ├── ✅ transfer.html
│       ├── ✅ register.html
│       ├── ✅ certificate.html
│       └── ✅ statement.html
│
├── ✅ cash/                  # Phase 3
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # 7 routes: sessions, open, close,
│   │                         # force-close, movements
│   ├── ✅ forms.py           # OpenSessionForm, CloseSessionForm,
│   │                         # ForceCloseForm, MovementForm;
│   │                         # _DenominationsMixin
│   ├── ✅ permissions.py     # cash.read, cash.session.open,
│   │                         # cash.session.close,
│   │                         # cash.variance.override
│   ├── ✅ models.py          # CashSession, CashMovement
│   ├── ✅ README.md
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ movement_service.py
│   │   └── ✅ session_service.py
│   └── ✅ templates/cash/
│       ├── ✅ sessions.html
│       ├── ✅ session_detail.html
│       ├── ✅ session_open.html
│       ├── ✅ movements.html
│       └── ✅ denominations.html
│
├── ✅ loans/                 # Phase 4 (Parts 1–8 complete)
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py
│   ├── ✅ routes.py          # 27 routes: products (4),
│   │                         # applications (11), guarantors (4),
│   │                         # loan accounts (7), reports (1)
│   ├── ✅ forms.py           # LoanProductForm, LoanApplicationForm,
│   │                         # GuarantorForm, ReviewForm,
│   │                         # RejectionForm, DisburseForm,
│   │                         # WriteOffForm, RepaymentForm
│   ├── ✅ permissions.py     # loans.read, loans.apply,
│   │                         # loans.review, loans.approve,
│   │                         # loans.approve.large, loans.reject,
│   │                         # loans.product.manage,
│   │                         # loans.disburse, loans.writeoff,
│   │                         # loans.repay, loans.restructure,
│   │                         # loans.provision.run
│   ├── ✅ models.py          # LoanProduct, LoanProductRate,
│   │                         # LoanProductFee, LoanApplication,
│   │                         # LoanGuarantor, Loan, LoanSchedule,
│   │                         # LoanTransaction, LoanProvision
│   ├── ✅ README.md
│   ├── ✅ static/js/
│   │   └── ✅ amortization_preview.js
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ product_service.py
│   │   ├── ✅ application_service.py   # _VALID_TRANSITIONS table +
│   │   │                               # submit / withdraw / revise /
│   │   │                               # review / approve / reject /
│   │   │                               # revise_from_rejected
│   │   ├── ✅ guarantor_service.py
│   │   ├── ✅ approval_service.py      # tier decision, self-approval
│   │   │                               # refusal, rejection codes,
│   │   │                               # available_actions helper
│   │   ├── ✅ loan_service.py          # create_from_application,
│   │   │                               # disburse, close, write_off,
│   │   │                               # suspend, resume,
│   │   │                               # assert_repayable
│   │   ├── ✅ schedule_service.py      # build_schedule + period math
│   │   ├── ✅ amortization_service.py  # flat / declining / bullet
│   │   ├── ✅ allocation.py            # Part 5 (pure function)
│   │   ├── ✅ repayment_service.py     # Part 5
│   │   ├── ✅ accrual_service.py       # Part 6 — accrue_one,
│   │   │                               # run_accrual,
│   │   │                               # calendar-month day count
│   │   ├── ✅ aging.py                 # Part 7 — compute_dpd,
│   │   │                               # compute_overdue_amount,
│   │   │                               # aging_bucket,
│   │   │                               # recompute_and_apply
│   │   ├── ✅ penalty_service.py       # Part 7 — accrue_penalty_one,
│   │   │                               # run_penalty_accrual,
│   │   │                               # grace, cap, non-compounding
│   │   ├── ✅ provision_service.py     # Part 8 — compute_required,
│   │   │                               # run_provision (renamed from
│   │   │                               #  provisioning_service.py)
│   │   ├── 🟡 appraisal_service.py     # empty scaffold
│   │   ├── 🟡 collateral_service.py    # empty scaffold
│   │   ├── 🟡 restructuring_service.py # empty scaffold
│   │   └── 🟡 disbursement_service.py  # empty scaffold — logic lives
│   │                                   # in loan_service; delete or
│   │                                   # fill (see handoff note)
│   ├── ✅ templates/loans/
│   │   ├── ✅ products/
│   │   │   ├── ✅ list.html
│   │   │   ├── ✅ form.html
│   │   │   └── ✅ detail.html
│   │   ├── ✅ applications/
│   │   │   ├── ✅ list.html
│   │   │   ├── ✅ form.html
│   │   │   ├── ✅ detail.html
│   │   │   ├── ✅ review.html
│   │   │   ├── ✅ reject.html
│   │   │   └── ✅ _guarantors.html
│   │   ├── ✅ accounts/
│   │   │   ├── ✅ list.html
│   │   │   ├── ✅ detail.html
│   │   │   ├── ✅ schedule.html
│   │   │   ├── ✅ disburse.html
│   │   │   ├── ✅ repay.html
│   │   │   └── ✅ write_off.html
│   │   ├── ✅ reports/
│   │   │   └── ✅ aging.html
│   │   ├── 🟡 form.html          # reservation (apply path)
│   │   ├── 🟡 approval.html      # reservation (approval memo)
│   │   ├── 🟡 appraisal.html     # reservation (appraisal)
│   │   ├── 🟡 collateral.html    # reservation (collateral)
│   │   ├── 🟡 guarantors.html    # reservation (guarantor register)
│   │   ├── 🟡 statement.html     # reserved for a later phase
│   │   └── 🟡 arrears.html       # reserved for a later phase
│   └── ✅ tests/
│       ├── ✅ __init__.py
│       ├── ✅ test_amortization.py
│       ├── ✅ test_ifrs9.py
│       ├── ✅ test_loan_lifecycle.py
│       ├── ✅ test_penalty.py
│       └── ✅ test_repayment_allocation.py
│
├── ✅ reports/               # Phase 5 Part 1 (ADR-0041)
│   ├── ✅ __init__.py        # module docstring (read-only; no models)
│   ├── ✅ blueprint.py       # name="reports", url_prefix="/reports"
│   ├── ✅ routes.py          # /reports/ (index), /income-statement,
│   │                         #  /balance-sheet, /cash-flow
│   │                         #  (each + ?format=csv)
│   ├── ✅ forms.py           # ReportPeriodForm, ReportAsOfForm
│   ├── ✅ permissions.py     # report.view, report.export
│   ├── ✅ classification.py  # CASH_ACCOUNTS, CASH_FLOW_CATEGORY,
│   │                         #  CASH_FLOW_LABELS,
│   │                         #  INCOME_STATEMENT_SECTIONS,
│   │                         #  BALANCE_SHEET_SECTIONS; ReportError
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ period.py                      # ReportPeriod,
│   │   │                                     #  prior_period,
│   │   │                                     #  prior_fiscal_year_end
│   │   ├── ✅ income_statement_service.py    # IncomeStatementService
│   │   ├── ✅ balance_sheet_service.py       # BalanceSheetService
│   │   └── ✅ cash_flow_service.py           # CashFlowService
│   └── ✅ templates/reports/
│       ├── ✅ index.html
│       ├── ✅ income_statement.html
│       ├── ✅ balance_sheet.html
│       ├── ✅ cash_flow.html
│       └── ✅ _period_picker.html
│       # No models.py (read-only module), no README.md, no local
│       # tests/ — all tests live in tests/unit/ and tests/integration/
├── ✅ bank/                   # Phase 5 Part 2 (ADR-0042)
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py       # template_folder="templates"
│   ├── ✅ routes.py          # /bank/, /import, /imports/<id>,
│   │                         #  auto-match, match, unmatch,
│   │                         #  finalise, prepare-adjustment
│   ├── ✅ forms.py           # ImportForm, ManualMatchForm
│   ├── ✅ permissions.py     # BANK_RECONCILE
│   ├── ✅ classification.py  # BankError, status enums,
│   │                         #  labels, badges
│   ├── ✅ models.py          # BankStatementImport,
│   │                         #  BankStatementLine,
│   │                         #  BankReconciliation
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   ├── ✅ importer_service.py       # CSV parse, header
│   │   │                                #  aliasing, balance
│   │   │                                #  continuity, sha256 dedup
│   │   └── ✅ reconciliation_service.py # auto_match, match_manually,
│   │                                    #  unmatch, finalise
│   ├── ✅ templates/bank/
│   │   ├── ✅ index.html
│   │   ├── ✅ import.html
│   │   └── ✅ detail.html
│   └── 🔵 tests/             # all tests in tests/
│
├── ✅ journal_adjustments/    # Phase 5 Part 3 (ADR-0043)
│   ├── ✅ __init__.py
│   ├── ✅ blueprint.py       # template_folder="templates";
│   │                         #  url_prefix="/accounting/journal-adjustments";
│   │                         #  strict_slashes=False on index
│   ├── ✅ routes.py          # /, /new, /<id>, /<id>/submit,
│   │                         #  /<id>/approve, /<id>/reject,
│   │                         #  /<id>/void
│   ├── ✅ forms.py           # PrepareForm, RejectForm, VoidForm
│   ├── ✅ permissions.py     # JOURNAL_READ, JOURNAL_PREPARE,
│   │                         #  JOURNAL_APPROVE
│   ├── ✅ classification.py  # JournalAdjustmentError,
│   │                         #  ALLOWED_TRANSITIONS, labels, badges
│   ├── ✅ models.py          # JournalAdjustment
│   ├── ✅ services/
│   │   ├── ✅ __init__.py
│   │   └── ✅ adjustment_service.py     # prepare, submit, approve,
│   │                                    #  reject, void
│   └── ✅ templates/journal_adjustments/
│       ├── ✅ index.html
│       ├── ✅ new.html
│       └── ✅ detail.html
│
├── 🔵 group/                 # Phase 6
├── 🔵 payments/              # Phase 7
├── 🔵 notifications/         # Phase 7
├── ✅ portal/                 # Phase 8.1 (done)
├── 🔵 ussd/                  # Phase 8
├── 🔵 compliance/            # Phase 9
└── 🔵 help/                  # Phase 11


```

§1.4 — app/api/
```text

app/api/
├── ✅ __init__.py
└── ✅ v1/
    ├── ✅ __init__.py
    ├── ✅ blueprint.py
    ├── ✅ routes.py          # /ping (placeholder)
    ├── 🔵 routes/            # Phase 8
    ├── 🔵 schemas/           # Phase 8
    ├── 🔵 middleware/        # Phase 8
    └── 🔵 openapi.yaml       # Phase 8


```

§1.5 — app/health/
```text

app/health/
├── ✅ __init__.py
├── ✅ blueprint.py
├── ✅ routes.py              # /live, /ready
└── ✅ tests/
    ├── ✅ __init__.py
    └── ✅ test_health.py     # 8 tests


```

§2 — migrations/
```text

migrations/
├── ✅ env.py                 # Reads app config; asserts
│                             # version advanced to head
│                             # after run_migrations()
├── ✅ script.py.mako
└── ✅ versions/
    ├── ✅ 0001_initial.py                    # Tenancy, identity, audit
    ├── ✅ 0002_rls_policies.py               # RLS on tenant tables
    ├── ✅ 0003_audit_log.py                  # audit_log + RLS
    ├── ✅ 0004_gl_accounts.py                # gl_accounts + RLS
    ├── ✅ 0005_roles_no_rls.py               # Remove RLS from roles
    ├── ✅ 0006_plans.py                      # Phase 1 Part 1
    ├── ✅ 0007_billing.py                    # Phase 1 Part 2
    ├── ✅ 0008_tenant_signups.py             # Phase 1 Part 3
    ├── ✅ 0009_billing_hardening.py          # Phase 1 Part 3 follow-up
    ├── ✅ 0010_platform_admin.py             # Phase 1 Part 4
    ├── ✅ 0011_recovery_codes.py             # Phase 1 Part 7
    ├── ✅ 0012_members.py                    # Phase 2 Part 1
    ├── ✅ 0013_uploaded_by_nullable.py
    ├── ✅ 0014_phone_hash_index.py
    ├── ✅ 0015_gender_widen.py
    ├── ✅ 0016_branch_columns.py
    ├── ✅ 0017_gl_core.py
    ├── ✅ 0018_savings.py
    ├── ✅ 0019_shares.py
    ├── ✅ 0020_cash.py
    ├── ✅ 0021_cash_gl_accounts.py
    ├── ✅ 0022_cash_variance_check.py
    ├── ✅ 0023_dividends.py                  # Phase 3 Part 6a
    ├── ✅ 0024_audit_log_no_rls.py           # Phase 3 hardening
    ├── ✅ 0025_tenant_columns.py             # Phase 4 pre-work
    ├── ✅ 0026_bank_accounts.py              # Phase 4 pre-work
    ├── ✅ 0027_backfill_bank_gl.py           # Phase 4 pre-work
    ├── ✅ 0028_tenant_domains_no_rls.py      # Phase 4 pre-condition (ADR-0040)
    ├── ✅ 0029_loan_products.py              # Phase 4 Part 1
    ├── ✅ 0030_backfill_loan_gl.py           # Phase 4 Part 1
    ├── ✅ 0031_loan_applications.py          # Phase 4 Part 2
    ├── ✅ 0032_loan_approval_threshold.py    # Phase 4 Part 3
    ├── ✅ 0033_loans.py                      # Phase 4 Part 4
    ├── ✅ 0034_loans_hardening.py            # Phase 4 Part 4
    ├── ✅ 0035_loans_accrual.py              # Phase 4 Part 6
    ├── ✅ 0036_loans_penalty.py              # Phase 4 Part 7
    ├── ✅ 0037_loans_provisioning.py         # Phase 4 Part 8
    ├── ✅ 0038_fix_gl_account_types.py       # Phase 5 Part 1
    ├── ✅ 0039_bank_reconciliation.py        # Phase 5 Part 2
    ├── ✅ 0040_journal_adjustments.py        # Phase 5 Part 3
    ├── ✅ 0041_journal_adjustment_lines.py   # Phase 5 Part 3
    ├── 🔵 0042_period_close.py               # Phase 5 Part 4 (pending)
    ├── 🔵 0043_bank_gl_codes.py              # Phase 5 Part 5 (pending)
    ├── 🔵 0044_partitions.py                 # Phase 11 (deferred)
    ├── 🔵 0045_group_edition.py              # Phase 6
    ├── 🔵 0046_payments.py                   # Phase 7
    └── 🔵 0047_notifications.py              # Phase 7

Head: 0060_egress_events.

```

§3 — tests/
```text

tests/
├── ✅ conftest.py            # Re-exports app/conftest.py
├── ✅ factories/
│   ├── ✅ __init__.py
│   ├── ✅ tenant.py          # make_tenant()
│   └── ✅ user.py            # make_user()
│
├── ✅ integration/
│   ├── ✅ test_audit_viewer.py               # Phase 1 Part 10 (10)
│   ├── ✅ test_billing_flow.py               # Phase 1 Part 2 (4)
│   ├── ✅ test_branches_crud.py              # Phase 1 Part 9 (16)
│   ├── ✅ test_feature_flag_enforcement.py   # Phase 1 Part 11 (6)
│   ├── ✅ test_feature_flags.py              # Phase 1 Part 8 (14)
│   ├── ✅ test_multi_tenant_isolation.py
│   ├── ✅ test_password_reset.py             # Phase 1 Part 6 (9)
│   ├── ✅ test_platform_admin.py             # Phase 1 Part 4 (30)
│   ├── ✅ test_signup_wizard.py              # Phase 1 Part 3 (6)
│   ├── ✅ test_tenant_provisioning.py
│   ├── ✅ test_two_factor_enrollment.py      # Phase 1 Part 7 (9)
│   ├── ✅ test_members_crud.py               # Phase 2
│   ├── ✅ test_member_lifecycle.py           # Phase 2
│   ├── ✅ test_kin_beneficiaries.py          # Phase 2
│   ├── ✅ test_document_uploads.py           # Phase 2
│   ├── ✅ test_member_search.py              # Phase 2
│   ├── ✅ test_member_import.py              # Phase 2
│   ├── ✅ test_statement_card.py             # Phase 2
│   ├── ✅ test_gl_entries.py                 # Phase 3 Part 1 (14)
│   ├── ✅ test_trial_balance.py              # Phase 3 Part 1 (11)
│   ├── ✅ test_savings_products.py           # Phase 3 Part 2 (18)
│   ├── ✅ test_savings_accounts.py           # Phase 3 Part 2 (15)
│   ├── ✅ test_savings_transactions.py       # Phase 3 Part 3 (21)
│   ├── ✅ test_interest_posting.py           # Phase 3 Part 4 (13)
│   ├── ✅ test_shares_products_accounts.py   # Phase 3 Part 5 (14)
│   ├── ✅ test_shares_transactions.py        # Phase 3 Part 5 (19)
│   ├── ✅ test_shares_http.py                # Phase 3 Part 5 (9)
│   ├── ✅ test_cash_session.py               # Phase 3 Part 7 (17)
│   ├── ✅ test_cash_http.py                  # Phase 3 Part 7 (8)
│   ├── ✅ test_dividend_service.py           # Phase 3 Part 6a (13)
│   ├── ✅ test_dividend_http.py              # Phase 3 Part 6a (5)
│   ├── ✅ test_certificate_service.py        # Phase 3 Part 6b (13)
│   ├── ✅ test_certificate_http.py           # Phase 3 Part 6b (5)
│   ├── ✅ test_passbook.py                   # Phase 3 Part 9 (6)
│   ├── ✅ test_share_statement.py            # Phase 3 Part 9 (7)
│   ├── ✅ test_ui_smoke.py                   # Phase 3 post-close +
│   │                                         #  Phase 4 parts (9)
│   ├── ✅ test_role_smoke.py                 # Phase 3 post-close +
│   │                                         #  Phase 4 parts
│   ├── ✅ test_platform_ui_smoke.py          # Phase 4 pre-condition
│   │                                         #  (27 + 1 skip)
│   ├── ✅ test_tenant_domains.py             # Phase 4 pre-condition (4)
│   ├── ✅ test_loan_products.py              # Phase 4 Part 1 (8)
│   ├── ✅ test_loan_product_gl.py            # Phase 4 Part 1 (5)
│   ├── ✅ test_loan_applications.py          # Phase 4 Part 2+3 (11)
│   ├── ✅ test_loan_guarantors.py            # Phase 4 Part 2 (5)
│   ├── ✅ test_loan_approval.py              # Phase 4 Part 3 (9)
│   ├── ✅ test_loan_accounts.py              # Phase 4 Part 4 (5)
│   ├── ✅ test_loan_repayments.py            # Phase 4 Part 5 (8)
│   ├── ✅ test_loan_lifecycle.py             # Phase 4 Parts 4–7 (5)
│   ├── ✅ test_loan_accrual.py               # Phase 4 Part 6 (12)
│   ├── ✅ test_loan_penalty.py               # Phase 4 Part 7 (12)
│   ├── ✅ test_loan_provision.py             # Phase 4 Part 8 (7)
│   ├── ✅ test_loan_suspension.py            # Phase 4 Part 8 (7)
│   ├── ✅ test_loan_aging_report.py          # Phase 4 Part 8 (3)
│   ├── ✅ test_reports_http.py               # Phase 5 Part 1 (3)
│   ├── ✅ test_reports_income_statement.py   # Phase 5 Part 1 (4)
│   ├── ✅ test_reports_balance_sheet.py      # Phase 5 Part 1 (3)
│   ├── ✅ test_reports_balance.py            # Phase 5 Part 1 (2; exit criterion)
│   ├── ✅ test_reports_cash_flow.py          # Phase 5 Part 1 (3)
│   ├── ✅ test_bank_import.py                # Phase 5 Part 2 (10)
│   ├── ✅ test_bank_http.py                  # Phase 5 Part 2 (7)
│   ├── ✅ test_bank_adjustment_bridge.py     # Phase 5 Parts 2–3 (6)
│   ├── ✅ test_journal_adjustments.py        # Phase 5 Part 3 (6)
│   └── ✅ test_role_smoke.py                 # 98 cases across six roles
│
├── ✅ security/
│   ├── ✅ test_audit_hash_chain.py
│   ├── ✅ test_field_encryption.py
│   ├── ✅ test_rls_enforced.py
│   └── ✅ test_rls_invariants.py             # 15 invariant tests
│
├── ✅ architecture/
│   ├── ✅ test_integrations_importable.py    # Phase 4 pre-work (5)
│   ├── ✅ test_config_guards.py              # Phase 4 hardening (10)
│   └── ✅ test_schema_matches_migrations.py
│
└── ✅ unit/
    ├── ✅ test_dates.py                      # 8 tests
    ├── ✅ test_money.py                      # 8 tests
    ├── ✅ test_pagination.py                 # 12 tests
    ├── ✅ test_passwords.py                  # 8 tests
    ├── ✅ test_rbac.py                       # 49 tests
    ├── ✅ test_validators.py                 # 34 tests
    ├── ✅ test_gl_posting.py                 # Phase 3 Part 1 (35)
    ├── ✅ test_maker_checker_service.py      # Phase 3 Part 3 (14)
    ├── ✅ test_savings_product_service.py    # Phase 3 Part 2 (22)
    ├── ✅ test_savings_account_service.py    # Phase 3 Part 2 (16)
    ├── ✅ test_savings_transaction_service.py # Phase 3 Part 3 (12)
    ├── ✅ test_interest_service.py           # Phase 3 Part 4 (22)
    ├── ✅ test_shares_product_service.py     # Phase 3 Part 5 (21)
    ├── ✅ test_variance_arithmetic.py        # Phase 3 Part 7 (30)
    ├── ✅ test_loan_product_service.py       # Phase 4 Part 1+3 (17)
    ├── ✅ test_application_service.py        # Phase 4 Part 2 (16)
    ├── ✅ test_guarantor_service.py          # Phase 4 Part 2 (11)
    ├── ✅ test_approval_service.py           # Phase 4 Part 3 (25)
    ├── ✅ test_loan_allocation.py            # Phase 4 Part 5 (10)
    ├── ✅ test_loan_accrual.py               # Phase 4 Part 6 (19)
    ├── ✅ test_aging.py                      # Phase 4 Part 7 (23)
    ├── ✅ test_loan_penalty.py               # Phase 4 Part 7 (7)
    ├── ✅ test_provisioning.py               # Phase 4 Part 8 (16)
    ├── ✅ test_reports_classification.py     # Phase 5 Part 1 (5)
    ├── ✅ test_report_period.py              # Phase 5 Part 1 (14)
    ├── ✅ test_income_statement_service.py   # Phase 5 Part 1 (6)
    ├── ✅ test_balance_sheet_service.py      # Phase 5 Part 1 (6)
    ├── ✅ test_cash_flow_service.py          # Phase 5 Part 1 (8)
    └── ✅ test_journal_adjustment_service.py # Phase 5 Part 3 (11)

```

**Total:** 2400 passed, 4 skipped.
§4 — ops/
```text

ops/
├── ✅ docker/
│   ├── ✅ Dockerfile
│   ├── ✅ Dockerfile.worker
│   ├── ✅ entrypoint.sh
│   └── ✅ nginx.conf
│
├── ✅ scripts/
│   ├── ✅ setup-dev.ps1              # One-shot dev bootstrap
│   ├── ✅ reset-dev-db.ps1
│   ├── ✅ reset-test-db.ps1
│   ├── ✅ migrate.py                 # Alembic Python API runner
│   │                                 # (works around the
│   │                                 # flask db upgrade silent
│   │                                 # failure; see 14_runbook)
│   ├── ✅ check.py                   # Dev DB / demo-tenant health
│   ├── ✅ check_docs.py              # Docs consistency check
│   ├── ✅ fix_adr_0035.py            # ADR-0035 formatting repair
│   ├── ✅ fix_adr_0039.py            # ADR-0039 formatting repair (1st pass)
│   ├── ✅ fix_adr_0039_residual.py   # ADR-0039 formatting repair (2nd pass)
│   ├── ✅ fix_23_handoff.py          # 23_handoff formatting repair
│   ├── ✅ fix_escaped_adrs.py        # Unescape backslash-markdown in ADRs
│   ├── ✅ fix_adr_formatting.py      # Legacy
│   ├── ✅ fix-adr-0029.py            # Legacy
│   ├── ✅ fix_tree_fences.py         # Legacy
│   └── ✅ normalise_tree_doc.py      # Legacy
│       # Consolidation to check_docs / normalise_docs / new_adr
│       # is a Phase 5 item (see 23_handoff §8).
│
├── 🔵 k8s/                           # Phase 11
└── 🔵 terraform/                     # Phase 11


```

§5 — docs/
```text

docs/
├── 🔵 00_overview.md                 # (planned: start here doc)
├── ✅ 01_vision_scope.md
├── ✅ 02_personas_journeys.md
├── ✅ 03_domain_glossary.md
├── ✅ 04_functional_spec_sacco.md    # §15 (Loans) complete
├── 🔵 05_functional_spec_group.md    # Phase 6
├── ✅ 06_data_model.md
├── ✅ 07_multi_tenancy.md
├── ✅ 08_security.md
├── ✅ 09_scalability.md
├── 🔵 10_api_spec.yaml               # Phase 8
├── 🔵 11_integrations.md             # Phase 7
├── 🔵 12_regulatory_mapping.md       # Phase 9
├── 🔵 13_threat_model.md             # Phase 9
├── ✅ 14_runbook.md
├── 🔵 15_onboarding_playbook.md      # Phase 11
├── 🔵 16_pricing.md                  # Phase 11
├── ✅ 17_roadmap.md
├── ✅ 18_blueprint_conventions.md
├── ✅ 19_implementation_document.md
├── ✅ 20_repository_structure.md
├── ✅ 21_development_phases.md
├── ✅ 22_expanded_repository_tree.md  # this file
├── ✅ 23_handoff.md
├── ✅ 24_phase1_closure.md
├── ✅ 24_phase2_closure.md
├── ✅ 24_phase3_closure.md
├── ✅ 25_phase2_plan.md               # superseded
├── ✅ 26_phase3_plan.md
├── ✅ 27_lender_edition_note.md
├── ✅ 28_phase4_plan.md
├── ✅ 29_phase4_scope_amendments.md
├── ✅ 30_demo_tenants.md                 # 2026-10-24
├── ✅ 30_phase5_plan.md
├── ✅ phase3_state.md
├── ✅ phase4_complete.md
│
├── ✅ adr/
│   ├── ✅ 0001-modular-monolith.md
│   ├── ✅ 0002-multi-tenancy-rls.md
│   ├── ✅ 0003-blueprint-template-ownership.md
│   ├── 🔵 0004-celery-queues.md                # Phase 7
│   ├── 🔵 0005-postgres-partitioning.md        # Phase 5
│   ├── ✅ 0006-pgcrypto-blind-index.md
│   ├── ✅ 0007-argon2id-passwords.md
│   ├── ✅ 0008-server-side-sessions.md
│   ├── ✅ 0009-jinja-htmx-over-spa.md
│   ├── 🔵 0010-momo-idempotency.md             # Phase 7
│   ├── ✅ 0011-roles-no-rls.md
│   ├── ✅ 0012-set-local-for-rls.md
│   ├── ✅ 0013-plans-not-rls.md
│   ├── ✅ 0014-invoice-numbering.md
│   ├── ✅ 0015-signup-lifecycle.md
│   ├── ✅ 0016-rls-after-begin-listener.md     # superseded
│   ├── ✅ 0017-platform-admin-role-split.md
│   ├── ✅ 0018-platform-admin-rls-context.md
│   ├── ✅ 0019-flask-login-session-protection.md
│   ├── ✅ 0020-member-numbering.md
│   ├── ✅ 0021-nin-validation.md
│   ├── ✅ 0022-document-storage-layout.md
│   ├── ✅ 0023-member-status-workflow.md
│   ├── ✅ 0024-interest-accrual.md             # Phase 3
│   ├── ✅ 0025-maker-checker.md                # Phase 3
│   ├── ✅ 0026-share-minimum-enforcement.md    # Phase 3
│   ├── ✅ 0027-cash-session-variance.md        # Phase 3
│   ├── ✅ 0028-gl-posting-timing.md            # Phase 3
│   ├── ✅ 0029-dividend-declaration-and-allocation.md  # Phase 3
│   ├── ✅ 0030-share-certificate-format.md     # Phase 3
│   ├── ✅ 0031-loan-interest-method.md         # Phase 4
│   ├── ✅ 0032-loan-approval-workflow.md       # Phase 4
│   ├── ✅ 0033-repayment-allocation-order.md   # Phase 4
│   ├── ✅ 0034-arrears-and-penalties.md        # Phase 4
│   ├── ✅ 0035-loan-loss-provisioning.md       # Phase 4
│   ├── ✅ 0036-loan-status-workflow.md         # Phase 4
│   ├── ✅ 0037-loan-gl-posting-map.md          # Phase 4
│   ├── ✅ 0038-tenant-hierarchy-and-multicountry.md           # Phase 4 pre-work
│   ├── ✅ 0039-bank-accounts-and-integration-interfaces.md    # Phase 4 pre-work
│   ├── ✅ 0040-rls-applies-to-tenant-data-only.md             # Phase 4 pre-condition
|   ├── ✅ 0041-financial-statement-formats.md                  # Phase 5 Part 1 (Accepted)
|   ├── ✅ 0042-bank-reconciliation-workflow.md                 # Phase 5 Part 2 (Accepted)
|   ├── ✅ 0043-manual-journal-entries.md                       # Phase 5 Part 3 (Accepted; deviations in            Post-implementation notes)
|   ├── 🟡 0044-period-close-and-fiscal-year-locks.md           # Phase 5 Part 4 (Proposed; pending)
|   └── 🟡 0045-bank-account-gl-codes.md
0047-group-edition.md
0048-celery-task-infrastructure.md
0049-sms-delivery-pipeline.md
0050-phase8-portal-ussd-api.md                        # Phase 8 (In progress; 8.1 + 8.2.1 + 8.2.2 + R6 bridge)
│
└── 🔵 diagrams/              # Phase 11
    ├── 🔵 architecture.drawio
    ├── 🔵 erd.drawio
    ├── 🔵 sequence_group_meeting.drawio
    ├── 🔵 sequence_loans.drawio
    └── 🔵 sequence_momo_callback.drawio


```

§6 — requirements/
```text

requirements/
├── ✅ base.txt
├── ✅ dev.txt
├── ✅ test.txt
└── ✅ prod.txt


```

§7 — .github/
```text

.github/
└── ✅ workflows/
    ├── ✅ ci.yml             # lint, test, bandit,
    │                         # pip-audit, Trivy
    ├── ✅ security-scan.yml  # weekly
    ├── 🔵 cd-staging.yml     # Phase 11
    └── 🔵 cd-prod.yml        # Phase 11


```

Phase-to-module map
Phase	Modules enabled	Migrations added
0	core, platform/tenants, platform/status, tenants/identity, tenants/dashboard, tenants/audit, tenants/accounting (schema), health, api/v1 skeleton	0001–0005
1	platform/plans, platform/billing, platform/admin, tenants/onboarding, tenants/organization, tenants/features, tenants/audit (viewer)	0006, 0007, 0008, 0009, 0010, 0011
2	tenants/members	0012, 0013, 0014, 0015
3	tenants/accounting (journal), tenants/savings, shares, cash	0016, 0017, 0018, 0019, 0020, 0021, 0022, 0023, 0024
3 (pre-work)	tenants/accounting (bank_accounts schema), app/integrations/ (interfaces)	0025, 0026, 0027
4	tenants/loans	0028, 0029, 0030, 0031, 0032, 0033, 0034, 0035, 0036, 0037
5	tenants/reports (Part 1 ✅); tenants/bank (Part 2 ✅); tenants/journal_adjustments (Part 3 ✅); tenants/accounting adds accounting_periods (Part 4, pending) + per-account bank GL codes (Part 5, pending)	0038 ✅ Part 1; 0039 ✅ Part 2; 0040 ✅ Part 3; 0041 ✅ Part 3; 0042/0043 planned Parts 4–5
6	tenants/group	0044, 0045, 0046 (shipped v0.15.7)
7	tenants/notifications	0047, 0048, 0049 (shipped v0.16.0); tenants/payments deferred to post-GA
8	tenants/portal (8.1 ✅), ussd; api/v1 full  0050, 0051
9	tenants/compliance; audit verifier	—
10	pilot — no new modules	—
11	platform/announcements, analytics; tenants/help	—
12	roadmap	—
Permissions catalogue (as of Phase 4 complete)
Permission	Phase introduced	Roles with it
platform.admin	1 Part 4	platform_admin
platform.tenants.read	1 Part 4	platform_admin
platform.tenants.write	1 Part 4	platform_admin
platform.users.read	1 Part 4	platform_admin
platform.users.write	1 Part 4	platform_admin
platform.impersonate	1 Part 4	platform_admin
tenant.*	0	tenant_admin
member.*	0	manager, teller (read), loan_officer (read)
members.read	2	tenant_admin, manager, teller, loan_officer, accountant, auditor, platform_admin
members.write	2	tenant_admin, manager, loan_officer
members.delete	2	tenant_admin, manager
members.import	2	tenant_admin, manager
members.pii.read	2	tenant_admin, manager
savings.*	0	manager, teller (deposit/withdraw)
loan.*	0	manager, loan_officer (apply/read)
accounting.*	0	accountant
report.*	0	manager, accountant (wildcard preserved as namespace; specific grants below gate routes)
report.view	5 Part 1	tenant_admin, manager, accountant, auditor
report.export	5 Part 1	tenant_admin, manager, accountant, auditor
audit.read	1	tenant_admin, manager, accountant, auditor, platform_admin
audit.verify	1	tenant_admin, auditor, platform_admin
plans.read / plans.write	1 Part 1	platform_admin (moved off tenant_admin in Part 4)
billing.read / billing.write	1 Part 2	platform_admin (moved off tenant_admin in Part 4)
branches.read / branches.write	1 Part 9	tenant_admin, manager; accountant (read); auditor (read via *.read)
features.read / features.write	1 Part 8	tenant_admin; manager (read)
accounting.read / accounting.post	3 Part 1	tenant_admin, manager, accountant, auditor, platform_admin (read); accountant (post, reserved for Phase 5)
savings.read	3 Part 2	tenant_admin, manager, teller, accountant, auditor
savings.transact	3 Part 2	tenant_admin, manager, teller
savings.approve	3 Part 3	tenant_admin, manager
savings.product.manage	3 Part 2	tenant_admin, manager
transactions.approve	3 Part 3	tenant_admin, manager
shares.read	3 Part 5	tenant_admin, manager, teller, accountant, auditor
shares.transact	3 Part 5	tenant_admin, manager, teller
shares.product.manage	3 Part 5	tenant_admin, manager
shares.override_minimum	3 Part 5	tenant_admin
cash.read	3 Part 7	tenant_admin, manager, teller, accountant, auditor
cash.session.open	3 Part 7	tenant_admin, manager, teller
cash.session.close	3 Part 7	tenant_admin, manager, teller
cash.variance.override	3 Part 7	tenant_admin, manager
group.*	6	group_chair
group.transact	6	group_secretary, group_treasurer
group.cashbox	6	group_treasurer
self.read	0 (default)	member, any user without a role
loans.read	4 Part 1	tenant_admin, manager, loan_officer, accountant, auditor
loans.product.manage	4 Part 1	tenant_admin, manager
loans.apply	4 Part 2	tenant_admin, manager, loan_officer
loans.review	4 Part 2	tenant_admin, manager, loan_officer
loans.approve	4 Part 2	tenant_admin, manager, loan_officer
loans.approve.large	4 Part 2	tenant_admin, manager
loans.reject	4 Part 2	tenant_admin, manager, loan_officer
loans.disburse	4 Part 1 (enforced in Part 4)	tenant_admin, manager
loans.writeoff	4 Part 1 (enforced in Part 4)	tenant_admin
loans.repay	4 Part 5	tenant_admin, manager, loan_officer, teller
loans.restructure	4 Part 1 (reserved)	tenant_admin, manager
loans.provision.run	4 Part 1 (reserved)	accountant

| bank.reconcile | 5 Part 2 | tenant_admin, manager, accountant |
| journal.adjustment.read | 5 Part 3 | tenant_admin, manager, accountant, auditor |
| journal.adjustment.prepare | 5 Part 3 | tenant_admin, manager, accountant |
| journal.adjustment.approve | 5 Part 3 | tenant_admin, manager (self-approval refused per-row) |
| bank.accounts.manage | 5 Part 5 | tenant_admin, accountant |

Phase 5 Part 2 added `bank.reconcile` gating the whole bank
module (index, import, detail, match, finalise) per ADR-0042
§D11 interim. `bank.read` from the ADR-0042 draft was dropped —
the module uses one permission. Phase 5 Part 5 splits
`bank.accounts.manage` off; until then `bank.reconcile` gates
bank-account CRUD.

Phase 5 Part 3 added the three `journal.adjustment.*` permissions
with the maker-checker split: accountant prepares but cannot
approve; manager prepares and approves but self-approval of a
specific adjustment is refused at the service layer (per-row, not
per-role). This is *module-local* maker-checker; the shared
`transactions.approve` workflow (ADR-0025) remains Phase 6.

Note on member.* vs members.*: member.* is the Phase 0 placeholder for the member portal (Phase 8). members.* is the Phase 2 SACCO staff module. They are unrelated.

The onboarding module is public. The platform admin console requires platform_admin; no other role can access it.

Phase 4 Part 1 added loans.read, loans.product.manage, and
the four permissions reserved for later parts (loans.disburse,
loans.writeoff, loans.restructure, loans.provision.run).
_PHASE4_LOANS_PERMISSIONS is the seventh block in rbac.py, wired
via the same walker as the six Phase 3 blocks.

Phase 4 Part 2 added loans.apply to tenant_admin, matching
the pattern in savings, shares, and cash. The ADR-0032 §D2 block
also introduced loans.review, loans.approve,
loans.approve.large, and loans.reject — see the table above.

Phase 4 pre-work (bank_accounts, app/integrations/ interfaces)
added no permissions.

Phase 4 Part 3 added no new permissions. The approval
workflow (loans.review, loans.approve, loans.approve.large,
loans.reject) was already in the _PHASE4_LOANS_PERMISSIONS
block from Part 2 — Part 3 wired them into the routes.

Phase 4 Part 4 added no new permissions. loans.disburse and
loans.writeoff were reserved in Part 1 and wired into the
/loans/accounts/* routes in Part 4 — see the table above.

Phase 4 Part 5 added loans.repay and enforced it on
POST /loans/accounts/<id>/repay. Held by teller, manager,
loan_officer, and tenant_admin. Deliberately not held by
accountant (read-only role) or auditor (read-only role +
audit.verify).

Phase 4 Part 6 (interest accrual) added no new permissions.
The flask loans accrue CLI runs under whatever role the operator
invokes it with; no route is exposed.

Phase 4 Part 7 (penalties) added no new permissions. The
flask loans penalise CLI runs under the operator's role.

Phase 5 Part 1 (financial statements) added report.view and
report.export to the four roles that prepare or audit the books:
tenant_admin, manager, accountant, auditor. Teller and loan_officer
do not have either. The split exists so a future ADR can grant a
narrower role view-only access without granting CSV export. The
report.* wildcard from Phase 0 is preserved as the namespace
(ADR-0041 §D9); the two specific permissions are what the routes
check. loans.provision.run (reserved in Part 1) now gates
the flask loans provision CLI and will gate a future UI button.
The aging report route (/loans/reports/aging) uses loans.read,
matching ADR-0035 §D10 (read-only).
TENANT_TABLES (test RLS reapplication)

Maintained in app/conftest.py. These tables receive RLS policies in the test DB so that RLS tests are not vacuous.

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
    # Phase 3 Part 7
    "cash_sessions",
    "cash_movements",
    # Phase 4 pre-work (schema only)
    "bank_accounts",
    "dividend_declarations",
    "dividend_allocations",
    # Phase 4 Part 1
    "loan_products",
    "loan_product_rates",
    "loan_product_fees",
    # Phase 4 Part 2
    "loan_applications",
    "loan_guarantors",
    # Phase 4 Part 4 + Part 8
    "loan_provisions",
    "loan_transactions",
    "loan_schedule",
    "loans",
    # Phase 5 Part 2 — bank reconciliation
    "bank_statement_imports",
    "bank_statement_lines",
    "bank_reconciliations",
    # Phase 5 Part 3 — manual journal adjustments
    "journal_adjustments",
    # Phase 5 Part 4 — accounting periods
    "accounting_periods",
    # Phase 6 (item 11, commit 26390a6)
    "group_cycles", "group_meetings", "group_attendance",
    "group_meeting_entries", "group_fines_catalog", "group_fines_applied",
    "group_positions", "group_loans", "group_loan_repayments",
    "group_shareout_runs", "group_shareout_payouts", "group_fund_transactions",
]

NULLABLE_TENANT_TABLES = {"users", "user_sessions"}

_WIPE_ORDER (central test wipe)

Maintained in app/conftest.py. Delete order is FK-safe; the operation uses DELETE (not TRUNCATE) with set_platform_admin(True) so the before_cursor_execute listener issues the RLS bypass before each statement. See handoff §8 for the two bugs this fixed.

_WIPE_ORDER = (
    "audit_log",
    # Phase 4 — loan children first, then the loan, then its parents.
    "loan_transactions",
    "loan_provisions",
    "loan_schedule",
    "loans",
    "loan_guarantors",
    "loan_applications",
    "loan_product_fees",
    "loan_product_rates",
    "loan_products",
    "dividend_allocations",
    "dividend_declarations",
    "cash_movements",
    "cash_sessions",
    "share_transactions",
    "share_accounts",
    "share_products",
    "savings_transactions",
    "savings_accounts",
    "savings_product_rates",
    "savings_products",
    # Phase 5 Part 2 — bank children, then bank_accounts
    "bank_statement_lines",
    "bank_statement_imports",
    "bank_reconciliations",
    "bank_accounts",
    # Phase 5 Part 3 — before journal_entries (FK to it)
    "journal_adjustments",
    "journal_lines",
    "journal_entries",
    "member_documents",
    "beneficiaries",
    "next_of_kin",
    "members",
)
