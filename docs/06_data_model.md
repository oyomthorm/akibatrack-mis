# Data Model

Schema reference for SACCO MIS. Reflects the current state of the
database, plus placeholder notes for tables planned in later phases.

**Last updated:** Phase 7 complete (2026-10-24). Phase 6 (Group Edition, 12 tables) and Phase 7 (SMS notifications, 5 tables) are documented in full in ADR-0047 and ADR-0049; this doc covers the schema through Phase 5 in detail and summarizes 6/7 in sections 2 and 21.7.

For tenancy mechanics see `docs/07_multi_tenancy.md`. For security
column treatment see `docs/08_security.md`. For the module that owns
each table, see `docs/20_repository_structure.md`.

---

## 1. Conventions

### 1.1 Naming

- Table names: **plural, snake_case**.
- Column names: **snake_case**.
- Primary key: always `id`.
- Foreign keys: `<singular>_id`.
- Encrypted fields: `<name>_enc` (`BYTEA`).
- Blind index: `<name>_hash` (`CHAR(64)`).
- Timestamps: `<verb>_at`.

### 1.2 Types

| Domain | Type | Notes |
|---|---|---|
| Money | `NUMERIC(18, 2)` | Never `FLOAT` |
| Timestamps | `TIMESTAMPTZ` | UTC on disk |
| IDs | `BIGSERIAL` / `SERIAL` | |
| Booleans | `BOOLEAN` | |
| Enums | `VARCHAR(N)` + `CHECK` | |
| JSON | `JSONB` | |
| Ciphertext | `BYTEA` | pgcrypto |
| Blind index | `CHAR(64)` | Hex SHA-256 |

### 1.3 Constraints

- Every FK indexed.
- Every tenant-scoped table indexed on `(tenant_id)` at minimum.
- Composite `(tenant_id, <column>)` on hot paths.
- Partial indexes on `WHERE deleted_at IS NULL` and status filters.
- Unique constraints on tenant-scoped columns are always composite
  with `tenant_id`.

### 1.4 Mixins

| Mixin | Adds | Where used |
|---|---|---|
| `TimestampMixin` | `created_at`, `updated_at` | Every table |
| `SoftDeleteMixin` | `deleted_at`, `deleted_by` | Master data |
| `TenantMixin` | `tenant_id` + SQLAlchemy events | Every tenant-scoped table |

### 1.5 RLS

Every tenant-scoped table has:

    ALTER TABLE <t> ENABLE ROW LEVEL SECURITY;
    ALTER TABLE <t> FORCE ROW LEVEL SECURITY;
    CREATE POLICY <t>_tenant_isolation ON <t>
      USING (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        [ OR tenant_id IS NULL ]   -- only for permissive tables
      )
      WITH CHECK (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
        [ OR tenant_id IS NULL ]   -- only for permissive tables
      );

Two branches:

- `current_setting('app.is_platform_admin', true) = 'true'` — platform
  admin context; grants cross-tenant visibility (ADR-0018).
- `tenant_id = current_tenant` — strict tenant-scoping.

The `OR tenant_id IS NULL` branch is added **only** for permissive
tables: `users`, `user_sessions`. Those tables allow
platform-scoped rows (platform staff). `audit_log` no longer has
an RLS policy — migration `0024_audit_log_no_rls` dropped it,
because the hash chain is a global invariant and RLS is a
per-tenant boundary.

Exceptions (each has an ADR or documented rationale):

- `tenants` — root table, no `tenant_id` column.
- `tenant_domains` — resolver reads it before any tenant context
  exists; RLS cannot scope it (ADR-0040, migration 0028).
- `roles` — shared system catalogue (ADR-0011).
- `plans`, `plan_features` — platform-scoped, shared across tenants
  (ADR-0013).
- `tenant_signups` — platform-scoped staging table for signups that
  don't yet have a tenant (ADR-0015).
- `impersonation_sessions` — platform-scoped audit table (ADR-0017).
- `audit_log` — global hash chain, not per-tenant (migration 0024).
- `alembic_version` — Alembic internal.

### 1.6 The `NULLABLE_TENANT_TABLES` set

In `app/conftest.py`, the list `NULLABLE_TENANT_TABLES` names the
tables whose policy includes `OR tenant_id IS NULL`:

    NULLABLE_TENANT_TABLES = {"users", "user_sessions"}

Adding a table to this set adds the `OR tenant_id IS NULL` clause to
its policy in the test DB. The production policy is set by the
migration.

---

## 2. Entity groups

| Group | Tables | Owner module | Phase |
|---|---|---|---|
| **Platform** | `tenants`, `tenant_configs`, `tenant_domains` | `app/platform/tenants/` | 0 |
| **Identity** | `roles`, `users`, `user_sessions`, `password_resets`, `recovery_codes` | `app/tenants/identity/` | 0 / 1 |
| **Organisation** | `branches` | `app/tenants/organization/` | 0 (schema) / 1 (CRUD) |
| **Features** | `tenant_feature_flags` | `app/tenants/features/` | 0 (schema) / 1 (services) |
| **Audit** | `audit_log` | `app/tenants/audit/` | 0 |
| **Accounting** | `gl_accounts` | `app/tenants/accounting/` | 0 (schema) / 5 (services) |
| **Plans** | `plans`, `plan_features`, `subscriptions` | `app/platform/plans/` | 1 Part 1 |
| **Billing** | `invoices`, `invoice_lines`, `payments` | `app/platform/billing/` | 1 Part 2 |
| **Signup** | `tenant_signups` | `app/tenants/onboarding/` | 1 Part 3 |
| **Platform admin** | `impersonation_sessions` | `app/platform/admin/` | 1 Part 4 |
| **Members** | `members`, `next_of_kin`, `beneficiaries`, `member_documents` | `app/tenants/members/` | 2 |
| **Savings** | `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions` | `app/tenants/savings/` | 3 |
| **Shares** | `share_products`, `share_accounts`, `share_transactions`, `dividend_declarations`, `dividend_allocations` | `app/tenants/shares/` | 3 |
| **Cash** | `cash_sessions`, `cash_movements` | `app/tenants/cash/` | 3 |
| **Loans** | Shipped (Parts 1–8): `loan_products`, `loan_product_rates`, `loan_product_fees`, `loan_applications`, `loan_guarantors`, `loans`, `loan_schedule`, `loan_transactions`, `loan_provisions`. Pending (Part 9+): `loan_restructurings`. | `app/tenants/loans/` | 4 |
| **GL core** | `journal_entries`, `journal_lines` | `app/tenants/accounting/` | 3 |
| **Banking** | `bank_accounts` (Phase 4 schema, Phase 5 services); `bank_statement_imports`, `bank_statement_lines`, `bank_reconciliations` (Phase 5 Part 2) | `app/tenants/bank/` | 4 / 5 |
| **Journal adjustments** | `journal_adjustments` (Phase 5 Part 3) | `app/tenants/journal_adjustments/` | 5 |
| **Group** | 12 tables: `group_cycles`, `group_meetings`, `group_attendance`, `group_meeting_entries`, `group_fines_catalog`, `group_fines_applied`, `group_positions`, `group_loans`, `group_loan_repayments`, `group_shareout_runs`, `group_shareout_payouts`, `group_fund_transactions` (schema in ADR-0047) | `app/tenants/group/` | 6 |
| **Payments** | (deferred to post-GA per roadmap v1.1) | — | — |
| **Notifications** | 5 tables: `sms_outbox`, `sms_delivery_log`, `notification_preferences`, `sms_usage`, `notification_templates` (schema in ADR-0049) | `app/tenants/notifications/` | 7 |
| **Reports** | `report_runs`, `regulatory_returns` | `app/tenants/reports/` | 5 |
| **Compliance** | `consent_log`, `dsr_requests` | `app/tenants/compliance/` | 9 |

Note on the name `payments`: it appears in both Billing (SaaS invoice
payments, Phase 1 Part 2) and Payments (member savings/loan payments,
Phase 7). The Phase 1 table is strictly about SaaS invoices. See
ADR-0014 for the naming plan.

---

## 3. Platform tables

### `tenants`

Root of the schema. One row per SACCO or Group using the platform.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `slug` | `VARCHAR(40) UNIQUE` | Subdomain identifier |
| `name` | `VARCHAR(120)` | |
| `legal_name` | `VARCHAR(200)` | |
| `umra_license_no` | `VARCHAR(60)` | |
| `tin` | `VARCHAR(20)` | |
| `edition` | `VARCHAR(20)` | `sacco` / `group` / `hybrid` |
| `plan` | `VARCHAR(20)` | `free` / `standard` / `premium` / `enterprise` |
| `status` | `VARCHAR(20)` | `trial` / `active` / `suspended` / `exited` |
| `primary_domain` | `VARCHAR(120) UNIQUE` | |
| `data_region` | `VARCHAR(20)` | |
| `country_code` | `VARCHAR(2)` | ISO 3166-1 alpha-2. Default `'UG'`. Reserved; no reader (ADR-0038) |
| `entity_type` | `VARCHAR(20)` | `sacco` / `group` / `union` / `platform`. Reserved; no reader (ADR-0038) |
| `parent_tenant_id` | `BIGINT NULL FK` | Self-reference; hierarchy slot. Reserved; no reader (ADR-0038) |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `entity_type IN ('sacco', 'group', 'union', 'platform')`.

Indexes: `ix_tenants_country_code` on `country_code`,
`ix_tenants_parent_tenant_id` on `parent_tenant_id`.

RLS: disabled — root table.

Audited: **yes** (added in Phase 1 Part 4). Platform admin actions on
tenants (suspend, exit, plan change) produce audit rows with
`tenant_id = NULL`. See section 10.

### `tenant_configs`

Per-tenant settings.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK UNIQUE` | 1:1 with tenant |
| `currency` | `VARCHAR(3)` | Default `UGX` |
| `timezone` | `VARCHAR(40)` | Default `Africa/Kampala` |
| `fiscal_year_start_month` | `INTEGER` | Default 1 |
| `default_interest_rate` | `NUMERIC(5,2)` | Default 15 |
| `settings` | `JSONB` | See below |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

RLS: strict.

`settings` JSONB holds per-tenant flags. Known keys:

| Key | Type | Purpose |
|---|---|---|
| `support_access_enabled` | bool | Consent flag for platform admin impersonation (ADR-0017 section D5) |
| `loan_provision_rates` | dict[str, str] | Per-bucket provisioning rates (`{"1": "0.01", ..., "5": "1.00"}`). Read by `provision_service._load_rates()`; absent means the ADR-0035 §D1 UMRA-typical defaults apply. (ADR-0035 §D11) |

### `tenant_domains`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `domain` | `VARCHAR(120) UNIQUE` | |
| `verified` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

RLS: **disabled** — migration `0028_tenant_domains_no_rls`
(ADR-0040). The resolver reads this table before any tenant context
exists; the policy could only be satisfied by a platform-admin escape
clause. Write access is enforced at the application layer. The
original policy remains defined but inert (`SELECT polname FROM
pg_policy WHERE polrelid = 'tenant_domains'::regclass`).

---

## 4. Identity tables

### `roles`

| Column | Type | Notes |
|---|---|---|
| `id` | `SERIAL PK` | |
| `tenant_id` | `BIGINT FK NULL` | NULL for system roles |
| `name` | `VARCHAR(40)` | |
| `description` | `VARCHAR(200)` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, name)`. RLS: disabled — system catalogue
(ADR-0011).

