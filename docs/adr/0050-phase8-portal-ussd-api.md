# ADR-0050: Phase 8 - Member Portal, USSD, and API

- **Status:** Accepted (implemented Phase 8, tagged v0.17.0-phase8)
**Date:** 2026-10-24  
**Related:** ADR-0008 (session auth), ADR-0013 (RLS), ADR-0049 (SMS), app/api/v1/README.md

## 1. Context

Phase 8 delivers five linked capabilities per docs/21_development_phases.md:

- Member portal with OTP-based login
- Online loan application
- REST API v1 implementation
- USSD gateway
- PWA with offline queue

**Payments are NOT in Phase 8.** The roadmap summary table historically said
"Payments + member portal + USSD + API"; fixed 2026-10-24. MoMo/Airtel move
to roadmap v1.1 (post-GA). Section 8 restates this.

The API contract is already specified in app/api/v1/README.md (10KB). This ADR
does not redesign it; it decides how Phase 8 implements against it, and how
member auth (the README does not cover in detail) fits in.

### 1.1 Sequencing

Phase 8 is delivered in five sub-phases, ordered by dependency:

1. OTP + portal foundation (unblocks 2, 3, 4)
2. Online loan application
3. API v1 (builds on 1)
4. USSD gateway (thin adapter over 3)
5. PWA offline queue (needs stable 1 + 3)
## 2. Authentication

Phase 8 introduces two auth primitives. They are separate on purpose.

### 2.1 Member OTP (portal + member API)

Members authenticate via member number + OTP to `Member.phone_enc`.
No `User` row, no password, no `User` -> `Member` link. Session is
bound to `member_id` directly.

**New table `member_otp`** mirrors `PasswordReset` (identity/models.py:117):

    id            BigInteger PK
    tenant_id     BigInteger FK tenants.id (RLS strict)
    member_id     BigInteger FK members.id
    code_hash     String(128)   # bcrypt of 6-digit code
    attempts      Integer default 0
    consumed_at   DateTime nullable
    expires_at    DateTime not null
    created_at    DateTime

**Lifecycle.** POST member_no -> lookup Member, generate 6-digit code,
store bcrypt hash, send via SMS, return 200 always (no member-exists
oracle). POST code -> verify against unexpired unconsumed row, increment
attempts on mismatch, consume on match. Rate limit: 3 sends/member/hour,
5 verify attempts/row.

**Session.** Flask cookie, HttpOnly, Secure (dev: off), 4-hour TTL,
signed with existing SECRET_KEY. Contains `member_id`, `tenant_id`.
Parallel to `current_user` via new `current_member` contextvar.
### 2.2 Staff API JWT (per app/api/v1/README.md)

Staff API auth follows the README as written: Flask-JWT-Extended,
username + password at `POST /api/v1/auth/login`, access token 15-min
HS256 with claims `sub`/`tenant_id`/`role`/`jti`/`ver`, refresh token
30-day single-use rotation, `jti` blocklist in Redis, `token_version`
on `User` for global revocation.

Permissions use the same strings as the web UI (`has_permission`), no
separate scope system.

### 2.3 Member API tokens

Members get an API token by exchanging their OTP session for a JWT:
`POST /api/v1/auth/member/token` with the session cookie. Returns the
same token shape as staff, but claims `sub = member:<id>` and
`role = "member"`. `has_permission` already returns true for
`self.read` on role `member` (rbac.py:133).

This lets USSD and mobile clients use the API uniformly, without the
aggregator needing cookies.

### 2.4 SMS delivery for OTP

OTP uses the existing SMS pipeline (ADR-0049). Two required additions:

1. **`critical=True` parameter** on `SmsService.enqueue()`. Current
   opt-out bypass keys on `CRITICAL_EVENTS` frozenset (sms_service.py:45);
   OTP is not a member-rights disclosure, so adding `member_otp` there
   would semantically pollute the set. Explicit param is cleaner.
2. **New template** `member_otp.txt` under `notifications/templates/sms/`,
   rendering `{{ code }}` and `{{ expires_minutes }}`.

Cost discipline: OTP is per-login, not per-event. The 3 sends/member/hour
limit caps worst-case cost at ~3 * active members * hour on the tenant's
SMS quota.

### 2.5 Phone plaintext access

OTP needs `Member.phone_enc` decrypted. `_decrypt_value` exists in
`member_service.py:79` but is module-private and already called from
`beneficiary_service.py` (existing private-function leak).

Phase 8 adds a public method `MemberService.get_phone(member) -> str`
that wraps `_decrypt_value`. No refactor of the existing leak - that is
logged as post-GA cleanup (see §8).
## 3. Member Portal

### 3.1 Pages

Server-rendered Jinja, blueprint `/portal/`. Existing patterns,
existing templates where possible.

| Route | Purpose | Read/Write |
|---|---|---|
| GET /portal/login | Member number entry | - |
| POST /portal/login | Send OTP | write |
| GET /portal/verify | Code entry | - |
| POST /portal/verify | Establish session | write |
| POST /portal/logout | Clear session | write |
| GET /portal/ | Dashboard: balances, next meeting | read |
| GET /portal/savings | Statements (reuse passbook service) | read |
| GET /portal/shares | Share register (reuse share_statement) | read |
| GET /portal/loans | Loan list + status | read |
| GET /portal/loans/{id} | Loan detail + schedule | read |
| GET /portal/loans/new | Application form | - |
| POST /portal/loans/new | Submit application | write |
| GET /portal/profile | Profile + next of kin | read |
| GET /portal/nok | NOK view (read-only v1) | read |

### 3.2 Online loan application

Reuses `application_service.create()` and `loan_product_service`.
Restrictions vs. staff form:

- Product dropdown limited to products the member is eligible for
  (active product, member savings >= min_amount / max_savings_multiple).
- Guarantors nominated by member (member_no entry). Not by staff.
- Self-approval guard unaffected: member is not an approver.

### 3.3 Guarantor SMS consent

The one new external surface. When a portal-submitted application lists
guarantors:

