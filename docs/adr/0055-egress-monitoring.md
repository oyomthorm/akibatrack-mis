# ADR-0055: Egress Monitoring

- **Status:** Accepted (implemented 2026-11-04, commit e3728ea)
- **Deciders:** Architect, Security Lead
- **Related:**
  - `docs/08_security.md` §6.7 (Egress Monitoring) — the policy this ADR implements (to be added in the docs-close commit)
  - `docs/13_threat_model.md` — T17 (compromised dependency); A3/A4/A6 (exfil capabilities); T16 (SSRF) forward-looking
  - `docs/adr/0052-anomaly-detection.md` — the engine this ADR feeds
  - `docs/adr/0054-retention-jobs.md` — the RLS-in-tests contract this ADR inherits

## Context

The application makes outbound HTTP/HTTPS calls to external providers. Today
there are exactly two:

- SMS delivery — `app/tenants/notifications/services/africastalking_adapter.py:70`,
  a single `requests.post` with per-provider credentials.
- Identity verification — `app/tenants/onboarding/services/verification_service.py:40`,
  a single `requests.post` to the KYC provider, submitting member PII
  (name, national ID) for verification.

Both use plain `requests.post`. No `httpx`, no `aiohttp`, no direct
`urllib.request.urlopen`. No `requests.Session` reuse. No webhook delivery,
email, S3, or bank-API integration exists yet.

`docs/08_security.md` already commits to two relevant invariants:

- §2 trust boundaries (line ~97): "Flask to providers — outbound HTTPS
  with per-provider credentials."
- §12 per-PR checklist (line ~761): "Every new external integration uses
  HTTPS with signature verification."

Neither invariant provides *detection* of an exfiltration attempt. The
audit-verifier design (§6.5.4, line ~625) explicitly notes: "external
alerting is deferred to the anomaly-detection deliverable" — that
deliverable landed at ADR-0052. Egress is the remaining gap.

The threat model enumerates three adversaries with "data exfil" or "data
sale" as capability (A3 malicious tenant admin, A4 malicious platform
operator, A6 compromised dependency) and one threat (T17, compromised
dependency) whose mitigation story addresses install-time scanning but
not runtime exfiltration. No outbound-detection control exists for any
of these. T16 (SSRF) has no current attack surface — the application
does not fetch user-supplied URLs — but would benefit from the same
telemetry once such a feature is added.

DPA 2019 §33 requires 72-hour breach notification. Notification is
contingent on detection. For an exfil channel that produces no other
signal (a compromised dependency silently POSTing to an attacker host
looks identical to a routine integration call at the HTTP layer), egress
monitoring is the primary detection mechanism.

Two patterns in the repository are directly applicable:

1. **Architecture-test enforcement** — `tests/architecture/test_route_authz_coverage.py`
   (T8 closing) uses an AST scan plus a 55-entry exemption allowlist to
   prevent any new authenticated route from shipping without an authz
   decision. The same shape applies here: scan for direct `requests.*`
   calls outside a wrapper module, force an explicit decision on each.
2. **Anomaly engine with rule categories** — `app/core/anomaly/rules/{access,data,system,transaction}_rules.py`
   (ADR-0052). A new `egress_rules.py` feeds the existing 04:00 batch
   scan without a new scheduled job. Rule IDs follow the existing
   two-part `category.name` convention (`access.cross_tenant_attempt`,
   `data.audit_export_burst`).

## Decision

### D1 — Log-only in v1; blocking deferred

Egress monitoring **records and alerts** but does **not block** outbound
calls in v1. A deny-list violation raises an `egress.host_novelty` anomaly
alert at the next batch scan; it does not interrupt the call.

Rationale:

- Prevention is already committed at the policy layer (§08 §12:
  HTTPS-only, signature verification per integration). Blocking is not
  the missing control.
- Detection is the missing control. DPA 2019 §33 requires notification
  within 72 hours; notification requires detection; detection requires
  telemetry. Log-only delivers telemetry.
- Blocking requires a policy engine (allow-list, break-glass, per-integration
  overrides), availability risk (a false-positive block takes SMS or KYC
  down), and a rollback story. For two call sites, that is the wrong
  cost ratio. If regulator posture requires prevention, a narrow
  follow-up ADR adds block-on-deny-list for specific rule IDs.