Seeded rows: 11 system roles, including `platform_admin` (added in
Phase 1 Part 4). See `app/core/security/rbac.py:SYSTEM_ROLES`.

### `users`

Staff accounts — both tenant staff and platform staff.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NULL` | NULL for platform staff (ADR-0017 section D3) |
| `username` | `VARCHAR(60)` | Unique per tenant |
| `email` | `VARCHAR(120)` | Unique per tenant |
| `password_hash` | `VARCHAR(255)` | Argon2id |
| `full_name` | `VARCHAR(120)` | |
| `phone_enc` / `phone_hash` | `BYTEA` / `CHAR(64)` | Encrypted + blind index |
| `role_id` | `INTEGER FK` | |
| `branch_id` | `BIGINT FK` | |
| `active` | `BOOLEAN` | |
| `totp_secret` | `VARCHAR(64)` | 2FA |
| `token_version` | `INTEGER` | |
| `failed_logins` | `INTEGER` | |
| `locked_until` | `TIMESTAMPTZ` | |
| `last_login_at` / `last_login_ip` | `TIMESTAMPTZ` / `VARCHAR(45)` | |
| `deleted_at` | `TIMESTAMPTZ` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, username)`, `(tenant_id, email)`.
Indexes: `(tenant_id)`, `(tenant_id, phone_hash)`.

RLS: **permissive.** The policy includes `OR tenant_id IS NULL`
because platform staff have `tenant_id = NULL`:

    USING (
      current_setting('app.is_platform_admin', true) = 'true'
      OR tenant_id IS NULL
      OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
    )

**Note on uniqueness:** the `(tenant_id, username)` and
`(tenant_id, email)` constraints do not prevent two platform staff
(whose `tenant_id IS NULL`) from sharing a username or email, because
Postgres treats NULLs as distinct. `PlatformUserService` checks
uniqueness explicitly. See ADR-0017.

Inherits `TenantMixin`. `TenantMixin`'s auto-stamp only fires when the
object's `tenant_id` is None — platform staff are created with
`tenant_id` explicitly `None`, so the stamp is skipped.

### `user_sessions`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NULL` | NULL for platform admin sessions (ADR-0017 section D3) |
| `user_id` | `BIGINT FK` | |
| `jti` | `VARCHAR(64)` | |
| `ip` | `VARCHAR(45)` | |
| `user_agent` | `VARCHAR(255)` | |
| `revoked_at` / `expires_at` | `TIMESTAMPTZ` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Index: `(tenant_id, user_id)`.

RLS: **permissive.** Same shape as `users`. Inherits `TenantMixin`.

### `password_resets`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | NOT NULL — password resets are tenant-scoped |
| `user_id` | `BIGINT FK` | |
| `token_hash` | `VARCHAR(128)` | SHA-256 |
| `used_at` / `expires_at` | `TIMESTAMPTZ` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Index: `(token_hash)`. RLS: strict. Inherits `TenantMixin`.

Note: platform admin password resets will be handled in a future phase
(directly by another platform admin via the console).

### `recovery_codes`

Phase 1 Part 7. Single-use recovery codes for 2FA. One row per code.
Only the SHA-256 hash is stored; the plaintext is shown once, at
enrolment.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `user_id` | `BIGINT FK` | |
| `code_hash` | `VARCHAR(128)` | SHA-256 hex of the plaintext code |
| `used_at` | `TIMESTAMPTZ` | Null until consumed |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Indexes: `(tenant_id)`, `(user_id)`, `(code_hash)`,
`(user_id, used_at)`.

RLS: strict. Inherits `TenantMixin`.

Codes are generated by `RecoveryCodeService.generate(user)` in
`app/tenants/identity/services/recovery_code_service.py`. The
alphabet excludes `I`, `O`, `0`, `1`. Codes are displayed with a
hyphen every five characters (`ABCDE-FGHIJ`) and normalized to
uppercase without hyphens before hashing.

---

## 5. Organisation

### `branches`

Phase 1 Part 9. Branch offices of a tenant. The model moved from
`app/platform/tenants/models.py` to `app/tenants/organization/models.py`
in Phase 1 Part 9.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `code` | `VARCHAR(20)` | Uppercase, 2–20 characters |
| `name` | `VARCHAR(120)` | |
| `address` | `VARCHAR(200)` | |
| `phone` | `VARCHAR(20)` | |
| `active` | `BOOLEAN` | Default `true` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, code)`. Index: `(tenant_id)`.

RLS: strict. Inherits `TenantMixin`.

Business rules enforced by `BranchService`:

- A tenant must always have at least one active branch. Deactivating
  the last active branch is refused.
- A branch with users assigned cannot be hard-deleted.
- `BranchService.ensure_default()` creates an `HQ` branch during
  tenant provisioning.

---

## 6. Features

### `tenant_feature_flags`

Phase 1 Part 8. Per-tenant feature flag overrides. The model moved
from `app/platform/tenants/models.py` to
`app/tenants/features/models.py` in Phase 1 Part 8.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `flag` | `VARCHAR(60)` | Matches a registry key |
| `enabled` | `BOOLEAN` | Default `false` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, flag)`. Index: `(tenant_id)`.

RLS: strict. Inherits `TenantMixin`.

Absence of a row means "use the registry default" — see
`app/tenants/features/registry.py`. Flags declared with
`manageable_by_tenant=False` are plan-gated and cannot be toggled by
a tenant; they are set by `FeatureService.reconcile_with_plan()` when
the tenant's subscription changes.

---

## 7. Audit

### `audit_log`

Hash-chained audit trail. The chain is GLOBAL, not per-tenant: every
row's `row_hash` includes the previous row's `row_hash` regardless of
tenant. Any modification or deletion breaks the chain from that point.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NULL` | NULL for platform events |
| `user_id` | `BIGINT` | Actor |
| `action` | `VARCHAR(60)` | `insert` / `update` / `delete` |
| `entity` | `VARCHAR(40)` | Table name |
| `entity_id` | `BIGINT` | |
| `old_value` / `new_value` | `TEXT` | JSON |
| `ip_address` / `user_agent` | `VARCHAR(45)` / `VARCHAR(255)` | |
| `request_id` | `VARCHAR(64)` | |
| `prev_hash` / `row_hash` | `CHAR(64)` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Index: `(tenant_id, created_at)`. RLS: **disabled** — migration
`0024_audit_log_no_rls` dropped the policy. The chain is global;
RLS is per-tenant. Tenant-scoped readers filter by `tenant_id` in
the query. Partitioned by month from Phase 5.

**Audited tables** (as of Phase 4 close; source of truth is
`AUDITED_TABLES` in `app/core/security/audit.py`):

    # Platform
    tenants, tenant_configs, tenant_signups,
    # Identity
    users, roles, user_sessions,
    # Organisation
    branches,
    # Members (Phase 2)
    members, next_of_kin, beneficiaries, member_documents,
    # Plans & billing
    invoices, invoice_lines, payments,
    # Platform admin
    impersonation_sessions,
    # Accounting
    gl_accounts, bank_accounts, journal_entries, journal_lines,
    # Bank reconciliation (Phase 5 Part 2)
    bank_statement_imports, bank_statement_lines, bank_reconciliations,
    # Manual journal adjustments (Phase 5 Part 3)
    journal_adjustments,
    # Accounting periods (Phase 5 Part 4)
    accounting_periods,
    # Savings (Phase 3)
    savings_products, savings_product_rates,
    savings_accounts, savings_transactions,
    # Shares (Phase 3)
    share_products, share_accounts, share_transactions,
    # Cash (Phase 3)
    cash_sessions, cash_movements,
    # Dividends (Phase 3)
    dividend_declarations, dividend_allocations,
    # Loans (Phase 4)
    loan_products, loan_product_rates, loan_product_fees,
    loan_applications, loan_guarantors,
    loan_schedule, loan_transactions, loan_provisions,
    # Deferred / reserved — see app/core/security/audit.py: AUDITED_TABLES
    # for the authoritative set. Phase 6 group_* tables and Phase 7 SMS
    # tables are handled by their own migrations; check the source directly.
    payment_callbacks, consent_log

`tenants` and `impersonation_sessions` were added in Phase 1 Part 4;
`tenants` produces audit rows for the platform admin's lifecycle
actions (suspend, exit, plan change). Phase 4 added `bank_accounts`
(pre-work), the eleven loan tables across Parts 1–5, and
`loan_provisions` (Part 8).

⚠️ **Known discrepancy.** Two entries currently in `AUDITED_TABLES`
do not match a real `__tablename__`: `loan_schedules` (the table is
`loan_schedule`, singular) and `loan_repayments` (no such table;
the ledger is `loan_transactions`). The audit listener compares
`__tablename__` against the set, so neither name ever fires — the
correct singular `loan_schedule` is in the set and audits correctly;
`loan_repayments` is dead code. Recording here so a Phase 5
housekeeping pass can delete both stale entries without
re-discovering the mismatch. The singular `loan_schedule` entry is
the one that matters and it is present.

**Platform-scoped writes:** rows written by a platform admin acting
on tenant data carry `tenant_id = NULL` in `audit_log`. Because
migration `0024_audit_log_no_rls` dropped the RLS policy on
`audit_log` (see §1.5), null-tenant audit rows are readable from
any context; authorisation to see them is enforced by the
`audit.read` permission at the route, not by the row policy.

---

## 8. Accounting

### `gl_accounts`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `code` | `VARCHAR(10)` | |
| `name` | `VARCHAR(120)` | |
| `type` | `VARCHAR(20)` | `asset` / `liability` / `equity` / `income` / `expense` |
| `active` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, code)`. RLS: strict. Inherits `TenantMixin`.