1. Create `LoanGuarantor` rows with status `proposed`.
2. Send SMS to each guarantor with a one-time consent URL.
3. URL hits `GET /portal/guarantor/{token}` -> renders accept/decline.
4. `POST` records decision, transitions guarantor status.
5. Token shape: signed `member_otp`-style row, 7-day TTL.

Uses existing `guarantor_service.add/accept/decline`. The only new
code is the SMS template + one-time URL + consent controller.
## 4. REST API v1

Implement `app/api/v1/README.md` as written. No redesign.

### 4.1 Endpoint scope

The 9 route files under `app/api/v1/routes/` define the surface. Phase 8
implements these modules:

| File | Status |
|---|---|
| auth.py | login, refresh, member token exchange |
| members.py | list, detail, lookup by member_no |
| savings.py | accounts, transactions, passbook |
| shares.py | accounts, transactions, register |
| loans.py | applications, accounts, schedule, repay |
| group.py | meetings, attendance, entries, loans (VSLA) |
| reports.py | trial balance, balance sheet, income statement |
| tenants.py | tenant info (read-only for tenant users) |
| payments.py | stub only - post-GA (roadmap v1.1) |

**`tenants.py` scope.** Only tenant-scoped reads (feature flags,
plan info). Platform-admin endpoints on `/platform/api/*` are out of
scope for Phase 8.

### 4.2 OpenAPI spec

`openapi.yaml` (currently 0 bytes) becomes the source of truth. Written
by hand at first (not auto-generated from Flask) so it can be reviewed
and shared with external consumers before code exists. Flask routes
implement against the spec, not the reverse.

CI check: `flask api openapi-validate` subcommand compares spec to
registered routes and fails on drift.

### 4.3 Middleware

`app/api/v1/middleware/` files (currently 0-byte stubs) implement:

- `tenant.py` - resolve_tenant + `SET LOCAL app.current_tenant` (RLS)
- `pagination.py` - cursor-based per README (§pagination section)
- `idempotency.py` - `Idempotency-Key` header support for POSTs

## 5. USSD gateway

Thin adapter over the API. Not a parallel system.

### 5.1 Aggregator

Africa's Talking Uganda. Contract is a business gate (2-4 weeks setup);
code can be built + mocked before the contract lands.

### 5.2 Protocol

AT posts to `POST /ussd/handler` with form fields `sessionId`,
`phoneNumber`, `text` (user inputs joined by `*`), and `serviceCode`.
Response is plain text: `CON <message>` to continue, `END <message>` to
terminate. Stateless - AT replays the full input chain each request.

### 5.3 Flow

1. Resolve member by phone (blind-index lookup on `phone_hash`).
2. Exchange for a short-lived internal token (bypass OTP - the phone
   itself is the authenticator).
3. Call internal API helpers directly (not HTTP - same process).
4. Format menu response.

### 5.4 Menu tree (v1)

- 1. Balance -> savings sum + shares
- 2. Mini-statement -> last 3 savings transactions
- 3. Loan status -> active loan + outstanding + next due date
- 4. Apply for loan -> end with "Visit branch or use member portal"

Loan application is NOT fully online via USSD. Reason: multi-screen
form (product, amount, term, guarantors) exceeds practical USSD UX.
USSD is read-heavy + single-write (opt-out) only.

### 5.5 Exit criterion

"USSD round-trip in under 3 seconds." Measured server-side (request
received to response emitted). AT's network latency is outside our
control but typically <500ms within Uganda. Server target: <500ms.
## 6. PWA offline queue

The highest-risk sub-phase. No JS tooling today (no package.json,
webpack, vite). Introduced as vanilla JS + Service Worker APIs.

### 6.1 Scope

PWA wraps the member portal. Installable on Android Chrome (target
platform for feature-phone-adjacent users). Installable on iOS Safari
with limitations (no background sync - degraded to online-only).

### 6.2 What queues

**Loan applications only.** Profile edits, NOK edits, and any other
write require online. Rationale: single highest-value offline write;
multi-write queuing creates conflict surface that is out of scope for
v1. Documented in §8.

### 6.3 Storage

- `manifest.json` at `/portal/manifest.json` - installable criteria
  (name, start_url, icons, theme_color, display=standalone).
- Service Worker at `/portal/sw.js` - cache shell assets, network-first
  for data, offline fallback shell page.
- IndexedDB `portal-queue` - queued writes with `idempotency_key`,
  `payload`, `created_at`, `attempts`, `last_error`.

### 6.4 Sync protocol

- On `online` event OR page load while online: drain queue oldest-first.
- Each write carries an `Idempotency-Key` header (server-side supported
  by `middleware/idempotency.py`).
- Server returns 201 (created) or 409 (duplicate key -> treat as
  success, fetch canonical response).
- On success: remove from queue, update UI to "submitted".
- On 4xx (validation error): keep in queue, mark with error, prompt
  member to edit or discard.
- On 5xx/network: keep, retry with exponential backoff (max 3 retries,
  then mark "sync failed - retry manually").

### 6.5 Conflict resolution

**None in v1.** If the queued write refers to a resource that changed
server-side (e.g. product deactivated while member was offline), the
server's validation error surfaces in the queue as a 4xx. Member edits
or discards. No automatic merge, no prompt-to-review dialog.

### 6.6 Testing

- Service worker cannot be exercised in pytest. Manual test matrix in
  `docs/14_runbook.md` (new section "PWA offline testing").
- Backend idempotency tested via HTTP (`test_api_idempotency.py`).

## 7. Exit criteria

Restated from roadmap §1013-1017, with Phase 8 additions:

| Criterion | Measurement |
|---|---|
| USSD round-trip < 3s | Server-side `<500ms` target; aggregator latency excluded |
| API covered by integration tests | Every endpoint in §4.1 has `test_api_*.py` |
| Member can apply for loan online | `test_portal_loan_application.py` end-to-end |
| PWA installs on phone | Manual matrix in runbook |
| PWA queues writes offline | Manual matrix in runbook |
| **OTP rate limit enforced** | `test_portal_otp.py` (new) |
| **OpenAPI spec validates** | `flask api openapi-validate` in CI |
## 8. Out of scope

Explicitly excluded from Phase 8, with rationale:

- **Payments (MoMo, Airtel).** Roadmap v1.1 post-GA. `routes/payments.py`
  stays a stub.
- **User row per member, User -> Member link.** OTP-login binds session
  to `member_id`; no `User` needed for portal. Reconsidered only if a
  future feature requires unified staff/member identity.
- **Lender edition support.** `docs/27_lender_edition_note.md` remains
  informational. Phase 8 is sacco/group only.
- **NIRA live verification.** Roadmap v1.2. NIN validation stays local
  (existing `verify_nin`). Phase 8 does not call NIRA.
- **Conflict resolution UI for PWA queue.** §6.5. Only idempotency +
  optimistic UI in v1. Auto-merge / prompt-to-review deferred post-GA.
- **Profile / NOK editing from portal.** Read-only v1. Editing requires
  staff verification (KYC rules); deferred to a later portal iteration.
- **Refactor of `_encrypt_value` / `_decrypt_value` out of
  `member_service.py`.** §2.5. New `MemberService.get_phone()` wrapper
  is added; existing private-function leak remains (documented, not fixed).
- **JS build pipeline.** §6. Vanilla JS + SW APIs. No webpack/vite.

## 9. Open questions

For review to resolve before implementation starts:

1. **USSD aggregator contract.** Africa's Talking in Uganda - who owns
   the commercial relationship? Contract needed 2-4 weeks before Phase 8.4
   can deploy. Code can proceed against a mock.
2. **SMS cost ownership.** OTP is per-login, not per-event. Does the
   tenant's SMS quota absorb it, or is it billed separately? Affects
   whether the 3-sends/hour limit is right.
3. **"Lost phone" support fallback.** Member loses the phone with the
   verified number -> cannot OTP -> cannot login. Options: call the
   branch (manual reset by staff), or a backup channel (email? - most
   members have none). Decision needed before 8.1 ships.
4. **PWA icons.** Who supplies the app icon (SACCO-branded or
   platform-branded)? Affects `manifest.json` content and store listing
   if we ever go native.
5. **OpenAPI spec review.** Who reviews the hand-written `openapi.yaml`
   before code implements against it? External consumers see this spec
   first.

## 10. Implementation status

Tracked across commits during Phase 8 delivery:

- [x] 8.1 OTP + portal foundation (2026-10-25)
- [x] 8.2 Online loan application (8.2.1 + 8.2.2 + 8.2.3 shipped 2026-10-25)
- [ ] 8.3 REST API v1
- [ ] 8.4 USSD gateway
- [ ] 8.5 PWA offline queue
- [ ] 8.6 Integration polish (SMS events, exit criteria)

**Status: In progress.** Ten revisions (R1-R10) landed ahead of
their respective code. Sub-phases 8.1, 8.2.1, 8.2.2, and the
R6 JSON bridge complete 2026-10-25. 8.3-8.6 pending.

## Revision R1 - 2026-10-24 - Pre-flight drift corrections

Pre-flight against shipped code (HEAD 1b38038) confirmed the ADR's claims
in most places. Three corrections are normative; body sections stand
except where amended.

### R1.1 — §2.1 PasswordReset path

Body says: "mirrors `PasswordReset` (identity/models.py:117)".
Actual: `PasswordReset` is at `app/tenants/identity/models.py:117`.
Line number is correct; the path is missing the `app/tenants/` prefix.
Fields `code_hash`, `attempts`, `consumed_at`, `expires_at` are all
present on the class, so the mirror shape is well-formed.
**Correction:** reference `app/tenants/identity/models.py:117`.

### R1.2 — §2.1 `current_user` terminology and portal gate (design-bearing)

Body says: "Parallel to `current_user` via new `current_member` contextvar."
Actual: `current_user` is Flask-Login's `LocalProxy` (25 import sites;
canonical definition at `app/core/security/rbac.py:32`). It is not a
contextvar and cannot be paralleled by one.

Two corrections implied:

1. `current_member` is a **new `contextvars.ContextVar`**, not "parallel to"
   Flask-Login. It shares only the Flask session cookie with staff auth —
   nothing else. Wording should read "separate from `current_user`" not
   "parallel to".
2. Flask-Login's `@login_required` does **not** gate `/portal/*` because it
   checks `current_user`, which will be `None` for OTP sessions. Phase 8.1
   adds a `portal_login_required` decorator that checks `current_member`
   and redirects to `/portal/login`. `before_request` on the portal
   blueprint is the standard place to populate `current_member`.

Implementation follows this reading unless revised.

### R1.3 — §3.2 product service path

Body says: "Reuses `application_service.create()` and `loan_product_service`."
Actual: `app/tenants/loans/services/application_service.py` exists and
defines `create` (confirmed). No `loan_product_service.py` exists. The
product service is `app/tenants/loans/services/product_service.py`.
**Correction:** reference `product_service`.

### Pre-flight facts confirmed (no correction)

- All 9 `app/api/v1/routes/*.py` stubs and 3 `middleware/*.py` stubs exist
  at 0 bytes. `openapi.yaml` 0 bytes. Matches §4.1/§4.3.
- `flask-jwt-extended` imported (`app/extensions.py`) — no new dependency
  for 8.3.
- `app/tenants/notifications/templates/sms/` has 4 files (Phase 7);
  `member_otp.txt` genuinely new (§2.4).
- `CRITICAL_EVENTS = frozenset({` at
  `app/tenants/notifications/services/sms_service.py:45`. §2.4's
  `critical=True` addition is correctly framed as new work.
- No `/ussd/handler` route, no `portal` blueprint — net-new (§5).
- `Member.phone_enc`/`phone_hash`, `User.token_version`,
  `LoanGuarantor.status` all present.
- `verify_nin`, `has_permission`, `guarantor_service.add/accept/decline`
  all present.
- `app/api/v1/README.md` line 73 specifies all five claims
  (`sub`, `tenant\_id`, `role`, `jti`, `ver`). §2.2's "follows the README
  as written" is accurate.
- `app/api/v1/README.md` has `cursor` (line 317) and `paginat` (6 lines);
  §4.3's "cursor-based per README" is accurate.
