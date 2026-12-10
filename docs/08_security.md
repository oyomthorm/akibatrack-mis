# Security Design

Design-level security of SACCO MIS. This document explains how the
system is secured and why.

- For vulnerability disclosure, see `SECURITY.md`.
- For multi-tenancy isolation specifics, see `docs/07_multi_tenancy.md`.
- For architecture decisions, see the ADRs in `docs/adr/`.

**Last updated:** Phase 1 Part 11 (closing sweep).

---

## 1. Security objectives

SACCO MIS holds:

- Financial records for thousands of members.
- Personal data — NIN, phone, photo, address, next of kin.
- Authentication secrets — password hashes, TOTP secrets.
- Operational secrets — encryption keys, API credentials for MTN
  MoMo, Airtel Money, SMS.

Five objectives drive every control in this document:

| # | Objective | Primary threat |
|---|---|---|
| O1 | Confidentiality of member and staff data | Cross-tenant leak, database compromise |
| O2 | Integrity of financial records | Insider tampering, silent corruption |
| O3 | Availability of the service | DoS, misconfiguration, dependency failure |
| O4 | Authenticity of users and actions | Credential theft, session hijacking, impersonation |
| O5 | Compliance with DPA 2019, UMRA, IFRS 9 | Regulatory sanction, reputational harm |

Every control maps back to one of these.

---

## 2. Threat model (abbreviated)

Full STRIDE analysis is in `docs/13_threat_model.md` (Phase 9.2a, v1 2026-11-03). This
section is the summary that justifies the controls in sections 3 to 8.

### 2.1 Adversaries

| Adversary | Capability | Motivation |
|---|---|---|
| External attacker | Network, credential stuffing, web exploitation | Financial theft, data sale |
| Curious tenant user | Legitimate account in one tenant | Read another tenant's data |
| Malicious tenant admin | Full control of one tenant | Escalate to platform or another tenant |
| Malicious platform operator | Full app and DB access | Extract data for sale or extortion |
| Rogue insider at a SACCO | Branch staff account | Modify records for personal gain |
| Compromised dependency | Supply-chain attack | Backdoor in production |
| Physical attacker | Access to a stolen device or backup | Read plaintext |

### 2.2 Highest-impact risks

Ranked by (likelihood times impact) at MVP scale:

| # | Risk | Impact | Primary mitigation |
|---|---|---|---|
| R1 | Cross-tenant data leak | Critical | RLS + app filter (ADR-0002) |
| R2 | PII leak from a DB dump | Critical | pgcrypto + blind index (ADR-0006) |
| R3 | Credential theft | High | Argon2id + 2FA + rate limits (ADR-0007) |
| R4 | Silent audit tampering | High | Hash-chained audit log |
| R5 | Unauthorized money movement | High | Maker-checker + audit + role split |
| R6 | Service unavailability | High | Multi-AZ, replicas, rate limits |
| R7 | Session hijack | Medium | Server-side sessions, cookie flags (ADR-0008) |

### 2.3 Trust boundaries

    Internet
        |
        v
    Cloudflare (WAF, TLS)
        |
        v
    Nginx Ingress (rate limit)
        |
        v
    Flask app (web pod)  <-- trusted application code
        |
        v
    Postgres (RLS-enforced)
        ^
        |
    Celery worker pods
        |
        v
    External providers (MoMo, Airtel, SMS, S3)

Boundaries where trust changes:

1. Internet to Cloudflare — unauthenticated traffic. TLS terminates here.
2. Cloudflare to Nginx — filtered traffic.
3. Nginx to Flask — application code; runs as non-root, no shell.
4. Flask to Postgres — DB role `sacco`, not superuser, no `BYPASSRLS`.
5. Flask to providers — outbound HTTPS with per-provider credentials.
6. Operators to production — via bastion and Vault, fully audited.

Every arrow crossing a boundary enforces at least one of: TLS,
authentication, authorization, rate limit, or content filtering.

---

## 3. Authentication

### 3.1 Password storage

- Algorithm: Argon2id. Parameters `t=3`, `m=64 MiB`, `p=4`.
- Salts: 16 bytes, per user, from `os.urandom`.
- Storage: a single `password_hash` column on `users`. Format
  `$argon2id$v=19$m=65536,t=3,p=4$...`.