26 default accounts seeded at provisioning (see
`DEFAULT_GL_ACCOUNTS` in `app/core/tenancy/provisioning.py`).
`1050 Bank - In Transit` and `5051 Bank Charges` arrived in migration
`0027_backfill_bank_gl` (ADR-0039). `1090 Allowance for Loan Losses`,
`2050 Member Loan Credits`, and `5060 Loan Recoveries` arrived in
migration `0030_backfill_loan_gl` (Phase 4 Part 1). All other codes
date from Phase 0 or Phase 3.

### `journal_entries` / `journal_lines`

See §14. These tables landed in Phase 3 Part 1, alongside the
existing `gl_accounts` catalogue.

---

## 9. Plans and subscriptions (Phase 1 Part 1)

### `plans`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `code` | `VARCHAR(40) UNIQUE` | `free` / `standard` / `premium` / `enterprise` |
| `name` | `VARCHAR(80)` | |
| `description` | `TEXT` | |
| `monthly_price` | `NUMERIC(18, 2)` | |
| `currency` | `VARCHAR(3)` | Default `UGX` |
| `max_members` | `INTEGER` | |
| `max_branches` | `INTEGER` | |
| `max_users` | `INTEGER` | |
| `is_public` | `BOOLEAN` | |
| `sort_order` | `INTEGER` | |
| `active` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

RLS: disabled — platform-scoped (ADR-0013).

Seeded rows: `free` (0 UGX / 50 members), `standard` (150k / 500),
`premium` (400k / 2000), `enterprise` (negotiated / 100k).

### `plan_features`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `plan_id` | `BIGINT FK` | ON DELETE CASCADE |
| `code` | `VARCHAR(40)` | |
| `enabled` | `BOOLEAN` | |
| `limit_value` | `INTEGER` | |
| `description` | `VARCHAR(200)` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(plan_id, code)`. RLS: disabled.

Seeded feature codes: `core`, `sms`, `api_access`, `custom_domain`,
`on_prem`. The mapping from `code` to registry flag is in
`app/tenants/features/registry.py`.

### `subscriptions`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `plan_id` | `BIGINT FK` | |
| `status` | `VARCHAR(20)` | `active` / `past_due` / `cancelled` / `trial` / `suspended` |
| `started_at` | `TIMESTAMPTZ` | |
| `current_period_start` / `current_period_end` | `TIMESTAMPTZ` | |
| `cancelled_at` | `TIMESTAMPTZ` | |
| `notes` | `TEXT` | Admin-supplied note on plan change |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Indexes: `(tenant_id)`, `(plan_id)`, `(tenant_id, status)`. RLS: strict.
Inherits `TenantMixin`.

`SubscriptionService.subscribe(tenant_id, plan_code, notes=None)`
cancels the prior active subscription, creates a new one, and calls
`FeatureService.reconcile_with_plan(plan, tenant_id=tenant_id)` to
align the tenant's flags with the plan.

---

## 10. Billing (Phase 1 Part 2)

### `invoices`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `subscription_id` | `BIGINT FK NULL` | |
| `invoice_number` | `VARCHAR(40)` | `INV-YYYY-NNNNNN`, unique per tenant |
| `period_start` / `period_end` | `TIMESTAMPTZ` | |
| `issue_date` / `due_date` | `TIMESTAMPTZ` | |
| `subtotal` / `tax` / `total` | `NUMERIC(18, 2)` | |
| `currency` | `VARCHAR(3)` | |
| `status` | `VARCHAR(20)` | `draft` / `issued` / `paid` / `overdue` / `void` |
| `notes` | `TEXT` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, invoice_number)`. Indexes: `(tenant_id)`,
`(subscription_id)`, `(tenant_id, status)`. RLS: strict. Inherits
`TenantMixin`.

### `invoice_lines`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `invoice_id` | `BIGINT FK` | ON DELETE CASCADE |
| `description` | `VARCHAR(200)` | |
| `quantity` | `INTEGER` | Migrated from `NUMERIC` in `0009_billing_hardening` |
| `unit_price` / `amount` | `NUMERIC(18, 2)` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Indexes: `(tenant_id)`, `(invoice_id)`. RLS: strict. Inherits
`TenantMixin`.

### `payments`

SaaS invoice payments. Not the same as member savings/loan payments
(Phase 7). See ADR-0014.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `invoice_id` | `BIGINT FK` | ON DELETE CASCADE |
| `amount` | `NUMERIC(18, 2)` | |
| `method` | `VARCHAR(20)` | `momo` / `bank` / `cash` |
| `provider_ref` | `VARCHAR(80) UNIQUE` | Idempotency key |
| `paid_at` | `TIMESTAMPTZ` | |
| `notes` | `TEXT` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(provider_ref)`. Indexes: `(tenant_id)`, `(invoice_id)`.
RLS: strict. Inherits `TenantMixin`.

---

## 11. Signup staging (Phase 1 Part 3)

### `tenant_signups`

Platform-scoped staging table for public signups. A row is created
when a user completes the signup wizard. It is provisioned into a live
tenant when the user clicks the verification link (or immediately, if
email verification is disabled).

**No `tenant_id` and no RLS** — there is no tenant yet. Once the
signup is provisioned, `tenant_id` points at the created tenant.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `organization_name` | `VARCHAR(120)` | What the user entered |
| `slug` | `VARCHAR(40)` | Requested subdomain, indexed |
| `edition` | `VARCHAR(20)` | `sacco` / `group` / `hybrid` |
| `plan_code` | `VARCHAR(20)` | Selected plan |
| `admin_full_name` | `VARCHAR(120)` | |
| `admin_email` | `VARCHAR(120)` | Indexed |
| `admin_phone` | `VARCHAR(20)` | Optional |
| `admin_password_hash` | `VARCHAR(255)` | Argon2id hash — never the plaintext |
| `legal_name` | `VARCHAR(200)` | Optional |
| `umra_license_no` | `VARCHAR(60)` | Optional |
| `tin` | `VARCHAR(20)` | Optional |
| `status` | `VARCHAR(20)` | `pending` / `verified` / `provisioned` / `expired` / `cancelled` |
| `token_hash` | `VARCHAR(128)` | SHA-256 hash of the verification token |
| `token_expires_at` | `TIMESTAMPTZ` | 24-hour TTL |
| `verified_at` | `TIMESTAMPTZ` | When the link was clicked |
| `ip_address` | `VARCHAR(45)` | |
| `user_agent` | `VARCHAR(255)` | |
| `tenant_id` | `BIGINT FK NULL` | Set on successful provisioning |
| `provisioned_at` | `TIMESTAMPTZ` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Indexes: `(slug)`, `(admin_email)`, `(token_hash)`.

Check constraint:
`status IN ('pending','verified','provisioned','expired','cancelled')`.

RLS: **disabled** — platform-scoped. There is no tenant yet.

Business rules:

- A signup is created at the end of Step 3 with status `pending`.
- The token is emailed as part of a link; only its hash is stored.
- On link click, the signup transitions to `verified` then to
  `provisioned` after `provision_tenant()` succeeds.
- A signup whose token has expired moves to `expired` on the next
  attempt to use it.
- The dev/test environment provisions immediately (no verification
  step), so no `tenant_signups` row is created in that mode.

---

## 12. Platform admin (Phase 1 Part 4)

### `impersonation_sessions`

One row per impersonation attempt. Created by
`ImpersonationService.start()`; closed by `stop()` or the idle
timeout.

**Platform-scoped — no RLS.** Only platform admins read these rows,
and only from the admin console. Writes are captured by the audit
listener.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `platform_admin_id` | `BIGINT FK` | → `users.id` |
| `tenant_id` | `BIGINT FK` | → `tenants.id` |
| `reason` | `TEXT` | Required; recorded in the audit trail |
| `ip` | `VARCHAR(45)` | Where the session started |
| `user_agent` | `VARCHAR(255)` | |
| `started_at` | `TIMESTAMPTZ` | |
| `last_seen_at` | `TIMESTAMPTZ` | Refreshed on every access (30-min idle timeout) |
| `ended_at` | `TIMESTAMPTZ` | NULL while active |
| `ended_reason` | `VARCHAR(40)` | `manual` / `idle_timeout` / `logout` / `admin_disabled` / `tenant_inactive` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Indexes:

- `(platform_admin_id, ended_at)` — "is this admin impersonating?"
- `(tenant_id, started_at)` — "who has impersonated this tenant?"

Check constraints:

- `ended_at IS NULL OR ended_reason IS NOT NULL`
- `ended_reason IN ('manual','idle_timeout','logout','admin_disabled','tenant_inactive')`

**Audit annotation:** every audited write during an impersonation
session carries an extra key in `new_value`:

    "_impersonation": {
      "impersonated_by": <platform_admin user id>,
      "session_id": <impersonation_sessions.id>,
      "reason": "<str>"
    }

The `_impersonation` key is not part of the hash chain; the context
is auditable via the `impersonation_sessions` audit row itself. See
ADR-0017 section D5 and
`app/core/security/audit.py:_impersonation_context`.

---
## 13. Members (Phase 2)

Four tables, all tenant-scoped, strict RLS. Introduced by migration
`0012_members`. Design decisions: ADR-0020 (numbering), ADR-0021
(NIN and NIRA), ADR-0022 (documents), ADR-0023 (status workflow).
Owner module: `app/tenants/members/`.

### `members`

The SACCO's authoritative record of a person. RLS: strict. Inherits
`TenantMixin`, `TimestampMixin`, `SoftDeleteMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | → `tenants.id` |
| `member_no` | `VARCHAR(15)` | `MBR-YYYY-NNNNNN`; unique per tenant (ADR-0020) |
| `legacy_member_no` | `VARCHAR(40)` | Optional; the SACCO's pre-migration number |
| `first_name` | `VARCHAR(60)` | |
| `middle_name` | `VARCHAR(60)` | Nullable |
| `last_name` | `VARCHAR(60)` | |
| `nin_enc` | `BYTEA` | pgcrypto ciphertext (ADR-0006) |
| `nin_hash` | `CHAR(64)` | HMAC-SHA256 blind index, per-tenant key |
| `phone_enc` | `BYTEA NOT NULL` | |
| `phone_hash` | `CHAR(64) NOT NULL` | |
| `email` | `VARCHAR(120)` | Nullable; not encrypted |
| `date_of_birth` | `DATE` | |
| `gender` | `VARCHAR(20)` | |
| `address` | `VARCHAR(200)` | |
| `branch_id` | `BIGINT FK` | → `branches.id` |
| `photo_doc_id` | `BIGINT FK NULL` | → `member_documents.id` |
| `signature_doc_id` | `BIGINT FK NULL` | → `member_documents.id` |
| `status` | `VARCHAR(20)` | `draft` / `pending_kyc` / `active` / `suspended` / `exited` / `deceased` (ADR-0023) |
| `status_reason` | `VARCHAR(200)` | Required per transition (ADR-0023 §D3) |
| `joined_at` | `TIMESTAMPTZ` | |
| `nira_verified_at` | `TIMESTAMPTZ NULL` | NIRA slot (ADR-0021 §D4); NULL until Phase 8 |
| `nira_verified_name` | `VARCHAR(200) NULL` | NIRA slot |
| `nira_verification_status` | `VARCHAR(20) NULL` | NIRA slot |
| `nira_verification_reason` | `VARCHAR(200) NULL` | NIRA slot |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, member_no)`, `(tenant_id, nin_hash)`.

Indexes: `(tenant_id)`, `(tenant_id, status)`,
`(tenant_id, last_name, first_name)`, GIN trigram on the lowercase
full-name expression (ADR-0020 §9.2).

CHECK constraints: `status IN (...)`, `nira_verification_status IS
NULL OR nira_verification_status IN (...)`.

### `next_of_kin`

A contact person for emergencies and death. RLS: strict.
Inherits `TenantMixin`, `TimestampMixin`, `SoftDeleteMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | ON DELETE CASCADE |
| `full_name` | `VARCHAR(120)` | |
| `relationship` | `VARCHAR(40)` | |
| `phone_enc` / `phone_hash` | `BYTEA` / `CHAR(64)` | Both nullable |
| `address` | `VARCHAR(200)` | |
| `is_primary` | `BOOLEAN` | Default `false` |

