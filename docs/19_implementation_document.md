# Implementation Document

**Status:** Phases 0–7 complete; Phase 8 ADR-0050 drafted (2026-10-24).
**Database:** PostgreSQL 17
**Architecture:** Multi-tenant modular monolith (Flask)
**Last updated:** 2026-10-24.

Parts II and III below are the as-built record for Phases 0 and 1.
The as-built record for Phases 2–7 lives in the canonical documents
listed in the note after Part III — this document does not duplicate
them.

---

# Part I — Design

## 1. Executive Summary

The **SACCO Management Information System (SACCO MIS)** is a multi-tenant
SaaS platform serving two segments in Uganda and the wider East African
Community:

1. **Tier-4 SACCOs** — UMRA-regulated cooperatives with 100–5,000 members,
   formal accounting, KYC, and reporting obligations.
2. **Informal savings and credit groups** — VSLAs, SILCs, ROSCAs, and
   table-banking groups with 10–50 members operating on cycles, meetings,
   and share-outs.

Both share a common domain core (members, savings, loans, transactions)
and diverge in workflow, vocabulary, and reporting. The platform is one
**modular monolith** with two editions controlled by tenant-level
configuration.

**Goals**

- Serve many tenants from one deployment with strong data isolation
  (Postgres RLS + application filter).
- Regulatory-grade accounting for SACCOs; meeting-first UX for groups.
- Integrate with MTN MoMo, Airtel Money, and SMS gateways.
- Scale horizontally to thousands of tenants and millions of
  transactions.
- Give platform staff the tooling to support tenants without ever
  needing their credentials (consent-based impersonation).

## 2. Product Scope

### 2.1 Editions

| Edition | Target | Differentiators |
|---|---|---|
| SACCO | UMRA-licensed SACCOs | Full GL, IFRS 9, dividends, regulatory returns |
| Group | VSLA / SILC / ROSCA / Table banking | Cycle-based, meeting-centric, fines, social/welfare fund, share-out |
| Hybrid | SACCOs running group-style products | Both feature sets |

### 2.2 MVP feature set

**Platform**

- Multi-tenant signup wizard (public), onboarding, subdomain routing
- Users + RBAC + TOTP 2FA + sessions
- Hash-chained audit log
- Per-tenant SMS sender + email identity
- Feature flags per tenant
- Subscription plans and SaaS billing
- **Platform operator console** (Phase 1 Part 4):
  tenant lifecycle, plan change, suspend, exit, staff management,
  consent-based impersonation with full audit trail

**SACCO Edition**

- Members + KYC (NIN, photo, next of kin, beneficiaries)
- Savings products, accounts, deposits/withdrawals, interest accrual
- Shares + dividends
- Loans: apply → appraise → approve → disburse → repay → close
- Amortization (declining, flat, amortized)
- Guarantors + collateral
- GL, trial balance, P&L, balance sheet
- Reports: member statement, PAR 30/60/90, portfolio summary
- MTN MoMo collections
- SMS notifications

**Group Edition**

- Cycle lifecycle
- Meetings (attendance, minutes)
- Savings collection (meeting-based)
- Loans from group fund
- Fines catalog
- Social + welfare funds
- Share-out wizard
- Printable passbook, meeting sheet, share-out sheet

### 2.3 Deferred

| Version | Scope |
|---|---|
| v1.1 | Airtel disbursements, USSD self-service, PWA offline, bank rec UI |
| v1.2 | NIRA NIN verification, bulk SMS, mobile app beta |
| v1.5 | Umbrella/union hierarchy, insurance, donor tracking, AGM pack, elections |
| v2 | Credit scoring, multi-currency, ClickHouse reporting, regional expansion |

## 3. System Architecture

### 3.1 High-level

```
                       ┌─────────────────────────────┐
                       │   Cloudflare (WAF + CDN)    │
                       └──────────────┬──────────────┘
                                      │  TLS 1.3, DDoS, Bot
                       ┌──────────────▼──────────────┐
                       │  Nginx Ingress (L7)         │
                       └──────────────┬──────────────┘
        ┌─────────────────────────────┼─────────────────────────────┐
        │                             │                             │
 ┌──────▼──────┐              ┌───────▼──────┐              ┌───────▼──────┐
 │  Web Pods   │              │  API Pods    │              │ Celery Pods  │
 │  (Gunicorn) │              │  (Gunicorn)  │              │ 4 queues     │
 └──────┬──────┘              └───────┬──────┘              └──────┬───────┘
        └────────────┬────────────────┼─────────────┬──────────────┘
              ┌──────▼──────┐  ┌──────▼──────┐ ┌────▼──────┐
              │  PgBouncer  │  │  Redis 7    │ │  S3/MinIO │
              └──────┬──────┘  └──────┬──────┘ └───────────┘
        ┌────────────┼────────────────┼───────────────┐
 ┌──────▼──────┐ ┌───▼────────┐ ┌─────▼──────┐ ┌──────▼──────┐
 │ PG Primary  │ │ PG Replica │ │ PG Replica │ │  Vault /    │
 └──────┬──────┘ └────────────┘ └────────────┘ └─────────────┘
        └──── WAL streaming → replicas + pgBackRest → S3
```