- Upgrades: `needs_rehash()` on successful login rotates the hash to
  the current parameters.

Full rationale in ADR-0007.

### 3.2 Password policy

| Rule | Value |
|---|---|
| Minimum length | 8 |
| Maximum length | 128 (Argon2id has no fixed limit; this is a form bound) |
| Complexity rules | none mandatory (length beats complexity) |
| Breach check | Phase 9 (Have I Been Pwned API or offline list) |
| Reuse check | not enforced at MVP |
| Rotation | user-driven, not enforced |

### 3.3 Multi-factor authentication

- TOTP via `pyotp`, compatible with Google Authenticator, Authy, and
  1Password.
- **Required** for privileged roles: `tenant_admin`, `manager`,
  `accountant`, `platform_admin`.
- **Setup:** `/auth/2fa/enroll` shows a QR code and a secret, then
  verifies the first TOTP code before persisting the secret.
- **Recovery codes:** ten single-use codes issued at enrolment,
  stored as SHA-256 hashes, displayed exactly once. A recovery code
  can be used in place of a TOTP code at login (`/auth/2fa/recovery`).
- **Enforcement:** the config flag `ENFORCE_2FA_FOR_PRIVILEGED`
  (see `app/config.py`) controls whether a privileged role with no
  TOTP secret is forced to enrol before login completes. It is `True`
  in production and staging, and `False` in `TestConfig` so the test
  suite does not have to set up 2FA for every privileged user.
- **Disable:** `/auth/2fa/disable` requires the account password and
  revokes all recovery codes.

Phase 1 Part 7 delivered the enrolment flow and recovery codes.

### 3.4 Login flow

    POST /auth/login
      |
      +-- Lookup user by (tenant, username)
      +-- If locked_until > now: 401 with "Account locked"
      +-- Verify password (Argon2id)
      |     +-- fail -> increment failed_logins, maybe lock, 401
      +-- If role in PRIVILEGED and user has totp_secret:
      |     +-- set session["pending_2fa_user"] = user.id
      |         redirect to /auth/2fa
      +-- If role in PRIVILEGED and ENFORCE_2FA_FOR_PRIVILEGED:
      |     +-- set session["pending_2fa_user"] = user.id
      |         set session["pending_2fa_enroll"] = True
      |         redirect to /auth/2fa/required
      +-- On 2FA success, or non-privileged user:
            +-- reset failed_logins, record last_login_at / ip
            +-- login_user(user, remember=form.remember.data)
            +-- rotate session id
            +-- redirect to dashboard

### 3.5 Brute-force protection

| Control | Value |
|---|---|
| Failed attempts before lock | 5 |
| Lock duration | 15 minutes |
| Rate limit on `/auth/login` | 10 per minute per IP and tenant |
| Rate limit on `/auth/2fa` | 10 per minute per session |
| Rate limit on `/auth/forgot-password` | 5 per minute per IP |
| Login failure signal | `auth.login_failed` published for alerting |

### 3.6 Session management

- Server-side sessions in Redis, keyed by an opaque 128-bit ID.
- Cookie flags: `HttpOnly`, `Secure` (prod), `SameSite=Lax`.
- Idle timeout: 8 hours. Absolute timeout: 30 days.
- Rotation on login, 2FA success, password change, role change,
  impersonation start.
- Revocation: "log out all" invalidates every session for a user.
- Enumeration: "active sessions" UI lists only the current user's
  sessions.

Full design in ADR-0008.

### 3.7 API authentication

- JWT access tokens (15 min) and refresh tokens (30 days, rotating).
- `token_version` on the user invalidates all tokens on password
  change or explicit logout-all.
- `jti` blocklist in Redis for immediate revocation.
- Refresh tokens are single-use; reuse revokes the chain.

### 3.8 Password reset

Delivered in Phase 1 Part 6.

- User requests a reset via `/auth/forgot-password` (rate-limited
  5/min per IP).
- A `PasswordReset` row is created with a SHA-256 hash of a random
  token. The plaintext token exists only in the emailed URL.
