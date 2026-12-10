\# Health



Liveness and readiness endpoints for Kubernetes, load balancers, and

the status page.



These endpoints are the platform's heartbeat. They must be fast,

unauthenticated, and \*\*must not leak any internal information\*\* to an

unauthenticated caller.



\---



\## Endpoints



Registered at `/health`. Public — no tenant, no login.



| Method | Path | Purpose | Expected responses |

|---|---|---|---|

| GET | `/health/live` | Liveness — is the process alive? | 200 always (unless the process is dead) |

| GET | `/health/ready` | Readiness — can the process serve traffic? | 200 if ready, 503 if not |



\### `/health/live`



Liveness. Kubernetes restarts the pod if this fails repeatedly.



Returns 200 with:



```json

{"status": "ok"}

```



This endpoint \*\*does not check dependencies\*\*. It exists only to

confirm the Python process is running and the WSGI stack can respond.

If it checks the DB and Redis, a transient DB slowdown would cause

Kubernetes to restart every pod — the wrong reaction.



\### `/health/ready`



Readiness. The load balancer routes traffic only to pods returning

200 here.



Returns 200 (ready) with:



```json

{

&#x20; "status": "ok",

&#x20; "checks": {

&#x20;   "db": "ok",

&#x20;   "redis": "ok"

&#x20; }

}

```



Returns 503 (not ready) with:



```json

{

&#x20; "status": "fail",

&#x20; "checks": {

&#x20;   "db": "fail: OperationalError",

&#x20;   "redis": "ok"

&#x20; }

}

```



Each check reports `ok` or `fail: <ExceptionClassName>`. The exception

\*\*class name\*\* is safe to expose (it's a category, not a message). The

exception \*\*message\*\* is not — it may contain connection strings, SQL

fragments, or PII.



\---



\## What is checked



| Check | Implementation | Timeout |

|---|---|---|

| `db` | `SELECT 1` against the primary | 2 seconds |

| `redis` | `PING` on the session Redis | 2 seconds |



Phase 11 additions (behind a platform-admin guard on the JSON view,

public on the aggregate view):



| Check | Notes |

|---|---|

| `celery` | At least one worker responds to a ping |

| `momo` | MTN MoMo API reachable (cached 60 s) |

| `airtel` | Airtel Money API reachable (cached 60 s) |

| `sms` | Africa's Talking API reachable (cached 60 s) |

| `s3` | Object storage bucket accessible |



The external checks are \*\*cached\*\* so that `/health/ready` doesn't

hammer third-party APIs on every probe.



\---



\## Why this matters



Kubernetes uses these endpoints for:



\- \*\*Liveness probe\*\*: `GET /health/live` every 10 s. On failure (3

&#x20; in a row), the pod is restarted.

\- \*\*Readiness probe\*\*: `GET /health/ready` every 5 s. On failure, the

&#x20; pod is removed from the load balancer pool — it stops receiving

&#x20; traffic but is not restarted.

\- \*\*Startup probe\*\* (Phase 11): `GET /health/ready` for up to 60 s.

&#x20; Prevents the pod from being killed before migrations finish.



Getting the split right is critical:



\- A \*\*liveness\*\* failure means "the process is beyond repair; restart

&#x20; it."

\- A \*\*readiness\*\* failure means "the process is fine but can't serve

&#x20; traffic right now; take it out of rotation until it can."



A common mistake is to make liveness check the DB. When the DB

blips, Kubernetes restarts every pod simultaneously. The correct

design: liveness checks only the process; readiness checks the

dependencies.



\---



\## Response format



The response body is JSON. Kubernetes only looks at the status code,

but humans and the status page read the body.



Fields:



| Field | Type | Notes |

|---|---|---|

| `status` | string | `ok` or `fail` |

| `checks` | object | Only present on `/ready`. Keys are check names; values are `ok` or `fail: <ClassName>` |

| `version` | string | Optional. Populated by the release pipeline in Phase 11 |



The response is intentionally minimal. Do not add stack traces, SQL

errors, or connection strings.



\---



\## Routes



```

app/health/

├── \_\_init\_\_.py             exports bp

├── blueprint.py            Blueprint definition

└── routes.py               /live, /ready

```



The blueprint is registered in `app/\_\_init\_\_.py:\_register\_blueprints`

with `url\_prefix="/health"`.



Both endpoints are in the `before\_request` allow-list in

`app/\_\_init\_\_.py`, so they work without a tenant context.



\---



\## Permissions



None. Both endpoints are public.



The public `/status` page (Phase 11) calls `/health/ready` internally

and rolls it up into a human-readable view. External callers hitting

`/health/ready` directly get the raw JSON.



\---



\## Events



None.



\---



\## Migrations



None. The health module owns no tables.



\---



\## Tests



Phase 0 has no dedicated test for these endpoints. Phase 1 adds:



\- `test\_health\_live.py` — `GET /health/live` returns 200 with

&#x20; `{"status": "ok"}` and no tenant.

\- `test\_health\_ready.py` — `GET /health/ready` returns 200 when DB

&#x20; and Redis are up.

\- `test\_health\_ready\_degraded.py` — with Redis down, returns 503 and

&#x20; `checks.redis` starts with `fail:`.



The `test\_health\_ready\_degraded` case is best tested with a fixture

that monkeypatches `redis\_client.raw().ping` to raise.



\---



\## Notes for future contributors



\- \*\*Never add authentication to these endpoints.\*\* Kubernetes probes

&#x20; do not carry tokens, and the load balancer cannot perform login.

\- \*\*Never leak internal state.\*\* Exception messages, SQL fragments,

&#x20; and connection strings are forbidden. Only the exception class name

&#x20; is allowed.

\- \*\*Keep it fast.\*\* `/ready` must respond in under 500 ms even with

&#x20; a degraded DB. Use short timeouts (2 s) and cached external checks.

\- \*\*Match the SLOs.\*\* The health endpoints are the ground truth for

&#x20; availability. If they flap, so does the SLO metric.

\- \*\*No tenant context.\*\* These endpoints never set

&#x20; `app.current\_tenant`. If you ever need to query a tenant-scoped

&#x20; table here, stop — you're doing something wrong.

\- \*\*Update the readiness checks as the system grows.\*\* When MoMo

&#x20; integration lands in Phase 7, add a `momo` check. When reports

&#x20; move to a dedicated queue, add a `reports\_queue` check. The list

&#x20; in `docs/09\_scalability.md` §10.1 is the source of truth.