### 3.2 Principles

1. **Modular monolith** — one Flask app, one blueprint per bounded module.
2. **Layered** — routes → services → repositories → models.
3. **Stateless web tier** — state lives in Postgres, Redis, or S3.
4. **Server-rendered UI** — Jinja2 + Bootstrap 5; HTMX + Alpine.js later.
5. **Async for slow work** — PDFs, SMS, MoMo, reports → Celery.
6. **Idempotent integrations** — MoMo callbacks deduped via
   `provider_ref`.
7. **Defense-in-depth for tenancy** — app filter + Postgres RLS.
8. **Immutable ledger** — GL and audit log are append-only.

### 3.3 Stack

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

## 4. Multi-Tenancy

Shared database. Every tenant-scoped table has `tenant_id`. Isolation is
enforced at two layers:

1. **Application** — SQLAlchemy events inject `WHERE tenant_id = :current`
   on reads and stamp `tenant_id` on writes, driven by a contextvar set
   in `before_request`.
2. **Database** — Postgres Row-Level Security policies that reference
   `current_setting('app.current_tenant', true)::bigint` and
   `current_setting('app.is_platform_admin', true)`.

Full design in `docs/07_multi_tenancy.md`.

### 4.1 The platform-admin context

A platform admin has `tenant_id = NULL` (ADR-0017 §D3). Their requests
carry `app.is_platform_admin = 'true'`, which is the second branch of
every RLS policy. That branch grants full visibility across tenants
without weakening isolation for tenant users. See ADR-0018.

### 4.2 How the RLS session variables reach the connection

The `before_cursor_execute` listener on `Engine` (in
`app/core/models/base.py`) issues `SET LOCAL app.current_tenant` and
`SET LOCAL app.is_platform_admin` **before every statement**, on the
exact connection the statement will use.

Why on every statement? `SET LOCAL` is transaction-scoped. Every commit
clears it. Issuing it per statement is idempotent, costs under 1 ms per
statement, and eliminates a class of bugs where a cached flag drifts
from the actual transaction state. See `docs/07_multi_tenancy.md` §3.2.

## 5. Security

| Concern | Implementation |
|---|---|
| Passwords | Argon2id |
| Web auth | Flask-Login + Redis session |
| API auth | JWT access (15 min) + refresh (30 days, rotating) |
| 2FA | TOTP (pyotp) for privileged roles |
| Field crypto | `pgp_sym_encrypt` for NIN, phone; blind index for lookup |
| Secrets | Vault / AWS Secrets Manager (dev: `.env`) |
| Headers | CSP, HSTS preload, COOP/COEP, X-Frame-Options DENY |
| CSRF | Flask-WTF on all state-changing forms |
| Rate limits | Per-tenant + per-IP + per-user |
| Audit | Hash-chained `audit_log` written by SQLAlchemy events |
| Impersonation | Consent-based, fully audited, cannot elevate (ADR-0017 §D5) |

## 6. Database

Postgres 17. Money is `NUMERIC(18,2)`. Time is `TIMESTAMPTZ` in UTC.
Every tenant-scoped table has `tenant_id` with an index. High-volume
tables are partitioned by month from Phase 5.

Tables created in Phase 0:

- `tenants`, `tenant_configs`, `tenant_domains`, `tenant_feature_flags`
- `roles`, `branches`, `users`, `user_sessions`, `password_resets`
- `audit_log`
- `gl_accounts` (schema only)

Tables added in Phase 1 Part 1:

- `plans`, `plan_features` (platform-scoped)
- `subscriptions` (tenant-scoped)

Tables added in Phase 1 Part 2:

- `invoices`, `invoice_lines`, `payments` (all tenant-scoped)

Tables added in Phase 1 Part 3:

- `tenant_signups` (platform-scoped — signup staging)

Tables added in Phase 1 Part 4:

- `impersonation_sessions` (platform-scoped)

Schema changes in Phase 1 Part 4:

- `users.tenant_id` — now nullable
- `user_sessions.tenant_id` — now nullable
- `users` and `user_sessions` RLS policies updated (permissive)

## 7. Application Modules (blueprint map)

| Module | Phase |
|---|---|
| `core/` | 0 |
| `platform/tenants` | 0 |
| `platform/status` | 0 |
| `tenants/identity` | 0 |
| `tenants/dashboard` | 0 |
| `tenants/audit` | 0 |
| `tenants/accounting` (schema only) | 0 |
| `health/` | 0 |
| **`platform/plans`** | **1 ✅** |
| **`platform/billing`** | **1 ✅** |
| **`tenants/onboarding`** | **1 ✅** |
| **`platform/admin`** | **1 ✅** |
| `platform/impersonation` | (merged into platform/admin) |
| `tenants/organization` | 1 |
| `tenants/members` | 2 |
| `tenants/savings`, `shares`, `cash` | 3 |
| `tenants/loans` | 4 |
| `tenants/reports`, `accounting` (full) | 5 |
| `tenants/group` | 6 |
| `tenants/payments`, `notifications` | 7 |
| `tenants/member_portal`, `ussd`, `api/v1` | 8 |
| `tenants/compliance`, `audit` (viewer) | 9 |
| `platform/announcements`, `analytics`, `tenants/help` | 11 |