- Token TTL: 1 hour. Single-use.
- The response is identical whether or not the email exists — no
  enumeration.
- On successful reset, the user's password is updated, the token is
  marked used, all sessions are revoked, and `token_version` is
  incremented.
- Failed reset attempts do not reveal anything about the token's
  validity beyond "not valid" (indistinguishable between expired,
  used, and unknown).

---

## 4. Authorization

### 4.1 Model

Role-Based Access Control with permission strings, deny-by-default.

- Every user has exactly one role.
- Every role maps to a set of permissions (`savings.deposit`,
  `loan.approve`, `report.read`, `platform.admin`, and so on).
- Every route declares the permission it requires:

      @require_permission("savings.deposit")
      def deposit():
          ...

- The permission matrix is centralized in
  `app/core/security/rbac.py`.

### 4.2 Roles

| Role | Scope | Notable permissions |
|---|---|---|
  | `platform_admin` | Platform | `platform.*`, `plans.*`, `billing.*` |
  | `tenant_admin` | Tenant | `accounting.read`, `audit.*`, `bank.accounts.manage`, `bank.reconcile`, `branches.*`, `cash.*`, `features.*`, `journal.adjustment.*`, `loans.*`, `members.*`, `period.*`, `report.*`, `savings.*`, `shares.*`, `tenant.*`, `transactions.approve`, `user.*` |
  | `manager` | Tenant | `accounting.read`, `audit.read`, `bank.reconcile`, `branches.*`, `cash.*`, `features.read`, `journal.adjustment.*`, `loans.*`, `members.*`, `report.*`, `savings.*`, `shares.*`, `transactions.approve`, `user.read` |
  | `accountant` | Tenant | `accounting.*`, `audit.read`, `bank.accounts.manage`, `bank.reconcile`, `branches.read`, `cash.read`, `journal.adjustment.prepare`, `journal.adjustment.read`, `loans.read`, `loans.provision.run`, `members.read`, `period.close`, `report.*`, `savings.read`, `shares.read`, `shares.dividend.read` |
  | `loan_officer` | Tenant | `loans.apply`, `loans.approve`, `loans.read`, `loans.reject`, `loans.repay`, `loans.review`, `members.read`, `members.write`, `savings.read` |
  | `teller` | Tenant | `cash.read`, `cash.session.close`, `cash.session.open`, `loans.repay`, `members.read`, `savings.read`, `savings.transact`, `shares.read`, `shares.transact` |
  | `auditor` | Tenant | `*.read`, `audit.verify` |
| `member` | Self | `self.read` |
| `group_chair` | Group | `group.*`, `member.read` |
| `group_secretary` | Group | `group.transact`, `group.read`, `member.read` |
| `group_treasurer` | Group | `group.transact`, `group.cashbox`, `group.read`, `member.read` |

Wildcard forms:

- `savings.*` matches any `savings.<action>`.
- `*.read` matches any `<resource>.read`.

Wildcards in the table above are family-level summaries — a role's exact set can be a subset of the family (e.g. `tenant_admin` has `accounting.read` but not `accounting.post`; the posting path is driven by `journal.adjustment.approve`, not a raw `accounting.post` route). The full mapping is in `app/core/security/rbac.py:ROLE_PERMISSIONS`.

### 4.3 Field-level restrictions

Some fields are masked by role, even within a permitted route:

- NIN: masked for `teller` and `loan_officer` (visible to `manager`,
  `accountant`, `tenant_admin`).
- ID scans: visible to `manager`, `accountant` only.
- Bank account details: visible to `accountant` and above.

Implementation: the service layer returns masked values for
unauthorized roles; the template renders what it is given.

### 4.4 Feature-level restrictions

Some routes are gated by a feature flag in addition to (or instead
of) a permission:

    @bp.route("/api/keys")
    @login_required
    @require_permission("apikeys.read")
    @require_feature("api_access")
    def list_keys():
        ...

`@require_feature` aborts 404 when the flag is off — a feature that
is not enabled does not exist for the tenant. Returning 403 would
leak the feature's existence. See `docs/08_security.md` (this file)
and `app/core/security/features.py`.

The order of decorators matters:

1. `@login_required` — authenticates the request.
2. `@require_permission` — authorizes the user's role.
3. `@require_feature` — gates on tenant feature availability.

### 4.5 Maker-checker

Two-person integrity, implemented in two distinct patterns depending on
the operation:

**Pattern A — credential re-entry (savings withdrawals, share redemptions).**
Owned by `app/tenants/savings/services/maker_checker_service.py`
(ADR-0025). No separate approval row is created.

- Threshold: per tenant, default **UGX 500,000** (`DEFAULT_THRESHOLD`).
  A withdrawal or redemption at or above the threshold requires a
  second person's credentials at the point of transaction.
- The approver must be a different user, active, in the same tenant,
  and hold `transactions.approve`.
- Refusal codes (ADR-0025 §D5–§D7): `approval_required`,
  `approval_invalid_credentials`, `self_approval_refused`,
  `approver_lacks_permission`.
- The approval is recorded on the transaction row itself
  (`approved_by_user_id`, `approval_reason` on `savings_transactions`;
  `overridden_by_user_id`, `override_reason` on `share_transactions`).

**Pattern B — review queue (manual journal adjustments).**
Owned by `app/tenants/journal_adjustments/services/adjustment_service.py`
(ADR-0043). The adjustment is *staged*, then approved in a separate
step.

- State machine: `draft → pending_approval → posted | rejected`,
  and `posted → voided`.
- `approve` and `reject` are the only transitions that move an
  adjustment out of `pending_approval`.
- Approver is recorded on `journal_adjustments.approved_by_user_id`;
  the resulting `journal_entries.id` lands in
  `journal_adjustments.journal_entry_id`.
- **Self-approval is refused per-row**, not per-role: the preparer
  cannot approve their own adjustment even if they hold
  `journal.adjustment.approve`. The `manager` role holds both
  `journal.adjustment.prepare` and `journal.adjustment.approve`, so
  the invariant lives in the service, not in RBAC.
- The four refusal codes from Pattern A do not apply; the state
  machine enforces order, and the service returns
  `JournalAdjustmentError` with codes such as `self_approval`,
  `invalid_transition`, `not_balanced`.

**What stays the same across both patterns.** No single user moves value
alone, the approver's identity is audited on the transaction or the
review row, and a refusal is returned rather than silently dropped.

### 4.6 Impersonation

Platform staff can view a tenant as if logged in as a tenant admin,
for support purposes.

Rules:

- Requires an explicit reason and tenant-admin consent (the tenant
  must have `support_access_enabled = true` in `tenant_configs`).
- Starts a distinct session (cookie value changes).
- Every request during impersonation is logged with
  `impersonated_by = <admin_id>` on the session and in the audit log
  via the `_impersonation` key in `new_value`.
- The UI shows a persistent yellow banner.
- Impersonation cannot be used to change roles or grant permissions.
- Terminates on logout, on idle timeout (30 minutes), or when the
  admin clicks "exit".
- Admin cannot toggle `support_access_enabled` for their own
  impersonation; that is a tenant action, audited as such.

Phase 1 Part 4 delivered this. See ADR-0017 section D5.

---

## 5. Multi-tenancy

Fully covered in `docs/07_multi_tenancy.md`. Summary:

- **Layer 1:** SQLAlchemy filter injects `WHERE tenant_id = :current`
  on every SELECT touching a `TenantMixin` model.
- **Layer 2:** Postgres Row-Level Security policies force the same
  filter at the DB.
- **Session context:** `SET LOCAL app.current_tenant = <int>` per
  transaction (ADR-0012). Applied by the `before_cursor_execute`
  listener on `Engine`, plus a `PoolEvents.checkout` listener that
  resets session variables on every connection retrieved from the
  pool.
- **Platform-admin context:** `SET LOCAL app.is_platform_admin = 'true'`
  grants cross-tenant visibility for platform staff (ADR-0018).
- **System catalogues** (`roles`, `plans`, `tenants`) are exempt from
  RLS with an ADR explaining why (ADR-0011, ADR-0013).
- **Test fixtures** reapply RLS on the test DB so that security tests
  run for real.

The two-layer design means a bug in either layer alone cannot leak
data.

---

## 6. Data protection