### D2 — Scope: app-level outbound HTTP/HTTPS only

In scope: every outbound HTTP/HTTPS call made from `app/` Python code.

Out of scope (infra-level, not this ADR):

- Database replication and backup transfer — network-layer, not
  application-layer.
- Log shipping (CloudWatch, Datadog) — same.
- Celery broker traffic (Redis) — same.
- Operator SSH/SSM — governed by §2 operator trust boundary.

Scope expansion would require a network-level control (VPC egress
filter, service-mesh sidecar) — a different ADR with different
operational tradeoffs.

### D3 — Two-tier capture: wrapper at call sites + architecture test

Every outbound call goes through a wrapper in a new module
`app/core/egress/`:

- `app/core/egress/__init__.py` — exports `get`, `post`, `put`, `delete`,
  `request`, mirroring `requests`' API surface for the methods the app
  actually uses (today: `post` only).
- `app/core/egress/wrapper.py` — implementation; calls `requests.<method>`
  internally after logging.
- `app/core/egress/context.py` — resolves tenant/user/task/request context
  at capture time.
- `app/core/egress/schema.py` — `EgressEvent` model (see D4).

Call sites are updated to `from app.core.egress import post as egress_post`.

An **architecture test** (D9) enforces that no new direct `requests.*`
calls appear in `app/` without an explicit allowlist entry. This is the
mechanism that carries forward — the two wrappers today are trivial;
the test is what ensures a fifth integration in 2027 still logs.

### D4 — Storage: `egress_events` table, tenant-scoped, one row per call

```sql
CREATE TABLE egress_events (
    id              BIGSERIAL    PRIMARY KEY,
    tenant_id       BIGINT       NOT NULL,
    user_id         BIGINT       NULL,           -- NULL for background tasks
    task_id         VARCHAR(64)  NULL,           -- celery id, NULL for request-path
    request_id      VARCHAR(64)  NULL,           -- flask request id, NULL for tasks
    method          VARCHAR(8)   NOT NULL,
    host            VARCHAR(255) NOT NULL,
    path            VARCHAR(512) NOT NULL,
    status_code     INTEGER      NULL,           -- NULL if call raised
    duration_ms     INTEGER      NOT NULL,
    bytes_sent      BIGINT       NULL,           -- from request body length
    bytes_received  BIGINT       NULL,           -- from response body length
    body_sha256     VARCHAR(64)  NULL,           -- hash of request body
    auth_present    BOOLEAN      NOT NULL,       -- request had Authorization header
    error_class     VARCHAR(64)  NULL,           -- exception name if call failed
    created_at      TIMESTAMP    NOT NULL DEFAULT now()
);

```

Indexes: (tenant_id, created_at DESC), (host, created_at DESC),
(created_at DESC) for cross-tenant scans.

RLS policy: standard tenant-scoped (current_setting('app.current_tenant')).

One row per call. Volume is bounded today by SMS and KYC volume —
thousands/day per tenant, not millions. Revisit (partitioning) at
~1M events/day/tenant (D-revisit below).

No audit_log writes. Egress events are operational telemetry,
not user-action audit. audit_log is per-tenant and hash-chained
globally (T13); polluting it with thousands of routine SMS rows per
day would degrade the chain verifier and confuse the accountability
story. The anomaly_alerts table (ADR-0052) is the precedent: separate
table, tenant-scoped, fed by an engine, consumed by an alert dashboard.

Not hash-chained. If tamper-evidence becomes a regulatory
requirement, add a per-day Merkle root of egress_events to audit_log
as a single row — one chained write per tenant per day, preserving T13
without chaining the high-volume table. See Consequences.

### D5 — Context capture

At capture time, resolve from the active context:
| Field | Source |
|---|---|
| `tenant_id` | `current_tenant()` — required; raise if None |
| `user_id` | `current_user.id` if authenticated, else NULL |
| `task_id` | `celery.current_task.request.id` if in a task, else NULL |
| `request_id` | Flask `g.request_id` (or `request.environ.get('werkzeug.request_id')`), else NULL |

