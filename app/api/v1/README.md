\# API v1



REST API for external clients: mobile apps, third-party integrations,

the USSD gateway, and partner systems.



Phase 0 delivers the blueprint skeleton and a single `/ping` endpoint

to prove the wiring. Phase 8 builds the full surface: auth, members,

savings, shares, loans, group, and reports.



\---



\## Purpose



The web UI is server-rendered (ADR-0009). The API exists for:



1\. \*\*Mobile apps\*\* — the member portal (Phase 8), the SACCO staff app

&#x20;  (v1.2), and any future native client.

2\. \*\*USSD gateway\*\* — Africa's Talking calls the API to build menu

&#x20;  responses.

3\. \*\*Partner integrations\*\* — payroll systems, ERPs, bank systems,

&#x20;  NIRA (NIN verification, v1.2).

4\. \*\*Automation\*\* — customers who want to move data in and out.



Every endpoint is JSON in, JSON out. The API is versioned at `/api/v1`.



\---



\## Authentication



Phase 0: unauthenticated `/ping` only.



Phase 8: JWT-based, using Flask-JWT-Extended.



| Aspect | Design |

|---|---|

| Login | `POST /api/v1/auth/login` with username + password → access + refresh tokens |

| Access token | 15-minute TTL, HS256, contains `sub`, `tenant\_id`, `role`, `jti`, `ver` |

| Refresh token | 30-day TTL, single-use with rotation; reuse revokes the chain |

| Transport | `Authorization: Bearer <access\_token>` header |

| Revocation | `jti` blocklist in Redis; `token\_version` on `User` invalidates all |

| Scopes | Same permission strings used by the web UI; no separate scope system |

| Tenant | Resolved from the `tenant\_id` claim in the token, or the `X-Tenant` header for pre-auth endpoints |



\### Why JWT and not sessions



Sessions are for browsers (ADR-0008). The API is for non-browser

clients that hold no cookies, work across domains, and must function

offline for a period. JWT is the standard for that case. Revocation is

handled by the `jti` blocklist, which reintroduces only as much state

as strictly necessary.



\---



\## Tenant context



Every API request carries the tenant in one of three ways:



1\. \*\*JWT claim `tenant\_id`\*\* — after login, the token identifies the

&#x20;  tenant. Preferred.

2\. \*\*`X-Tenant` header\*\* — for pre-auth endpoints (login, signup) that

&#x20;  need to identify the tenant before a token exists.

3\. \*\*Subdomain\*\* — for integrations that call

&#x20;  `https://acme.sacco.ug/api/v1/...`.



The same `resolve\_tenant()` used by the web UI runs on every request.

On success, `SET LOCAL app.current\_tenant` is issued on the DB session

by the `after\_begin` listener (ADR-0013). \*\*Every API query is

RLS-scoped.\*\*



\---



\## Versioning strategy



\- The path prefix is `/api/v1`. Version 1 is frozen at its launch

&#x20; shape.

\- \*\*Additive changes\*\* within v1: new fields, new endpoints, new

&#x20; optional parameters. Non-breaking.

\- \*\*Breaking changes\*\* require `/api/v2`. What counts as breaking:

&#x20; - Removing or renaming a field.

&#x20; - Changing a field's type.

&#x20; - Changing an error's HTTP status.

&#x20; - Changing the shape of a paginated response.

\- Deprecations are announced at least 90 days in advance via the

&#x20; changelog and a `Deprecation` response header.

\- Old versions stay live for at least 12 months after the successor

&#x20; launches.



\---



\## Response format



Every response is JSON. Success responses use the resource shape

directly (no wrapper); error responses use a consistent envelope:



```json

{

&#x20; "error": {

&#x20;   "code": "validation\_error",

&#x20;   "message": "Human-readable summary",

&#x20;   "details": \[

&#x20;     {"field": "phone", "code": "invalid\_format", "message": "..."}

&#x20;   ],

&#x20;   "request\_id": "b1f3c2a1-..."

&#x20; }

}

```



\- `code` is a stable string (never a number). Clients switch on it.

\- `message` is human-readable. May change without notice.

\- `details` is optional and only present for validation errors.

\- `request\_id` matches the response `X-Request-ID` header and the

&#x20; server log entry.



HTTP status codes are used properly:



| Status | Meaning |

|---|---|

| 200 | Success (GET, PUT, PATCH) |

| 201 | Created (POST that creates a resource) |

| 204 | No content (DELETE that succeeded) |

| 400 | Malformed request |

| 401 | Missing or invalid token |

| 403 | Authenticated but not permitted |

| 404 | Resource does not exist (or is in another tenant) |

| 409 | Conflict (e.g. duplicate unique key) |

| 422 | Validation failed (body parses but fails business rules) |

| 429 | Rate limited |

| 500 | Server error (should be rare) |



\*\*Never\*\* return a `404` for a resource that exists in another tenant

if that would leak existence. RLS returns zero rows, and the API

returns `404`. This is deliberate.



\---



\## Pagination



List endpoints return:



```json

{

&#x20; "items": \[ ... ],

&#x20; "pagination": {

&#x20;   "page": 1,

&#x20;   "per\_page": 25,

&#x20;   "total": 1204,

&#x20;   "pages": 49,

&#x20;   "next": "/api/v1/members?page=2\&per\_page=25",

&#x20;   "prev": null

&#x20; }

}

```



Query parameters:



\- `page` (default 1)

\- `per\_page` (default 25, max 200)



Cursor pagination is planned for high-volume endpoints in Phase 8

(e.g. transactions), where offset-based pagination becomes expensive.



\---



\## Idempotency



Every state-changing endpoint accepts an `Idempotency-Key` header.

Two requests with the same key within 24 hours return the same

response body and status code, without re-executing the mutation.



This is essential for payment callbacks and mobile clients that retry

on network failure. Implemented via a Redis key

`idem:<tenant\_id>:<key>` holding the response body hash.



\---



\## Rate limiting



All endpoints are rate-limited per token (or per IP for

unauthenticated endpoints):



| Scope | Default |

|---|---|

| Authenticated user | 600 / minute |

| Authenticated tenant | 10,000 / minute |

| Unauthenticated IP | 60 / minute |

| `/auth/login` | 10 / minute / IP |

| Payment webhooks | 200 / minute (provider flood protection) |



Response headers on every call:



```

X-RateLimit-Limit: 600

X-RateLimit-Remaining: 583

X-RateLimit-Reset: 1698012345

```



429 responses carry `Retry-After`.



\---



\## Endpoints



\### Phase 0



| Method | Path | Notes |

|---|---|---|

| GET | `/api/v1/ping` | Returns `{"status": "ok", "api": "v1"}`. No auth. |



\### Phase 8 (planned)



| Area | Endpoints |

|---|---|

| Auth | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout` |

| Members | `GET/POST /members`, `GET/PATCH /members/<id>` |

| Savings | `GET /savings/accounts`, `POST /savings/deposits`, `POST /savings/withdrawals` |

| Shares | `GET /shares/accounts`, `POST /shares/purchases` |

| Loans | `GET/POST /loans`, `GET /loans/<id>`, `POST /loans/<id>/repayments` |

| Payments | `POST /payments/momo/initiate`, webhook at `/api/webhooks/momo` |

| Group | `GET /group/cycles`, `POST /group/meetings`, `POST /group/meetings/<id>/close` |

| Reports | `GET /reports/par`, `GET /reports/portfolio` |



The full spec lives in `app/api/v1/openapi.yaml` (OpenAPI 3.1, Phase 8).



\---



\## Directory layout (Phase 8 target)



```

app/api/v1/

├── \_\_init\_\_.py

├── blueprint.py            registers routes + middleware

├── routes/

│   ├── \_\_init\_\_.py

│   ├── auth.py

│   ├── members.py

│   ├── savings.py

│   ├── shares.py

│   ├── loans.py

│   ├── payments.py

│   ├── group.py

│   └── reports.py

├── schemas/                marshmallow or pydantic

│   ├── member.py

│   ├── savings.py

│   ├── loan.py

│   └── payment.py

├── middleware/

│   ├── tenant.py           X-Tenant enforcement

│   ├── idempotency.py      Idempotency-Key handling

│   └── pagination.py       standard page/per\_page parsing

├── services/               thin adapters over core services

├── openapi.yaml

└── tests/

```



Phase 0 has just `blueprint.py` and `routes.py` with `/ping`.



\---



\## Error handling and observability



\- Every response carries `X-Request-ID` (matching the log entry).

\- 5xx responses are logged with full context and a stack trace,

&#x20; scrubbed of PII.

\- Successful responses are logged with method, path, status, latency,

&#x20; tenant, and user (via `request\_id` correlation).

\- Traces (OpenTelemetry, Phase 9+) carry the same `request\_id`

&#x20; through the DB and any external HTTP calls.



\---



\## Tests



Phase 0:



\- `/ping` returns 200 with the expected body.



Phase 8 adds:



\- Auth flow (login, refresh, logout, revocation)

\- Tenant isolation (Token A cannot read Tenant B's resources)

\- Idempotency (same key returns same response)

\- Rate limits (429 after threshold)

\- Every endpoint's happy path + at least two failure paths

\- Response schema is stable (contract tests against `openapi.yaml`)



\---



\## Notes for future contributors



\- \*\*RLS protects the API too.\*\* Do not bypass it. Never connect as

&#x20; `postgres` from API code.

\- \*\*Do not invent new error codes.\*\* Reuse the ones in this document.

&#x20; If a new one is needed, add it here first.

\- \*\*Never expose stack traces.\*\* 500 responses return the standard

&#x20; error envelope with a `request\_id`. The full traceback goes to the

&#x20; logs only.

\- \*\*Field masks.\*\* PII in responses follows the same masking rules as

&#x20; the web UI (see `docs/08\_security.md`).

\- \*\*Version discipline.\*\* Every breaking change requires a new

&#x20; version, a deprecation notice, and a migration guide.

