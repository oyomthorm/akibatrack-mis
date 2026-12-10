# Phase 1 Closure

Summary of Phase 1 of SACCO MIS. What was built, what it does, what
remains, and what Phase 2 starts from.

**Phase:** 1 — Tenant lifecycle, platform admin, 2FA, features, audit.
**Status:** Complete.
**Closed:** Phase 1 Part 11.
**Migration head:** `0011_recovery_codes`.
**Test suite:** 261 passed, 0 failed.

For current state and next steps, see `docs/23_handoff.md`. For the
phase-by-phase delivery plan, see `docs/21_development_phases.md`.

---

## 1. What Phase 1 was for

Phase 0 built the foundations: multi-tenant isolation, authentication,
RLS, and the audit log. Phase 1 was about turning those foundations
into a usable product for two audiences:

1. **Tenant admins and staff** — people running a SACCO or a savings
   group. They need to sign up, manage their own users, enrol in 2FA,
   see what is happening in their tenant, and configure the system.
2. **Platform staff** — us, the operators of the SaaS. We need to
   onboard tenants, manage plans and billing, help tenants when they
   get stuck, and never touch tenant data without an explicit,
   audited reason.

Phase 1 delivered both. It also added two infrastructure pieces that
the rest of the roadmap depends on: a per-tenant feature-flag system
and a hardening pass over the tenancy/RLC plumbing.

---

## 2. Feature inventory

Eleven parts, delivered in order. Each part has its own section in
`docs/21_development_phases.md`.

| # | Part | What it delivers |
|---|---|---|
| 1 | Plans module | Subscription tiers (`free`, `standard`, `premium`, `enterprise`). Platform admin UI at `/platform/plans/`. Migration `0006_plans`. |
| 2 | Billing module | Invoices, invoice lines, payments. Auto-numbered `INV-YYYY-NNNNNN`. Idempotent MoMo billing callback. Migration `0007_billing`. |
| 3 | Public signup wizard | 3-step wizard at `/signup/`. Optional email verification. Staging table `tenant_signups`. Migration `0008_tenant_signups`. |
| 4 | Platform admin console | Split `platform_admin` from `tenant_admin`. Tenant lifecycle (view, suspend, exit, plan change). Platform staff CRUD. Consent-based impersonation. Migration `0010_platform_admin`. |
| 5 | Impersonation | Merged into Part 4. Session-based, audited, tenant-consent gated. |
| 6 | Password reset | Forgot/reset flow. SHA-256 token hashes, 1-hour TTL, single-use. Email via `EmailService`. No enumeration. Rate-limited. |
| 7 | 2FA enrolment | TOTP enrolment with QR, verification, recovery codes. Enforcement for privileged roles (feature-flagged). Migration `0011_recovery_codes`. |
| 8 | Feature flags | Per-tenant flags with a registry, service, and `@require_feature` decorator. Plan reconciliation. Tenant admin UI at `/features/`. |
| 9 | Branches CRUD | Branch offices per tenant. Code uniqueness, last-active-branch protection, delete-with-users protection. Model moved to `app/tenants/organization/`. |
| 10 | Audit viewer | Tenant-scoped audit list with filters. Detail view with before/after diff. Hash-chain verification. |
| 11 | Closing sweep | Deprecation cleanup, pool-level RLS reset, migration version check, migration workaround, feature-flag cache correctness, `@require_feature` integration tests. |

---

## 3. What Phase 1 enables end-to-end

The full tenant lifecycle works, from public signup to day-to-day
operation.

**Signup**

A stranger visits `/signup/`. They enter organisation details, create
an admin account, choose a plan, and either receive a verification
email (staging/prod) or are provisioned immediately (dev/test). On
provisioning, the platform creates the tenant, seeds the standard
roles, seeds the default GL accounts (SACCO edition), creates the
first `tenant_admin` user, subscribes the tenant to the chosen plan,
and creates a default `HQ` branch. This is one transaction, one
request, and the resulting tenant is fully usable.

**Login**

A tenant admin or a platform admin logs in via the same form. Tenant
admins are resolved by subdomain or custom domain; platform staff
are resolved by the bare domain and have `tenant_id = NULL`. Login
handles lockout, failed-login counting, and TOTP 2FA. Privileged
roles with no TOTP secret are redirected to `/auth/2fa/required` when
enforcement is on.