- Roadmap §1013-1017 quote verified at 1117-line file.
- `rbac.py:133-135` — `"member": ["self.read"]` confirmed; ADR §2.3's
  `self.read` claim is correct.

### Methodology note (for future pre-flights)

Two of the seven initial findings were false positives:

1. **Markdown-escaped identifiers.** README writes `tenant\_id`, not
   `tenant_id`. A literal `tenant_id` grep misses it. Pre-flight regexes
   should search `tenant.?id` or strip backslash-escapes before matching.
2. **Multi-line / case-insensitive claims.** `rbac.py:133` was correct but
   `self.read` is on line 134 inside a list; `paginat`/`cursor` were
   present but my grep was case-sensitive. Line-number checks should
   verify a small window, not a single line; string checks should be
   case-insensitive unless there's reason not to.

Net: 3 real corrections from 7 initial findings.

## Revision R2 - 2026-10-24 - Pre-flight drift, Phase 8.1 step 2

Pre-flight against shipped code found two additional divergences
between ADR-0050 and the repository, surfaced while preparing the OTP
service (step 2). Both corrections are normative.

### R2.1 - Section 2.1 OTP code hash: bcrypt -> Argon2id

Body says: "code_hash String(128) # bcrypt of 6-digit code".

Actual: `app/core/security/passwords.py` (canonical hasher for every
application password) uses **Argon2id** via
`argon2.PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)`.
`hash_password()` / `verify_password()` are the only hash primitives
used app-wide; there is no bcrypt in the codebase.

**Correction:** Section 2.1 line becomes `code_hash String(128) #
Argon2id hash of 6-digit code`. The 128-char column width accommodates
Argon2id (~96 chars) with headroom. `OtpService` calls `hash_password`
/ `verify_password` from `app/core/security/passwords.py` - same
primitives as User passwords.

### R2.2 - Section 2.5 phone plaintext: `reveal_phone` already exists

