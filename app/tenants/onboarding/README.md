# Tenants — Onboarding

Public, mobile-first, multi-step tenant signup wizard. Turns a visitor
into a provisioned SACCO or Group tenant with an admin user, roles,
chart of accounts, and an active subscription.

---

## Responsibilities

- Serve the public landing page at `/signup/`.
- Collect organisation details in three wizard steps.
- Validate slugs against existing tenants and in-progress signups.
- Optionally verify email ownership via a signed token.
- Optionally verify the visitor with Cloudflare Turnstile.
- Delegate all provisioning to `app/platform/tenants/services/signup_service.py`.

This module owns the **user experience** of signup. It does not own the
provisioning logic, the tenant schema, or the subscription schema — those
belong to the platform tenants and plans modules respectively.

---

## Routes (prefix `/signup`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Landing page with value props and "Get started" |
| GET/POST | `/start` | Step 1 — organisation details |
| GET/POST | `/admin` | Step 2 — admin account details |
| GET/POST | `/confirm` | Step 3 — review + create |
| GET | `/done` | Success page with login link |
| GET | `/verify-sent` | "Check your email" page (when verification is required) |
| GET | `/verify/<token>` | Email verification + provisioning |

All routes are **public** (no login required). They are in the
`public` endpoint allow-list in `app/__init__.py` so the tenant-resolver
middleware does not block them.

---

## Models

### `TenantSignup`

Staging table for public signup attempts.

**Platform-scoped.** There is no tenant yet, so the table has no
`tenant_id` for RLS purposes and is not RLS-protected. See ADR-0015.

Fields:

| Field | Type | Purpose |
|---|---|---|
| `id` | BigInteger PK | |
| `organization_name` | String(120) | SACCO or group name |
| `slug` | String(40) | Subdomain identifier, unique among pending signups |
| `edition` | String(20) | `sacco` / `group` / `hybrid` |
| `plan_code` | String(20) | The plan the user selected |
| `admin_full_name` | String(120) | |
| `admin_email` | String(120) | |
| `admin_phone` | String(20) | Optional |
| `admin_password_hash` | String(255) | Argon2id hash of the chosen password |
| `legal_name` | String(200) | Optional |
| `umra_license_no` | String(60) | Optional |
| `tin` | String(20) | Optional |
| `status` | String(20) | `pending` / `verified` / `provisioned` / `expired` / `cancelled` |
| `token_hash` | String(128) | SHA-256 of the verification token |
| `token_expires_at` | DateTime | 24-hour TTL |
| `verified_at` | DateTime | When email ownership was proven |
| `ip_address` | String(45) | |
| `user_agent` | String(255) | |
| `tenant_id` | BigInteger FK | Populated once the tenant is created |
| `provisioned_at` | DateTime | |

Helper methods:

- `generate_token() -> (plaintext, hash)` — creates a new verification token.
- `hash_token(plaintext) -> hash` — deterministic hash for lookups.
- `is_expired` — True when `token_expires_at` is in the past.
- `mark_verified()` / `mark_provisioned(tenant_id)` — status transitions.

---

## Services

### `WizardService`

Session-backed state between the three steps. Keys live under
`session["signup_wizard"]`.

| Method | Purpose |
|---|---|
| `get_state()` | Returns a copy of the current wizard state |
| `set_state(dict)` | Replaces the wizard state |
| `update(dict)` | Merges into the wizard state |
| `clear()` | Removes the wizard state |
| `has_step1()` | True when step 1 required fields are present |
| `has_step2()` | True when step 1 and step 2 required fields are present |
| `stage_step1(form)` | Store organisation details |
| `stage_step2(form)` | Store admin details (never the password) |
| `stage_step3(form)` | Store plan selection |

Passwords are deliberately **not** stored in the session. The user
re-enters the password on step 3, and it is used only for the
provisioning call.

### `VerificationService`

Anti-bot and email verification.

| Method | Purpose |
|---|---|
| `is_turnstile_enabled()` | True when `TURNSTILE_SECRET_KEY` is set |
| `verify_turnstile(token, ip)` | Verifies the Cloudflare response token |
| `new_token()` | Returns `(plaintext, sha256_hash)` for email verification |
| `hash_token(plaintext)` | Deterministic hash |
| `token_ttl_hours()` | 24 |

### `VerificationEmailService`

Sends (or logs) the verification link.

| Method | Purpose |
|---|---|
| `send(signup, plaintext_token)` | Sends a plain-text email with the verification URL |

In dev (`FLASK_ENV=dev`) or when `MAIL_SUPPRESS_SEND` is True, the
service logs the link to the console instead of sending. In staging
and production, it uses Flask-Mail.

---

## Permissions

None. Onboarding is public. `permissions.py` exists to satisfy the
blueprint conventions and to reserve the namespace for future
invite-only or admin-only onboarding tools.