### 6.1 Classification

| Class | Examples | Handling |
|---|---|---|
| **Secret** | Password hashes, TOTP secrets, encryption keys, provider credentials | Encrypted at rest by KMS/Vault; never logged; never in URLs; never in audit bodies |
| **PII** | NIN, phone, photo, address, next of kin | Encrypted at rest (pgcrypto); never logged; never in URLs |
| **Financial** | Balances, transactions, loan history | Standard DB protection; audit-logged on write |
| **Operational** | Timestamps, IPs, session metadata | Standard DB protection; retention limited |

Classification is enforced in `app/core/security/audit.py` (the
`SKIP_FIELDS` set) and reviewed at every PR touching models.

### 6.2 At rest

- Disk: EBS/RDS volumes encrypted with KMS keys.
- Database backups: encrypted with KMS before upload to S3.
- Sensitive columns: pgcrypto (`nin_enc`, `phone_enc`, ...).
- Blind index: HMAC-SHA256 with per-tenant key, for lookups without
  decrypting.

### 6.3 In transit

- External: TLS 1.3 only. HSTS preload. Certificate managed by
  Cloudflare or ACM.
- Internal: TLS between app pods and Postgres (RDS requires
  `sslmode=require`). Redis and S3 traffic stays inside the VPC (VPC
  endpoint for S3).

### 6.4 Key management

| Key | Where | Rotation |
|---|---|---|
| `SECRET_KEY` (Flask session signing) | Vault / AWS SM | Quarterly |
| `JWT_SECRET_KEY` | Vault / AWS SM | Quarterly |
| `ENCRYPTION_KEY` (pgcrypto master) | Vault / AWS SM | Annually, with dual-key window |
| Per-tenant blind index key | Derived: `HMAC(master, tenant_id)` | Follows master |
| Provider credentials (MoMo, Airtel, SMS) | Vault / AWS SM | On provider guidance |
| DB role password | Vault / AWS SM | Quarterly |
| KMS keys | AWS KMS | Annual |

Keys are never in git, never in `.env` in production, and never in
backups.

### 6.5 Retention

| Data | Retention |
|---|---|
| Member share & savings accounts | 10 years min. -- S.I. 51/2020 Reg 33(1) |
| GL, transactions, loan postings | 7 years -- internal policy |
| Audit log | 5 years |
| Member PII | Until member exits + 90 days, then purged |
| Session data | Until expiry (30 days max) |
| SMS logs | 2 years |
| Email logs | 1 year |
| Backups | 35 days PITR, 12 months monthly fulls, 7 years annual archives |

Retention jobs run nightly. Per-type minimums are hard floors: the member-account row is 10 years because S.I. 51/2020 Reg 33(1) requires it, not because it was chosen. Where two rules apply to the same data class, the maximum applies.

Retention purges are implemented per ADR-0054 (`retention_service.py`,
`retention_tasks.py`). Three purge classes: `user_sessions` (expires_at
+ 30d), `sms_delivery_log` + `sms_outbox` (created_at + 730d),
`member_pii_escrow` (retain_until + 30d). Floor classes (member accounts
10y, GL 7y, audit log 5y) are not purged — obligations to preserve.

### 6.6 Data subject rights (DPA 2019)

- Consent log records what a member consented to and when.
- DSR endpoints (Phase 9) allow a member to access, correct, or
  delete their data.
- Export: full tenant export (JSON, Excel, PDF) available on demand
  and on tenant exit.
- Erasure: on member exit, PII is purged; ledger rows are retained
  (legal obligation) but pseudonymized where possible.

---

## 7. Application hardening

### 7.1 HTTP security headers

Set by `app/core/security/headers.py` on every response:

| Header | Value |
|---|---|
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains; preload` |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Permissions-Policy` | `geolocation=(), microphone=(), camera=()` |
| `Content-Security-Policy` | strict, `default-src 'self'`, no inline scripts |
| `Cross-Origin-Opener-Policy` | `same-origin` |
| `Cross-Origin-Embedder-Policy` | `require-corp` |
| `Server` | removed |

### 7.2 CSRF