The wrapper reads context; it does not guess. If tenant_id is None,
the call is refused with a clear exception (EgressContextMissing) —
this matches the RLS contract (a tenanted write with no context is a
bug, not a tolerated state) and is the direct inheritance of the
ADR-0054 Turn 4 lesson.

Exception to "refuse if no context": a bootstrap path (first tenant,
first user) may legitimately lack context. Handled by an explicit
with egress.unscoped(): context manager that sets tenant_id to a
reserved sentinel UUID and is itself anomaly-rule-flagged
(egress.unscoped_call). Today there is no such path; reserve the
mechanism, don't exercise it.

### D6 — PII redaction at write

At capture, before insert:

- URL — store host and path separately. Strip query string.
  Query strings can carry tokens, phone numbers, and PII
  (a KYC call with ?id_number=... in the URL would leak).

- Headers — do not store values. Store auth_present: bool only.
  If a specific header name is needed for a rule, it becomes a dedicated
  column, not a headers JSON dump.

- Request body — store SHA-256 and length only. The KYC call
  submits member PII; storing the body would put raw PII into a second
  table with a different retention window than member_pii_escrow.

- Response body — never stored. Status code + bytes_received only.

- user_id / task_id — stored as-is; they are identifiers, not PII.

This is not optional. Redaction happens at write in the wrapper, not at
read in the query layer — a bug in one query can leak all rows; a bug
in the wrapper leaks one call.

### D7 — Fail-open

If the wrapper's logging path raises (DB unavailable, EgressEvent
insert fails, context resolution throws unexpectedly), the outbound
call proceeds. Failure is logged to the standard application
logger at WARNING with the exception trace.

Rationale: egress monitoring is a detection control. An outage in the
detection control must not become an outage in the business operation.
This matches the design principle applied to anomaly_alerts — a
failed anomaly scan does not stop the underlying operation; it emits
a meta-alert.

Consequence for testing: the wrapper's test suite includes a case
where the DB is unavailable; the call must succeed and the fallback
log must be emitted. Tracked in D12.

### D8 — Anomaly rules — 5 initial, category egress.*

New module app/core/anomaly/rules/egress_rules.py; rule IDs
two-part egress.<name>, matching access.cross_tenant_attempt and
data.audit_export_burst.

Initial rules:
| Rule ID | Trigger | Severity |
|---|---|---|
| `egress.host_novelty` | Host not in trailing 30d for this tenant (and not in `EGRESS_ALLOWED_HOSTS`) | P1 |
| `egress.volume_spike` | `bytes_sent` in 15-min window > 10x tenant's 30d p95 | P1 |
| `egress.auth_stripped` | Request had no `Authorization` header but host is in `EGRESS_ALLOWED_HOSTS` (credentials missing — could be misconfiguration or credential theft) | P2 |
| `egress.error_burst` | >=5 consecutive 5xx from same host within 10 min | P2 |
| `egress.off_hours` | Call outside 07:00-20:00 tenant-local, tenant's normal pattern is in-hours | P3 |

No new Celery beat job. Egress rules register in the existing
app/core/anomaly/registry.py and execute during the 04:00 batch scan
alongside the other rule categories. Anomalies surface on the existing
dashboard. This preserves the retention-era scheduling discipline —
the batch queue already has a full schedule (02:00 audit verify,
03:00 member erase, 04:00 anomaly scan, 05:00 retention purge,
06:00 reminders, 07:00 digest); a new job would displace one.

Rule thresholds will be tuned after 4 weeks of baseline data — the
initial values are drawn from the retention and anomaly ADR patterns,
not measured against this application's actual egress distribution.
The ADR records the initial thresholds; a revision R1 records the
tuning.

### D9 — Architecture test — AST scan with allowlist

tests/architecture/test_egress_coverage.py. Mirrors
test_route_authz_coverage.py:

- AST-scan every .py under app/ (excluding app/core/egress/).

- Fail if any Call node references requests.get|post|put|delete|request
  or requests.Session(...).

- Allowlist entries (start: 2) are files with a comment naming the
  wrapper function that replaces them. Adding an allowlist entry
  requires a one-line justification in the test file (this forces
  the reviewer to see the diff in one file).

