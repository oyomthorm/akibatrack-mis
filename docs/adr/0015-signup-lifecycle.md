# ADR-0015: Signup Lifecycle — Two Paths and Staging Table Ownership

- **Status:** Accepted, implemented in Phase 1 Part 3
- **Date:** Phase 1 Part 3
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:**
  - ADR-0011 (roles not RLS-protected)
  - ADR-0013 (plans not RLS-protected)
  - ADR-0014 (invoice numbering; Billing vs Payments split)
  - ADR-0016 (`after_begin` listener re-applies RLS context)

---

## Context

The platform has two ways to create a tenant:

1. **Operator-initiated signup.** A platform staff member or an invited
   partner creates a tenant directly. This is the flow used for demos,
   for partner SACCOs onboarded through sales, and for internal
   provisioning. It existed in Phase 0 as
   `POST /platform/tenants/signup`.

2. **Public self-serve signup.** A stranger on the internet visits
   `/signup/`, fills a three-step wizard, and provisions their own
   tenant. This is the flow delivered in Phase 1 Part 3.

These flows have different requirements:

- The operator path can provision **immediately** — the operator is
  trusted and the SACCO's details are known.
- The public path should **verify email ownership** before creating a
  tenant. Otherwise a stranger can create tenants at will, and a typo
  in the email leaves a tenant with no one able to log in.

Two design questions had to be settled:

- **Q1:** Do we keep the operator path, replace it with the wizard, or
  support both?
- **Q2:** Where does the `TenantSignup` staging model live — in the
  platform-tenants module, or in a dedicated onboarding module?

A third, less obvious question surfaced during implementation:

- **Q3:** How does the signup flow interact with the RLS contextvar,
  given that provisioning happens outside a normal request (in a CLI
  command, a callback, or a background job)?

Q1 and Q2 drove the decision below. Q3 is documented here because it
directly caused a subset of the fixes shipped with Part 3.

---

## Decision

### D1 — Keep both signup paths

We keep the operator path (`/platform/tenants/signup` →
`SignupService.create_signup()`) **and** add the public path
(`/signup/` → `SignupService.create_pending_signup()` +
`SignupService.verify_and_provision()`).

Both delegate the actual tenant creation to the RLS-aware
`provision_tenant()` in `app/core/tenancy/provisioning.py`. They differ
only in **when** provisioning happens:

| Path | Route | Flow | When tenant is created |
|---|---|---|---|
| Operator | `/platform/tenants/signup` | Form → `create_signup()` | Immediately |
| Public | `/signup/` (3 steps) | Wizard → `create_pending_signup()` → email → `verify_and_provision()` | On verification link click |

The operator path is useful for:

- Demonstrations and local dev setup.
- Partner SACCOs where the operator knows the admin's email.
- Internal provisioning (a "test" tenant, a sandbox, etc.).

The public path is the only way to reach the broader market without
sales involvement.

### D2 — `TenantSignup` lives in `app/tenants/onboarding/`

The staging table is owned by the onboarding module, not the platform
tenants module.

Reasons:

- **Cohesion.** The wizard, its services, its templates, and its
  staging table are one concern. They belong together.
- **The platform tenants module owns tenants, not signups.** A signup
  is a pre-tenant record. Placing it in the platform module mixes the
  "tenant lifecycle" concern with the "acquisition" concern.
- **Blueprint conventions.** The repository convention is that a
  module owns its models. A model referenced primarily by the wizard
  should live with the wizard.

`app/platform/tenants/models.py` retains `Tenant`, `TenantConfig`,
`TenantDomain`, `TenantFeatureFlag`, and `Branch`. It no longer has
`TenantSignup`.

The `SignupService` in `app/platform/tenants/services/signup_service.py`
imports the model from the onboarding module. This is a deliberate
cross-module import: services may call other modules' services, and
in this case the platform-tenants service coordinates both paths,
so it imports the staging model to do so. Documented in the module
README.