- Every state-changing form has a CSRF token (Flask-WTF).
- Tokens are per-session, verified server-side.
- The API uses JWT auth, which is not CSRF-susceptible if the token
  is in the `Authorization` header (as intended).

### 7.3 XSS

- Jinja2 autoescape is on.
- CSP disallows inline scripts.
- Any `| safe` filter in a template requires a code review comment.
- User-generated content that must be rendered as HTML is sanitized
  via `bleach` (Phase 8).

### 7.4 SQL injection

- All queries are SQLAlchemy parameterized queries.
- The single exception is `SET LOCAL app.current_tenant = {int(id)}`
  (ADR-0012), where `int()` guarantees safety.
- Raw `text()` calls in code are reviewed by security-conscious
  reviewers.

### 7.5 File uploads

- Allowed MIME types: `image/jpeg`, `image/png`, `application/pdf`.
- Maximum size: 5 MB.
- Files are re-encoded and stripped of metadata before storing in S3.
- Stored with a server-generated key, never the client filename.
- Served via time-limited presigned URLs (default 10 minutes).
- S3 bucket has no public access.

### 7.6 Rate limiting

Implemented via `Flask-Limiter` with Redis storage. The limiter is
`False` in `TestConfig` (`RATELIMIT_ENABLED = False`) so the test
suite is not blocked.

| Endpoint | Limit |
|---|---|
| `/auth/login` | 10/min/IP |
| `/auth/2fa` | 10/min/session |
| `/auth/forgot-password` | 5/min/IP |
| `/platform/tenants/signup` | 5/min/IP |
| `/api/v1/*` | 200/min/token |
| `/payments/momo/callback` | 100/min (provider-side flood protection) |
| Global default | 1000/hour/tenant |

Exceeded limits return 429 with `Retry-After`.

### 7.7 Input validation

- Every form uses Flask-WTF with explicit validators.
- API payloads validated against schemas (`marshmallow` or
  `pydantic` — decision in Phase 8).
- Reject-by-default on unknown fields.
- Reject unknown MIME types on uploads.

### 7.8 Dependency hygiene

- `pip-audit` in CI; fails on HIGH/CRITICAL.
- Dependabot opens PRs weekly for dependency bumps.
- `Trivy` scans the built container image; fails on HIGH/CRITICAL.
- `bandit` runs on every PR.
- `gitleaks` pre-commit hook blocks secret commits.

### 7.9 Containers

- Base image: `python:3.13-slim`.
- Non-root user.
- Read-only filesystem except for `/tmp` and mounted volumes.
- No shell in the runtime image (distroless variant planned Phase 9).
- Container scanning in CI.

---

### 7.10 Image signing and SBOM verification

Every release image is signed by the release workflow (release.yml)
using cosign keyless signing (GitHub Actions OIDC); the corresponding
SBOM is attested and bound to the image digest (ADR-0056).

Before deploying any image to staging or production, verify its
signature:

~~~bash
cosign verify --certificate-identity-regexp '^https://github\.com/oyomthorm/sacco-mis/\.github/workflows/release\.yml@refs/tags/v.*$' --certificate-oidc-issuer https://token.actions.githubusercontent.com ghcr.io/oyomthorm/sacco-mis:TAG
~~~

A valid verification returns a JSON payload containing the certificate
identity and transparency-log entry. Absence of output, or an error,
means the image is not signed by this workflow - do not deploy.

To verify the SBOM attestation (proves what is inside the image):

~~~bash
cosign verify-attestation --type cyclonedx --certificate-identity-regexp '^https://github\.com/oyomthorm/sacco-mis/\.github/workflows/release\.yml@refs/tags/v.*$' --certificate-oidc-issuer https://token.actions.githubusercontent.com ghcr.io/oyomthorm/sacco-mis:TAG
~~~

A valid attestation returns a JSON payload whose payload field
contains the CycloneDX SBOM. The same SBOM is also committed at
sbom/TAG.cdx.json and attached to the GitHub Release page.
## 8. Audit logging

### 8.1 What gets logged