Rationale: the wrapper covers today's two sites. The test prevents
the third site from shipping unwrapped. This is the same pattern
that closed T8 (authz coverage) and holds up under hundreds of commits.

### D10 — Retention: 90 days initial, not in ADR-0054 §6.5 floor scope

egress_events retained for 90 days, then purged. Not folded into
ADR-0054's three purge classes (§6.5 floors apply to member accounts,
GL, audit log — not operational telemetry).

Purge execution: add a fourth class to
RetentionService.run_all() in the same commit that adds the
egress_events table (migration 0060). The purge deletes
created_at < as_of - 90d and is idempotent under the same as_of
contract. This keeps retention centralized and does not create a
second scheduler.

If a regulator later requires longer retention for egress evidence,
a revision extends the window; the floor classes remain governed by
§6.5.

### D11 — Configuration

Environment variables:

- EGRESS_ENABLED — bool, default true in production and staging,
  false in test unless explicitly set (avoids noise in test logs
  and the retention table wipe cycle).
- EGRESS_ALLOWED_HOSTS — comma-separated host list. Used by
  egress.host_novelty and egress.auth_stripped. Not used to
  block (D1) — used to distinguish "expected" from "novel" in alerts.
- EGRESS_RETENTION_DAYS — int, default 90. Governed by D10.

No EGRESS_LOG_BODIES flag — D6 is absolute; raw bodies are never
stored, regardless of configuration.

### D12 — Test contract — inherit ADR-0054 Turn 4 RLS discipline

Every test that writes or reads egress_events establishes tenant
context before the call. Two accepted mechanisms:

- Use the seed_user fixture (sets context via set_tenant side effect).

- Wrap the call in with tenant_context(...) explicitly.

Direct calls without context will fail with EgressContextMissing
(per D5) — the symptom is loud (exception), not silent (purge matches
0 rows). This is the direct application of the ADR-0054 Turn 4 lesson:
RLS is a second line; the wrapper's context check is the first.

Test surface at implementation:

- **Wrapper unit tests** (8+ cases):
  - Happy path — POST succeeds, one row written with correct fields.
  - Query string stripped (assert no `?` in stored `path`).
  - Auth header name only (assert `auth_present` true, values absent).
  - Body hashed, not stored (assert `body_sha256` present, length > 0,
    body absent — schema has no body column, so this is a positive
    assertion on `body_sha256`).
  - Fail-open: force a DB exception, assert call succeeds, fallback
    log emitted.
  - `EgressContextMissing` raised when `current_tenant()` is None and
    no `unscoped()` wrapper used.
  - All 5 outbound methods (`get`/`post`/`put`/`delete`/`request`)
    route through the wrapper.
  - Duration and bytes captured correctly (use a fake `requests`
    transport via monkeypatch).
- **Architecture test** (1): AST scan + allowlist of 2.
- **Anomaly rule unit tests** (5+ cases): one per rule, each asserts
  the rule fires on synthetic `egress_events` and stays silent on the
  negative case.
- **Integration test** (2): `RetentionService.purge_egress` deletes
  rows older than 90d, keeps recent; task runs across tenants with
  proper isolation.
- **Purge integration test** (2, extending existing retention suite):
  cross-tenant isolation; idempotency under same `as_of`.

Total expected: ~15–18 tests. Roughly comparable to retention's 9.

### D13 — Migration 0060 and schema registration

One migration: 0060_egress_events.py — creates the table, indexes,
RLS policy. Downgrade drops the table.

Registration in test scaffolding:

- `app/conftest.py` — add `egress_events` to `TENANT_TABLES`.
- `app/conftest.py` — add `egress_events` to `_WIPE_ORDER` before
  `members` (it has no FK to `members`, but tenant-scoped tables that
  will eventually join should cluster with the members group for
  readability; the position is functionally arbitrary, choose
  alphabetical within the anomaly-adjacent block).
- No `_PRE_DELETE_SQL` entry needed (no self-FK, no RESTRICT).

Migration head moves 0059 → 0060. docs/23_handoff.md migration-head
line and 00_resume_here.md migration-head line both update at
docs-close.

### D14 — Associated docs tasks (docs-close commit, not this ADR commit)