### D3 — Email verification is configurable

The wizard reads
`current_app.config["SIGNUP_REQUIRE_EMAIL_VERIFICATION"]`:

- **`True` (staging, production):** the wizard stages the signup,
  sends a verification email, and shows a "check your email" page.
  The tenant is created when the user clicks the link.
- **`False` (dev, test):** the wizard provisions immediately and
  redirects to the success page. No email is sent.

Defaults:

| Config | Value |
|---|---|
| `BaseConfig` | `True` |
| `DevConfig` | `False` (log emails to console) |
| `TestConfig` | `False` (skip verification in tests) |
| `StagingConfig`, `ProdConfig` | inherit `True` from base |

This lets developers and CI run the entire wizard without SMTP, while
production gets the safer flow automatically.

### D4 — Status lifecycle

`TenantSignup.status` moves through:

```
pending       → recorded, verification email sent
verified      → email ownership proven (link clicked)
provisioned   → tenant created
expired       → token expired before use
cancelled     → user abandoned or admin rejected
```

The wizard sets `pending` on Step 3 submit. Verification sets
`verified`, then `provisioned` in the same transaction as the tenant
creation. Expiry is implicit (`token_expires_at` in the past); the
verify route marks it `expired` on first access after expiry.

### D5 — Password is never stored in the session

The wizard collects the password on Step 2 and asks for it again on
Step 3 (confirm). The password is never written to the Flask session;
only the hash is stored in `TenantSignup.admin_password_hash`.

This means two extra keystrokes for the user. It eliminates a class of
session-leak risk.

### D6 — Turnstile is optional

The wizard supports Cloudflare Turnstile as anti-bot protection:

- **Disabled** when `TURNSTILE_SECRET_KEY` is empty (dev, test).
- **Enabled** when set (staging, production).
- The check runs on Step 3 submit; a failed check re-renders Step 3
  with an error.

Turnstile is not enforced in tests because the siteverify network call
would slow the suite and require internet access.

### D7 — Provisioning happens outside the request cycle, so RLS context is set explicitly

The public signup path has two provisioning moments:

1. **Immediate (dev/test):** `create_signup()` runs inside the wizard's
   request handler. The `before_request` hook and the `after_begin`
   listener (ADR-0016) have already set the tenant contextvar and the
   DB session variable. No special handling needed.

2. **Deferred (staging/prod):** `verify_and_provision()` runs when the
   user clicks the verification link. This is a GET request with no
   tenant context — the resolver can't find a tenant because none
   exists yet. `provision_tenant()` sets the contextvar and issues
   `SET LOCAL app.current_tenant = <new_id>` after the tenant row is
   flushed. All subsequent writes (config, roles, GL, admin user,
   subscription) run in that context.

This pattern matches every other out-of-request provisioning path
(CLI seeding, background jobs). See ADR-0002 and ADR-0016 for the
mechanics.

---

## Consequences

### Positive

- **Market reach without sales.** The wizard is the only way to serve
  thousands of small groups who won't wait for a sales call.
- **Safer onboarding by default.** Production requires email
  verification; a typo leaves no orphan tenant.
- **Both flows share one domain service.** `SignupService` is the
  single entry point; every caller benefits from the same validation,
  provisioning, and subscription logic.
- **`TenantSignup` has one home.** No more duplicate model class, no
  more "which one is authoritative?"
- **Configurable for every environment.** Dev is fast, prod is safe.
- **Auditable.** Every signup attempt is recorded in
  `tenant_signups` (for the public path) and in the audit log.
- **Consistent with the tenancy design.** Every provisioning path sets
  the RLS context the same way (D7).

### Negative

- **Two signup UIs to maintain.** The operator form is small; the
  wizard is a full flow. The maintenance cost is real but bounded.
- **Password re-entry on Step 3.** Adds friction to the public path.
  Accepted for security.