---

## Templates

All templates extend `onboarding/base.html` (a mobile-first layout
with the brand header, progress indicator slot, and footer).

| Template | Purpose |
|---|---|
| `base.html` | Layout with shared CSS, responsive rules, Turnstile script |
| `landing.html` | Public hero card + value props + "Create your account" |
| `step1.html` | Organisation details form (with live slug preview) |
| `step2.html` | Admin account form (with password strength meter) |
| `step3.html` | Review + confirm + plan selection + Turnstile |
| `done.html` | Success page with login URL |
| `verify_sent.html` | "Check your email" page |
| `partials/_steps.html` | 3-step progress indicator |
| `partials/_field.html` | Single field with label, description, and inline errors |

Design principles:

- Every form field is 48px tall (touch-friendly).
- Buttons span full width on mobile.
- Font size 16px minimum on inputs (prevents iOS auto-zoom).
- The step indicator collapses its labels on screens narrower than 400px.
- Colour contrast meets WCAG AA.
- No JavaScript is required to complete the flow (the enhancements
  are progressive).

---

## Session state

The wizard relies on `session["signup_wizard"]`, which lives only as
long as the browser session. Abandoned signups leave no database
rows — the `TenantSignup` record is created only on the confirm step.

The session must be protected by a `SECRET_KEY` (required for
Flask-WTF CSRF and Flask-Login anyway). In production, sessions are
stored server-side in Redis (ADR-0008).

---

## Two provisioning paths

The wizard supports two flows, selected by
`SIGNUP_REQUIRE_EMAIL_VERIFICATION`:

### Immediate path (`SIGNUP_REQUIRE_EMAIL_VERIFICATION = False`)

Used in **dev** and **tests** so the wizard can be exercised without an
SMTP server.

1. User completes all three steps.
2. `SignupService.create_signup()` provisions the tenant immediately.
3. Redirect to `/signup/done`.

No `TenantSignup` row is created in this mode.

### Verified path (`SIGNUP_REQUIRE_EMAIL_VERIFICATION = True`)

Used in **staging** and **production**.

1. User completes all three steps.
2. `SignupService.create_pending_signup()` stages the attempt in
   `tenant_signups`, hashes the password, generates a verification
   token, and returns the plaintext token.
3. `VerificationEmailService` sends the verification link.
4. Redirect to `/signup/verify-sent`.
5. User clicks the link.
6. `/signup/verify/<token>` looks up the signup by token hash and calls
   `SignupService.verify_and_provision()`.
7. Tenant is provisioned, signup is marked `provisioned`, and the user
   is redirected to `/signup/done`.

See **ADR-0015** for the two-path decision and the table ownership.

---

## Events

This module does not emit signals directly. The
`SignupService` emits `tenant.provisioned` once provisioning succeeds.

---

## Dependencies

- `app.platform.tenants.services.signup_service` — the signup engine
- `app.platform.plans.services.plan_service` — available plans
- `app.core.security.passwords` — Argon2id hashing
- `app.extensions` — database session, rate limiter, mail
- `app.signals` — notification hooks

---

## Tests

`tests/integration/test_signup_wizard.py`:

| Test | Covers |
|---|---|
| `test_landing_renders` | Landing page returns 200 and contains expected text |
| `test_step1_get` | Step 1 form renders |
| `test_step1_post_advances` | Valid step 1 POST redirects to `/signup/admin` |
| `test_step1_rejects_bad_slug` | Invalid slug shows error |
| `test_step2_requires_step1` | Step 2 without session state redirects to step 1 |
| `test_full_wizard_provisions_tenant` | End-to-end: all three steps → tenant + admin created |

---

## Non-obvious behaviour

- **Slug uniqueness is checked twice.** Once against existing tenants,
  and once against in-progress (`pending` or `verified`) signups. Two
  concurrent signups cannot target the same slug.
- **Email uniqueness is checked against in-progress signups.** A user
  cannot have two pending signups.
- **Password is never stored in the session.** The user re-enters it on
  step 3. This is deliberate.
- **Password is hashed at signup time.** The wizard stores the
  Argon2id hash in `TenantSignup.admin_password_hash`. After
  provisioning, the hash is applied to the new admin user. This avoids
  re-hashing and keeps the plaintext out of the DB.
- **Turnstile is disabled when the secret key is empty.** Dev and test
  runs are not blocked. Staging and production enable it by setting
  `TURNSTILE_SECRET_KEY`.
- **Verification tokens are hashed at rest.** The plaintext token
  appears only in the email link.

---

## References

- ADR-0011 — `roles` is not RLS-protected (analogous decision)
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
- ADR-0015 — Signup lifecycle and `tenant_signups` ownership
- `docs/18_blueprint_conventions.md` — blueprint layout rules
- `docs/19_implementation_document.md` §17.3 — Part 3 as-built