Not in this ADR's commit. Recorded here so the docs-close session
has a checklist:

- docs/08_security.md — add §6.7 "Egress monitoring", referencing
  this ADR and naming the two current integrations.

- docs/13_threat_model.md — T17 mitigation row: add "runtime egress
  monitoring — see ADR-0055". No new T-number; A3/A4/A6 already list
  exfil as a capability, and this ADR is a detection control against
  those capabilities, not a new threat.

- docs/21_development_phases.md — 9.2a checklist item 6 (currently
  bare "Egress monitoring") gets a DONE annotation matching the pattern
  used for items 1–5.

No SQL changes to existing tables. No TENANT_TABLES/_WIPE_ORDER
changes outside D13. No changes to the Celery beat schedule.

## Alternatives considered

### A1 — Global requests monkey-patch on import

Wrap requests at app/__init__.py import time so every requests.*
call is intercepted, without touching call sites.

Rejected. Three reasons: (a) requests is imported by pip-audit,
check_docs.py, and pytest itself — a monkey-patch breaks tooling that
expects the library's documented behavior; (b) a malicious package
that imports requests before the app does would receive the unwrapped
library; the patch is bypassed by accident; (c) it obscures the stack
in tracebacks, making incident response harder. Architecture-test +
explicit wrapper is the same discipline with an audit trail.

### A2 — Network egress firewall / VPC allow-list only

Configure VPC egress to allow only known provider IPs; alert on
deny.

Rejected as the sole control. (a) The control is opaque to the
application — no tenant attribution, no request context; (b) allow-list
must be maintained at two layers (network and app config) — drift is
inevitable; (c) at the current scale (SMS + KYC), the operational
overhead of a VPC allow-list exceeds its value. App-level wrapper is
the same detection with better attribution. Network-level egress
filtering remains a valid future addition if scope expands.

### A3 — Emit to audit_log instead of a separate table

Route egress events through the existing hash-chained audit log.

Rejected. audit_log is per-tenant-scoped and hash-chained
globally (T13). At thousands of routine SMS rows per day per tenant,
audit_log becomes a firehose that degrades the daily chain verifier
and obscures user-action accountability. anomaly_alerts (ADR-0052)
set the precedent: high-volume detection telemetry gets its own
table; the audit chain stays focused on user actions. If tamper-evidence
for egress is required, add a per-day Merkle root to audit_log — one
chained write per tenant per day (see Consequences).

### A4 — Block on deny-list in v1

Wrap outbound calls with a policy check that raises before the call
if host not in EGRESS_ALLOWED_HOSTS.

Rejected for v1. Reasons in D1: availability risk, policy-engine
complexity, false-positive impact on SMS and KYC. Reversible: a
follow-up ADR adds blocking once baseline exists and regulator
guidance is confirmed. Log-only is the reversible choice.

### A5 — Defer until a third integration exists

Argue "two call sites is too few to justify the mechanism."

Rejected. The cost of the discipline is small now: two wrapped
sites, one wrapper module, one architecture test. It grows
non-linearly with each subsequent site — a fifth integration added
without the arch test would have no reason to route through the
wrapper; retrofitting requires an audit of every requests.* call
in history and a decision per site. The discipline is cheaper at
n=2 than at n=5. Build it now.

## Implementation snapshot

Session 2 (2026-11-04) — implementation committed as the single
commit following `482aa65`. Full suite at session close:
2400 passed, 4 skipped (36 min). Migration head:
`0060_egress_events`.

**Files created:**

- `app/core/egress/__init__.py` — public API (get/post/put/delete/request/unscoped)
- `app/core/egress/wrapper.py` — 5 methods, D6 redaction, D7 fail-open
- `app/core/egress/context.py` — EgressContext, resolve_context, EgressContextMissing
- `app/core/egress/schema.py` — EgressEvent model (tenant_id FK RESTRICT per R1 sub-pt 3; Turn 7 fixed)
- `app/core/anomaly/rules/egress_rules.py` — 5 batch rules (P1/P1/P2/P2/P3 per R1 sub-pt 2)
- `migrations/versions/0060_egress_events.py` — table + 4 indexes + RLS, matches 0059 pattern
- `tests/unit/core/egress/__init__.py` — package marker
- `tests/unit/core/egress/test_wrapper.py` — 8 cases (D12)
- `tests/unit/anomaly/test_egress_rules.py` — 10 cases (5 pos + 5 neg)
- `tests/integration/test_egress_purge.py` — 4 cases (D10/D12)
- `tests/integration/test_egress_wiring.py` — 1 case (end-to-end through wrapper)
- `tests/architecture/test_egress_coverage.py` — 2 cases (AST scan + stale-allowlist guard per R2)

