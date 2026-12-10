# ADR-0008: Server-Side Sessions in Redis



- **Status:** Accepted, implemented in Phase 0 (dev fallback: in-memory)

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Tech Lead

- **Related:** ADR-0007 (Argon2id passwords), ADR-0002 (multi-tenancy)



---



## Context



The web UI uses Flask-Login for authentication. Flask-Login stores an

identifier (typically `user.id`) in the session and looks up the user

on each request.



Flask's default session backend is a **signed cookie**:



- The session data is JSON-encoded.

- It is signed with `SECRET_KEY` and sent to the browser as a cookie.

- The server does not store any session state.



This is convenient and works for many apps. For SACCO MIS it is

insufficient because:



1. **Immediate revocation is required.** When a tenant admin clicks

&#x20;  "log out all devices", every active session for that user must be

&#x20;  invalidated. With signed-cookie sessions, the browser keeps the

&#x20;  cookie until it expires; the server has no lever to revoke it.

2. **Session fixation prevention needs state.** Flask-Login calls

&#x20;  `session.regenerate()` on privilege transitions (login, 2FA

&#x20;  completion, password change). Server-side sessions make

&#x20;  regeneration deterministic.

3. **Multi-device management.** Users need to see "these are the

&#x20;  devices currently signed in" and revoke individual ones. That

&#x20;  requires server-side enumeration of sessions.

4. **Session data may grow.** Role, tenant id, impersonation flags,

&#x20;  CSRF tokens, and audit context may all live in the session. Cookies

&#x20;  are limited to 4 KB.

5. **Cookie size and CSRF.** Any PII or secrets must never end up in

&#x20;  a cookie, even signed. Keeping sessions server-side makes the

&#x20;  cookie a single opaque ID.



We also run **Celery workers** and a **REST API** that already use

Redis as a broker. Adding Redis for sessions introduces no new

infrastructure.



---



## Decision



Store **session state on the server**, in **Redis**, keyed by an

opaque **session ID** that is delivered to the browser as a cookie.



### How it works