**2FA enrolment**

A privileged user completes a short flow: see a QR code, scan it in
an authenticator app, enter the first 6-digit code, receive ten
single-use recovery codes. The recovery codes are shown exactly once
and stored as SHA-256 hashes. A user who loses access to their
authenticator can log in with a recovery code.

**Password reset**

A user who has forgotten their password requests a reset link. The
link is a SHA-256-hashed token, single-use, 1-hour TTL. The response
is identical whether or not the email exists (no enumeration). On
successful reset, all the user's sessions are revoked.

**Platform admin work**

A platform staff member logs in on the bare domain and sees the admin
console. They can list tenants, filter by status, view tenant detail,
suspend or exit a tenant, change a tenant's plan, and manage platform
staff accounts. When a tenant reports a problem, the platform admin
opens a consent-gated impersonation session — the tenant must have
enabled support access first, and the admin must supply a reason.
The session is logged with actor, reason, IP, and duration.

**Tenant admin work**

A tenant admin logs in on their subdomain and sees the tenant
dashboard. They can:
- Manage their own users and branches.
- Change tenant-manageable feature flags.
- View the tenant audit log, filter by entity/action/user, and verify
  the hash chain for a period.
- (Phase 2 will add members and KYC.)

**Feature gating**

Every tenant has a set of flags. Some flags are tenant-manageable
(e.g. enforce 2FA); others are plan-gated (e.g. API access, custom
domain, SMS notifications). Plan-gated flags are reconciled when the
subscription changes. Route handlers declare what they need via
`@require_feature("api_access")`, and unauthorised requests get 404 —
the feature does not exist for that tenant.

**Audit**

Every INSERT, UPDATE, and DELETE on a sensitive table writes a row to
`audit_log`. The chain is hash-chained globally, not per-tenant. Any
modification to a past row breaks the chain from that point forward.
Tenant admins can view their tenant's rows; auditors can verify the
chain; platform admins can view across tenants.

---

## 4. Tables added or modified in Phase 1

| Revision | Tables |
|---|---|
| `0006_plans` | `plans`, `plan_features`, `subscriptions` |
| `0007_billing` | `invoices`, `invoice_lines`, `payments` |
| `0008_tenant_signups` | `tenant_signups` |
| `0009_billing_hardening` | `invoice_lines.quantity` cast to `INTEGER` |
| `0010_platform_admin` | `users.tenant_id` nullable; `user_sessions.tenant_id` nullable; permissive RLS on both; `impersonation_sessions`; seed `platform_admin` role |
| `0011_recovery_codes` | `recovery_codes` |

Full schema reference in `docs/06_data_model.md`.

---

## 5. Modules added in Phase 1

| Module | Path | Purpose |
|---|---|---|
| Plans | `app/platform/plans/` | Subscription tiers, features, subscriptions |
| Billing | `app/platform/billing/` | SaaS invoices and payments |
| Platform admin | `app/platform/admin/` | Tenant lifecycle, staff, impersonation |
| Onboarding | `app/tenants/onboarding/` | Public signup wizard |
| Organisation | `app/tenants/organization/` | Branches CRUD |
| Features | `app/tenants/features/` | Per-tenant feature flags |
| Audit viewer | `app/tenants/audit/` | Tenant audit UI |
| Feature decorator | `app/core/security/features.py` | `@require_feature` |
| Identity additions | `app/tenants/identity/services/` | `password_reset_service.py`, `recovery_code_service.py`, `email_service.py` |

Full repository layout in `docs/20_repository_structure.md` and
`docs/22_expanded_repository_tree.md`.

---

## 6. Test coverage at Phase 1 end

261 tests, all passing on PostgreSQL 17.