**Files modified:**

- `app/__init__.py` — `_import_models()` registers `app.core.egress.schema` (R1 sub-pt 4)
- `app/conftest.py` — `TENANT_TABLES` + `_WIPE_ORDER` add `egress_events` (D13)
- `app/core/anomaly/registry.py` — category tuple extended with `"egress"` (R1 sub-pt 1)
- `app/core/anomaly/rules/__init__.py` — import `egress_rules`
- `app/tenants/compliance/services/retention_service.py` — fourth purge class `purge_egress` + run_all aggregation (D10)
- `app/tenants/notifications/services/africastalking_adapter.py` — SMS call site routed through `egress_post` (D3)
- `app/tenants/onboarding/services/verification_service.py` — KYC call site routed through `egress_post` (D3)
- `tests/integration/test_africastalking_adapter.py` — mock target `requests.post` -> `requests.request`; autouse `_egress_off` fixture

**Test count:** 2375 baseline + 25 new = 2400 passed, 4 skipped
(unchanged skips).

**Migration head at commit:** `0060_egress_events`.

**No ADR-0052 rules retired;** `egress.*` is additive (5 rules,
all `batch` trigger, no `_EVENT_TO_RULE` entry, no new beat job).

## Revision log

R0 — 2026-11-04 — initial draft.

Zero revisions at session-1 close. Retention closed with R0 only; if
egress ends R0, the ADR was correct from day one.

R1 — 2026-11-04 — Category, severity, type, and model-registration adaptations.

Recon against ADR-0052's registry (`app/core/anomaly/registry.py`) and
the tenant-scoped model conventions surfaced four places where D3/D4/D8
as drafted contradict contracts already enforced at runtime. All four
are adaptations to existing convention, not changes to the decisions.

1. Category — extend the registry to include "egress".
   `app/core/anomaly/registry.py:28` validates category ∈
   {transaction, access, data, system}. The D8 rule IDs `egress.*`
   imply a fifth category. Extend the tuple with "egress" — one-line
   additive change. Rationale: egress is a distinct threat class
   (outbound exfiltration vs. internal access patterns); grouping under
   "data" would obscure dashboard filtering. All consumers of the
   `category` field (`iter_rules`, dashboard read model) are
   category-agnostic, so this is additive, not a contract break.

2. Severity — D8's high/medium/low become P1/P2/P3.
   `app/core/anomaly/registry.py:34` validates severity ∈ {P1, P2, P3}.
   Mapping is 1:1, semantics preserved:
     - `egress.host_novelty`  P1  (was: high)
     - `egress.volume_spike`  P1  (was: high)
     - `egress.auth_stripped` P2  (was: medium)
     - `egress.error_burst`   P2  (was: medium)
     - `egress.off_hours`     P3  (was: low)
   D8's table is updated in this revision.

3. Column types — match codebase conventions, not D4's aspirational SQL.
   D4 declared `tenant_id UUID`, `user_id UUID`, `body_sha256 CHAR(64)`.
   Every tenant-scoped model in the codebase uses `db.BigInteger` for IDs
   (e.g. `User.tenant_id`, `AnomalyAlert` per migration 0059); hash
   columns use `db.String(64)` (e.g. `User.phone_hash`). Adopt the
   codebase types:
     - `tenant_id`, `user_id`: BIGINT (was: UUID)
     - `body_sha256`: VARCHAR(64) (was: CHAR(64))
   No semantic change; UUID would have been a footgun at every FK join.
   D4's SQL block is updated in this revision.