Indexes: `(tenant_id)`, `(tenant_id, member_id)`.

### `beneficiaries`

A person who receives the member's estate on death. RLS: strict.
Inherits `TenantMixin`, `TimestampMixin`, `SoftDeleteMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | ON DELETE CASCADE |
| `full_name` | `VARCHAR(120)` | |
| `relationship` | `VARCHAR(40)` | |
| `phone_enc` / `phone_hash` | `BYTEA` / `CHAR(64)` | Both nullable |
| `share_percent` | `NUMERIC(5,2)` | 0.01–100.00; sum across live beneficiaries must equal 100 |

CHECK: `share_percent > 0 AND share_percent <= 100`.

Indexes: `(tenant_id)`, `(tenant_id, member_id)`.

### `member_documents`

Metadata for a document stored in object storage (ADR-0022). The
file bytes are never in the database. RLS: strict. Inherits
`TenantMixin`, `TimestampMixin`, `SoftDeleteMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | ON DELETE CASCADE |
| `kind` | `VARCHAR(30)` | `nin_card` / `photo` / `signature` / `other` |
| `s3_key` | `VARCHAR(255)` | Unique |
| `mime_type` | `VARCHAR(80)` | |
| `size_bytes` | `BIGINT` | |
| `checksum_sha256` | `CHAR(64)` | Tamper-evidence |
| `uploaded_by` | `BIGINT FK NULL` | → `users.id`; NULL for system-generated documents |
| `uploaded_at` | `TIMESTAMPTZ` | |
| `deleted_at` | `TIMESTAMPTZ NULL` | |

CHECK: `kind IN (...)`.

Indexes: `(tenant_id)`, `(tenant_id, member_id)`,
`(tenant_id, member_id, kind)`.

### Audit

All four tables are in `AUDITED_TABLES`. `nin_enc`, `nin_hash`,
`phone_enc`, `phone_hash` are in `SKIP_FIELDS`; they are replaced
with `"***"` in audit snapshots.

---

## 14. General ledger (Phase 3 Part 1)

Two tables, both tenant-scoped, strict RLS. Introduced by migration
`0017_gl_core`. Design decisions: ADR-0028. Owner module:
`app/tenants/accounting/`.

### `journal_entries`

One row per balanced posting. Immutable.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `posting_date` | `DATE` | |
| `source_kind` | `VARCHAR(60)` | e.g. `savings.deposit`, `cash.session.close.variance.short`, `loans.interest`. Validated against `KNOWN_SOURCE_KINDS` at `GLService.post()` time (see §14.1). |
| `source_id` | `BIGINT NULL` | The originating row's id |
| `total_debit` | `NUMERIC(18,2)` | Equals `total_credit` |
| `total_credit` | `NUMERIC(18,2)` | |
| `created_by_user_id` | `BIGINT FK NULL` | |
| `reversed_by_entry_id` | `BIGINT FK NULL` | Self-reference; write-once |
| `reversal_reason` | `TEXT NULL` | Written with the reversal pointer |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK constraints: `total_debit = total_credit`; both non-negative;
`total_debit > 0`; the reversal pointer and reason travel together
or are both null.

Indexes: `(tenant_id, posting_date)`,
`(tenant_id, source_kind, source_id)`, `(tenant_id)`.

### `journal_lines`

Two or more rows per entry. One account affected per row.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `entry_id` | `BIGINT FK` | ON DELETE CASCADE |
| `account_id` | `BIGINT FK` | → `gl_accounts.id` |
| `debit` | `NUMERIC(18,2)` | Default `0` |
| `credit` | `NUMERIC(18,2)` | Default `0` |

CHECK constraints: both non-negative; exactly one side non-zero.

Indexes: `(tenant_id, account_id)`, `(tenant_id, entry_id)`,
`(tenant_id)`.

### `gl_accounts` — catalogue only

`gl_accounts` holds the chart of accounts (code, name, type,
active). It has never carried a balance; balances are computed from
`journal_lines` via `TrialBalanceService`.

### 14.1 Source-kind validation

`GLService.post()` rejects any `source_kind` not in
`KNOWN_SOURCE_KINDS` (defined in `gl_service.py`) with
`GLError("unknown_source_kind")`. This catches typos at the posting
boundary rather than leaving an orphan journal entry that no service
owns.

Two exceptions are accepted automatically:

- `<kind>.reversal` (and nested `<kind>.reversal.reversal`), because
  `GLService.reverse()` posts with that suffix.
- Any name under the reserved `test.*` (dot) prefix. This namespace
  exists solely for `tests/integration/test_gl_entries.py`, which
  exercises the line-validator and account-lookup paths without a
  real business movement behind them. A `test_something` (underscore)
  source kind is still rejected — the typo case the guard exists to
  catch.

New money movements must add their `source_kind` to
`KNOWN_SOURCE_KINDS` in the same commit that introduces the first
`GLService.post()` call, or the first posting raises. ADR-0037 §D11
lists the loan-module kinds; Phase 3 service kinds are enumerated in
the frozenset's docstring.

---

## 15. Savings (Phase 3 Part 1)

Four tables, all tenant-scoped, strict RLS. Introduced by migration
`0018_savings`. Design decisions: ADR-0024 (interest), ADR-0025
(maker-checker). Owner module: `app/tenants/savings/`.

### `savings_products`

Product catalogue. Unique `(tenant_id, code)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `code` | `VARCHAR(20)` | `ORDINARY`, `FIXED`, `TARGET`, `CHILDREN` seeded |
| `name` | `VARCHAR(80)` | |
| `description` | `TEXT` | |
| `interest_method` | `VARCHAR(30)` | `flat` / `average_daily_balance` / `tiered` |
| `interest_rate` | `NUMERIC(5,2)` | Denormalised cache of the latest rate |
| `minimum_balance` | `NUMERIC(18,2)` | |
| `monthly_fee` | `NUMERIC(18,2)` | |
| `term_months` | `INTEGER NULL` | |
| `active` | `BOOLEAN` | |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |

### `savings_product_rates`

Rate history (ADR-0024 §D4). Unique
`(tenant_id, product_id, effective_from)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `product_id` | `BIGINT FK` | ON DELETE CASCADE |
| `effective_from` | `DATE` | |
| `annual_rate` | `NUMERIC(5,2)` | |

### `savings_accounts`

One per member per product. Unique `(tenant_id, account_no)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` / `member_id` / `product_id` | `BIGINT FK` | |
| `account_no` | `VARCHAR(20)` | `SAV-YYYY-NNNNNN` |
| `balance` | `NUMERIC(18,2)` | Cache; authoritative source is transactions |
| `interest_accrued_unposted` | `NUMERIC(18,6)` | Daily accrual buffer (ADR-0024 §D8) |
| `last_accrual_date` | `DATE NULL` | |
| `status` | `VARCHAR(20)` | `active` / `closed` / `dormant` |
| `opened_at` | `TIMESTAMPTZ` | |
| `closed_at` / `closed_by_user_id` | `TIMESTAMPTZ` / `BIGINT` | |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |

### `savings_transactions`

Immutable. Every deposit, withdrawal, interest, fee, adjustment.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` / `account_id` | `BIGINT FK` | |
| `kind` | `VARCHAR(20)` | `deposit` / `withdrawal` / `interest` / `fee` / `adjustment` |
| `amount` | `NUMERIC(18,2)` | Positive; direction implied by `kind` |
| `balance_after` | `NUMERIC(18,2)` | |
| `posted_at` | `TIMESTAMPTZ` | |
| `posted_by_user_id` | `BIGINT FK NULL` | |
| `approved_by_user_id` | `BIGINT FK NULL` | ADR-0025 §D8 |
| `approval_reason` | `VARCHAR(200) NULL` | |
| `source_kind` / `source_id` | `VARCHAR(40)` / `BIGINT NULL` | |
| `notes` | `TEXT` | |
| `reversed_by_transaction_id` | `BIGINT FK NULL` | Self-reference; write-once |
| `reversal_reason` | `TEXT NULL` | |

CHECK constraints: `kind IN (...)`; `amount > 0`;
`balance_after >= 0`; reversal pointer and reason travel together.

---

## 16. Shares (Phase 3 Part 5)

Three tables, all tenant-scoped, strict RLS. Introduced by migration
`0019_shares`. Design decisions: ADR-0026 (share minimum
enforcement). Owner module: `app/tenants/shares/`.

### `share_products`

Product catalogue. Unique `(tenant_id, code)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `code` | `VARCHAR(20)` | |
| `name` | `VARCHAR(80)` | |
| `description` | `TEXT` | |
| `par_value` | `NUMERIC(18, 2)` | Value of one share in UGX |
| `minimum_shares` | `INTEGER` | Smallest holding a member may retain (ADR-0026 §D1) |
| `active` | `BOOLEAN` | |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |

CHECK: `par_value > 0`; `minimum_shares >= 0`.

### `share_accounts`