Every INSERT, UPDATE, and DELETE on these tables:

    tenants, members, next_of_kin, beneficiaries,
    member_documents,
    users, roles, user_sessions, password_resets,
    recovery_codes,
    gl_accounts, journal_entries, journal_lines,
    savings_products, savings_product_rates,
    savings_accounts, savings_transactions,
    share_products, share_accounts, share_transactions,
    dividend_declarations, dividend_allocations,
    cash_sessions, cash_movements,
    loans, loan_schedules, loan_repayments,
    payments, payment_callbacks,
    groups_cycles, groups_meetings, groups_shareouts,
    consent_log, tenant_configs,
    tenant_signups,
    invoices, invoice_lines,
    impersonation_sessions

Configured in `app/core/security/audit.py: AUDITED_TABLES`.

### 8.2 What gets captured

For every audited event:

- `tenant_id`, `user_id` (if any), `ip_address`, `user_agent`,
  `request_id`
- `action` (`insert` / `update` / `delete`)
- `entity` and `entity_id`
- `old_value` (JSON) and `new_value` (JSON)
- `prev_hash` and `row_hash` (SHA-256)

### 8.3 Hash chain

Each row's hash covers the previous row's hash. Any modification to
a past row invalidates every subsequent hash. The chain is **global**,
not per-tenant: rows from different tenants are interleaved in `id`
order, and each row links to the row that immediately precedes it in
the global sequence.

A single SELECT over the chain detects tampering. Two verifiers exist:

- **Tenant-scoped** (`AuditService.verify_chain`,
  `app/tenants/audit/services/audit_service.py`): walks the current
  tenant's rows and reports breaks within contiguous runs. Exposed at
  `GET /audit/verify`; gated by the `audit.verify` permission.

- **Full-chain** (`verify_global_chain`,
  `app/tenants/audit/services/audit_verifier.py`): walks the entire
  global chain, verifies every adjacent link, and reports any
  ID-sequence gap. Runs daily at 02:00 via
  `app.tasks.audit_verifier.verify_audit_chain` on the `batch` queue
  (schedule configured in `app/extensions.py`). On a detected break,
  logs at ERROR; external alerting is deferred to the
  anomaly-detection deliverable.

### 8.4 Impersonation context

Every write during an impersonation session carries an extra key in
`new_value`:

    "_impersonation": {
      "impersonated_by": <platform_admin user id>,
      "session_id": <impersonation_sessions.id>,
      "reason": "<str>"
    }

The `_impersonation` key is not part of the hash chain; the context
is auditable via the `impersonation_sessions` audit row itself. See
ADR-0017 section D5.

### 8.5 What never goes in the audit body

Configured in `SKIP_FIELDS`:

- `password_hash`
- `totp_secret`
- `nin_enc`, `phone_enc` (ciphertext only, and only in a form safe
  for logs — the plaintext never appears)

Other PII is written as raw ciphertext or a redacted token.

### 8.6 Retention

- 5 years, partitioned by month from Phase 5.
- Writes are synchronous with the transaction: no lost audit even
  if the request fails after commit.

---

## 9. Monitoring, alerting, response

### 9.1 Metrics

- HTTP: request rate, latency (p50/p95/p99), error rate per route.
- DB: connection count, query latency, replication lag.
- Auth: login success/failure rate, locked accounts, 2FA failures.
- Business: transactions/min, PAR, active tenants.
- Queue: Celery queue depth, task latency, failed tasks.

### 9.2 Alerts

| Trigger | Severity | Channel |
|---|---|---|
| Login failure spike (5x baseline) | P2 | Slack |
| New country login for admin | P2 | Email and Slack |
| Cross-tenant read anomaly | P1 | PagerDuty |
| DB replication lag > 30s | P2 | Slack |
| Celery failed tasks > 10/min | P2 | Slack |
| HTTP 5xx rate > 1% for 5 min | P1 | PagerDuty |
| Disk > 80% | P2 | Slack |
| Backup failure | P1 | PagerDuty |

### 9.3 Log management

- Structured JSON, one line per event.
- `request_id` correlation across web, worker, and DB.
- Loki retention: 30 days hot, 12 months cold.
- PII is redacted before shipping to logs.

### 9.4 Incident response

- Severity matrix: P1 (customer-impacting, security), P2 (degraded,
  no data loss), P3 (minor).