4. Model registration — added to `app/__init__.py:_import_models()`.
   D3 placed `EgressEvent` correctly at `app/core/egress/schema.py`.
   What was missing: registration in the project's model-import registry
   so `create_all()` (test DB) and Alembic autogenerate (production) see
   the table. One-line addition matching the anomaly precedent — every
   model module is explicitly imported in `_import_models()` with a
   `# noqa: F401` marker. No file move required. The wrapper's lazy
   import of `schema` during `_capture()` covers runtime;
   `_import_models()` covers schema creation; both are needed and
   neither is redundant.

The arc ends R1, not R0 — R0's forward-looking "if egress ends R0" is
superseded by this revision.

R2 — 2026-11-04 — Architecture test allowlist is empty after D3 fully implemented.

D9 described an allowlist starting at 2 entries (one per current
call site at `482aa65`). Turn 4 routed both call sites through
`egress_post` per D3, so neither requires direct `requests.*`
access. The allowlist in `tests/architecture/test_egress_coverage.py`
is therefore empty.

This is a stronger outcome than D9 anticipated. Adding an entry
still requires the D9 one-line justification; the empty starting
point just means the enforcement is total today. Not a decision
change: the intent of D9 (prevent future unwrapped calls) is fully
achieved, and any new integration must either route through the
wrapper or land an explicit, justified allowlist entry in the same
commit.

Verified at Turn 7: `test_no_direct_http_calls_outside_wrapper`
finds zero violations across `app/` (excluding `app/core/egress/`);
`test_allowlist_entries_exist` has nothing to check (allowlist
empty).

## Revisit criteria

- Third outbound integration appears. Re-evaluate whether wrapper
  coverage is sufficient or whether a requests.Session-based
  abstraction (or a broader HTTP client) is warranted. Rewrite D3's
  wrapper surface.

- Regulator requires block-on-deny. Narrow follow-up ADR: block
  specific rule IDs (e.g., egress.host_novelty when host not in
  EGRESS_ALLOWED_HOSTS), preserve log-first for all others.

- Volume exceeds ~1M events/day/tenant. Add monthly partitioning
  to egress_events and adjust the purge to DETACH PARTITION +
  drop. Migration-only change.

- Real exfiltration incident or pen-test finding. Add egress
  coverage to pen-test scope; expand D8 rules from post-hoc analysis
  of incident telemetry.

- Rule thresholds prove miscalibrated (e.g., volume_spike
  false-positives above 10% of scans). Revision R1 records measured
  thresholds against actual distribution.

## Consequences

Positive:

- First application-level detection control for exfiltration across
  A3, A4, A6 threat actors. Closes the audit-verifier §6.5.4 gap
  ("external alerting deferred to anomaly-detection deliverable").

- Reuses the anomaly engine, registry, and dashboard — no new
  operational surface.

- Architecture test enforces discipline across future integrations —
  the pattern is proven (T8).

- PII redaction at write means egress_events does not expand the
  PII surface; the KYC call's PII is captured as a hash, not as
  payload.

Negative / accepted:

- egress_events is not tamper-evident by design. A compromised
  application can delete rows. Mitigation is indirect: an attacker
  who deletes egress rows before a scan may still trigger
  egress.host_novelty if the batch runs before the deletion. If
  tamper-evidence becomes a regulatory requirement, add the daily
  Merkle-root-to-audit_log extension. Accepted risk: for adversaries
  A3/A4, exfil detection evidence is nice-to-have; for A6 (compromised
  dependency), the attacker rarely has DB access to delete rows.

- The wrapper only sees wrapped calls. Unwrapped calls (a
  dependency making outbound HTTP internally) are invisible. The
  architecture test catches app-level misses; a requests call
  from inside a pip install-ed package cannot be caught this way.
  Accepted — the alternative (A1) has worse tradeoffs.

- Two call sites is a small surface today. Value is realized only
  as integrations accumulate. Accepted — building the discipline at
  n=2 is the cheapest point to build it.

- Rule thresholds are guesses. First 4 weeks of baseline will
  recalibrate. Accepted — thresholds are additive revisions, not
  contract changes.

- Volume bounded by SMS + KYC today, but grows with integrations.
  90-day retention with 1M/day/tenant ceiling leaves headroom for
  ~90M rows per tenant in a partition-less table. Adequate for years
  at current scale.