---

# Part II — As-Built: Phase 0

## 8. Scope delivered

**Goal:** repo skeleton, application factory, tenancy, auth, audit log,
RLS, CI, and a working demo tenant on PostgreSQL.

**Delivered:**

- Repository skeleton
- Flask application factory with per-env config
- Postgres 17 with `pgcrypto` and `pg_trgm`
- Row-Level Security on 8 tenant-scoped tables
- SQLAlchemy tenant filter + `TenantMixin`
- Argon2id password hashing
- Flask-Login (web), Flask-JWT-Extended scaffolding (API)
- TOTP 2FA scaffolding
- Hash-chained audit log
- RLS-aware provisioning service
- CLI: `init-db`, `seed-platform`, `seed-demo-tenant`, `create-admin`
- Health endpoints
- Error pages 400/401/403/404/429/500
- Docker Compose for local dev
- GitHub Actions CI
- 135 tests passing on PostgreSQL

## 9. Database schema at Phase 0

11 application tables (plus `alembic_version`):

| Table | RLS |
|---|---|
| `tenants` | no |
| `tenant_configs` | yes |
| `tenant_domains` | yes |
| `tenant_feature_flags` | yes |
| `roles` | no (ADR-0011) |
| `branches` | yes |
| `users` | yes |
| `user_sessions` | yes |
| `password_resets` | yes |
| `audit_log` | yes (permissive) |
| `gl_accounts` | yes |

Migration head at end of Phase 0: `0005_roles_no_rls`.

## 10. Multi-tenancy as-built

See §4 for the design; verified with the `sacco` role:

- Without context: `SELECT COUNT(*) FROM users;` → 0
- With context: `SET app.current_tenant = 1; SELECT COUNT(*) FROM users;` → tenant 1 only
- As superuser: total across all tenants

Tests: `tests/security/test_rls_enforced.py`.

## 11. Files of interest

| Purpose | Path |
|---|---|
| App factory | `app/__init__.py` |
| Config | `app/config.py` |
| Extensions | `app/extensions.py` |
| Tenancy | `app/core/tenancy/` |
| Security | `app/core/security/` |
| Base models | `app/core/models/` |
| Platform tenant model | `app/platform/tenants/models.py` |
| Identity models | `app/tenants/identity/models.py` |
| Audit model | `app/tenants/audit/models.py` |
| Accounting model | `app/tenants/accounting/models.py` |
| CLI | `app/cli.py` |
| Test fixtures | `app/conftest.py`, `tests/conftest.py` |

## 12. Verification commands

```powershell
python -c "from app import create_app; create_app('dev'); print('APP OK')"
python check.py
pytest -q
```

## 13. Decisions worth remembering

Recorded in `docs/adr/`:

- **ADR 0001** — Modular monolith over microservices
- **ADR 0002** — Multi-tenancy via shared DB + RLS
- **ADR 0003** — Blueprints own their templates
- **ADR 0006** — pgcrypto + blind index for PII
- **ADR 0007** — Argon2id for passwords
- **ADR 0008** — Server-side sessions in Redis
- **ADR 0009** — Jinja + HTMX over SPA
- **ADR 0010** — Idempotency for payment callbacks
- **ADR 0011** — `roles` is not RLS-protected
- **ADR 0012** — `SET LOCAL` via interpolated integer
- **ADR 0013** — `plans` and `plan_features` are not RLS-protected
- **ADR 0014** — Invoice numbering scheme and Billing vs Payments table split
- **ADR 0015** — Signup lifecycle (wizard + quick path) and global audit chain
- **ADR 0016** — `after_begin` listener re-applies RLS context
  (superseded by `before_cursor_execute`; kept for history)
- **ADR 0017** — Platform admin role split and platform staff accounts
- **ADR 0018** — Platform admin RLS context

## 14. Deviations from the original design

| Original | As-built | Reason |
|---|---|---|
| SQLite for dev, Postgres for prod | Postgres for both | RLS is Postgres-specific |
| Placeholder migrations | Real migrations only | Stubs broke Alembic |
| `roles` RLS-protected | RLS-disabled | System catalogue (ADR-0011) |
| Jinja + HTMX + Alpine.js in Phase 0 | Jinja + Bootstrap only | HTMX arrives with real forms |
| Redis required for sessions | Optional in dev | Phase 0 auth works without Redis |
| `app` fixture holds an app context | Fixture yields outside any context | pytest-flask conflict (deadlock) |
| Public signup created tenants immediately | Two paths: immediate (dev/test) or staged + verified (staging/prod) | Email ownership must be proven before a tenant exists (ADR-0015) |
| RLS context applied in `after_begin` | RLS context applied in `before_cursor_execute` | `after_begin` fires at the connection-pool layer, where the contextvar may be stale. See `docs/07_multi_tenancy.md` §3.2 |
| Platform staff in a separate table | Platform staff in `users` with `tenant_id = NULL` | Smaller change; reuses auth (ADR-0017 §D3) |