Body says: "Phase 8 adds a public method `MemberService.get_phone(member)
-> str` that wraps `_decrypt_value`."

Actual: `MemberService.reveal_phone(member: Member) -> str` already
exists at `app/tenants/members/services/member_service.py:281-285`,
doing exactly `_decrypt_value(member.phone_enc, member.tenant_id)`. It
is the public wrapper the ADR proposes to add.

**Correction:** "Phase 8 calls the existing
`MemberService.reveal_phone()`; no new method is added. The existing
`_decrypt_value` module-private leak via `beneficiary_service.py`
remains deferred (unchanged from Section 8)."

### Pre-flight facts confirmed (no correction)

- `SmsService.enqueue` signature: `(member, event_code, context,
  dedupe_key=None, scheduled_for=None, *, adapter=None)`. `critical=True`
  slots in as keyword-only after `adapter`.
- `SmsService.enqueue` enforces template existence, tenant context,
  dedupe, feature-flag, and quota. It does not check opt-out itself.
- Four SMS templates exist under
  `app/tenants/notifications/templates/sms/` (fine_applied,
  loan_approved, meeting_reminder, shareout_computed). All single-line
  Jinja with `{{ var }}`. `member_otp.txt` is genuinely new.
- Flask-Limiter is wired at route level via `@limiter.limit(...)`.
  The business rule "3 sends/member/hour" is enforced at service
  level via `MemberOtp.query` count - no Redis dependency, works for
  USSD too. Route-level rate limits at step 6 add defense-in-depth.
- `PasswordResetService` (`app/tenants/identity/services/password_reset_service.py`)
  is the structural template for `OtpService`: class with classmethods,
  class constants (`TOKEN_BYTES`, `RESET_TTL`), a `hash_token` static
  method, and `request` / `validate` / `consume` methods. `OtpService`
  mirrors that shape.
- No `Member.query.filter_by(member_no=...)` helper exists today;
  `OtpService` adds a module-private `_find_member`.

Net: 2 real corrections from the step-2 pre-flight.

## Revision R3 - 2026-10-24 - Pre-flight drift, Phase 8.1 step 3

Pre-flight before writing the portal blueprint found three
implementation-level details ADR-0050 body did not specify. Recorded
as R3 (matches R1/R2 pattern: revisions land before code).

### R3.1 - Section 2.1 "4-hour TTL" vs. global session lifetime

Body says: "Flask cookie, HttpOnly, Secure (dev: off), 4-hour TTL."

Actual: `PERMANENT_SESSION_LIFETIME = timedelta(hours=8)`
(`app/config.py:112`). Changing the global would affect staff
sessions too.

**Correction:** the 4-hour TTL is enforced by an explicit
`portal_expires_at` timestamp in the Flask session, checked on every
portal request by `context.load_from_session()`. It does not depend
on the cookie's own expiry. When `portal_expires_at` is past, the
portal keys are cleared and the request proceeds as unauthenticated.

### R3.2 - Public-set gate in `app.before_request`

Not an ADR drift, but a codebase integration note. `app/__init__.py`
lines 379-380 abort with 404 any endpoint not in the `public` set
when no tenant is resolved by `resolve_tenant()`.

`/portal/login`, `/portal/verify`, `/portal/logout` must be added to
the `public` set. Protection on `/portal/` (dashboard) is provided by
`@portal_login_required`, not by the public-set gate.

Rationale:
- In production (subdomain routing), `resolve_tenant()` finds the
  tenant before the public-set check; the check is a no-op there.
- In dev (bare `localhost`), the check would 404 before the login
  form renders. Adding to `public` lets the form render; the
  `OtpService.send()` call silently no-ops when no tenant context
  exists, matching the anti-enumeration contract.

### R3.3 - Session model: single cookie, separate keys

Body says: "Session. Flask cookie, HttpOnly, Secure (dev: off),
4-hour TTL, signed with existing SECRET_KEY. Contains `member_id`,
`tenant_id`. Parallel to `current_user` via new `current_member`
contextvar."

Actual approach: single Flask session cookie, separate keys. Portal
session lives under `portal_member_id` and `portal_expires_at` in the
same cookie as staff sessions. No separate cookie is created.

Rationale:
- Flask's session cookie already provides HttpOnly + SameSite=Lax +
  signature; a second cookie adds complexity without security
  benefit.
- Portal and staff sessions are mutually exclusive in normal usage
  (a person is either a member or a staff user). The "one logs out
  the other" concern from R1.2 does not materialize.
- If a future feature requires simultaneous sessions, splitting is a
  small refactor (Flask sessions are per-request dicts, so
  `session["portal_*"]` and `session["_user_id"]` can coexist safely).

`current_member` is a real `ContextVar` populated by the portal's
`before_request` hook (see R1.2). Not a Flask-Login LocalProxy.

Net: 3 implementation details recorded. No new section number;
all additive.

## Revision R4 - 2026-10-25 - Split sub-phase 8.2 across three commits

Body sections 1.1 (Sequencing) and 10 (Implementation status) treat
sub-phase 8.2 "Online loan application" as one unit. Pre-flight
against shipped code shows the full end-to-end flow requires three
distinct pieces that can ship independently:

1. Member creates draft application from portal (8.2.1, this commit)
2. Member adds proposed guarantors by member_no (8.2.2)
3. Guarantor consent via SMS + auto-accept + auto-submit (8.2.3)

Reasoning:
- `application_service.create()` accepts `(member_id, product_id,
  requested_amount, requested_term_months, purpose=None)` and returns
  a draft. Sufficient for a portal create.
- `application_service.submit()` (draft -> submitted) requires the
  count of `accepted` guarantors to meet the product's
  `requires_guarantors`. Guarantor `accept` today is a staff-driven
  action; full portal self-service submit blocks on 8.2.3.
- Section 3.3 (guarantor SMS consent) is genuinely multi-day: SMS
  template, one-time URL, consent controller, guarantor session
  verification.

Correction: Section 10's `8.2` line splits into three sub-items:
  - 8.2.1 Portal draft application create (shipped 2026-10-25)
  - 8.2.2 Portal guarantor nomination
  - 8.2.3 Guarantor SMS consent + auto-submit

Interim member experience after 8.2.1: draft application lands in
`/portal/loans` with a "Draft" badge; the member is told (via flash)
that the branch will complete guarantors and submit on their behalf.
Real capability: member no longer needs to walk to the branch to
*apply* — just to complete the guarantee step.

Net: 1 implementation detail + 1 sub-phase split recorded.

## Revision R5 - 2026-10-25 - Portal application URLs

Body section 3.1 lists `/portal/loans/{id}` for loan detail. Sub-phase
8.2.2 introduces an application detail page with the same URL shape
(`/portal/loans/<int>`). Flask's router registers both; the first rule
for a given path pattern wins. The 8.1.4 loan-detail route
(`/portal/loans/<int:loan_id>`) is registered before 8.2.2's
application-detail route, so `/portal/loans/1` routes to `loan_detail`
which 404s when id 1 is an application, not a loan.

**Correction:** application URLs live under `/portal/applications/...`:

- `GET  /portal/applications/<app_id>`
- `POST /portal/applications/<app_id>/guarantors`
- `POST /portal/applications/<app_id>/guarantors/<guarantor_id>/remove`

Disbursed loans keep `/portal/loans/<loan_id>` (8.1.4 unchanged). This
matches the staff URL convention (`/loans/applications/<id>` vs
`/loans/<id>`).

Net: 1 URL-namespace decision recorded. No further sub-phase impact.

## Revision R6 - 2026-10-25 - JSON bridge for the Flutter client

Phase 8.1's HTML portal is fully functional in a browser, and the
Flutter member app (also 8.1-era, mock-backed) is running on a real
Android phone. Bridging them today (before 8.3's REST API v1) is a
small, preview-scope addition that gives the Flutter app real data
without waiting for the full 8.3 build.

**Addition:** 9 endpoints under `/portal/api/*` that reuse the existing
session-cookie auth (same `set_member_session` / `current_member`
contextvar as the HTML portal), return JSON, and delegate to the same
services the HTML routes use.

- POST /portal/api/login       -> OtpService.send
- POST /portal/api/verify      -> OtpService.verify + set session
- POST /portal/api/logout
- GET  /portal/api/me          -> member + savings/shares/loans counts
- GET  /portal/api/savings     -> SavingsAccount list
- GET  /portal/api/shares      -> ShareAccount list
- GET  /portal/api/loans       -> applications + loans
- POST /portal/api/loans       -> application_service.create (draft)
- GET  /portal/api/products    -> active LoanProduct list

**Auth:** Session cookie, not JWT. The Flutter client persists the
cookie via `cookie_jar` + `dio_cookie_manager` — same mechanism as a
browser. Members still have no `User` row (ADR-0050 §2.1 unchanged).

**CSRF:** POST endpoints are `@csrf.exempt` and require
`Content-Type: application/json` (415 otherwise). SameSite=Lax on the
session cookie blocks cross-origin form-POST attempts; the JSON
requirement blocks the case where an attacker could somehow bypass
SameSite.

**Public set:** `portal.api_login` and `portal.api_verify` are added
to `app.before_request`'s public set (matching `portal.login` /
`portal.verify` for the HTML flow). The data endpoints require auth
via `@portal_api_login_required` and therefore implicitly require a
resolved tenant (which the session carries once the first login
request has run).

**Migration plan to 8.3:** When Phase 8.3 ships `/api/v1/*` with JWT
auth, the Flutter `ApiClient` implementation swaps `HttpApiClient`
(endpoint URLs + auth mechanism) but the interface, screens, and
navigation stay identical. The bridge is deleted at that point. R6
records the intent so no one treats it as load-bearing.

Net: 9 preview endpoints + 1 JSON auth decorator. No schema, no
services change. Sub-phase 8.3 remains the target for the durable
API.

## Revision R7 - 2026-10-25 - Guarantor SMS consent (Phase 8.2.3)

§3.3 specifies the flow; pre-flight against shipped code pins the
implementation. This revision is normative for Phase 8.2.3 and
amends §3.3 in three places, marked below (D2, D6, D7).

### D1 - Token shape

Mirrors `PasswordResetService` (`identity/services/password_reset_service.py`):

- Generator: `secrets.token_urlsafe(32)` (256 bits).
- At rest: SHA-256 hex digest (`hash_token` static method). Raw
  token exists only in the SMS link.
- TTL: **7 days** (§3.3), enforced lazily on every lookup. Sweep
  job deferred.
- Single-use: `used_at` set on accept or decline. Lookup filters
  `used_at IS NULL` and `expires_at > now()`.
- Prior unused tokens for the same guarantor invalidated on issue,
  matching `PasswordResetService.request`'s
  `PasswordReset.query.filter_by(used_at=None).update(...)`.

### D2 - Schema (amends §3.3)

Body §3.3 says "Token shape: signed `member_otp`-style row" —
interpreted as a **separate table**, following both
`password_resets` and `member_otp`:

**New table `guarantor_consent_token`**

    id            BigInteger PK
    tenant_id     BigInteger FK tenants.id (RLS strict)
    guarantor_id  BigInteger FK loan_guarantors.id, ondelete=CASCADE
    token_hash    String(64) not null, indexed
    expires_at    DateTime not null
    used_at       DateTime nullable
    decision      String(16) nullable   # 'accepted' | 'declined'
    created_at    TimestampMixin

**No change to `LoanGuarantor`.** Its `status` column
(`proposed|accepted|declined`) remains the canonical state.
Token lifecycle is orthogonal: a `proposed` guarantor with an
expired token can still be accepted by staff or by a re-issued
token. No `expired` / `superseded` values added to
`LoanGuarantor.status`.

### D3 - Endpoints

Per §3.3's URL shape (adopted verbatim; no `/portal/consent/`
divergence):

- `GET  /portal/guarantor/<token>` — read-only render of
  applicant + amount + Accept / Decline buttons.
  **Never mutates.** Link-preview scanners and Android Messages
  issue a GET on delivery; mutate-on-GET would auto-decide every
  nomination before the guarantor reads the message.
- `POST /portal/guarantor/<token>/accept`
- `POST /portal/guarantor/<token>/decline`

**Auth:** the token is the credential. Endpoints are **exempt**
from the session-cookie guard used by the rest of `/portal/api/*`.
`portal.guarantor_consent_view` is added to `app.before_request`'s
public set alongside `portal.login` / `portal.verify` (matches
R3.2's pattern for the login form). POST endpoints are
`@csrf.exempt` and require
`Content-Type: application/x-www-form-urlencoded` (form submission
from the rendered page). Server does not trust the browser's
SameSite — the token is the sole authenticator.

### D4 - Idempotency and concurrency

Service-level primitives are `guarantor_service.accept/decline`,
both of which raise `GuarantorError("invalid_state_transition")`
when `status != 'proposed'`. Idempotency handling lives in the
**controller**, not the service:

- On `invalid_state_transition`:
  - If current `status` matches requested action → **200** with
    current state (SMS-provider retry, double-tap).
  - Else → **409** with current state (opposing action wins).
- Expired token → **410 Gone** with `status='expired'`.
- Used token → **410 Gone** with `status='used'`.
- Unknown token → **404**.

No `SELECT … FOR UPDATE`. The existing `db.session.commit()` in
`accept`/`decline` is the transaction boundary: concurrent
same-action taps both see `proposed`, both write `accepted`,
last-commit-wins is idempotent. Concurrent opposite-action taps:
first commits, second sees the new state and raises — controller
turns that into 409. Correct behavior already.

### D5 - Auto-submit

After a successful `accept`, if the application is still in
`draft`, call `application_service.submit()`:

```python
guarantor = GuarantorConsentService.record_decision(token, "accepted")
app = guarantor.application
if app.status == "draft":
    try:
        application_service.submit(app, actor_id=None)
    except ApplicationError:
        pass   # not all guarantors accepted yet
```

`submit()` already calls `_assert_guarantor_requirements`
(`application_service.py:552`), which raises
`insufficient_accepted_guarantors` when `accepted < required`.
**No new helper.** The submit guard and the auto-submit trigger
are the same code path by construction, closing the divergent-
guard bug class from §8 of the handoff.

`decline` does **not** trigger auto-submit. Declining is a
shortfall, not a veto: the applicant's remedy is re-nomination
(D7). No new shared predicate; the existing guard is the single
source of truth.

### D6 - SMS delivery (amends §3.3)

Reuses the shipped pipeline; no new adapter, no new outbox table,
no new provider code.

- **Template:** new `guarantor_consent.txt` under
  `app/tenants/notifications/templates/sms/`.
  Renders `{{ applicant_name }}`, `{{ consent_url }}`,
  `{{ expires_days }}`.
- **Enqueue:** `SmsService.enqueue(member=<guarantor member>,
  event_code="guarantor_consent", context={...},
  dedupe_key="guarantor_consent:<token_id>",
  critical=True)`. Enqueued **inside the caller's transaction**
  (per `sms_service.py:79-80`), so a rollback drops both the
  guarantor row and the SMS.
- **`critical=True` rationale.** Guarantor consent is structurally
  the same case as OTP: the recipient is a self-selected party
  whose consent is required for the applicant's transaction. If
  opt-out is honored, the nomination is undeliverable and the
  applicant is forced to a branch. The 0051 author added the
  `critical` **parameter** precisely so new categories would not
  widen `CRITICAL_EVENTS` (0051 docstring, lines 9-15). This is
  the parameter's intended use. No schema change, no new bypass
  category.
- **Drainage:** already shipped —
  `dispatch_due_sms()` polls every 60s (`extensions.py:115`),
  `deliver_sms(outbox_id)` delivers one row
  (`notification_tasks.py:26`). Nothing new to build.
- **Token in the outbox body.** The consent URL (with plaintext
  token) exists in the outbox `body` column until delivery.
  Document in `docs/14_runbook.md` under SMS outbox retention:
  consent bodies are credential-bearing; purge on delivery +
  retention window, same treatment as `member_otp`.

### D7 - Re-nomination (amends §3.3)

Reuses existing `guarantor_service.remove` + `add`; no new state,
no `superseded_by` FK, no resurrection path.

- `remove()` works in `draft`, refuses `accepted`
  (`guarantor_service.py:159-165`) — a declined row can be
  removed.
- `add()` refuses duplicates and creates a fresh `proposed` row
  (`guarantor_service.py:61-84`).
- `GuarantorConsentService.issue_for(guarantor)` invalidates prior
  unused tokens for the same `guarantor_id` (matches
  `PasswordResetService`'s invalidate-on-issue pattern); old token
  rows cascade-delete with the removed guarantor (D2).

Audit history is preserved via the audit log, not the guarantor
row. This matches `remove()`'s existing behavior for proposed
guarantors removed from a draft.

### D8 - Audit

Logged events: `guarantor.consent.issued`,
`guarantor.consent.accepted`, `guarantor.consent.declined`,
`guarantor.consent.expired` (on lookup miss due to expiry).
Actor = `guarantor_id` (the guarantor's member id). Token hash
never logged. Repeats (idempotent 200s from D4) do not re-audit.

### Deferred (explicitly not in 8.2.3)

- Real-provider swap: `AfricaTalkingAdapter` already ships
  (Phase 7.2). Only swap mechanics (`sms_service.py` caller) if
  a provider change is later required.
- Resend endpoint (guarantor lost the SMS). Natural follow-up
  built on `issue_for()` + `SmsService.enqueue()`, but
  scope-creep for 8.2.3.
- Sweep job for proactive token expiry; lazy expiry is correct.
- Rate limiting on consent endpoints; token entropy + single-use
  make this not-urgent.
- Applicant-facing re-nomination UI in the Flutter client. API
  support lands in 8.2.3; the screen is a follow-up.

### Consequences

- Positive: §3.3 closes; 8.2.3 unblocks; reuses the shipped SMS
  pipeline (no new provider debt); the divergent-guard bug class
  from §8 is closed by construction (D5).
- Negative: `guarantor_consent_token` is a new table with a
  `guarantor_id` CASCADE FK — any future migration touching
  `loan_guarantors` must consider it (single, well-scoped
  impact).
- Neutral: no change to `LoanGuarantor.status`; existing tests,
  forms, and views are untouched.

Net: 8 decisions, 1 new table, 3 §3.3 amendments, 0 schema changes
to existing tables, 0 new external dependencies.

## Revision R8 - 2026-10-25 - Phase 8.3 pre-flight: spec, path, gate

Six drift items between ADR-0050 / README / shipped code, resolved
before Phase 8.3 (REST API v1) starts.

### R8.1 - Section 4.3 pagination: page/per_page for v1 launch

Body Section 4.3 says: "pagination.py - cursor-based per README
(Section pagination)". README Section Pagination (L271-321) specifies
page/per_page (default 25, max 200) as the v1 contract; cursor is
"planned for high-volume endpoints in Phase 8" but not the v1 launch.

**Correction:** middleware/pagination.py implements page/per_page
for v1. Cursor pagination is a future enhancement tracked separately.

### R8.2 - Section 4.2 openapi.yaml canonical path

Body Section 4.2 references openapi.yaml without a path. README L443
references docs/10_api_spec.yaml (stale; that file does not exist).

**Correction:** canonical path is app/api/v1/openapi.yaml, matching
Section 4.1's directory layout and the existing 0-byte file. README
L443 is corrected in the same commit as the spec bootstrap.

### R8.3 - Section 4.1 schemas library: marshmallow

Body Section 4.1 does not specify. README L483 says "marshmallow or
pydantic".

**Correction:** marshmallow. Matches existing Flask-WTF use; the
team's mental model; smaller dependency surface than pydantic.
Adds marshmallow to requirements.txt when the first schema file
lands (pyproject.toml remains metadata-only per handoff Section 8).

### R8.4 - /api/v1 endpoints and the public-set gate

app/__init__.py (per R3.2) aborts 404 any endpoint not in `public`
when resolve_tenant() returns None. Pre-flight probe of
GET /api/v1/ping returned 404: scaffolding is correct (blueprint
registered, /ping route defined, jwt.init_app called), but the gate
blocks unauthenticated /api/v1 traffic.

**Correction:**
- Pre-auth endpoints (api_v1.ping, api_v1.login, api_v1.refresh) are
  added to the public set.
- Authenticated /api/v1/* endpoints resolve tenant from the JWT
  `tenant_id` claim. Strategy: extend resolve_tenant() to also check
  `Authorization: Bearer <token>` (after subdomain and X-Tenant),
  decoding JWT to set tenant context. Confirmed implementation detail
  lands with the auth endpoints (Phase 8.3 commit 4).

### R8.5 - Section 4.3 rate limiting in scope for v1

Body Section 4.3 lists pagination + idempotency but not rate
limiting. README Section Rate limiting (L351-393) specifies
per-endpoint limits (600/min per user, 10/min per IP for login,
200/min for webhooks).

**Correction:** rate limiting is in scope for v1, implemented as
@limiter.limit(...) decorators per endpoint following the identity
routes pattern. Not deferred.

### R8.6 - API v1 tests location

README Section Directory layout shows tests under app/api/v1/tests/.
Repo conftest treats app/**/tests/ and tests/ as parallel; recent
work (Phases 8.1-8.2.3) put tests under tests/integration/ and
tests/unit/.