One per member per product. Unique on
`(tenant_id, member_id, product_id)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | → `members.id` |
| `product_id` | `BIGINT FK` | → `share_products.id` |
| `shares_held` | `INTEGER` | The count the minimum is measured against |
| `opened_at` | `TIMESTAMPTZ` | |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |

CHECK: `shares_held >= 0`.

### `share_transactions`

Immutable. Every purchase, redemption, transfer, dividend,
adjustment.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` / `account_id` | `BIGINT FK` | |
| `kind` | `VARCHAR(20)` | `purchase` / `redeem` / `transfer_out` / `transfer_in` / `dividend` / `adjustment` |
| `shares` | `INTEGER` | Positive |
| `amount` | `NUMERIC(18, 2)` | Non-negative |
| `posted_at` | `TIMESTAMPTZ` | |
| `posted_by_user_id` | `BIGINT FK NULL` | |
| `overridden_by_user_id` | `BIGINT FK NULL` | ADR-0026 §D5 |
| `override_reason` | `VARCHAR(200) NULL` | Required when `overridden_by_user_id` is set |
| `transfer_group_id` | `BIGINT NULL` | Links the two legs of one transfer |
| `source_kind` / `source_id` | `VARCHAR(40)` / `BIGINT NULL` | |
| `notes` | `TEXT` | |

CHECK constraints: `kind IN (...)`; `shares > 0`; `amount >= 0`;
override pointer and reason travel together.

---

## 17. Cash (Phase 3 Part 7)

Two tables, both tenant-scoped, strict RLS. Introduced by migration
`0020_cash`. Design decisions: ADR-0027 (cash session variance).
Owner module: `app/tenants/cash/`.

### `cash_sessions`

One drawer per teller per day.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `teller_id` | `BIGINT FK` | → `users.id` |
| `branch_id` | `BIGINT FK` | → `branches.id` |
| `opened_at` | `TIMESTAMPTZ` | |
| `opening_amount` | `NUMERIC(18, 2)` | Counted total |
| `opening_denominations` | `JSONB` | `{"50000": 10, "20000": 5, ...}` |
| `closed_at` | `TIMESTAMPTZ NULL` | |
| `closing_amount` | `NUMERIC(18, 2) NULL` | Counted total |
| `closing_denominations` | `JSONB NULL` | |
| `expected_amount` | `NUMERIC(18, 2) NULL` | Computed at close |
| `variance` | `NUMERIC(18, 2) NULL` | `closing_amount - expected_amount` |
| `variance_reason` | `VARCHAR(500) NULL` | Required when `variance != 0` |
| `variance_approved_by` | `BIGINT FK NULL` | Required when `abs(variance) > tolerance` |
| `variance_approved_at` | `TIMESTAMPTZ NULL` | |
| `status` | `VARCHAR(20)` | `open` / `closed` / `force_closed` |
| `force_close_reason` | `VARCHAR(500) NULL` | Required when `status = 'force_closed'` |
| `deleted_at` / `deleted_by` | `TIMESTAMPTZ` / `BIGINT` | `SoftDeleteMixin` |

CHECK constraints: `status IN (...)`; `opening_amount >= 0`;
`closing_amount IS NULL OR closing_amount >= 0`;
`(variance IS NULL) OR (variance = 0) OR (variance_reason IS NOT NULL)`;
`(status = 'open') OR (closed_at IS NOT NULL)`;
`(status <> 'force_closed') OR (force_close_reason IS NOT NULL)`.

The variance-reason check was relaxed by migration
`0022_cash_variance_check` to allow zero-variance closes without a
reason (ADR-0027 §D1, §D2).

### `cash_movements`

One physical cash movement through a drawer. Not a GL posting;
the GL entry for the underlying transaction was written when that
transaction happened (ADR-0028 §D5).

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` / `session_id` | `BIGINT FK` | `session_id` → `cash_sessions.id` ON DELETE CASCADE |
| `kind` | `VARCHAR(10)` | `in` / `out` |
| `amount` | `NUMERIC(18, 2)` | Positive |
| `posted_at` | `TIMESTAMPTZ` | |
| `posted_by_user_id` | `BIGINT FK NULL` | |
| `source_kind` / `source_id` | `VARCHAR(40)` / `BIGINT NULL` | |
| `notes` | `TEXT` | |

CHECK constraints: `kind IN ('in', 'out')`; `amount > 0`.

---

## 18. Banking (Phase 4 schema; Phase 5 services)

One table. It exists so that Phase 5's bank statement import and
reconciliation can be built against a stable schema, and so that
a SACCO can record its bank accounts before the reconciliation
feature lands. See ADR-0039.

### `bank_accounts`

The SACCO's account at a bank. Strict RLS. Inherits `TenantMixin`
and `TimestampMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | → `tenants.id` |
| `bank_name` | `VARCHAR(120)` | "Stanbic", "Centenary", or `'MTN'`/`'Airtel'` for a MoMo wallet |
| `branch_name` | `VARCHAR(120) NULL` | |
| `account_name` | `VARCHAR(200)` | The name on the account |
| `account_number` | `VARCHAR(40)` | The bank's account number |
| `account_type` | `VARCHAR(20)` | `current` / `savings` / `fixed_deposit` / `loan` / `momo` |
| `currency` | `VARCHAR(3)` | Default `'UGX'` |
| `gl_account_id` | `BIGINT FK NOT NULL` | → `gl_accounts.id` |
| `opening_balance` | `NUMERIC(18, 2)` | Default `0` |
| `opening_balance_date` | `DATE NULL` | |
| `current_balance` | `NUMERIC(18, 2)` | Cache; see below |
| `current_balance_date` | `DATE NULL` | |
| `active` | `BOOLEAN` | Default `true` |
| `notes` | `TEXT NULL` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, bank_name, account_number)`.

Indexes: `(tenant_id)`, `(tenant_id, active)`, `(gl_account_id)`.

CHECK: `account_type IN (...)`, `opening_balance >= 0`.

**On `current_balance`.** It is a cache. The authoritative source
is the sum of `journal_lines` posted to the linked
`gl_account_id`. The cache is refreshed by Phase 5's
reconciliation process, not on every posting. The invariant
`current_balance == opening_balance + sum(journal_lines on
gl_account_id)`, to the cent, is what reconciliation asserts.

**On `account_type = 'momo'`.** A mobile money wallet is treated
as a virtual bank account. It has an account number (the till),
a balance, a statement, and it reconciles like a bank account.
This keeps the consolidated cash position a single view over
cash box, MoMo, and banks.

### `bank_statement_imports`

One row per CSV upload (Phase 5 Part 2, ADR-0042). Introduced by
migration `0039_bank_reconciliation`. Strict RLS. Inherits
`TenantMixin`, `TimestampMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | → `tenants.id` |
| `bank_account_id` | `BIGINT FK NOT NULL` | → `bank_accounts.id` |
| `filename` | `VARCHAR(255)` | As uploaded |
| `file_sha256` | `CHAR(64)` | Dedup key with `(tenant_id, bank_account_id)` |
| `file_size_bytes` | `INTEGER` | |
| `imported_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `imported_at` | `TIMESTAMPTZ` | |
| `statement_period_start` / `statement_period_end` | `DATE` | Inferred from row dates |
| `opening_balance` / `closing_balance` | `NUMERIC(18, 2) NULL` | Nullable — some bank CSVs do not print them. Present values enable the ADR-0042 §D2 balance-continuity check |
| `line_count` | `INTEGER` | Number of statement rows |
| `column_mapping` | `JSONB` | Resolved header-aliasing map (§D2): `{"date": "Date", "debit": "Withdrawal", ...}` |
| `status` | `VARCHAR(20)` | `pending` / `imported` / `failed` / `reconciled` |
| `error_message` | `TEXT NULL` | Set on `failed` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `status IN (...)`, `statement_period_end >= statement_period_start`,
`file_size_bytes >= 0`, `line_count >= 0`.

Unique: `(tenant_id, bank_account_id, file_sha256)` — re-upload of
the same bytes is refused with `BankImportError("duplicate_file")`.

Index: `(tenant_id, bank_account_id, statement_period_start)`.

### `bank_statement_lines`

One row per CSV row. Introduced by migration
`0039_bank_reconciliation`. Strict RLS.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `import_id` | `BIGINT FK` | → `bank_statement_imports.id`; `ON DELETE CASCADE` |
| `line_number` | `INTEGER` | 1-based, per import |
| `transaction_date` | `DATE` | |
| `value_date` | `DATE NULL` | Some banks print it; not every importer sets it |
| `description` | `TEXT` | |
| `reference` | `VARCHAR(255) NULL` | |
| `external_id` | `VARCHAR(255) NULL` | Reserved for future bank-specific IDs |
| `debit` / `credit` | `NUMERIC(18, 2)` | Non-negative, exactly one side non-zero |
| `balance_after` | `NUMERIC(18, 2) NULL` | When present, enables the row-level continuity check |
| `match_status` | `VARCHAR(20)` | `unmatched` / `auto_matched` / `manual_matched` / `excluded` / `voided` |
| `matched_journal_entry_id` | `BIGINT FK NULL` | → `journal_entries.id`; `ON DELETE SET NULL` |
| `matched_at` / `matched_by_user_id` | `TIMESTAMPTZ` / `BIGINT FK NULL` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `match_status IN (...)`, `debit >= 0 AND credit >= 0`,
`NOT (debit > 0 AND credit > 0)`, `line_number >= 1`.

Unique: `(import_id, line_number)`.

Indexes: `(tenant_id, transaction_date)`, `(tenant_id, match_status)`,
partial index on `(matched_journal_entry_id) WHERE
matched_journal_entry_id IS NOT NULL`.

### `bank_reconciliations`

One row per finalisation of a statement. Introduced by migration
`0039_bank_reconciliation`. Strict RLS.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `bank_account_id` | `BIGINT FK NOT NULL` | → `bank_accounts.id` |
| `statement_period_start` / `statement_period_end` | `DATE` | |
| `statement_closing_balance` | `NUMERIC(18, 2)` | From the import |
| `gl_closing_balance` | `NUMERIC(18, 2)` | **Frozen** snapshot of the GL at finalise time |
| `difference` | `NUMERIC(18, 2)` | `statement_closing - gl_closing` |
| `status` | `VARCHAR(20)` | `in_progress` / `completed` / `voided` |
| `matched_count` / `unmatched_statement_count` / `unmatched_gl_count` | `INTEGER` | Snapshot at finalise |
| `reconciled_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `reconciled_at` | `TIMESTAMPTZ NULL` | |
| `notes` | `TEXT NULL` | |
| `created_at` | `TIMESTAMPTZ` | |

CHECK: `status IN (...)`, `statement_period_end >= statement_period_start`,
counts non-negative.

Index: `(tenant_id, bank_account_id, statement_period_end)`.