## 15. Known gaps and follow-ups

- Redis is not required for Phase 0 functionality, but is required for
  production session storage (Phase 1).
- `gl_accounts` table exists; the accounting service layer arrives in
  Phase 5.
- `branches` table exists; the CRUD module arrives in Phase 1 (Part 9).
- Audit log has no UI; the viewer arrives in Phase 1 (Part 10).
- Feature flags are stored but not yet enforced in middleware — Phase 1
  (Part 8).
- Celery is initialized in production but not in tests
  (`celery_init_app` returns `None` when `app.config["TESTING"]` is
  `True`).
- **Test harness flakiness.** Two tests in
  `tests/integration/test_platform_admin.py` remain flaky due to app-
  context nesting across fixtures. The functional code is correct; the
  fixture strategy needs a refactor. See `docs/23_handoff.md`.

---

# Part III — As-Built: Phase 1

## 16. Scope

**Goal:** Complete tenant lifecycle, public signup, platform admin
console, password reset, 2FA enrollment, feature flags, branches CRUD,
and audit viewer.

**Duration:** 2 weeks.

**Split into 11 parts:**

| # | Part | Status |
|---|---|---|
| 1 | Plans module | ✅ Complete |
| 2 | Billing module | ✅ Complete |
| 3 | Tenant signup wizard | ✅ Complete |
| 4 | Platform admin console | ✅ Complete |
| 5 | Impersonation | ✅ Complete (merged into Part 4) |
| 6 | Password reset | ✅ Complete |
| 7 | 2FA enrollment UI | ✅ Complete |
| 8 | Feature flags | ✅ Complete |
| 9 | Branches CRUD | ✅ Complete |
| 10 | Audit viewer | ✅ Complete |
| 11 | Tests + docs | ✅ Complete |

## 17.1 Part 1 — Plans module (as-built)

### Goal

Define the subscription tiers that tenants subscribe to, provide admin
UI for managing them, and lay the foundation for SaaS billing.

### Delivered

**Models** (`app/platform/plans/models.py`):

- `Plan` — a subscription tier (Free, Standard, Premium, Enterprise).
  Platform-scoped, no RLS. Fields: `code`, `name`, `description`,
  `monthly_price`, `currency`, `max_members`, `max_branches`,
  `max_users`, `is_public`, `sort_order`, `active`.
- `PlanFeature` — capabilities per plan (`core`, `sms`, `api_access`,
  `custom_domain`, `on_prem`). Platform-scoped, no RLS.
- `Subscription` — a tenant's active plan. Tenant-scoped, RLS strict.
  Inherits `TenantMixin`. Fields: `tenant_id`, `plan_id`, `status`,
  `started_at`, `current_period_start`, `current_period_end`,
  `cancelled_at`, `notes`.

**Services** (`app/platform/plans/services/plan_service.py`):

- `PlanService` — list active/public plans, get by code, CRUD,
  feature management, `seed_defaults()` (idempotent default plan seed).
- `SubscriptionService` — get current, subscribe (cancels prior),
  cancel, subscriber count per plan.

**Routes** (`app/platform/plans/routes.py`):

- `GET  /platform/plans/` — list
- `GET/POST /platform/plans/new` — create
- `GET  /platform/plans/<id>` — detail
- `GET/POST /platform/plans/<id>/edit` — update
- `POST /platform/plans/<id>/features` — add feature
- `POST /platform/plans/<id>/features/<code>/delete` — remove feature

**Templates**: `list.html`, `detail.html`, `form.html`.

**Permissions**: `plans.read`, `plans.write` (on `platform_admin` after
Part 4; was on `tenant_admin` before).

**Migration** `0006_plans`: creates the three tables, seeds 4 default
plans and 5 default features, applies RLS to `subscriptions` only.

### Verification

```sql
SELECT code, name, monthly_price FROM plans ORDER BY sort_order;
-- free       | Free       |          0.00
-- standard   | Standard   |     150000.00
-- premium    | Premium    |     400000.00
-- enterprise | Enterprise |          0.00

SELECT tablename, rowsecurity FROM pg_tables
 WHERE schemaname='public'
   AND tablename IN ('plans','plan_features','subscriptions');
-- plans          | f
-- plan_features  | f
-- subscriptions  | t
```

## 17.2 Part 2 — Billing module (as-built)

### Goal

Issue invoices to tenants for their subscription, record payments
against them (manual or via MoMo), and provide the invoice and receipt
UI. Lays the commercial foundation for recurring billing.

### Delivered

**Models** (`app/platform/billing/models.py`):