**Correction:** API v1 tests land at tests/integration/test_api_*.py,
matching ADR Section 10's exit criterion ("Every endpoint in Section
4.1 has test_api_*.py"). app/api/v1/tests/ stays empty; deleted in a
future cleanup.

### Confirmed without correction

- GET /ping body matches README L413 ({status, api})
- jwt.init_app at app/__init__.py:137
- limiter.init_app at app/__init__.py:139 (storage memory:// in dev;
  Redis required in prod per config.py L307)
- REDIS_URL, RATELIMIT_STORAGE_URI present - idempotency storage ready
- All 9 route stubs + 3 middleware stubs 0-byte
- schemas/, services/, tests/ directories exist (not in Section 4.1
  list; additive, no correction needed)

Net: 6 corrections, 0 new deps yet (marshmallow when first schema
lands), 0 code changes implied.

## Revision R9 - 2026-10-26 - Middleware drift corrections (Phase 8.3 commit 5)

Pre-flight against shipped code (HEAD 19c0b48) found §4.3 stale on two of
three middleware files and an unstated blocklist namespace convention.
R9 is normative; §4.3 body stands except where amended.

### R9.1 - §4.3 `pagination.py` is page-based, not cursor-based

Body says: `pagination.py` - "cursor-based per README (§pagination
section)". README §pagination (L271-321) specifies `page`/`per_page` with
`total`, `pages`, `next`, `prev` -- page-based. `openapi.yaml:133-157`
`Pagination` schema is page-based. Cursor pagination is explicitly
deferred: README L317-319 says "Cursor pagination is planned for
high-volume endpoints in Phase 8 (e.g. transactions), where offset-based
pagination becomes expensive." ADR is wrong.