| Category | Where | What it covers |
|---|---|---|
| Unit | `tests/unit/` | Dates, money, pagination, passwords, validators, RBAC |
| Integration — billing | `tests/integration/test_billing_flow.py` | Invoice totals, idempotent mark-paid, RLS isolation, MoMo callback |
| Integration — branches | `tests/integration/test_branches_crud.py` | CRUD, code conflicts, last-active protection, delete-with-users |
| Integration — feature flags | `tests/integration/test_feature_flags.py` | Registry, service, reconciliation, RLS, UI |
| Integration — feature enforcement | `tests/integration/test_feature_flag_enforcement.py` | `@require_feature` through real routes |
| Integration — multi-tenant | `tests/integration/test_multi_tenant_isolation.py` | Tenant filter isolation |
| Integration — password reset | `tests/integration/test_password_reset.py` | Full flow, single-use, expiry, no enumeration |
| Integration — platform admin | `tests/integration/test_platform_admin.py` | Access control, tenants, plan change, impersonation, staff |
| Integration — signup wizard | `tests/integration/test_signup_wizard.py` | All 3 steps, provisioning |
| Integration — tenant provisioning | `tests/integration/test_tenant_provisioning.py` | End-to-end provisioning |
| Integration — 2FA | `tests/integration/test_two_factor_enrollment.py` | Enforcement, enrolment, recovery codes, disable |
| Security — audit chain | `tests/security/test_audit_hash_chain.py` | Global hash chain link verification |
| Security — field encryption | `tests/security/test_field_encryption.py` | Blind index determinism and per-tenant separation |
| Security — RLS enforced | `tests/security/test_rls_enforced.py` | Cross-tenant read blocked at the DB |
| Security — RLS invariants | `tests/security/test_rls_invariants.py` | 15 invariant tests over the tenancy plumbing |
| Application — health | `app/health/tests/test_health.py` | `/live`, `/ready` |
| Application — auth service | `app/tenants/identity/tests/test_auth_service.py` | Login flow, lockouts, error paths |
| Application — login | `app/tenants/identity/tests/test_login.py` | Browser-level login flow |
| Application — provisioning | `app/platform/tenants/tests/test_provisioning.py` | Service-level provisioning |

The test suite runs in about 25 seconds on the developer machine.

---

## 7. Known debts at closure

Tracked here so they do not get lost. None block Phase 2.

### 7.1 SQLAlchemy internal deprecation warnings

`sqlalchemy/sql/schema.py` calls `datetime.utcnow()` internally on
Windows. The warning appears in test output but is not in our code.
It will disappear with a future SQLAlchemy release. Our own code is
clean — verified with `Select-String -Path app\**\*.py -Pattern "utcnow\("`.

### 7.2 `flask db upgrade` silent failure on the dev database

Occasionally the migration body runs but the DDL does not commit,
and the version table does not advance. The workaround is
`python ops/scripts/migrate.py`. `migrations/env.py` now asserts that
the version advances to head, so a silent failure will raise rather
than pass. Full discussion in `docs/14_runbook.md`.

### 7.3 Test-only routes ship in the container

`register_test_routes(app)` in `app/tenants/features/routes.py` is
guarded by `TESTING=True` and never runs in production, but the code
ships in the image. If this becomes a concern, move the function to
a test support module and import it from `create_app` only under
`TESTING`.

### 7.4 `_reset_feature_flags` autouse fixture

The test harness wipes `tenant_feature_flags` before and after every
test to prevent cross-test leakage. This is safe but stateful. If
feature-flag persistence becomes part of a test's contract, the
fixture should be scoped to specific tests.

### 7.5 Documentation gaps

The following docs are placeholders and belong to later phases:

| Doc | Target phase |
|---|---|
| `docs/04_functional_spec_sacco.md` | 2 |
| `docs/05_functional_spec_group.md` | 6 |
| `docs/10_api_spec.yaml` | 8 |
| `docs/11_integrations.md` | 7 |
| `docs/12_regulatory_mapping.md` | 9 |
| `docs/13_threat_model.md` | 9 |
| `docs/15_onboarding_playbook.md` | 11 |
| `docs/16_pricing.md` | 11 |
| `docs/00_overview.md` | 11 |

ADR-0018 (`platform-admin-rls-context`) is partial. It should be
expanded to match the length and depth of the other ADRs before
Phase 2.

### 7.6 Diagrams

The five `.drawio` files under `docs/diagrams/` are empty. They will
be drawn when the architecture stabilises, likely Phase 11.