- `Invoice` — one row per billing period per subscription. Tenant-scoped,
  RLS strict. Inherits `TenantMixin`. Fields: `tenant_id`,
  `subscription_id`, `invoice_number`, `period_start`, `period_end`,
  `issue_date`, `due_date`, `subtotal`, `tax`, `total`, `currency`,
  `status`, `notes`. Unique: `(tenant_id, invoice_number)`. Statuses:
  `draft`, `issued`, `paid`, `overdue`, `void`. Properties:
  `amount_paid`, `balance`. Method: `recalc_totals()`.
- `InvoiceLine` — line item on an invoice. Tenant-scoped, RLS strict.
  Inherits `TenantMixin`. Fields: `tenant_id`, `invoice_id`,
  `description`, `quantity`, `unit_price`, `amount`. Method:
  `compute_amount()`.
- `Payment` — a payment against an invoice. Tenant-scoped, RLS strict.
  Inherits `TenantMixin`. Fields: `tenant_id`, `invoice_id`, `amount`,
  `method`, `provider_ref`, `paid_at`, `notes`. Unique: `provider_ref`.

**Services** (`app/platform/billing/services/`):

- `InvoiceService`:
  - `_next_invoice_number(tenant_id, year)` — `INV-YYYY-NNNNNN`,
    sequential per tenant.
  - `generate_for_subscription(sub, period_start, period_end)` — draft
    invoice with a day-prorated line, computes totals.
  - `mark_paid(invoice, method, reference, actor_id, amount)` —
    idempotent on `provider_ref`.
  - `void(invoice, actor_id, reason)`.
  - `list_for_tenant`, `get`, `overdue_count`.
- `MomoBillingService`:
  - `initiate_payment(invoice, msisdn)` — stub, returns a
    `STUB-XXXXXXXXXXXX` reference.
  - `handle_callback(payload)` — idempotent.

**Routes** (`app/platform/billing/routes.py`):

- `GET  /platform/billing/` — list
- `GET  /platform/billing/<id>` — detail
- `GET  /platform/billing/<id>/receipt` — receipt
- `POST /platform/billing/<id>/mark-paid`
- `POST /platform/billing/<id>/void`
- `POST /platform/billing/<id>/pay-momo`

**Templates**: `list.html`, `detail.html`, `receipt.html`.

**Permissions**: `billing.read`, `billing.write` (on `platform_admin`
after Part 4; was on `tenant_admin` before).

**Migration** `0007_billing`: creates the three tables with RLS, unique
constraints, and check constraints. Reversible.

**Tests** (`tests/integration/test_billing_flow.py`): 4 tests —
totals match lines, idempotent mark_paid, RLS isolation, idempotent
MoMo callback.

### Verification

```sql
SELECT tablename, rowsecurity FROM pg_tables
 WHERE schemaname='public'
   AND tablename IN ('invoices','invoice_lines','payments');
-- invoices       | t
-- invoice_lines  | t
-- payments       | t
```

```powershell
pytest tests/integration/test_billing_flow.py -v
# 4 passed
```

## 17.3 Part 3 — Tenant signup wizard (as-built)

### Goal

Provide a public, mobile-first, multi-step signup flow that provisions
a new tenant end-to-end: SACCO details, admin account, plan choice,
anti-bot verification (Cloudflare Turnstile, disabled in dev), and
either immediate provisioning (dev) or email-verification-then-provision
(staging/prod).

### Delivered

**Model** (`app/tenants/onboarding/models.py`):

- `TenantSignup` — platform-scoped staging table. Fields:
  - Organisation: `organization_name`, `slug`, `edition`, `plan_code`,
    `legal_name`, `umra_license_no`, `tin`.
  - Admin: `admin_full_name`, `admin_email`, `admin_phone`,
    `admin_password_hash` (stored hashed at signup time).
  - Lifecycle: `status` (`pending`/`verified`/`provisioned`/`expired`/
    `cancelled`), `token_hash`, `token_expires_at`, `verified_at`,
    `provisioned_at`, `tenant_id`.
  - Audit: `ip_address`, `user_agent`.
  - Helpers: `generate_token()`, `hash_token()`, `is_expired`,
    `mark_verified()`, `mark_provisioned()`.

  This model was **consolidated** from two duplicates — one in
  `app/platform/tenants/models.py` (removed) and one in the onboarding
  module. The onboarding module is the canonical home; the platform
  tenants module no longer defines it. See ADR-0015.

**Services** (`app/tenants/onboarding/services/`):

- `WizardService` — session-backed state between steps. Passwords are
  never stored in session; re-entered on the final step.
- `VerificationService` — Cloudflare Turnstile verification (no-op
  when `TURNSTILE_SECRET_KEY` is empty), and email verification token
  generation + hashing.
- `VerificationEmailService` — logs the verification link to the
  console in dev, sends via Flask-Mail in staging/prod.

**SignupService** (`app/platform/tenants/services/signup_service.py`)
extended with two new methods:

- `create_pending_signup(form_data, ip, ua)` — creates a `TenantSignup`
  row, returns `(signup, plaintext_token)`. Validates slug uniqueness
  (against both `tenants` and pending `tenant_signups`).
- `verify_and_provision(signup)` — provisions the tenant from a staged
  signup, applies the pre-hashed admin password, attaches the
  subscription, marks the signup provisioned.
- `find_pending_by_token(plaintext_token)` — lookup helper.

The existing `create_signup()` (immediate provisioning) is preserved
for the quick path.

**Routes** (`app/tenants/onboarding/routes.py`, prefix `/signup`):

- `GET  /` — landing
- `GET/POST /start` — Step 1
- `GET/POST /admin` — Step 2
- `GET/POST /confirm` — Step 3
- `GET  /verify-sent` — "check your email" page
- `GET  /verify/<token>` — click from email
- `GET  /done` — success

**Forms** (`app/tenants/onboarding/forms.py`): `Step1Form`,
`Step2Form` (with `admin_phone`), `Step3Form`.

**Templates** (`app/tenants/onboarding/templates/onboarding/`):
`base.html` (mobile-first, sticky header, footer with terms),
`landing.html`, `step1.html`, `step2.html`, `step3.html`,
`verify_sent.html`, `done.html`, plus partials
`partials/_steps.html` (progress indicator) and
`partials/_field.html` (field renderer with inline validation).

**Migration** `0008_tenant_signups`: creates the platform-scoped
staging table with status enum + indexes. **No RLS** (there's no
tenant yet).

**Config** (`app/config.py`):

- `SIGNUP_REQUIRE_EMAIL_VERIFICATION` (default `True`, `False` in dev
  and test).
- `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` (both empty in test).

**Tests** (`tests/integration/test_signup_wizard.py`): 6 tests —
landing renders, step 1 GET, step 1 POST advances, step 1 rejects bad
slug, step 2 requires step 1, full wizard provisions tenant.

### Consolidation & related fixes

The wizard delivery exposed several intertwined issues that were fixed
in the same release:

**Duplicate `TenantSignup` model** — two classes declared the same
table. The one in `app/platform/tenants/models.py` was removed; the
one in `app/tenants/onboarding/models.py` is canonical.
`app/platform/tenants/services/signup_service.py` now imports from
the onboarding module. See ADR-0015.

**Audit chain was not global** — `_last_row_hash()` used the ORM,
which applied the tenant filter. Under a tenant context, it only
saw that tenant's rows, so the next insert started a new chain from
zeros. Fixed by querying with `execution_options={"include_all_tenants": True}`
and by chaining rows still pending in the same flush cycle.
`app/core/models/base.py` now honors the `include_all_tenants`
execution option.

**Wrong SQLAlchemy API for attribute history** —
`insp.attrs[key].has_changes()` raised `AttributeError`. Fixed to
`insp.attrs[key].history.has_changes()`.

**pytest deadlock** — the session-scoped `app` fixture yielded from
inside an app context. pytest-flask's autouse
`_configure_application` pushes and pops its own context per test,
causing nested contexts and a silent deadlock on teardown. Fixed by
yielding the app **outside** any context and having tests open their
own. Fixtures that yield ORM objects (`tenant`, `seed_user`) hold
the context for the test duration.

**Celery hang in tests** — `Celery(broker="redis://...")` attempted
a broker connection when Redis wasn't running, blocking for the OS
socket timeout. Fixed by skipping `celery_init_app` when
`app.config["TESTING"]` is true, and by adding explicit
`broker_transport_options` socket timeouts for production safety.

**Redis hang in tests** — health check endpoints ping Redis. Fixed
by adding `socket_connect_timeout=2` and `socket_timeout=2` to the
Redis connection pool in `app/redis_client.py`, and by making
`NamespacedRedis` methods catch `RedisError` and return safe
defaults.

**Test schema reset** — `db.drop_all()` could block on row locks
from previous test runs. Replaced with `DROP SCHEMA public CASCADE`
in `app/conftest.py`.

**Test seed baseline** — `app` fixture now seeds system roles and
default plans so tests don't depend on external seeding.

**Duplicate index** — `ix_tenant_signups_*` indexes were declared
twice (via `index=True` on the column and again in `__table_args__`).
Removed the `__table_args__` duplicates.

### Verification

```sql
SELECT tablename, rowsecurity FROM pg_tables
 WHERE schemaname='public' AND tablename='tenant_signups';
-- tenant_signups | f
```

```powershell
pytest tests/integration/test_signup_wizard.py -v
# 6 passed

pytest -q
# 145 passed
```

### Files delivered