**Correction:** `pagination.py` implements page-based pagination matching
the README envelope exactly. Cursor pagination remains future work, not
v1.

### R9.2 - §4.3 `tenant.py` is covered by `_install_request_hooks`

Body says: `tenant.py` - "resolve_tenant + `SET LOCAL app.current_tenant`
(RLS)". Actual: both already happen inline in
`app/__init__.py:_install_request_hooks` (L325-348), predating Phase 8.3:

    resolve_tenant()                       # L338
    db.session.execute(SET LOCAL ...)      # L346

And `resolve_tenant()` (in `app/core/tenancy/resolver.py`) already reads
the JWT `tenant_id` claim (via `_from_jwt()`, L73-85) and the `X-Tenant`
header (via `_from_header()`, L88-94). There is nothing left for
`middleware/tenant.py` to build.

**Correction:** `tenant.py` stays a 0-byte stub **by design**, not as a
TODO. It is a placeholder for any future per-request tenant gating that
cannot live in `_install_request_hooks` (e.g. per-blueprint
tenant-required enforcement when a protected API endpoint is added). No
code lands in this file in Phase 8.3.

### R9.3 - Blocklist namespace convention: raw/global keys

Body §2.2 and README §Authentication both say "jti blocklist in Redis"
but neither specifies whether blocklist keys are namespaced per-tenant.
The actual convention in `app/core/security/tokens.py` is raw/global:

    revoke_jti(jti)      -> redis_client.raw().setex(f"revoked:{jti}", ...)
    issue_tokens(...)    -> redis_client.raw().setex(f"rt:{jti}", ...)
    revoke_all(user)     -> redis_client.raw().scan_iter("rt:*")