**On the frozen GL snapshot.** `gl_closing_balance` is written
once and never recomputed. A later journal reversal does not
retroactively change what the reconciliation recorded — that's
the audit-trail guarantee. If a new reconciliation is run for
the same period, it produces a *second* row.

## 19. Journal adjustments (Phase 5 Part 3)

One table. Introduced by migration `0040_journal_adjustments`;
the `lines` column added by `0041_journal_adjustment_lines`.
Design decision: ADR-0043. Owner module:
`app/tenants/journal_adjustments/` — a sibling of `bank/`,
`reports/`, `savings/`, `shares/`, `loans/`, not a sub-package of
`accounting/`.

### `journal_adjustments`

A maker-checker review-queue row for a manual GL adjustment.
Strict RLS. Inherits `TenantMixin`, `TimestampMixin`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `reference` | `VARCHAR(60)` | Unique per tenant |
| `description` | `TEXT` | What the adjustment records |
| `reason` | `TEXT` | *Why* — distinct from `description`; audit trail |
| `period_year` | `SMALLINT` | 2000–2100 |
| `period_month` | `SMALLINT` | 1–12 |
| `total_debit` / `total_credit` | `NUMERIC(18, 2)` | CHECK-enforced equal |
| `lines` | `JSONB` | Staged DR/CR rows. Format `[{"code": "1010", "debit": "500.00", "credit": "0.00"}, ...]` — decimal *strings*, not floats, to avoid JSONB round-trip drift. Added by `0041_journal_adjustment_lines`. |
| `status` | `VARCHAR(20)` | `draft` / `pending_approval` / `posted` / `rejected` / `voided` |
| `prepared_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `prepared_at` | `TIMESTAMPTZ` | |
| `approved_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `approved_at` | `TIMESTAMPTZ NULL` | |
| `rejection_reason` | `TEXT NULL` | Set on `rejected` |
| `journal_entry_id` | `BIGINT FK NULL` | → `journal_entries.id`; `ON DELETE SET NULL`. Set on `posted` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `status IN ('draft','pending_approval','posted','rejected','voided')`,
`period_month BETWEEN 1 AND 12`, `period_year BETWEEN 2000 AND 2100`,
`total_debit = total_credit`, `total_debit >= 0 AND total_credit >= 0`.

Unique: `(tenant_id, reference)`.

Indexes: `(tenant_id, status)`, `(tenant_id, period_year, period_month)`.

**On `lines` vs `journal_lines`.** The `lines` column is staging
data — the pre-posting DR/CR the approver reviews. On `approve()`,
`adjustment_service` passes `lines` to `GLService.post()`, which
writes them into `journal_lines` (the authoritative ledger) and
records the resulting `journal_entries.id` in this row's
`journal_entry_id`. The `lines` column remains as the historical
record of what was staged and approved.

**On `void`.** A `posted` adjustment can be voided. Void reverses
the linked `journal_entry` via `GLService.reverse()` at the
original entry's `posting_date`, so the void nets to zero in the
same accounting period. A `pending_approval` adjustment cannot be
voided — it's rejected instead.

**On self-approval.** `approve()` and `reject()` refuse when the
actor is the preparer, even if the same user holds both
`journal.adjustment.prepare` and `journal.adjustment.approve`
(the `manager` role does). The invariant is per-row, not per-role.

## 20. Accounting periods (Phase 5 Part 4)

One table, tenant-scoped, strict RLS. Introduced by migration
`0042_period_close`. Design decision: ADR-0044. Owner module:
`app/tenants/accounting/` (alongside `gl_accounts`,
`journal_entries`, `journal_lines`).

### `accounting_periods`

A month or fiscal-year close. Rows are created lazily: a period
exists only once someone has explicitly closed it. "No row" means
"no one has managed this period", which is semantically "open, no
lock". A date with no covering row is open by default.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | → `tenants.id` |
| `period_type` | `VARCHAR(10)` | `month` / `year` |
| `start_date` | `DATE` | Inclusive |
| `end_date` | `DATE` | Inclusive |
| `label` | `VARCHAR(30)` | "Sep 2025", "FY2026", "FY2026-27" — UI display |
| `status` | `VARCHAR(10)` | `open` / `closed` |
| `closing_entry_id` | `BIGINT FK NULL` | → `journal_entries.id`; only populated for years with IS activity |
| `closed_at` | `TIMESTAMPTZ NULL` | Required when `status = 'closed'` |
| `closed_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `reopened_at` | `TIMESTAMPTZ NULL` | Set by reopen; cleared by re-close |
| `reopened_by_user_id` | `BIGINT FK NULL` | → `users.id`; `ON DELETE SET NULL` |
| `reopen_reason` | `TEXT NULL` | Required when reopening (min 15 chars, service-level) |
| `notes` | `TEXT NULL` | Freeform |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `period_type IN ('month','year')`, `status IN ('open','closed')`,
`start_date <= end_date`, `period_type != 'month' OR closing_entry_id IS NULL`
(months carry no closing entry), `status != 'closed' OR closed_at IS NOT NULL`.

Unique: `(tenant_id, period_type, start_date)` — given a fixed
`period_type`, the `start_date` uniquely identifies the period.

Indexes: `(tenant_id, period_type, start_date DESC)`,
`(tenant_id, status) WHERE status = 'open'` (partial — keeps open
periods cheap to find), `(tenant_id, start_date, end_date)` (the lock
check does a range query; see below).

**On `closing_entry_id`.** Populated only for `period_type = 'year'`
and only when at least one income or expense account had non-zero
activity in the fiscal year. A fiscal year that closed with zero
activity gets `closing_entry_id = NULL` — the close is a lock event
even if there is nothing to transfer. If a later journal reversal
removes the last IS balance, `closing_entry_id` still points at the
original (now imbalanced) entry; the reversal appears as a separate
entry. That's the audit-trail guarantee: a close is a fact, not a
recomputation.

**On the lock check.** `PeriodCloseService.is_locked(tenant_id,
posting_date)` queries `accounting_periods` for any closed row where
`start_date <= posting_date <= end_date`. This is a range query, which
is why the covering index exists. It runs on every manual journal
adjustment submission and approval, and (future) on any service that
posts with a user-supplied posting date.

**On the `label` for non-calendar fiscal years.** A fiscal year starting
July 1, 2026 and ending June 30, 2027 is labelled `FY2026-27`. A
calendar fiscal year is `FY2026`. The service derives both from
`tenant_configs.fiscal_year_start_month`. Phase 5 fixes that column at
1 (calendar year); a future ADR may lift the restriction.

**What this table does NOT do.** It does not prevent `GLService.post()`
from writing to a locked date. `GLService.post()` is a primitive that
respects its caller's authority; lock enforcement lives in the service
that has a user-supplied date (`AdjustmentService.submit()` and
`.approve()` in Phase 5). This matches ADR-0028 §D6 (caller owns
business rules) and ADR-0044 §D8.

## 21. Loans (Phase 4 Parts 1–8)

Nine tables on disk. One more deferred (see §21.7). All
tenant-scoped, strict RLS. Owner module: `app/tenants/loans/`.
Design decisions: ADR-0031 (interest method), ADR-0032 (approval
workflow), ADR-0033 (allocation order), ADR-0034 (arrears and
penalties), ADR-0035 (provisioning), ADR-0036 (status workflow),
ADR-0037 (GL posting map).

### `loan_products`

Product catalogue. Unique `(tenant_id, code)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `code` | `VARCHAR(20)` | `EMERG`, `BUSINESS`, `DEVELOP`, `AGRI` seeded |
| `name` | `VARCHAR(80)` | |
| `interest_method` | `VARCHAR(30)` | `flat` / `declining_balance` (ADR-0031) |
| `interest_rate` | `NUMERIC(18, 6)` | Monthly rate, e.g. `2.000000` = 2%/month |
| `min_amount` / `max_amount` | `NUMERIC(18, 2)` | |
| `min_term_months` / `max_term_months` | `INTEGER` | |
| `max_savings_multiple` | `NUMERIC(6, 2)` | Loan cap vs member savings |
| `approval_threshold` | `NUMERIC(18, 2)` | Default `500000.00`; tier boundary for approval (ADR-0032 §D3). Added by `0032_loan_approval_threshold`. |
| `requires_guarantors` | `INTEGER` | 0/2/3 |
| `penalty_rate_per_day` | `NUMERIC(18, 6) NULL` | Despite the column name this is a **monthly** percentage per ADR-0034 §D4; the name predates the ADR. |
| `grace_days` | `INTEGER NOT NULL` | Default `0`; per-product grace before penalty accrual starts (ADR-0034 §D3). Added by `0036_loans_penalty`. |
| `penalty_cap_percent` | `NUMERIC(6, 3) NULL` | Lifetime cap on accrued penalty as % of principal (ADR-0034 §D7). Added by `0036_loans_penalty`. |
| `schedule_frequency` | `VARCHAR(20)` | `daily` / `weekly` / `monthly` / `bullet` |
| `active` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `interest_method IN ('flat','declining_balance')`,
`schedule_frequency IN ('daily','weekly','monthly','bullet')`,
`min_amount <= max_amount`, `min_term_months <= max_term_months`,
`requires_guarantors >= 0`, `approval_threshold >= 0`.

Unique: `(tenant_id, code)`. Index: `(tenant_id, active)`.

### `loan_product_rates`