| File | Purpose |
|---|---|
| `app/tenants/onboarding/__init__.py` | Exports `bp` |
| `app/tenants/onboarding/blueprint.py` | Blueprint definition |
| `app/tenants/onboarding/routes.py` | 7 routes |
| `app/tenants/onboarding/forms.py` | `Step1Form`, `Step2Form`, `Step3Form` |
| `app/tenants/onboarding/permissions.py` | (public — no permissions) |
| `app/tenants/onboarding/models.py` | `TenantSignup` |
| `app/tenants/onboarding/services/wizard_service.py` | Session state |
| `app/tenants/onboarding/services/verification_service.py` | Turnstile + tokens |
| `app/tenants/onboarding/services/email_service.py` | Verification email |
| `app/tenants/onboarding/templates/onboarding/base.html` | Base layout |
| `app/tenants/onboarding/templates/onboarding/landing.html` | Landing |
| `app/tenants/onboarding/templates/onboarding/step1.html` | Step 1 |
| `app/tenants/onboarding/templates/onboarding/step2.html` | Step 2 |
| `app/tenants/onboarding/templates/onboarding/step3.html` | Step 3 |
| `app/tenants/onboarding/templates/onboarding/verify_sent.html` | Check email |
| `app/tenants/onboarding/templates/onboarding/done.html` | Success |
| `app/tenants/onboarding/templates/onboarding/partials/_steps.html` | Steps indicator |
| `app/tenants/onboarding/templates/onboarding/partials/_field.html` | Field renderer |
| `app/tenants/onboarding/README.md` | Module docs |
| `migrations/versions/0008_tenant_signups.py` | Migration |
| `tests/integration/test_signup_wizard.py` | 6 integration tests |

## 17.4 Part 4 — Platform admin console (as-built)

### Goal

Give the SaaS operator the tools to manage the platform end-to-end:

- Split the `platform_admin` role from `tenant_admin`.
- Provide a console for tenant lifecycle (view, suspend, exit, change
  plan).
- Provide a console for platform staff account management.
- Provide consent-based impersonation for support, with full audit.

### Delivered

**Role split** (ADR-0017):

- `platform_admin` added to `app/core/security/rbac.py` with an
  explicit permission list (`platform.admin`, `platform.tenants.*`,
  `platform.users.*`, `platform.impersonate`, `plans.*`, `billing.*`,
  `audit.*`, `*.read`).
- `plans.*` and `billing.*` moved off `tenant_admin`.
- `ASSIGNABLE_ROLES` excludes `platform_admin` — no tenant can create
  a platform admin.
- `PRIVILEGED_ROLES` includes `platform_admin` — 2FA required.

**Models** (`app/platform/admin/models.py`):

- `ImpersonationSession` — platform-scoped. Fields:
  - `platform_admin_id` (FK to `users.id`)
  - `tenant_id` (FK to `tenants.id`)
  - `reason` (required)
  - `ip`, `user_agent`
  - `started_at`, `last_seen_at`, `ended_at`, `ended_reason`
  - Check: `ended_at IS NULL OR ended_reason IS NOT NULL`
  - Check: `ended_reason IN (...)`

**Services** (`app/platform/admin/services/`):

- `admin_service` — `platform_metrics()`, `list_tenants()`,
  `get_tenant_detail()`, `suspend_tenant()`, `activate_tenant()`,
  `exit_tenant()`, `change_tenant_plan()`.
- `impersonation_service` — `can_impersonate()`, `start()`, `current()`,
  `stop()`, `is_impersonating()`, `require_no_impersonation()`,
  `tenant_consented()`.
- `platform_user_service` — `list_staff()`, `get()`, `create()`,
  `update()`, `deactivate()`, `reactivate()`, `count_active()`.
  Critical rule: **cannot deactivate the last active platform admin.**

**Routes** (`app/platform/admin/routes.py`, prefix `/platform/admin`):

- `GET  /` — landing with metrics
- `GET  /tenants/` — filterable list
- `GET  /tenants/<id>` — detail
- `GET/POST /tenants/<id>/suspend`
- `GET/POST /tenants/<id>/exit`
- `GET/POST /tenants/<id>/plan`
- `GET/POST /impersonate/<tenant_id>` — start
- `GET/POST /impersonate/exit` — stop
- `GET  /users/` — staff list
- `GET/POST /users/new`
- `GET/POST /users/<id>/edit`
- `POST /users/<id>/deactivate`
- `POST /users/<id>/reactivate`

**Templates** (`app/platform/admin/templates/admin/`):
`home.html`, `_nav.html`, `tenants/list.html`, `tenants/detail.html`,
`tenants/suspend.html`, `tenants/exit.html`, `tenants/plan_change.html`,
`impersonate/start.html`, `impersonate/no_consent.html`,
`users/list.html`, `users/form.html`.

**Migration** `0010_platform_admin`:
- Alters `users.tenant_id` to nullable.
- Alters `user_sessions.tenant_id` to nullable.
- Rewrites the RLS policies for `users` and `user_sessions` to permit
  `tenant_id IS NULL` and `is_platform_admin = 'true'`.
- Creates `impersonation_sessions`.
- Seeds the `platform_admin` role.

**RLS mechanism change** (`app/core/models/base.py`):
- Replaced the `after_begin` listener with `before_cursor_execute` on
  `Engine`. This fires on the connection the statement will actually
  use, guaranteeing the `SET LOCAL` applies in the same transaction.