- **Turnstile config is a footgun.** If `TURNSTILE_SECRET_KEY` is set
  in dev by accident, the wizard will hit Cloudflare's network on
  every submit. Mitigation: dev/test configs explicitly empty the
  keys.
- **Tests need to be aware of the mode.** A test that expects a
  `TenantSignup` row will fail in dev mode (immediate provisioning
  doesn't create one). Mitigation: tests tolerate both modes; see
  `tests/integration/test_signup_wizard.py`.
- **`tenant_signups` accumulates rows.** Every public signup attempt
  leaves a row, whether it completes or not. Mitigation: the
  `provisioned`, `expired`, and `cancelled` statuses make it easy to
  filter; a Phase 9 retention job will purge rows older than the
  retention window.

### Neutral

- The wizard uses the same `PlanService.list_public()` as the operator
  path. Plans are seeded by `flask seed-platform` and by the test
  session fixture.
- The wizard's `WizardService` uses the Flask session. Sessions are
  scoped per browser and cleared on completion. No data is persisted
  until Step 3.
- The staging table's `slug` is only unique among `pending`/`verified`
  rows in practice; the DB has a plain (non-unique) index. The service
  layer enforces uniqueness against both existing tenants and pending
  signups.

---

## Alternatives considered and rejected

### Replace the operator path with the wizard

Rejected. The operator path is useful for demos, internal provisioning,
and partner onboarding. It's also faster than the wizard for known
contacts. Keeping both costs little.

### Provision immediately on the public path

Rejected. Without email verification, a mistyped email creates a tenant
that no one can administer. Cleanup would require manual intervention.
The "check your email" step is a small cost for a large safety gain.

### Store the password in the session between Step 2 and Step 3

Rejected. Session data is server-side in Redis (see ADR-0008), but
storing plaintext passwords anywhere between requests is a bad habit.
Re-entry costs the user 5 seconds.

### Put `TenantSignup` in `platform/tenants/models.py`

Rejected. See D2. The onboarding module owns the signup concern.

### Only one status enum value (`pending` then deleted on provision)

Rejected. The `tenant_signups` table is useful for support: "did this
signup reach us?" Keeping rows around as `provisioned` gives a
permanent record of what was requested and when.

### Send the verification email synchronously

Rejected for production, kept for dev. In production, the email send
goes through `VerificationEmailService` synchronously for now; Phase 7
will move it to the `notify` Celery queue. In dev, it's logged to the
console.

### Require Turnstile in tests

Rejected. Tests must not depend on the internet.

### Unique DB constraint on `tenant_signups.slug`

Considered. Would prevent two pending signups from targeting the same
slug at the DB level. Rejected for Phase 1 because the constraint must
be **partial** (only `pending` and `verified` rows), and partial unique
indexes add complexity for a rare race condition. The service layer
already checks for conflicts; a uniqueness violation would surface as
a `SignupServiceError` with code `slug_taken`. If the race ever
materializes in practice, add a partial unique index in a follow-up
migration.

---

## Implementation snapshot

| File | Role |
|---|---|
| `app/tenants/onboarding/models.py` | `TenantSignup` (the only definition) |
| `app/tenants/onboarding/routes.py` | Wizard routes at `/signup/` |
| `app/tenants/onboarding/forms.py` | Step1Form, Step2Form, Step3Form |
| `app/tenants/onboarding/services/wizard_service.py` | Session state between steps |
| `app/tenants/onboarding/services/verification_service.py` | Turnstile + tokens |
| `app/tenants/onboarding/services/email_service.py` | Verification email |
| `app/platform/tenants/services/signup_service.py` | `SignupService` — operator + wizard paths |
| `app/platform/tenants/routes.py` | Operator path at `/platform/tenants/signup` |
| `migrations/versions/0008_tenant_signups.py` | Staging table |
| `app/config.py` | `SIGNUP_REQUIRE_EMAIL_VERIFICATION` flag |
| `tests/integration/test_signup_wizard.py` | 6 tests covering both paths |
| `docs/06_data_model.md` | `tenant_signups` table documented |
| `docs/19_implementation_document.md` | As-Built section §17.3 |
| `docs/20_repository_structure.md` | Onboarding module added |
| `docs/22_expanded_repository_tree.md` | Onboarding module marked ✅ |
| `docs/23_handoff.md` | Handoff state |
| `docs/21_development_phases.md` | Phase 1 Part 3 ✅ |

Verified:

```sql
-- Staging table exists, is platform-scoped
SELECT tablename, rowsecurity FROM pg_tables
 WHERE schemaname='public' AND tablename='tenant_signups';
-- tenant_signups | f

-- Immediate provisioning (dev / test mode)
SELECT id, slug, status FROM tenants ORDER BY id DESC LIMIT 1;
-- new tenant row present

-- Deferred provisioning (prod mode)
SELECT id, slug, status FROM tenant_signups ORDER BY id DESC LIMIT 1;
-- pending row present, awaiting email verification
```

```powershell
pytest -q
# 145 passed
```

---

## Follow-ups from this decision

The Phase 1 Part 3 delivery exposed a set of interrelated fixes that
shipped in the same commit. They are documented here because they are
directly relevant to the signup path:

- **Duplicate `TenantSignup` model.** Two classes declared the same
  table. The one in `app/platform/tenants/models.py` was removed; the
  one in `app/tenants/onboarding/models.py` is canonical. Both
  `signup_service.py` and the platform tenants `forms.py` now import
  from the onboarding module.
- **Global audit chain.** `_last_row_hash()` originally used the ORM,
  which applied the tenant filter. Under a tenant context, it only
  saw that tenant's rows, so the next insert started a new chain from
  zeros. Fixed by querying with
  `execution_options={"include_all_tenants": True}` and by chaining
  rows still pending in the same flush cycle. `TenantMixin` now honors
  the `include_all_tenants` execution option.
- **pytest deadlock.** The `app` fixture yielded from inside an app
  context. pytest-flask's autouse `_configure_application` pushes and
  pops its own context per test, causing nested contexts and a silent
  deadlock on teardown. Fixed by yielding the app **outside** any
  context and having tests open their own.
- **Celery and Redis hangs in tests.** Fixed with broker transport
  socket timeouts and 2-second Redis connect/read timeouts.

These are summarised in `docs/19_implementation_document.md` §17.3
("Consolidation & related fixes") and tracked in
`docs/23_handoff.md` §9 as pre-Part-4 work.

---

## Revisit criteria

- **The operator path becomes unused.** If, after six months, no tenant
  was created via `/platform/tenants/signup`, retire it and route the
  URL to the wizard.
- **Email verification becomes a burden.** If industry norms shift (or
  if UMRA mandates specific onboarding), revisit. Unlikely.
- **Password re-entry proves error-prone.** If support tickets show
  users failing to re-enter the password, consider a single-use,
  short-TTL, encrypted session token for the password. Requires a
  crypto review.
- **Turnstile is bypassed at scale.** If we see bot signup attempts in
  production despite Turnstile, add a second signal (rate limit per IP,
  email domain reputation, disposable-email detection).
- **A slug race materializes in production.** Add a partial unique
  index on `(slug)` for rows where `status IN ('pending','verified')`.

---

## References

- ADR-0002 — Multi-tenancy via shared DB + RLS
- ADR-0008 — Server-side sessions in Redis
- ADR-0011 — `roles` is not RLS-protected
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
- ADR-0014 — Invoice numbering and Billing vs Payments split
- ADR-0016 — `after_begin` listener re-applies RLS context
- `docs/06_data_model.md` — `tenant_signups` table (§6)
- `docs/19_implementation_document.md` §17.3
- `docs/21_development_phases.md` — Phase 1 Part 3
- `app/tenants/onboarding/` — wizard code
- `app/platform/tenants/services/signup_service.py`
- `app/core/tenancy/provisioning.py` — `provision_tenant()`