Append-only rate history (ADR-0031). Unique
`(tenant_id, product_id, effective_from)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `product_id` | `BIGINT FK` | ON DELETE CASCADE |
| `rate` | `NUMERIC(18, 6)` | |
| `effective_from` | `DATE` | |

Index: `(tenant_id, product_id)`.

### `loan_product_fees`

First-class fee catalogue per product. Introduced by the scope
amendment in `docs/29_phase4_scope_amendments.md` §2. Unique
`(tenant_id, product_id, code)`.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `product_id` | `BIGINT FK` | ON DELETE CASCADE |
| `code` | `VARCHAR(20)` | `PROC`, `INS`, `SMS`, `LATE`, `SETTLE` |
| `name` | `VARCHAR(80)` | |
| `basis` | `VARCHAR(30)` | `percentage_of_principal` / `fixed` / `per_instalment` |
| `rate` | `NUMERIC(18, 6)` | |
| `timing` | `VARCHAR(30)` | `upfront` / `at_disbursement` / `accrued` |
| `active` | `BOOLEAN` | |

CHECK: `basis IN (...)`, `timing IN (...)`.

Index: `(tenant_id, product_id)`.

### `loan_applications`

The request to borrow, in its full lifecycle. Seven states per
ADR-0036 §D1. Snapshot JSONB and `threshold_at_submission` freeze
the product terms and the approval tier at submit time (ADR-0032
§D9).

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | → `members.id` |
| `product_id` | `BIGINT FK` | → `loan_products.id` |
| `requested_amount` | `NUMERIC(18, 2)` | |
| `requested_term_months` | `INTEGER` | |
| `purpose` | `TEXT NULL` | |
| `status` | `VARCHAR(20)` | `draft` / `submitted` / `under_review` / `approved` / `rejected` / `withdrawn` / `disbursed` |
| `snapshot` | `JSONB NULL` | Product terms frozen at submit |
| `threshold_at_submission` | `NUMERIC(18, 2) NULL` | Approval tier boundary (ADR-0032 §D9) |
| `submitted_at` / `submitted_by` | `TIMESTAMPTZ` / `BIGINT FK NULL` | |
| `reviewed_at` / `reviewed_by` | `TIMESTAMPTZ` / `BIGINT FK NULL` | Part 3 |
| `review_notes` | `TEXT NULL` | Part 3 |
| `approved_at` / `approved_by` | `TIMESTAMPTZ` / `BIGINT FK NULL` | Part 3 |
| `rejection_code` | `VARCHAR(40) NULL` | ADR-0032 §D5 (7 codes) |
| `rejection_reason` | `TEXT NULL` | Required when `rejection_code` set |
| `withdrawn_at` | `TIMESTAMPTZ NULL` | ADR-0032 §D10 (30-day window) |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `status IN (...)`, `rejection_code IN (...) OR
rejection_code IS NULL`, `requested_amount > 0`,
`requested_term_months >= 1`,
`(rejection_code IS NULL) = (rejection_reason IS NULL)`.

Indexes: `(tenant_id, status)`, `(tenant_id, member_id)`,
`(tenant_id, submitted_at)`.

### `loan_guarantors`

A member's pledge against another member's application. Unique
`(tenant_id, application_id, member_id)`. Self-guarantee is
refused at the service layer (a join, not a CHECK).

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `application_id` | `BIGINT FK` | ON DELETE CASCADE |
| `member_id` | `BIGINT FK` | → `members.id` |
| `pledged_amount` | `NUMERIC(18, 2)` | |
| `status` | `VARCHAR(20)` | `proposed` / `accepted` / `declined` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `status IN (...)`, `pledged_amount > 0`.

Indexes: `(tenant_id, application_id)`, `(tenant_id, member_id)`.

### `loans`

The active loan contract. One row per disbursed loan. Unique on
`(tenant_id, application_id)` — one loan per approved application.
Brought onto disk by migrations `0033_loans` (schema) and
`0034_loans_hardening` (CHECKs, UNIQUE, FK action fix, RLS policy
fix); extended by `0035_loans_accrual`, `0036_loans_penalty`, and
`0037_loans_provisioning`. Design decisions: ADR-0031, ADR-0034,
ADR-0036 §D4, ADR-0037 §D1.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | → `members.id` |
| `product_id` | `BIGINT FK` | → `loan_products.id` |
| `application_id` | `BIGINT FK NULL` | → `loan_applications.id`; UNIQUE with `tenant_id` |
| `principal` | `NUMERIC(18, 2)` | Snapshot at disbursement |
| `interest_rate` | `NUMERIC(18, 6)` | Snapshot from product |
| `interest_method` | `VARCHAR(30)` | `flat` / `declining_balance` |
| `schedule_frequency` | `VARCHAR(20)` | `daily` / `weekly` / `monthly` / `bullet` |
| `term_months` | `INTEGER` | |
| `disbursed_at` | `TIMESTAMPTZ NULL` | |
| `maturity_date` | `DATE NULL` | |
| `status` | `VARCHAR(20)` | `pending_disbursement` / `active` / `in_arrears` / `closed` / `written_off` / `suspended` (ADR-0036 §D2) |
| `status_reason` | `TEXT NULL` | Free-form reason on manual transitions (ADR-0036 §D7). Added by `0037_loans_provisioning`. |
| `status_reason_code` | `VARCHAR(40) NULL` | Grouping code (`suspend`, `resume`, `write_off`). Added by `0037_loans_provisioning`. |
| `status_changed_at` | `TIMESTAMPTZ NULL` | Timestamp of the last status transition (ADR-0036 §D11). Added by `0037_loans_provisioning`. |
| `balance_principal` | `NUMERIC(18, 2)` | Default `0` |
| `balance_interest` | `NUMERIC(18, 2)` | Default `0`; grows on accrual (Part 6), shrinks on repayment |
| `balance_penalty` | `NUMERIC(18, 2)` | Default `0`; grows on penalty accrual (Part 7) |
| `balance_credit` | `NUMERIC(18, 2)` | Default `0`; overpayment liability per ADR-0033 §D5 |
| `last_accrued_date` | `DATE NULL` | Anchor for the interest-accrual window (ADR-0031 §D7). NULL means "never accrued"; service falls back to `disbursed_at - 1 day`. Added by `0035_loans_accrual`. |
| `interest_accrued_unposted` | `NUMERIC(18, 6)` | Default `0.000000`. Unrounded micro-cent accumulator; rounded half-up at month-end posting. Added by `0035_loans_accrual`. |
| `days_past_due` | `INTEGER` | Default `0`. Recomputed by `aging.recompute_and_apply`; drives the `active ↔ in_arrears` flip (ADR-0034 §D1, §D2, §D8). Added by `0036_loans_penalty`. |
| `penalty_rate_per_day` | `NUMERIC(18, 6) NULL` | Snapshot from product. Despite the name, this is a **monthly** percentage per ADR-0034 §D4. Added by `0036_loans_penalty`. |
| `penalty_accrued_unposted` | `NUMERIC(18, 6)` | Default `0.000000`. Same accumulator pattern as interest. Added by `0036_loans_penalty`. |
| `penalty_accrued_total` | `NUMERIC(18, 2)` | Default `0.00`. Lifetime total for the cap check (ADR-0034 §D7). Added by `0036_loans_penalty`. |
| `last_penalty_date` | `DATE NULL` | Anchor for the penalty-accrual window (ADR-0034 §D10). Added by `0036_loans_penalty`. |
| `grace_days` | `INTEGER` | Default `0`. Snapshot from product (ADR-0034 §D3). Added by `0036_loans_penalty`. |
| `penalty_cap_percent` | `NUMERIC(6, 3) NULL` | Snapshot from product (ADR-0034 §D7). Added by `0036_loans_penalty`. |
| `closed_at` | `TIMESTAMPTZ NULL` | |
| `written_off_at` | `TIMESTAMPTZ NULL` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `status IN (...)`, `principal > 0`, `term_months >= 1`.

Unique: `(tenant_id, application_id)`. Indexes: `(tenant_id)`,
`(tenant_id, member_id)`, `(tenant_id, status)`.

**On `balance_credit`.** A SACCO liability to the member, not a
loan obligation. `loan_service.close()` excludes it from the
"balances zero" check: a loan with `balance_credit > 0` and the
other three balances at zero is validly closed.

### `loan_schedule`

One row per scheduled installment. Generated at disbursement;
`paid` columns updated by repayment posting (ADR-0033 §D10).
Brought onto disk by migrations `0033_loans` and
`0034_loans_hardening`. Design decisions: ADR-0031 (schedule
generation), ADR-0033 §D10.

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `loan_id` | `BIGINT FK` | ON DELETE CASCADE |
| `installment_no` | `INTEGER` | 1-based |
| `due_date` | `DATE` | |
| `principal_due` | `NUMERIC(18, 2)` | |
| `interest_due` | `NUMERIC(18, 2)` | |
| `penalty_due` | `NUMERIC(18, 2)` | |
| `principal_paid` | `NUMERIC(18, 2)` | Default `0` |
| `interest_paid` | `NUMERIC(18, 2)` | Default `0` |
| `penalty_paid` | `NUMERIC(18, 2)` | Default `0` |
| `status` | `VARCHAR(20)` | `pending` / `partial` / `paid` / `overdue` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(loan_id, installment_no)`. Indexes: `(tenant_id)`,
`(loan_id, due_date)`.

CHECK: `status IN (...)`. The status column is derived from the
`paid` vs `due` columns and the current date on every repayment
write (see `repayment_service._derive_status`). `overdue` is the
state written to schedule rows past their `due_date` with any
unpaid amount — the accrual/arrears job (Part 7) refreshes it.

### `loan_transactions`

The ledger of loan money movements. Immutable. Brought onto disk
by migrations `0033_loans` and `0034_loans_hardening`; widened by
`0035_loans_accrual` and `0036_loans_penalty` (two new kinds).
Design decisions: ADR-0033 §D7 (allocation frozen at posting),
ADR-0037 (GL posting map).

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `loan_id` | `BIGINT FK` | ON DELETE CASCADE |
| `kind` | `VARCHAR(20)` | `disbursement` / `repayment` / `interest_accrual` / `penalty_accrual` / `fee` / `writeoff` / `adjustment` / `reversal` |
| `amount` | `NUMERIC(18, 2)` | |
| `allocated_to_principal` | `NUMERIC(18, 2)` | Default `0` |
| `allocated_to_interest` | `NUMERIC(18, 2)` | Default `0` |
| `allocated_to_penalty` | `NUMERIC(18, 2)` | Default `0` |
| `fee_code` | `VARCHAR(20) NULL` | |
| `fee_amount` | `NUMERIC(18, 2) NULL` | |
| `posted_at` | `TIMESTAMPTZ` | |
| `posted_by_user_id` | `BIGINT FK NULL` | → `users.id`; FK `ON DELETE SET NULL` (added in `0034_loans_hardening`) |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

CHECK: `kind IN (...)`, `amount > 0`.

Indexes: `(tenant_id)`, `(loan_id, posted_at)`.

**On allocation.** For a `repayment` row, the three
`allocated_to_*` fields record the split decided by
`allocation.allocate()` (ADR-0033 §D8). For a `disbursement`
row, all three are zero — disbursement is its own `kind` rather
than a repayment whose allocation is entirely to principal. For
a `writeoff` row, the three fields record what was written off
in each bucket (ADR-0037 §D8). For `interest_accrual` and
`penalty_accrual` rows, all three are zero — the accrual posts
the amount to 1110 / 4000 (or 4020) but does not allocate it.

### `loan_provisions`