- P1 process: page on-call, war room, 2-hour update cadence.
- Postmortem: within 5 business days, blameless, published to
  tenants if it involved their data.

### 9.5 Breach response

Per DPA 2019:

- Contain (revoke keys, rotate secrets, disable compromised accounts).
- Assess (scope, data classes affected, number of subjects).
- Notify the PDPO within 72 hours if there is a risk to data subjects.
- Notify affected tenants in the same window.
- Publish a postmortem within 30 days.

Runbook: `docs/14_runbook.md` (Phase 9 extends it).

---

## 10. Compliance mapping

| Requirement | Control | Where |
|---|---|---|
| DPA 2019 — lawful basis | Consent log | Phase 8 (ADR-0050) -- done |
| DPA 2019 — data minimization | Classification and redaction | section 6.1 |
| DPA 2019 — security of processing | Encryption, RLS, audit | sections 5, 6 |
| DPA 2019 — breach notification | 72-hour runbook | section 9.5 |
| DPA 2019 — DSR | Endpoints and export | Phase 9.2a (in progress) |
| DPA 2019 — sub-processor disclosure | Published register | `docs/33_subprocessors.md` (Phase 9.2a, `c5e1989`) |
| UMRA — regulatory returns | Auto-generated reports (Forms 1-7 + Return 8) | Phase 9.1 -- done (Returns 9/10 deferred per ADR-0046) |
| UMRA — capital adequacy | Provisioning and balance sheet | Phases 4 and 5 |
| IFRS 9 — ECL staging | Provisioning engine | Phase 4 |
| AML/CFT — monitoring | Transaction anomaly rules | Phase 9.2a -- done (ADR-0052) |
| AML/CFT — SAR | Report generator | Phase 9.2a -- SAR-tag + export stub (ADR-0052 D10); FIA form format deferred |
| PCI-DSS | Not applicable (no card data) | n/a |

---

## 11. Deliberate exclusions

Things we are not doing at MVP, with reasons:

| Excluded | Why |
|---|---|
| Hardware Security Module (HSM) | Cost; Vault/KMS is sufficient at this scale |
| Customer-managed keys (BYOK) | No requirement yet |
| Federated identity (SSO, OIDC) | Not needed for SACCO staff |
| IP allowlisting | Rural branches have dynamic IPs |
| WAF rules beyond Cloudflare defaults | Phase 11 |
| Field-level access logging | Standard audit is sufficient for now |
| End-to-end encryption for member data | Members use app functionality that requires plaintext at the server |

These will be revisited if a tenant or regulator requests them.

---

## 12. Security checklist

Reviewers should be able to check off these items for every PR
touching security-relevant code:

- [ ] No new secrets in code or config
- [ ] No PII in logs or URLs
- [ ] Every new tenant-scoped table has RLS (or an ADR justifying the exception)
- [ ] Every new route has an explicit `@require_permission`
- [ ] Every new form has CSRF protection
- [ ] Every raw SQL uses parameterized queries (or `int()` for `SET LOCAL`)
- [ ] Every new external integration uses HTTPS with signature verification
- [ ] Every new column is classified (secret, PII, financial, operational)
- [ ] No new dependency without a `pip-audit` pass
- [ ] `bandit` and `gitleaks` clean
- [ ] When deploying, image signature verified per 7.10
- [ ] Tests cover the security-relevant behavior

---

## 13. References

- `SECURITY.md` — disclosure policy
- `docs/07_multi_tenancy.md` — tenant isolation
- `docs/13_threat_model.md` — full STRIDE (Phase 9)
- `docs/14_runbook.md` — operational procedures
- ADR-0002 — Multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto and blind index for field-level encryption
- ADR-0007 — Argon2id for password hashing
- ADR-0008 — Server-side sessions in Redis
- ADR-0011 — `roles` is not RLS-protected
- ADR-0012 — `SET LOCAL` via interpolated integer
- ADR-0017 — Platform admin role split and impersonation
- ADR-0018 — Platform admin RLS context
- OWASP ASVS L2, OWASP Top 10
- Uganda *Data Protection and Privacy Act, 2019*
- Uganda *Tier 4 Microfinance Institutions and Money Lenders Act, 2016*
- IFRS 9