Rationale: `jti` is a UUID (globally unique), so namespacing by tenant
adds no safety. Namespacing would break cross-tenant revocation flows
(platform admin holds tokens issued against tenant A, admin's own tenant
is NULL -- a namespaced key would be `g:revoked:jti` versus the writer's
`revoked:jti`, never matching).

**Correction:** every reader and writer of `revoked:{jti}` and `rt:{jti}`
uses `redis_client.raw()` (global namespace). The reader at
`app/__init__.py:178` was using `redis_client.get()` (namespaced) --
mismatching the writer and silently letting revoked access tokens through
`@jwt_required()`. Fixed in the same commit that lands R9.

## Revision R10 - 2026-10-27 - Phase 8.4 USSD implementation corrections

Pre-flight against shipped code (HEAD `dc0b47a`) found two §5 statements
that did not survive implementation. R10 is normative; §5 body stands
except where amended.

### R10.1 - §5.3 "short-lived internal token" contradicts §5.2 stateless protocol

Body §5.2: "Stateless - AT replays the full input chain each request."

Body §5.3 step 2: "Exchange for a short-lived internal token (bypass OTP -
the phone itself is the authenticator)."

These are incompatible. A token requires a session store; stateless USSD
has no session to key it against. The intent behind §5.3's parenthetical
("bypass OTP") is achieved more cleanly without a token: each AT callback
re-resolves the member by phone number via blind-index lookup
(`Member.phone_hash`), and dispatches on the first token of the text
chain. No state persists between calls.

**Correction:** Phase 8.4 does not issue a token. `POST /ussd/handler`
resolves the member fresh on every request. `sessionId` from AT is
recorded for logging only; it does not gate state. See
`app/tenants/ussd/handler.py` `_resolve_member`.

### R10.2 - §5.2 is silent on tenant resolution

Body §5.2 describes the AT protocol but never says how a USSD request
identifies its tenant. §5.3 step 1 says "Resolve member by phone
(blind-index lookup on phone_hash)" -- but `phone_hash` is
**HMAC(tenant_key, normalized_phone)**, per-tenant. The same phone number
hashes differently in each tenant. Phone lookup is therefore impossible
without prior tenant resolution.

Implementation choice: tenant is resolved from the **subdomain** via the
existing `_install_request_hooks` -> `resolve_tenant()` ->
`_from_subdomain()` path that runs on every request. Africa's Talking
posts to `https://<tenant>.sacco.ug/ussd/handler`; the resolver populates
`g.tenant` before the handler runs. No serviceCode -> tenant mapping in
v1.

**Correction:** §5.2 is silent on tenant resolution because the resolver
already handles it. Future AT contract negotiation must confirm whether
AT can be configured per-tenant with distinct callback URLs (subdomain
routing) or whether a single URL plus serviceCode -> tenant mapping is
required. If the latter, that becomes an R11 addition; the code change
is a lookup dict, not a redesign.

### R10.3 - §5.5 exit criterion met on dev workstation

§5.5 target: "Server target: <500ms". Measured 2026-10-27 on dev
workstation: median 53ms, max 153ms over 20 sequential calls against the
balance branch. Well under target. Baseline recorded in
`docs/23_handoff.md` section 8.

### R10.4 - AT contract remains an open business gate

§5.1 says "Contract is a business gate (2-4 weeks setup); code can be
built + mocked before the contract lands." Code is built and tested
against the protocol shape (form-encoded POST, plain-text CON/END).
No live AT integration. This is by design, not slippage -- but §5.5's
"USSD round-trip < 3s" exit criterion is unconfirmed end-to-end until
the contract signs.