1. On login, the server generates a random session ID (128 bits from

&#x20;  `secrets.token_urlsafe`).

2. Session data (`user_id`, `tenant_id`, `csrf_token`, `created_at`,

&#x20;  `ip`, `user_agent`) is written to Redis under a namespaced key:



&#x20;  ```

&#x20;  t:<tenant_id>:sess:<session_id>

&#x20;  ```



3. The browser receives a cookie containing only the session ID:



&#x20;  ```

&#x20;  Set-Cookie: session=<session_id>; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=28800

&#x20;  ```



4. On each request, Flask-Login loads the session ID from the cookie,

&#x20;  reads the record from Redis, and populates the request context.



5. On logout, the Redis key is deleted. The cookie becomes useless

&#x20;  immediately.



### Namespacing



Every session key is prefixed with the tenant ID:



```

t:<tenant_id>:sess:<session_id>

```



This means:



- A session belonging to tenant A can never be looked up while

&#x20; resolving tenant B.

- Redis cleanup for a tenant (suspend, exit) is a single

&#x20; `SCAN`/`DEL` over the tenant's namespace.

- The same `NamespacedRedis` wrapper used everywhere else in the app

&#x20; handles this transparently (see `app/redis_client.py`).



### Cookie flags



| Flag | Value | Purpose |

|---|---|---|

| `HttpOnly` | always | Prevent JavaScript from reading the cookie (mitigates XSS-based session theft) |

| `Secure` | prod / staging | Only sent over HTTPS |

| `SameSite` | `Lax` | Mitigates CSRF; allows top-level navigations from external links |

| `Path` | `/` | Standard |

| `Max-Age` | 8 hours | Matches idle timeout |

| `Domain` | tenant's subdomain | Not shared across tenants |



### Session lifetime



- **Idle timeout**: 8 hours of no activity → session expires.

- **Absolute timeout**: 30 days since login → session expires even if

&#x20; active. Matches the JWT refresh window.

- **Rotation**: session ID is regenerated on:

&#x20; - successful login

&#x20; - successful 2FA verification

&#x20; - password change

&#x20; - role change by an admin

&#x20; - start of impersonation



Rotation prevents session fixation (an attacker who plants a session

ID cannot use it after the victim logs in).



### Storage contents



The session record is a Redis hash (or JSON string) with:



| Field | Purpose |

|---|---|

| `user_id` | Flask-Login identity |

| `tenant_id` | Which tenant the session belongs to |

| `role` | Role at time of login (for quick permission checks) |

| `csrf_token` | CSRF token for forms |

| `created_at` | For absolute timeout |

| `last_seen_at` | For idle timeout |

| `ip` | Recorded for anomaly detection |

| `user_agent` | Recorded for the "active sessions" UI |

| `impersonated_by` | If the session is an impersonation, the original admin's user id |

| `impersonation_reason` | Text entered by the admin |



No password material, no PII beyond what's needed, no tokens from

external providers.



### TTL and cleanup



- Each session key has a Redis TTL set to the absolute timeout.

- Writes update `last_seen_at` but do not extend the absolute TTL.

- If Redis restarts, sessions are lost. Users are asked to log in again.

&#x20; This is acceptable: the alternative (persisting sessions to disk)

&#x20; makes Redis a stateful component requiring backups.



### Dev fallback



In development without Redis running, Flask-Login falls back to

Flask's default signed-cookie sessions. This is a **dev-only**

convenience and is off in staging and production.



The check lives in `app/extensions.py`:



```python

if app.config.get("SESSION_TYPE") == "redis":

&#x20;   app.config["SESSION_REDIS"] = redis_client.raw()

&#x20;   Session(app)

```



In dev, `SESSION_TYPE` is unset, so Flask uses cookies. In staging

and production, `SESSION_TYPE=redis` is set.



---



## Why Redis and not the database



Redis is a natural fit for sessions:



| Aspect | Redis | Postgres |

|---|---|---|

| Read latency | sub-millisecond | 1–5 ms |

| Write latency | sub-millisecond | 1–5 ms |

| Native TTL | yes | requires a background job |

| Write volume tolerance | very high | would add load to primary DB |

| Store complexity | simple key/value | schema + indexes |

| Data loss on restart | lost (acceptable) | persists (overkill) |



Sessions change on every request (`last_seen_at`), which would create

significant write traffic on the primary DB. Redis is designed for

this pattern.



Redis is already in the stack as the Celery broker, so this introduces

no new infrastructure.



---



## Consequences



### Positive



- **Immediate revocation.** Deleting the Redis key logs the user out

&#x20; on their next request. No waiting for cookie expiry.

- **Multi-device session management.** The "active sessions" UI can

&#x20; list every session for a user by scanning

&#x20; `t:<tenant_id>:user:<user_id>:sess:*`.

- **Session fixation prevention.** Regenerating the ID on privilege

&#x20; transitions is straightforward.

- **Small cookies.** Only the opaque session ID travels in the

&#x20; browser.

- **No PII in the cookie.** Even if a cookie is intercepted

&#x20; (TLS misconfiguration), the value is meaningless without Redis

&#x20; access.

- **Tenant-scoped cleanup.** Suspending a tenant can delete all its

&#x20; sessions in one operation.



### Negative



- **Redis becomes a hard dependency in production.** If Redis is

&#x20; down, logins fail. Mitigations:

&#x20; - Redis runs in HA mode (Sentinel or ElastiCache Multi-AZ) in

&#x20;   production.

&#x20; - A session outage fails closed: users cannot authenticate, but

&#x20;   existing requests fail cleanly.

&#x20; - Health checks cover Redis (see `/health/ready`).

- **Session data is lost on restart.** Acceptable — users re-login.

- **Slightly more complex than cookies.** One more component to

&#x20; monitor, tune, and back up (though Redis is treated as ephemeral

&#x20; in this stack).

- **Requires Redis in dev to test session behavior.** Mitigated by

&#x20; the cookie fallback in dev, and by CI running Redis as a service.



### Neutral



- The session ID is a random 128-bit value; guessing is infeasible.

- The cookie flags are set per environment via `config.py`.



---



## Alternatives rejected



### Alternative A — Signed cookies (Flask default)



Rejected because it cannot support immediate revocation,

multi-device session management, or fine-grained session metadata.

Also, sensitive session data (CSRF tokens, impersonation state) would

sit in the browser.



### Alternative B — Sessions in Postgres



Rejected because it adds significant write traffic to the primary DB

and requires a background cleanup job. Redis is better suited for

high-churn ephemeral data.



### Alternative C — Sessions in a separate Postgres schema or table



Same objections as B, plus operational overhead of another

`schema_migrations`-like process.



### Alternative D — Encrypted cookies with short TTL



Would mitigate size and revocation concerns (by rotating an epoch key),

but does not solve multi-device enumeration or impersonation state

cleanly. Redis is simpler.



### Alternative E — Stateless JWT for web sessions



Rejected for the web tier. JWTs solve the API problem well but bring

downsides for browsers:



- Revocation requires a blocklist, effectively reintroducing server

&#x20; state.

- Cookies are still the transport, so CSRF is still a concern.

- Token rotation is more complex than session rotation.



We do use JWTs for the REST API (Flask-JWT-Extended), where they are

appropriate. The web UI keeps server-side sessions.



---



## Implementation snapshot (Phase 0)



Files:



- `app/extensions.py` — Redis session init hook

- `app/redis_client.py` — `NamespacedRedis` wrapper (already present)

- `app/tenants/identity/services/session_service.py` — records

&#x20; sessions to `user_sessions` table for audit and UI

- `app/tenants/identity/routes.py` — login, logout, logout-all

- `app/tenants/identity/models.py` — `UserSession` model

- `app/config.py` — `SESSION_TYPE`, `SESSION_COOKIE_*` flags



Verified in Phase 0:



- Login works on the demo tenant with cookie sessions (dev).

- Redis session backend is wired but only required in staging and

&#x20; production.

- `UserSession` table records login metadata (ip, user_agent,

&#x20; expires_at, revoked_at).



Tests to add in Phase 1:



- Session fixation prevention on login

- Session invalidation on logout

- Logout-all invalidates all sessions for a user

- Session ID rotation on privilege change

- Idle timeout enforcement

- Absolute timeout enforcement

- Session enumeration returns only the current user's sessions

- Cross-tenant session lookup is impossible (namespacing)



---



## Session vs JWT — when each applies



| Access path | Mechanism | Rationale |

|---|---|---|

| Web UI (browser) | Server-side session (Redis) | Cookies, revocation, multi-device, CSRF via SameSite + token |

| REST API (mobile, integrations) | JWT access + refresh | Stateless, no cookies, works for non-browser clients |

| USSD (Phase 8) | One-time token per interaction | No session concept; each request is stateless |

| Internal service-to-service | mTLS + short-lived JWT | Phase 11 |



This separation is deliberate: browsers get the ergonomic, revocable

experience; API clients get stateless tokens; USSD gets single-use

codes.



---



## Revisit criteria



This decision should be revisited if:



- Redis operations in this region become unreliable (would push us

&#x20; toward Postgres-backed sessions with a background expiry job).

- Session volume becomes so high that Redis memory is a constraint

&#x20; (would push us toward shorter absolute timeout or a compaction

&#x20; strategy).

- A compliance requirement forces sessions to be persistent across

&#x20; Redis restarts (would push us toward Postgres or Redis with AOF

&#x20; persistence).

- We adopt a service mesh that provides its own session management

&#x20; (unlikely to replace this layer).



---



## References



- ADR-0002 — Multi-tenancy via shared DB + RLS

- ADR-0007 — Argon2id for password hashing

- `docs/19_implementation_document.md`

- `app/extensions.py`

- `app/redis_client.py`

- `app/tenants/identity/services/session_service.py`

- `app/tenants/identity/models.py` — `UserSession`

- Flask-Login docs

- Flask-Session docs

- OWASP Session Management Cheat Sheet