One row per loan per provisioning run, written only when the
per-loan delta is non-zero (ADR-0035 §D12). Introduced by
migration `0037_loans_provisioning`. Design decisions: ADR-0035
§D1 (buckets), §D2 (base), §D7 (rates source), §D12 (idempotence).

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `loan_id` | `BIGINT FK` | ON DELETE CASCADE |
| `run_date` | `DATE` | The provision run date (usually month-end) |
| `bucket` | `VARCHAR(2)` | `'1'`–`'5'` per ADR-0035 §D1 |
| `days_past_due` | `INTEGER` | At run date |
| `outstanding_principal` | `NUMERIC(18, 2)` | Base for the provision calc; principal only (ADR-0035 §D2) |
| `required_amount` | `NUMERIC(18, 2)` | `outstanding_principal × rate(bucket)` |
| `previous_amount` | `NUMERIC(18, 2)` | The loan's most recent `required_amount` on or before `run_date`; `0` if first run |
| `delta` | `NUMERIC(18, 2)` | `required_amount − previous_amount` |
| `created_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, run_date, loan_id)` — enforces the §D12
idempotence. Indexes: `(tenant_id, run_date)`.

CHECK: `bucket IN ('1','2','3','4','5')`, `days_past_due >= 0`,
`required_amount >= 0`, `previous_amount >= 0`.

**On the aggregate GL entry.** The GL posting per run is a single
delta entry (`DR 5030 / CR 1090` or reverse) covering all loans in
that run; the per-loan rows above are the computation audit trail
(ADR-0037 §Alt F). The `source_id` on the GL entry is the first
`loan_provisions.id` from the run — the entry aggregates across
rows.

### 21.7 Tables still deferred

| Phase | Tables |
|---|---|
| 4 (deferred) | `loan_restructurings` |
| 5 (deferred) | `fixed_assets`, `report_runs`, `regulatory_returns` |
| 9 | `consent_log`, `dsr_requests` |

Phase 6 (Group Edition, 12 tables) and Phase 7 (SMS, 5 tables) are shipped — see ADR-0047 and ADR-0049 for full table definitions, and §2 above for the table lists.

## 22. Indexes strategy

1. Every FK indexed.
2. Every tenant-scoped table has `(tenant_id)`.
3. Composite `(tenant_id, <hot column>)` on query paths.
4. Partial indexes on `WHERE deleted_at IS NULL` and status filters.
5. GIN on JSONB.
6. BRIN on `created_at` for append-only, partitioned tables.
7. `pg_trgm` for fuzzy text search.

---

## 23. Partitioning plan

| Table | Partition key | Cadence | Retention |
|---|---|---|---|
| `savings_transactions` | `posted_at` | monthly | 7 yrs hot, then S3 |
| `journal_lines` | `created_at` | monthly | 7 yrs |
| `audit_log` | `created_at` | monthly | 5 yrs |
| `loan_transactions` | `posted_at` | monthly | 7 yrs |
| `sms_log` | `created_at` | monthly | 2 yrs |

---

## 24. Migration history

| Revision | Purpose |
|---|---|
| `0001_initial` | Tenancy, identity, audit schema |
| `0002_rls_policies` | Enable RLS on tenant-scoped tables |
| `0003_audit_log` | `audit_log` table + RLS |
| `0004_gl_accounts` | `gl_accounts` table + RLS |
| `0005_roles_no_rls` | Remove RLS from `roles` (ADR-0011) |
| `0006_plans` | `plans`, `plan_features`, `subscriptions` |
| `0007_billing` | `invoices`, `invoice_lines`, `payments` |
| `0008_tenant_signups` | Signup staging table |
| `0009_billing_hardening` | `invoice_lines.quantity` cast to INTEGER |
| `0010_platform_admin` | Nullable `tenant_id` on users/sessions; `impersonation_sessions`; `platform_admin` role |
| `0011_recovery_codes` | `recovery_codes` table + RLS |
| `0012_members` | `members`, `next_of_kin`, `beneficiaries`, `member_documents` |
| `0013_uploaded_by_nullable` | `member_documents.uploaded_by` becomes nullable |
| `0014_phone_hash_index` | Index on `(tenant_id, phone_hash)` |
| `0015_gender_widen` | `members.gender` widened to `VARCHAR(20)` |
| `0016_branch_columns` | `branches.address`, `branches.phone` |
| `0017_gl_core` | `journal_entries`, `journal_lines` |
| `0018_savings` | `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions` |
| `0019_shares` | `share_products`, `share_accounts`, `share_transactions` |
| `0020_cash` | `cash_sessions`, `cash_movements` |
| `0021_cash_gl_accounts` | Backfill `4030 Cash Over`, `5050 Cash Short` for pre-Phase-3 tenants |
| `0022_cash_variance_check` | Relax the variance-reason CHECK on `cash_sessions` |
| `0023_dividends` | `dividend_declarations`, `dividend_allocations` |
| `0024_audit_log_no_rls` | Drop RLS on `audit_log` (global chain, not per-tenant) |
| `0025_tenant_columns` | Reserve `country_code`, `entity_type`, `parent_tenant_id` on `tenants` (ADR-0038) |
| `0026_bank_accounts` | Reserve `bank_accounts` (ADR-0039) |
| `0027_backfill_bank_gl` | Backfill `1050 Bank - In Transit`, `5051 Bank Charges` for existing tenants |
| `0028_tenant_domains_no_rls` | Disable RLS on `tenant_domains` (ADR-0040) |
| `0029_loan_products` | `loan_products`, `loan_product_rates`, `loan_product_fees` + RLS (Phase 4 Part 1) |
| `0030_backfill_loan_gl` | Backfill `1090`, `2050`, `5060` for existing tenants (Phase 4 Part 1) |
| `0031_loan_applications` | `loan_applications`, `loan_guarantors` + RLS (Phase 4 Part 2) |
| `0032_loan_approval_threshold` | `approval_threshold NUMERIC(18,2)` on `loan_products` (Phase 4 Part 3) |
| `0033_loans` | `loans`, `loan_schedule`, `loan_transactions` + RLS (Phase 4 Part 4) |
| `0034_loans_hardening` | Status/kind CHECKs, `UNIQUE (tenant_id, application_id)`, FK `SET NULL` on `posted_by_user_id`, and RLS policy fix on the three loan tables (Phase 4 Part 4) |
| `0035_loans_accrual` | `loans.last_accrued_date`, `loans.interest_accrued_unposted`; `ck_loan_transactions_kind += 'interest_accrual'` (Phase 4 Part 6) |
| `0036_loans_penalty` | `loans.days_past_due`, `penalty_rate_per_day`, `penalty_accrued_unposted`, `penalty_accrued_total`, `last_penalty_date`, `grace_days`, `penalty_cap_percent`; `loan_products.grace_days`, `penalty_cap_percent`; `ck_loan_transactions_kind += 'penalty_accrual'` (Phase 4 Part 7) |
| `0037_loans_provisioning` | `loan_provisions` table + RLS; `loans.status_reason`, `status_reason_code`, `status_changed_at` (Phase 4 Part 8) |
| `0038_fix_gl_account_types` | Corrects seeded `gl_accounts.type` values: `1090` `ASSET`→`asset`, `2050` `LIABILITY`→`liability`, `5060` `EXPENSE`→`income` (Phase 5 Part 1 — Phase 4 seed-bug fix) |
| `0039_bank_reconciliation` | `bank_statement_imports`, `bank_statement_lines`, `bank_reconciliations` + RLS (Phase 5 Part 2) |
| `0040_journal_adjustments` | `journal_adjustments` review-queue table + RLS (Phase 5 Part 3) |
| `0041_journal_adjustment_lines` | `journal_adjustments.lines` JSONB column (Phase 5 Part 3) |
| `0042_period_close` | `accounting_periods` — month/year close state, closing-entry FK + RLS (Phase 5 Part 4) |
| `0043_bank_gl_codes` | `ux_bank_accounts_tenant_gl_active` partial unique index + `bank_accounts` seed + `4015 Bank Interest Income` backfill (Phase 5 Part 5) |

Head is a single revision: `0060_egress_events`.

Migrations 0044–0046 add the 12 Phase 6 group tables; 0047–0048 add the 5 Phase 7 SMS tables plus the `feature_disabled` status; 0049 adds the platform_admin RLS branch. Full migration descriptions are in ADR-0047 (Phase 6) and ADR-0049 (Phase 7).

---

## 25. Data volumes

| Table | 1 SACCO, year 1 | 500 SACCOs, year 1 |
|---|---|---|
| `members` | 1,000 rows | 500,000 |
| `savings_transactions` | 200,000 | 100M |
| `loans` | 2,000 | 1M |
| `loan_schedule` | 24,000 | 12M |
| `loan_transactions` | 24,000 | 12M |
| `journal_lines` | 400,000 | 200M |
| `audit_log` | 1M | 500M |
| `sms_log` | 50,000 | 25M |
| `plans` / `plan_features` | 4 / 20 (platform-wide) | 4 / 20 |
| `subscriptions` | 1 active + history | ≤ 500 active |
| `invoices` / `invoice_lines` | 12 / ~12 | ≤ 6,000 / ≤ 72,000 |
| `payments` | ~12 | ≤ 6,000 |
| `tenant_signups` | 1 per provisioning | ≤ 10,000 pending over time |
| `impersonation_sessions` | < 100 | ≤ 5,000 |
| `recovery_codes` | ≤ 200 | ≤ 100,000 |

---

## 26. Future extensions

- `platform_users` — separate from tenant users (deferred; currently
  platform staff live in `users` with `tenant_id = NULL`).
- `tenant_roles` — custom per-tenant roles (Phase 2).
- `tenant_plans` — per-tenant plan overrides if a bespoke plan is
  ever needed (ADR-0013 revisit criteria).
- `backup_runs`, `restore_drills` (Phase 9).
- `feature_flag_overrides` (Phase 11).

---

## 27. References

- `docs/07_multi_tenancy.md`
- `docs/08_security.md`
- `docs/09_scalability.md`
- `docs/18_blueprint_conventions.md`
- `docs/19_implementation_document.md`
- `docs/23_handoff.md`
- `docs/phase3_state.md`
- ADR-0002, ADR-0006, ADR-0011, ADR-0012, ADR-0013, ADR-0014,
  ADR-0015, ADR-0017, ADR-0018
- ADR-0024, ADR-0025, ADR-0026, ADR-0027, ADR-0028 — Phase 3 decisions
- ADR-0031, ADR-0032, ADR-0033, ADR-0034, ADR-0035, ADR-0036, ADR-0037 — Phase 4 decisions
- ADR-0038, ADR-0039, ADR-0040 — Phase 4 pre-work / tenant hierarchy / bank interface decisions
- ADR-0041, ADR-0042, ADR-0043, ADR-0044, ADR-0045 — Phase 5 decisions (0041–0043 implemented; 0044–0045 Proposed)
- `app/core/models/base.py` — mixins
- `app/conftest.py` — test-time RLS reapplication
- `migrations/versions/` — canonical schema