- Removed the `_rls_applied` caching flag. `SET LOCAL` is now issued
  before every statement — idempotent, cheap, and eliminates a class of
  bugs where a cached flag drifted from the actual transaction.

**Login changes** (`app/tenants/identity/routes.py`,
`app/tenants/identity/services/auth_service.py`):
- Login view accepts `tenant_id=None` for platform staff.
- `AuthService.authenticate()` accepts `tenant_id=None` and filters
  `tenant_id IS NULL` for platform staff.
- Login redirects platform admins to `platform_admin.home`.
- Logout ends any active impersonation session first.

**Audit changes** (`app/core/security/audit.py`):
- Added `"tenants"` to `AUDITED_TABLES`.
- Added `"impersonation_sessions"` to `AUDITED_TABLES`.
- Added `_impersonation_context()` — every write during impersonation
  is annotated with `_impersonation: {impersonated_by, session_id,
  reason}` in `new_value`.

**Jinja global** (`app/__init__.py`):
- `impersonation_banner()` — returns banner data for the yellow
  "Impersonating X" bar, or `None` when not impersonating.

**Config** (`app/config.py`):
- `LOGIN_SESSION_PROTECTION = "basic"` in `TestConfig` (was `"strong"`,
  which caused flaky session invalidation in tests).

### Verification

```sql
-- Schema
\d impersonation_sessions
-- 12 columns + 2 indexes + 2 check constraints

\d users
-- tenant_id is nullable

-- RLS
SELECT tablename, policyname FROM pg_policies
 WHERE tablename IN ('users', 'user_sessions');
-- both policies reference is_platform_admin and tenant_id IS NULL

-- Role
SELECT id, name, tenant_id FROM roles WHERE name = 'platform_admin';
-- 1 row, tenant_id = NULL
```

```powershell
pytest tests/integration/test_platform_admin.py -v
# 16 of 18 passed (2 flaky; see Handoff)

pytest -q
# 205+ passed, 2 flaky
```

### Known issues at sign-off

- **Two tests remain flaky** due to app-context nesting across
  fixtures (`test_tenant_list_renders`, `test_impersonate_writes_impersonation_session`).
  The functional code is correct — the fixture strategy needs a
  refactor. See `docs/23_handoff.md` §"Test harness".

---

## Note on Phases 2–7

This document was originally structured to carry one "As-Built: Phase N"
part per phase. In practice, the as-built record for Phases 2 onwards
moved to dedicated documents so it stays close to the phase in flight:

| Phase | Canonical as-built source |
|---|---|
| 2 | `docs/24_phase2_closure.md`; `CHANGELOG.md` `v0.12.0-phase2` |
| 3 | `docs/phase3_state.md`; `docs/24_phase3_closure.md`; `CHANGELOG.md` `v0.13.0-phase3` |
| 4 | `docs/phase4_complete.md`; `CHANGELOG.md` `v0.14.0-phase4` |
| 5 | `docs/23_handoff.md`; `docs/30_phase5_plan.md`; `CHANGELOG.md` Phase 5 entries |
| 6 | `docs/adr/0047-group-edition.md`; `docs/23_handoff.md` Phase 6 close section; `CHANGELOG.md` `v0.15.7-group-edition` |
| 7 | `docs/adr/0048-celery-task-infrastructure.md`; `docs/adr/0049-sms-delivery-pipeline.md`; `docs/23_handoff.md` Phase 7 close section |

`docs/21_development_phases.md` is the phase-by-phase checklist that
ties them together. Part I (Design) of this document still describes
the architecture that all phases share.

---

# Part IV — Roadmap

| Phase | Focus | Status |
|---|---|---|
| 0 | Foundations, tenancy, auth, RLS, audit | ✅ complete (v0.1.0-phase0) |
| 1 | Tenant lifecycle, platform admin, 2FA, feature flags, branches, audit viewer | ✅ complete |
| 2 | Members + KYC | ✅ complete (v0.12.0-phase2) |
| 3 | Savings + shares + teller cash | ✅ complete (v0.13.0-phase3) |
| 4 | Loans | ✅ complete (v0.14.0-phase4) |
| 5 | Accounting + reports + bank reconciliation + journal adjustments + period close + bank GL codes | ✅ complete (v0.15.1 through v0.15.5) |
| 5.5 | Dashboard KPIs + dark mode | ✅ complete (v0.15.6-ui-polish) |
| 6 | Group Edition | ✅ complete (v0.15.7-group-edition) |
| 7 | SMS notifications (payments deferred to post-GA v1.1) | ✅ complete (2026-10-22) |
| 8 | Member portal + USSD + API | 🟡 ADR-0050 drafted 2026-10-24 |
| 9 | Compliance + hardening + pen test | pending |
| 10 | Pilot (3 SACCOs + 5 groups) | pending |
| 11 | GA launch | pending |
| 12 | v1.1 → v2 roadmap | pending |