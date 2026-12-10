# Tenants — Identity

Users, roles, sessions, and 2FA. Owns authentication for the tenant
admin area and the platform admin console, plus the identity model
used by every other module.

## Purpose

This module is the entry point for staff authentication. It manages
the lifecycle of a user account from creation through login, 2FA
enrolment, password change, and logout. It also owns the RBAC role
catalogue that governs what every other module's routes are allowed
to do.

Members are NOT users. `Member` (Phase 2, `app/tenants/members/`) is a
person who saves with the SACCO. `User` is a staff login. They are
separate models with separate lifecycles, though a user may in rare
cases be linked to a member record.

**Two kinds of users share this module:**

- **Tenant users** — `tenant_id` is set. Login URL is
  `<slug>.domain/auth/login`. Tenant is required.
- **Platform admins** — `tenant_id` is `NULL`. Login URL is
  `domain/auth/login` (bare domain, no subdomain). See ADR-0017 §D3.

Both use the same `LoginForm`, the same `AuthService.authenticate`,
and the same session management. The login view branches on the
resolved tenant and on the user's role to decide where to redirect.

## Models

| Model | Table | Purpose |
|---|---|---|
| `Role` | `roles` | Named permission set. `tenant_id` is NULL for system roles. |
| `User` | `users` | Staff account with Argon2id password, TOTP secret, token version. |
| `UserSession` | `user_sessions` | Per-login record: IP, user agent, expiry, revocation. |
| `PasswordReset` | `password_resets` | Time-limited password reset tokens (SHA-256 hashed). |

`Role` is shared across tenants (system catalogue). It is excluded from
RLS — see ADR-0011.

`User`, `UserSession`, and `PasswordReset` are tenant-scoped and
RLS-protected. `User.tenant_id` and `UserSession.tenant_id` are
**nullable** — platform staff have no tenant. The RLS policies for
these two tables allow `tenant_id IS NULL`. See ADR-0017 §D3.

## Services

| Service | Responsibility |
|---|---|
| `AuthService` | Credential verification, lockout after failed attempts, anomaly hooks. |
| `SessionService` | Record login sessions, revoke all sessions for a user. |
| `RoleService` | Ensure the 11 system roles exist (idempotent). |
| `TotpService` | Generate TOTP secrets, verify codes, build provisioning URIs. |

### `AuthService.authenticate` — caching pattern

`authenticate` reads every attribute the caller will need **before**
any `commit()`, and returns them as a cached tuple. This is
deliberate: after a commit, SQLAlchemy expires every instance's
attributes, and the next read triggers a refresh SELECT. If the
refresh runs without a valid RLS tenant context, the row is invisible
and SQLAlchemy raises `ObjectDeletedError`.

The cached tuple is `(user_id, role_name, totp_secret)`. The login
view uses it directly instead of touching `user.id` / `user.role` /
`user.totp_secret`. See `docs/adr/0019-flask-login-session-protection.md`
for the related testing implications.

## Routes

All routes are mounted under the `/auth` URL prefix.

| Method | Path | Purpose |
|---|---|---|
| `GET, POST` | `/login` | Username + password sign-in (tenant OR platform admin). |
| `GET, POST` | `/2fa` | TOTP verification (second factor). |
| `GET` | `/2fa/setup` | QR code + secret for TOTP enrolment. |
| `GET` | `/logout` | End the current session. Also ends any active impersonation. |
| `POST` | `/logout-all` | Revoke every session for the current user. |
| `GET, POST` | `/profile` | View profile, change password. |
| `GET, POST` | `/forgot-password` | Request a reset link by email. |
| `GET, POST` | `/reset-password/<token>` | Complete a password reset. |

### Login flow — both user kinds

The login route decides what to look up based on the resolved tenant:

```python
tenant = get_tenant()
tenant_id = tenant.id if tenant else None

user, status, cached = AuthService.authenticate(
    username=form.username.data.strip(),
    password=form.password.data,
tenant_id=tenant_id,
    ip=request.remote_addr or "",
)
AuthService.authenticate matches tenant_id = X when a tenant is
resolved, or tenant_id IS NULL when there is no tenant (platform
admin login). A tenant user without a tenant is refused.

After successful authentication, the route restores the cached
attributes onto the user instance so login_user doesn't trigger a
refresh, then redirects to /platform/admin/ for a platform admin or
/dashboard/ for anyone else.

Events
Publishes:

auth.login — on successful sign-in (includes new-IP anomaly flag).

auth.login_failed — on failed credential attempt.

Subscribes: none.

Signal definitions live in app/signals.py. Subscribers (SMS notices,
audit entries, alerting) live in their own modules.

Permissions
This module declares the permission strings for user management:

identity.users.read

identity.users.write

identity.sessions.revoke

They are mapped to roles in app/core/security/rbac.py. Routes use
@require_permission(...) or @require_role(...) decorators.

Privileged roles (tenant_admin, manager, accountant,
platform_admin) must have TOTP 2FA enabled to sign in.

Security notes
Passwords are hashed with Argon2id (t=3, m=64MiB, p=4). See ADR-0007.

Failed logins increment failed_logins; five failures lock the account
for 15 minutes.

TOTP secrets are stored in users.totp_secret. They are excluded from
audit snapshots (SKIP_FIELDS in app/core/security/audit.py).

Login is rate-limited: 10 attempts per minute per IP + tenant.

Sessions are server-side (Redis in production), not signed cookies.

Password resets store only the SHA-256 hash of the reset token; the
plaintext is emailed once and never persisted.

LOGIN_SESSION_PROTECTION config
Flask-Login's session_protection setting is configurable per
environment:

Environment	Value	Why
Dev	"strong"	Default; matches production behaviour
Test	"basic"	Fingerprint check causes flaky tests; the anti-fixation protection from "basic" is enough
Staging / Prod	"strong"	Anti-hijack; ties the session to IP + user agent
The setting is read in app/__init__.py from
app.config["LOGIN_SESSION_PROTECTION"]. See
docs/adr/0019-flask-login-session-protection.md.

Testing
Tests live in tests/ under this module. They cover:

Login success, failure, and lockout.

TOTP setup and verification.

Password change and reset flow.

Session listing and revocation.

Platform admin login (no tenant).

Fixtures come from app/conftest.py. Tests that need a live request
context use the client or tenant_client fixtures.

Important: read all ORM fixture attributes inside an explicit
with app.app_context(): block. A test HTTP request opens its own
app context; when it finishes, the outer session can be torn down and
the fixture object becomes detached.

Dependencies
app.core.security — passwords, tokens, RBAC, TOTP, audit.

app.core.tenancy — context, resolver, provisioning.

app.platform.tenants — tenant model, branch model (FK targets).

app.platform.admin — imported in the logout view to end an active
impersonation session. This is a deliberate cross-module call: the
logout flow must coordinate with impersonation state.

This module does not import any other tenant blueprint's models. All
cross-module interaction is through services or signals.

Related documents
docs/08_security.md — password policy, 2FA, session design.

docs/adr/0007-argon2id-passwords.md

docs/adr/0008-server-side-sessions.md

docs/adr/0011-roles-no-rls.md

docs/adr/0017-platform-admin-role-split.md

docs/adr/0019-flask-login-session-protection.md


---

## File #13 — `app/tenants/audit/README.md`

**Changes:**
- Added `tenants` to `AUDITED_TABLES`.
- Documented the `_impersonation` reserved key in `new_value`.
- Noted the Phase 1 Part 4 fix (audit row for tenant suspend/exit).

```markdown
# Tenants — Audit

Tamper-evident, hash-chained audit log of every write to a sensitive
table. Captures who did what, when, from where, and the before/after
state of the row.

The audit log is a **compliance and forensics** foundation. It exists
because DPA 2019, UMRA inspections, and the SACCO's own board all
require a verifiable record that cannot be silently altered.

---

## Models

| Model | Table | Purpose |
|---|---|---|
| `AuditLog` | `audit_log` | One row per INSERT/UPDATE/DELETE on an audited table. Hash-chained. |

### Columns

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL` | |
| `tenant_id` | `BIGINT` | `NULL` for platform-level events |
| `user_id` | `BIGINT` | Actor, or `NULL` for system events |
| `action` | `VARCHAR(60)` | `insert` / `update` / `delete` |
| `entity` | `VARCHAR(40)` | Table name |
| `entity_id` | `BIGINT` | Row id |
| `old_value` | `TEXT` | JSON snapshot (or `NULL` on insert) |
| `new_value` | `TEXT` | JSON snapshot |
| `ip_address` | `VARCHAR(45)` | |
| `user_agent` | `VARCHAR(255)` | |
| `request_id` | `VARCHAR(64)` | Correlates with logs |
| `prev_hash` | `CHAR(64)` | Hash of the previous audit row |
| `row_hash` | `CHAR(64)` | SHA-256 of `prev_hash` + canonical payload |
| `created_at` | `TIMESTAMPTZ` | UTC |
| `updated_at` | `TIMESTAMPTZ` | UTC |

Index: `(tenant_id, created_at)`.

### RLS

`audit_log` has a **permissive** RLS policy that allows rows with
`tenant_id IS NULL` (platform events) alongside rows scoped to a
tenant. This is the one table where a `NULL` tenant is legitimate.

```sql
USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id IS NULL
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
)