---

## 8. What Phase 1 does NOT do

Explicit non-goals, so that no one expects them.

- **No member records.** That is Phase 2.
- **No savings, shares, or loans.** Those are Phases 3 and 4.
- **No full accounting service.** `gl_accounts` exists as a schema
  only; the service layer is Phase 5.
- **No Group Edition workflows.** Cycles, meetings, fines, share-outs
  are Phase 6.
- **No live payments.** MoMo billing is a stub. Real integrations
  are Phase 7.
- **No member portal, USSD, or REST API.** Phase 8.
- **No regulatory returns.** Phase 9.
- **No pilot onboarding.** Phase 10.

---

## 9. What Phase 2 starts from

Phase 2 is Members + KYC. It begins with:

- A working multi-tenant platform with signup, auth, 2FA, feature
  flags, and audit.
- 261 green tests as a baseline.
- All conventions documented: blueprint layout, `TENANT_TABLES`,
  RLS policy shape, `@require_feature`, migration discipline.
- The migration chain ready for `0012_members`.

### Planned deliverables

- Member CRUD with per-tenant auto member numbering.
- KYC: NIN, photo, signature, next of kin, beneficiaries.
- Document upload to S3 via presigned URLs.
- NIN validation and NIRA API stub.
- Phone normalization.
- Search with Postgres FTS and `pg_trgm`.
- Bulk import from Excel with dry-run preview.
- Member status workflow.
- Member statement (PDF).
- Membership card (PDF).
- Field encryption applied to `nin_enc` and `phone_enc`.

### Planned tables

- `members`
- `next_of_kin`
- `beneficiaries`
- `member_documents`

### Planned migration

- `0012_members`

### Exit criteria

- Import 1,000 members in under 30 seconds.
- Statement matches the GL.
- Encrypted fields retrievable only by authorized roles.
- `member_no` unique per tenant.

See `docs/21_development_phases.md` for the full phase description and
`docs/23_handoff.md` section 7 for the exact next task.

---

## 10. Commit and tag history for Phase 1

| Tag | Commit subject |
|---|---|
| `v0.2.0-phase1-part1` | Plans module |
| `v0.3.0-phase1-part2` | Billing module |
| `v0.4.0-phase1-part3` | Tenant signup wizard |
| `v0.5.0-phase1-part4` | Platform admin console |
| `v0.6.0-phase1-part6` | Password reset |
| `v0.7.0-phase1-part7` | 2FA enrolment |
| `v0.8.0-phase1-part8` | Feature flags |
| `v0.9.0-phase1-part9` | Branches CRUD |
| `v0.10.0-phase1-part10` | Audit viewer |
| `v0.11.0-phase1` | Closing sweep (final) |

Tag names align with the phase plan in `docs/21_development_phases.md`.
Later commits may consolidate tags; `git tag -l` is the source of
truth.

---

## 11. Summary

Phase 1 turned a technical foundation into a product. A tenant can
now self-onboard, secure itself with 2FA, configure the system, and
see what is happening inside it. Platform staff can manage tenants
end-to-end without ever needing a tenant's credentials. Every action
is audited and every feature is per-tenant controlled.

The phase ended with a hardening pass that closed several classes of
subtle bug: the pool-level RLS reset, the migration version check,
and the feature-flag cache correction. These are the kinds of issues
that would otherwise surface as flaky tests or silent data problems
in production. Fixing them now means Phase 2 starts from a stable
base.

**Phase 2 — Members + KYC — begins from a clean, tested, well-documented
foundation.**

---

## 12. References

- `docs/23_handoff.md` — current state, next task
- `docs/21_development_phases.md` — phase-by-phase plan
- `docs/19_implementation_document.md` — full as-built
- `docs/20_repository_structure.md` — module layout
- `docs/22_expanded_repository_tree.md` — file-level map
- `docs/06_data_model.md` — schema reference
- `docs/07_multi_tenancy.md` — tenancy mechanics
- `docs/08_security.md` — security design
- `docs/14_runbook.md` — dev workflow and troubleshooting
- `docs/18_blueprint_conventions.md` — module conventions
- `docs/adr/` — all ADRs