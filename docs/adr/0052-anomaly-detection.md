# ADR-0052: Anomaly Detection and Alerting

- **Status:** Accepted (implemented 2026-11-03)
- **Date:** Phase 9.2a planning (2026-11-03)
- **Deciders:** Architect, Tech Lead, Security Lead, Product Owner, Compliance Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS) -- per-tenant RLS scopes alert queries
  - ADR-0025 (maker-checker thresholds) -- the threshold gap is the target of `tx.structuring_threshold`
  - ADR-0049 (SMS delivery pipeline) -- delivery infrastructure reused for staff email fallback
  - ADR-0050 (portal, USSD, API) -- login-event source for access rules
  - ADR-0051 (DSR endpoints) -- DSR events feed the `data.dsr_abuse` rule
  - `docs/08_security.md` sections 9.2 (ops alerts) and 10 (compliance mapping)
  - `docs/13_threat_model.md` T10 (Celery cross-tenant), T13 (audit tampering), T23 (DSR abuse)
  - Uganda Financial Intelligence Authority (FIA) AML/CFT obligations
  - S.I. 51/2020 Reg 22 (committee internal control responsibilities)

---

## Context

### Two alert systems, not one

`docs/08_security.md` section 9.2 already declares eight alert triggers:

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

Those are **infrastructure-monitoring alerts**. They are Prometheus queries,
fed to Slack or PagerDuty, consumed by on-call operators. They detect
operational state: "the system is degraded," "a node is down," "the queue
is backing up." They are the concern of the platform team, not the tenants.

This ADR is about a **different system**: application-layer business
anomaly detection. The signals are the same raw events (a login, a
transaction, a DSR request) but the audience is the tenant admin and the
platform admin, the detection mechanism is business rules evaluated
against domain data, and the response is a workflow
(acknowledge / resolve), not an on-call page.

Overlap exists. "Login failure spike" and "cross-tenant read anomaly" appear
in both. That overlap is intentional: the infrastructure alert pages
on-call to a service-degradation event; the business alert notifies a
tenant manager that a member account is under attack. Different audiences,
same trigger, different response.

### What the compliance mapping already commits to

`docs/08_security.md` section 10 says, in the compliance mapping table:

| Requirement | Control | Where |
|---|---|---|
| AML/CFT -- monitoring | Transaction anomaly rules | Phase 9.2a |
| AML/CFT -- SAR | Report generator | Phase 9.2a |

These are not optional. Uganda's Financial Intelligence Authority (FIA)
regulations require a SACCO -- as a reporting entity under the
Anti-Money Laundering Act, 2013 -- to monitor for suspicious transactions
and to file Suspicious Activity Reports (SARs). A SACCO MIS that cannot
produce either is a compliance failure for every tenant that uses it.

### What the threat model already commits to

Three threats have "response" or "alerting" as a residual gap:

- **T10 -- Celery task tenant isolation.** The `try/finally: clear_all()`
  fix (2026-11-03) closes the happy path. A residual remains: a new task
  added in the future could reproduce the leak. A `system.audit_chain_break`
  alert will not catch that; a "Celery task ran with tenant_id = N but
  the query touched a row with tenant_id = M" signal would.
- **T13 -- Audit log tampering.** The daily `verify_global_chain` task logs
  ERROR on detection. No alert is raised. **T13 status explicitly names
  "alerting gated on the anomaly-detection deliverable" as the residual.**
- **T23 -- DSR abuse as evidence erasure.** ADR-0051 mitigates by requiring
  a written reason and auditing every escrow read. But a staff member with
  `members.pii.erase` who runs erasure on 15 members in an afternoon (say,
  to destroy records of a fraud they were complicit in) triggers no
  alert. The `data.dsr_abuse` rule below closes that.

### What exists today (verified 2026-11-03)

- **Zero alerting infrastructure.** `grep -r "alert|notify_ops|page_oncall"
  app/` returns approval-threshold code (maker-checker, unrelated),
  config soft-caps (billing), and the audit_verifier which explicitly
  notes "no external alerting."
- **Zero anomaly detection rules.** No rule registry, no threshold table,
  no alert storage table.
- **Domain vocabulary exists.** `docs/03_domain_glossary.md` defines
  AML, CFT, SAR, FIA. `docs/01_vision_scope.md` calls out FIA/AML
  obligations.
- **Event sources exist.** Every financial movement passes through
  `GLService.post()` (ADR-0028). Every member change passes through the
  audit listener (`app/core/security/audit.py`). Every login is recorded
  in `user_sessions` and `member_otp`. Every DSR request lands in
  `member_dsr_requests` (ADR-0051). The event data is present; the
  detection layer is what is missing.
- **Notification infrastructure exists.** `SmsService` (Phase 7) delivers
  SMS through Africa's Talking. The `dispatch_due_sms` task handles
  per-outbox-row delivery. This can be reused for staff-alert SMS
  (out of v1 scope; see D6) or built on.
- **No email transport.** Flask-Mail is not installed. Email delivery
  requires a new dependency (SMTP) and configuration.

### What is out of scope for v1

- Machine learning, statistical baselining beyond fixed rolling windows,
  or any trained model. See Alternative B.
- Automated blocking / quarantine actions. All alerts are advisory;
  the response is human. See D4.
- Real-time paging (Slack, PagerDuty, SMS per-alert). Those are the
  infrastructure alerts in section 9.2, not this system.
- Full FIA-formatted SAR output. A SAR *stub* ships in v1 (D10); the
  FIA template export is future scope.
- Cross-tenant correlation (e.g., "same phone number tried at 5
  tenants"). Cross-tenant correlation needs platform-wide visibility
  and raises privacy concerns; it is future work.

---

## Decision

### D1 -- Four signal categories: transaction, access, data, system

Every alert in this system falls into exactly one of four categories:

| Category | Signal source | Primary audience |
|---|---|---|
| **transaction** | `savings_transactions`, `loan_transactions`, `cash_movements`, `journal_lines`, `share_transactions` | Tenant manager, compliance officer |
| **access** | `user_sessions`, login attempt log, permission-denial events | Tenant admin, platform security |
| **data** | `member_dsr_requests`, `audit_log` on `members` writes, document exports | Compliance officer |
| **system** | Celery task context (T10 pattern), `audit_log` chain state (T13) | Platform admin |

Rationale for these four (and not more): each is anchored to an existing
event source with a compliance obligation, a threat-model threat, or a
real fraud vector. Adding a "geographic" or "device" category without a
corresponding event source would produce alerts nothing can compute.

### D2 -- Rules only, no ML.

Detection is a set of named, versioned rules. Each rule is a Python
function decorated with `@rule(id, category, severity)` that takes a
context object and either returns an `AlertDraft` or `None`.

Why not ML:

- **Explainability.** A SACCO auditor asking "why was this alert
  raised?" must get an answer in terms of business logic. "The model's
  score was 0.73" is not an audit answer.
- **Testability.** A rule is unit-testable with fixed inputs. A model
  requires a training pipeline, dataset provenance, drift monitoring,
  and a much larger surface for silent failure.
- **Data volume.** At MVP scale (pilot tenants), the transaction volume
  is small enough that no statistical model has enough signal to
  outperform a fixed rule.
- **Regulatory posture.** An FIA inspection may ask to see the detection
  methodology. Rules are transparent; ML is a black box.

The rules live in `app/core/anomaly/rules/`, one file per category:
`transaction_rules.py`, `access_rules.py`, `data_rules.py`,
`system_rules.py`. Each registers via `@register_rule`. A rule change is
a code change: reviewed, tested, versioned. Not a runtime setting.

### D3 -- Two evaluation paths: event-driven and batch.

Different rules want different triggers.

| Rule trigger | When | Example rules |
|---|---|---|
| **Event-driven** | Synchronously after the triggering transaction commits | `tx.structuring_threshold`, `access.login_failure_burst`, `data.dsr_burst`, `system.audit_chain_break` |
| **Batch** | Nightly at 04:00 KLA on the `batch` queue | `tx.rapid_succession`, `tx.outlier_baseline`, `access.unusual_login_time`, `access.cross_tenant_attempt` |

Why two paths:

- **Event-driven rules are cheap and obvious.** `amount > threshold` needs
  the transaction body only; it can run in the same request that created
  the transaction, with no query cost. Running it inline is faster and
  simpler than a queue hop. The trigger must fire **after** the
  transaction commits (see D5), not during the transaction, so a
  rollback cannot leave a phantom alert.
- **Batch rules need aggregation.** "Same user did 5 failed logins in
  10 minutes" requires reading the login log. Doing that on every
  login is wasteful; doing it once a night is fine.

Rules are tagged `trigger="event"` or `trigger="batch"` in the decorator.
The evaluation paths are separate: `AnomalyEngine.on_event(...)` for
event-driven, `AnomalyEngine.batch_scan(category=...)` for batch.

### D4 -- Alert-only response. No automated blocking.

Alerts are advisory. The system raises an alert; a human decides what to
do.

- **No automatic member suspension** on transaction anomalies. A
  legitimate large deposit would suspend a member.
- **No automatic password reset** on access anomalies. A legitimate
  traveler from a new country would lock themselves out.
- **No automatic DSR rejection** on `data.dsr_burst`. A genuine case
  of 10 members leaving a tenant's service in a day would block
  legitimate erasure rights.

The response to an alert is a documented human workflow (D7). The
alternative (auto-quarantine) is a Phase 10 item; ADR-0051 and this
ADR document the revisit criteria.

Exception: `system.audit_chain_break` (T13) still needs human response,
but the existing infrastructure alert from section 9.2 (PagerDuty) pages
on-call ops. The business alert in this system notifies the platform
admin console for post-hoc review. Both fire; neither blocks.

### D5 -- Alert storage in `anomaly_alerts` (RLS-strict, per-tenant).

A new table stores every alert.

    anomaly_alerts
      id                     BIGINT PK
      tenant_id              BIGINT nullable     -- NULL for platform-scope alerts
      rule_id                VARCHAR(80) NOT NULL
      category               VARCHAR(20) NOT NULL -- 'transaction'|'access'|'data'|'system'
      severity               VARCHAR(2)  NOT NULL -- 'P1'|'P2'|'P3'
      triggered_at           TIMESTAMPTZ NOT NULL
      dedupe_key             VARCHAR(120) NOT NULL
      occurrence_count       INT NOT NULL DEFAULT 1
      first_seen_at          TIMESTAMPTZ NOT NULL
      last_seen_at           TIMESTAMPTZ NOT NULL
      state                  VARCHAR(20) NOT NULL -- 'new'|'acknowledged'|'resolved'|'false_positive'
      acknowledged_by_user_id BIGINT nullable
      acknowledged_at        TIMESTAMPTZ nullable
      resolved_by_user_id    BIGINT nullable
      resolved_at            TIMESTAMPTZ nullable
      resolution_reason      TEXT nullable
      summary                TEXT NOT NULL       -- one-line human-readable
      detail                 JSONB NOT NULL      -- structured rule output
      entity_type            VARCHAR(40) nullable -- 'member'|'user'|'transaction'|...
      entity_id              BIGINT nullable
      suspicious_activity    BOOLEAN NOT NULL DEFAULT false -- tagged for SAR
      UNIQUE (tenant_id, dedupe_key) WHERE state = 'new'

The partial unique index on `(tenant_id, dedupe_key) WHERE state = 'new'`
implements **deduplication**. A rule that fires on the same entity
within the same window produces one row, with `occurrence_count` and
`last_seen_at` updated. This prevents alert storms (a brute-force attacker
hitting 1000 logins in 60 seconds produces one alert, not 1000).

The `state = 'new'` predicate in the partial unique index is critical:
once an alert is acknowledged, the same `dedupe_key` can fire again if
the underlying condition recurs. Acknowledgment means "I saw this, I
will handle it"; recurrence means "it happened again." The two are
distinct.

Added to `AUDITED_TABLES` in `app/core/security/audit.py`. Every alert
lifecycle event (creation, acknowledgment, resolution) lands in the
hash-chained audit log. T13's tamper-detection therefore also protects
the alert trail.

Why a dedicated table (not just audit-log rows): the audit log is
append-only and global; alert queries need to filter by tenant, state,
severity, and time. A dedicated table indexable on
`(tenant_id, state, triggered_at)` answers the dashboard query in one
SELECT.

### D6 -- Delivery: in-app dashboard + daily email digest.

Every alert is immediately visible in the in-app dashboard:

- **Tenant view:** `/admin/anomalies` (new blueprint route in
  `app/tenants/anomalies/`), gated by `anomaly.read`.
- **Platform view:** `/platform/anomalies` (new route in
  `app/platform/anomalies/`), gated by `platform.anomaly.read`, shows
  all tenants plus system-category alerts.

The dashboard shows:

- New alerts count per severity (P1 / P2 / P3) at the top.
- Table of alerts, sortable, filterable by category, severity, state.
- Detail view per alert: full `detail` JSON rendered, entity links,
  acknowledge / resolve actions.
- Acknowledge requires a note. Resolve requires a resolution category
  (`confirmed | false_positive | mitigated`) and a note.

Email delivery is a **daily digest at 07:00 KLA**, not per-alert:

- One email per tenant per day, only if there are new or acknowledged
  alerts from the last 24 hours.
- Recipients: all users with `anomaly.read` who have email configured
  and have opted in (default off, requires explicit opt-in via the
  notification preferences page from ADR-0049).
- Contents: count per severity, links to each alert in the dashboard.
  **No alert detail in the email body** -- clicking through to the
  authenticated dashboard is what gives access to the detail.

Why no real-time delivery:

- **Alert storms.** A single brute-force attempt produces one deduped
  alert. A distributed attempt across 100 attacker IPs produces 100.
  Sending 100 emails in an hour trains the recipient to ignore alerts.
  Daily digest flattens the burst.
- **Cost.** SMS is expensive; email is cheap but SMTP delivery is a new
  dependency. Per-alert email at scale adds more moving parts than
  the compliance requirement warrants.
- **PII.** An alert detail may carry member PII. Sending it in an email
  body moves PII into a new transport channel. Digest-with-links
  keeps PII in the authenticated dashboard.

Revisit criteria: if a tenant with high transaction volume needs
sub-daily alerting, add an `anomaly.read.realtime` permission and a
per-user preference for instantaneous delivery of P1 alerts only.
### D7 -- Alert workflow: 4 states, 2 required transitions.

An alert lifecycle:

    new --(acknowledge)--> acknowledged --(resolve)--> resolved
                         \--(mark false positive)--> false_positive

Transitions:

- **new -> acknowledged**: any user with `anomaly.manage`. Requires a
  free-text note (`acknowledged_note` in a related `anomaly_alert_events`
  table; see Implementation snapshot). Acknowledgment means "I have
  seen this and I will handle it." The alert stops appearing in the
  daily digest but stays visible in the dashboard.
- **acknowledged -> resolved**: requires a `resolution_category`
  (`confirmed | mitigated | escalated`) plus a note. `confirmed` means
  the anomaly was real and has been acted on. `mitigated` means it was
  real but the mitigation was procedural (a phone call to the member,
  a manual block at the branch). `escalated` means it was handed to
  the tenant's committee or the FIA.
- **new -> false_positive**: same permission and note requirement as
  acknowledge. A false positive is terminal for this alert; a
  recurrence creates a fresh alert (D5 dedup).

**No state deletion.** Alerts are never deleted. A false positive is
a state, not a delete. The audit chain preserves every transition.

**Stale alerts.** An alert in `new` state older than 7 days is not
auto-resolved; it stays visible with a "stale" badge in the dashboard.
Auto-resolution would hide real anomalies that the tenant ignored.
An alert in `acknowledged` state older than 30 days gets a
`system.stale_acknowledgment` follow-up alert (this is a system-category
meta-rule).

### D8 -- Rules registry, ~14 rules in v1, 4 per category.

The initial rule set is chosen to cover every event source that already
exists, every threat-model threat with an alerting residual, and every
compliance obligation in `08_security.md` section 10.

| Rule ID | Category | Severity | Trigger | What it detects |
|---|---|---|---|---|
| `tx.structuring_threshold` | transaction | P2 | event | Three or more transactions by the same member within 24h, each just below the maker-checker threshold (ADR-0025). Structuring is a classic AML pattern. |
| `tx.rapid_succession` | transaction | P3 | batch | Five or more transactions by the same member within 60 seconds. Could be an attacker draining an account, or could be an API integration retrying. Alert, investigate, decide. |
| `tx.outlier_baseline` | transaction | P2 | batch | A transaction > 5x the member's 90-day median transaction amount. First-time baseline is skipped (no history). |
| `tx.round_amount_burst` | transaction | P3 | batch | Three or more round amounts (e.g., 100000, 500000) by the same member on the same day, where the member's historical pattern shows non-round amounts. A possible layering indicator. |
| `access.login_failure_burst` | access | P2 | event | Five or more login failures for the same username within 10 minutes. |
| `access.unusual_login_time` | access | P3 | batch | First login by a user in a 3-hour window they have not used in the prior 30 days. |
| `access.cross_tenant_attempt` | access | P1 | batch | Five or more permission-denial audit entries for the same user across 10 minutes, where the denied resource belongs to a different tenant. Attempted RLS bypass. |
| `access.api_key_export` | access | P2 | event | An API key was created and then used to call an export endpoint within 60 seconds. Possible credential theft. |
| `data.dsr_burst` | data | P2 | event | Five or more DSR erasure requests by the same user within 1 hour. T23 mitigation. |
| `data.dsr_escrow_read_burst` | data | P1 | event | Three or more escrow reads by the same user within 24 hours. Post-ADR-0051 detection for insider PII harvesting. |
| `data.audit_export_burst` | data | P3 | batch | Five or more audit-log exports by the same user within 24 hours. |
| `system.audit_chain_break` | system | P1 | event | `verify_global_chain` returns `ok=False`. Fired by the daily verifier, not a separate scan. |
| `system.celery_tenant_mismatch` | system | P1 | event | A Celery task runs with `tenant_id = N` in the contextvar but the task writes a row with `tenant_id = M`. T10 residual detection. |
| `system.stale_acknowledgment` | system | P3 | batch | Alerts in `acknowledged` state for 30+ days. |

14 rules, 4 per category. Every rule is unit-tested with at least one
positive and one negative case. The `system.celery_tenant_mismatch`
rule requires a hook in the audit listener (see Implementation
snapshot) -- it is not purely passive.

**Rules deferred to a later phase:** geographic login (no GeoIP service
yet), device fingerprint changes (no device fingerprint collection),
cross-tenant correlation (privacy concern, ADR-0050 deferred it),
velocity across a member's beneficiaries (needs cross-member joins that
would be expensive at scale).

### D9 -- Permissions: tenant and platform scoped separately.

Four new permissions:

| Permission | Scope | Granted to |
|---|---|---|
| `anomaly.read` | tenant | `tenant_admin`, `manager`, `accountant`, `auditor` |
| `anomaly.manage` | tenant | `tenant_admin`, `manager` |
| `platform.anomaly.read` | platform | `platform_admin` |
| `platform.anomaly.manage` | platform | `platform_admin` |

The split matters: an `auditor` can see alerts (independence of the
audit function) but cannot acknowledge or resolve them (that would
compromise independence). A `teller` sees no alerts at all -- the
alerts contain member PII and transaction details a teller has no
business seeing.

Granted via the same extension-in-`rbac.py` pattern used in Phases
3, 6, and 9.1a.

### D10 -- SAR stub: tag-and-export, not filing.

The `suspicious_activity` boolean on `anomaly_alerts` is set when a
user marks an alert as a SAR candidate. The tagging action itself is
audited. A tenant-level export at `/admin/anomalies/sar-export`
produces a JSON file with all `suspicious_activity = true` alerts
from a date range.

The FIA-approved SAR form (a specific structured format) is not part
of v1. The export is a JSON envelope with the fields a compliance
officer would need to fill the FIA form: suspicious transaction
details, entity details, nature of suspicion, and a narrative field.
The officer downloads the JSON, transcribes into the FIA portal.

Why not full SAR output: the FIA does not publish its SAR template
openly (an analogous situation to NIRA's API in ADR-0021). Building
against an unpublished format is a waste. The stub provides the data;
the human files.

Revisit criteria: if the FIA publishes the SAR format (or provides
it to reporting entities via an API), add the export format.

### D11 -- No automated retention job in v1; alerts persist.

Alerts do not expire in v1. Every alert remains queryable indefinitely.

Rationale:

- **Compliance evidence.** A regulator asking "how many
  suspicious-activity alerts did you raise in Q3 2026?" needs the
  alerts to still exist in Q3 2027.
- **False-positive memory.** A rule that repeatedly fires and gets
  marked false-positive is a signal to tune the rule. That signal
  requires history.
- **Retention volume is small.** At pilot-tenant scale (a few hundred
  events per tenant per day, most of which don't trip a rule), the
  alert table is tiny compared to the transaction tables.

Revisit criteria: if alerts cross 10M rows globally, add an
archive-to-cold-storage rule at 2 years. Not a v1 concern.

---

## Consequences

### Positive

- **Compliance mapping closes two rows.** `AML/CFT -- monitoring` and
  `AML/CFT -- SAR` move from "Phase 9.2a" (meaning "pending") to
  "Phase 9.2a -- done" once this is implemented.
- **T13 residual closes.** The daily `verify_global_chain` task gets a
  companion that raises a `system.audit_chain_break` P1 alert. A
  tampering attempt pages the platform admin *and* is a named
  compliance signal, not just a log line.
- **T23 residual closes.** The `data.dsr_burst` and
  `data.dsr_escrow_read_burst` rules detect abuse of the DSR
  endpoints (ADR-0051), which was called out in ADR-0051's residual
  as needing anomaly detection.
- **T10 residual closes.** The `system.celery_tenant_mismatch` rule
  detects a future regression of the Celery task isolation fix
  (2026-11-03) before it becomes a data-leak incident.
- **Explainable alerts.** Every alert carries a `rule_id` and a
  `detail` JSON that names the numeric thresholds the rule used. A
  compliance officer can read the alert and the rule's documentation
  and understand exactly why it fired.
- **Reuses existing patterns.** RLS, audit listener, permission
  gating, Celery queue, batch schedule -- none is new. Composition
  of what already works.

### Negative

- **New SMTP dependency.** Email delivery requires `Flask-Mail` (or
  equivalent) in `requirements/base.txt`, SMTP configuration in
  `config.py`, and delivery-error handling. Modest but real
  integration cost.
- **Rule maintenance is ongoing.** New rules must be added as new
  event sources appear. Existing rules must be retuned when
  thresholds drift. This is a living system, not a "ship once"
  deliverable.
- **PII in alert details.** A `tx.structuring_threshold` alert's
  `detail` names member IDs, transaction IDs, and amounts. Combined
  with the `members` table join, the alert dashboard can reveal PII
  to any user with `anomaly.read`. Mitigation: `anomaly.read` is
  not granted to any role that does not already have
  `members.pii.read`. This is enforced by convention in the
  seed data, not by a schema constraint. Consider a follow-up
  constraint if this drifts.
- **Daily digest latency.** A P1 alert from 08:00 is not visible to a
  user who checks email but never opens the dashboard until 07:00 the
  next day. The dashboard is real-time; the digest is not. Users
  must be told "check the dashboard for new alerts" in any onboarding
  material.
- **Detection is best-effort.** A rule that fires too narrowly misses
  anomalies; a rule that fires too broadly produces false positives
  that train users to ignore alerts. Getting the balance right
  requires tuning against real tenant data, which does not exist at
  MVP scale. Threshold defaults are educated guesses; they will need
  adjustment.

### Neutral

- Alert volume will be near-zero at pilot scale. Do not interpret
  this as "the system is fine" or as "the system is useless." Small
  tenants have small anomaly surfaces; the system scales with the
  tenant base.
- The `suspicious_activity` tag is a compliance signal, not a legal
  conclusion. Only a human compliance officer files a SAR.
- Batch rules run at 04:00 KLA. A batch-detected anomaly from 02:00
  appears in the 04:00 batch scan and is visible by 04:15. Acceptable
  latency for the batch category (P2/P3 rules, none P1).

---

## Alternatives rejected

### A -- Use only infrastructure monitoring (Prometheus + section 9.2 alerts)

Rejected. Infrastructure alerts do not detect business anomalies.
"HTTP 5xx rate > 1%" catches a crash. "Same member made three
structuring-sized deposits in 24h" catches AML. Section 9.2 is
necessary but not sufficient.

### B -- Machine learning / statistical baseline

Rejected. See D2. At MVP scale, no training data exists; the model
would learn nothing. The explainability requirement of FIA
inspections is the harder constraint: "the model said so" is not
audit-compliant.

### C -- Auto-block / auto-quarantine on detection

Rejected. See D4. A false positive that auto-suspends a member is a
worse outcome than an unacknowledged alert. The cost of a delayed
human decision is low; the cost of an automated wrong decision is
high.

### D -- Real-time paging per alert (Slack/SMS per-alert)

Rejected. See D6. Alert storms flatten the value of real-time
delivery. Daily digest scales linearly with tenant count; per-alert
delivery scales with alert volume, which is nonlinear during an
attack.

### E -- Cross-tenant correlation at v1

Rejected. "Same phone number tried at 5 tenants" would require
platform-wide visibility of login attempts, which is precisely the
data boundary RLS was designed to enforce. The detection value is
real but the privacy cost is too high for v1. Phase 10 or later,
with an explicit consent model.

### F -- Same rule set for all tenants (no per-tenant tuning)

Rejected for v1 but flagged as future scope. A `tx.structuring_threshold`
that fires at 500,000 UGX is right for a mid-sized SACCO and wrong
for a large one. Per-tenant threshold config is a Phase 10 feature:
add a `TenantConfig.settings.anomaly.thresholds` block with rule-ID
keys and default values. Out of v1 scope; the current rule defaults
are tenant-agnostic.

### G -- Alert storage in the audit log only

Rejected. See D5. The audit log has the right durability and
tamper-evidence but the wrong query shape (global, append-only,
RLS-less). A dashboard filtering by tenant + state + severity would
require walking the whole chain. `anomaly_alerts` is a projection
that answers the query; the audit log preserves the durable record.

### H -- Synchronous alert-raising during the triggering transaction

Rejected. The alert must fire **after** the triggering transaction
commits. If the alert is raised in the same transaction and the
transaction rolls back, the alert persists -- a phantom alert. The
`on_event` path runs post-commit via a
`sqlalchemy.event.listens_for(Session, 'after_commit')` hook (see
Implementation snapshot).

### I -- Email every new P1 alert individually

Rejected. See D6. Digest flattening is the point. Revisit if a
tenant with high volume requests it; the per-user preference and
`anomaly.read.realtime` permission are the extension points.

### J -- Store all possible alert detail fields, use a wide column schema

Rejected. A wide fixed schema for `detail` would have to anticipate
every rule's output shape. `JSONB` is the right storage: the rule
defines the shape, and the JSONB column carries it. Queries filter
on `rule_id` and `severity` (indexed), then read `detail` for the
full payload. The cost of `JSONB` (no per-field index without
expression indices) is outweighed by the flexibility.

---

## Implementation snapshot

Files affected in Phase 9.2a:

| File | Role |
|---|---|
| `migrations/versions/00NN_anomaly.sql` | New tables: `anomaly_alerts`, `anomaly_alert_events`; partial unique index; RLS |
| `app/core/anomaly/__init__.py` | Package init |
| `app/core/anomaly/registry.py` | `@register_rule`, `iter_rules()`, `get_rule(rule_id)` |
| `app/core/anomaly/types.py` | `Rule`, `AlertDraft`, `AlertContext` dataclasses |
| `app/core/anomaly/engine.py` | `AnomalyEngine.on_event`, `AnomalyEngine.batch_scan` |
| `app/core/anomaly/rules/transaction_rules.py` | 4 rules per D8 |
| `app/core/anomaly/rules/access_rules.py` | 4 rules per D8 |
| `app/core/anomaly/rules/data_rules.py` | 3 rules per D8 |
| `app/core/anomaly/rules/system_rules.py` | 3 rules per D8 |
| `app/tenants/anomalies/models.py` | `AnomalyAlert`, `AnomalyAlertEvent` ORM models |
| `app/tenants/anomalies/routes.py` | `/admin/anomalies` dashboard + detail + acknowledge/resolve routes |
| `app/tenants/anomalies/permissions.py` | `anomaly.read`, `anomaly.manage` |
| `app/tenants/anomalies/templates/anomalies/` | dashboard.html, detail.html |
| `app/platform/anomalies/routes.py` | `/platform/anomalies` cross-tenant view |
| `app/platform/anomalies/templates/anomalies/` | dashboard.html |
| `app/tasks/anomaly_tasks.py` | `batch_scan_all_tenants` nightly task; `daily_digest` 07:00 task |
| `app/tasks/__init__.py` | Register new tasks |
| `app/extensions.py` | Beat schedule: 04:00 batch scan, 07:00 digest |
| `app/core/security/audit.py` | Add `anomaly_alerts`, `anomaly_alert_events` to `AUDITED_TABLES`; add `celery_tenant_mismatch` hook |
| `requirements/base.txt` | Add `Flask-Mail` |
| `app/config.py` | SMTP configuration |
| `app/tenants/notifications/preferences.py` | Add `anomaly_digest_opted_in` preference |
| `tests/unit/anomaly/test_registry.py` | Decorator, iteration, duplicate-rule detection |
| `tests/unit/anomaly/test_engine_event.py` | Event-driven dispatch, dedup, post-commit timing |
| `tests/unit/anomaly/test_engine_batch.py` | Batch iteration, per-tenant scoping |
| `tests/unit/anomaly/test_rule_transaction.py` | Each transaction rule: positive + negative |
| `tests/unit/anomaly/test_rule_access.py` | Each access rule: positive + negative |
| `tests/unit/anomaly/test_rule_data.py` | Each data rule: positive + negative |
| `tests/unit/anomaly/test_rule_system.py` | Each system rule: positive + negative |
| `tests/integration/test_anomaly_dashboard.py` | Tenant + platform views, permission gating |
| `tests/integration/test_anomaly_workflow.py` | Acknowledge / resolve / false-positive state transitions |
| `tests/integration/test_anomaly_digest.py` | Daily digest is only sent if new alerts exist |
| `tests/integration/test_anomaly_sar_export.py` | SAR-tagged alert export |

`Rule` and `AlertDraft`:

    @dataclass(frozen=True)
    class AlertDraft:
        rule_id: str
        tenant_id: int | None
        category: str
        severity: str
        summary: str
        detail: dict
        dedupe_key: str
        entity_type: str | None = None
        entity_id: int | None = None

    @dataclass(frozen=True)
    class Rule:
        id: str
        category: str
        severity: str
        trigger: str  # 'event' | 'batch'
        fn: Callable

    def register_rule(id, category, severity, trigger):
        def decorator(fn):
            _RULES[id] = Rule(id, category, severity, trigger, fn)
            return fn
        return decorator

    def iter_rules(*, trigger=None, category=None):
        for rule in _RULES.values():
            if trigger and rule.trigger != trigger:
                continue
            if category and rule.category != category:
                continue
            yield rule

`AnomalyEngine.on_event`:

    def on_event(session, event_type, payload):
        ctx = AlertContext(tenant_id=get_tenant_id(), payload=payload)
        for rule in iter_rules(trigger='event'):
            try:
                draft = rule.fn(ctx)
            except Exception:
                logger.exception('rule %s raised', rule.id)
                continue
            if draft is None:
                continue
            _upsert_alert(session, draft)

    @event.listens_for(Session, 'after_commit')
    def _post_commit_scan(session):
        for event_type, payload in session.info.pop('_anomaly_events', []):
            on_event(session, event_type, payload)

The `Session.info['_anomaly_events']` queue is populated by
`GLService.post()`, login handlers, and DSR routes via
`queue_anomaly_event(...)`. The `after_commit` listener drains the
queue. **A rollback discards the queue, so no phantom alerts.**

Verified at sign-off (test cases):

- Registering two rules with the same `id` raises at import.
- `tx.structuring_threshold` fires on three 490,000 UGX deposits in
  24h, does not fire on one 490,000 and one 600,000.
- `access.login_failure_burst` fires on 5 failures in 10 min, does not
  fire on 4.
- `data.dsr_burst` fires on 5 erasures in 1h by the same user.
- `system.celery_tenant_mismatch` fires when a task writes with a
  tenant_id that differs from the contextvar.
- A rolled-back transaction does not produce an alert (D3, D5, H).
- Acknowledgment requires a note; resolution requires a category +
  note.
- Acknowledged alerts no longer appear in the daily digest count.
- Escrow reads by a user with `members.pii.escrow.read` produce a
  `data.dsr_escrow_read_burst` alert if three in 24h.
- A tenant user with `anomaly.read` sees only their own tenant's
  alerts (RLS).
- A platform admin sees all tenants plus system-category alerts.
- A teller receives a 403 on `/admin/anomalies`.
- SAR-tagged alerts appear in the SAR export; non-tagged do not.

---

## Revisit criteria

This decision should be revisited if:

- **An FIA inspection requires a specific SAR format.** Add the export
  format (D10 revisit).
- **Alert volume exceeds 10M rows globally.** Add an archive rule at
  2 years (D11 revisit).
- **A tenant requests per-tenant threshold tuning.** Add
  `TenantConfig.settings.anomaly.thresholds` (Alternative F).
- **A tenant requests real-time paging for P1 alerts.** Add
  `anomaly.read.realtime` permission + per-user preference (D6
  revisit).
- **A cross-tenant correlation opportunity is legally permitted.**
  Revisit Alternative E with a consent model.
- **The rule set proves too noisy on real tenant data.** Retune
  thresholds; the `false_positive` state exists precisely to make
  this measurable.

---

## References

- `docs/08_security.md` -- sections 9.2 (ops alerts), 10 (compliance
  mapping)
- `docs/13_threat_model.md` -- T10, T13, T23
- `docs/03_domain_glossary.md` -- AML, CFT, SAR, FIA definitions
- `docs/01_vision_scope.md` -- FIA/AML obligations
- ADR-0002 -- multi-tenancy via RLS
- ADR-0025 -- maker-checker thresholds (source of
  `tx.structuring_threshold`'s boundary)
- ADR-0028 -- GL posting timing (event source)
- ADR-0049 -- SMS delivery pipeline (notification preference schema)
- ADR-0050 -- portal, USSD, API (login-event source)
- ADR-0051 -- DSR endpoints (source of `data.dsr_burst` and
  `data.dsr_escrow_read_burst`)
- `app/core/security/audit.py` -- the audit listener this ADR extends
  with the `celery_tenant_mismatch` hook
- `app/tasks/audit_verifier.py` -- the daily verifier whose ERROR log
  this ADR promotes to a `system.audit_chain_break` alert
- Anti-Money Laundering Act, 2013 (Uganda)
- FIA AML/CFT Regulations
- S.I. 51/2020 Reg 22 -- committee internal control responsibilities
---

## Revisions

### R1 — 2026-11-03 — `app/core/security/anomaly.py` is dead-code, not live infrastructure

The "What exists today" evidence in this ADR was a content-grep for
`alert|notify_ops|page_oncall`, which cannot see a file whose content
uses different vocabulary. `app/core/security/anomaly.py` (735 bytes)
exists and defines `record_login(user_id, ip)` and
`record_failed_login(user_id)` -- lightweight Redis-backed anomaly
scoring for login events. Same class of blind spot as ADR-0051 R1:
populated files invisible to vocabulary-grep.

Additional finding: **zero call sites** -- `grep record_login|record_failed_login
across app/` returns only the definition file. The helpers were
drafted during planning and never wired. They also call
`redis_client.raw()`, bypassing the tenant namespace prefix that
`NamespacedRedis._ns()` adds, so tenant-scoped use would collide
across tenants.

Resolution:
  - `app/core/security/anomaly.py` is deleted in the commit that
    writes `access_rules.py`. The failure-counter and login-event
    logic goes into `access_rules.py` inline, using
    `redis_client.incr` / `redis_client.setex` (namespaced) directly.
  - The login handler gains a `queue_anomaly_event('access.login_failed', ...)`
    call site in the same commit.

### R2 — 2026-11-03 — Flask-Mail is installed, wired, and running

ADR-0052's "Negative" section named "New SMTP dependency" as a
downside and the Implementation snapshot named
`requirements/base.txt` as the file to add Flask-Mail. Both are wrong.

Discovery:
  - `Flask-Mail==0.10.0` is on line 6 of `requirements/base.txt`
    (installed; verified with `pip list`).
  - `app/extensions.py:23` imports `Mail` and line ~40 instantiates
    `mail = Mail()`.
  - `app/config.py` BaseConfig already declares all eight `MAIL_*`
    keys (lines 158-165).
  - Two live email services:
    `app/tenants/identity/services/email_service.py` and
    `app/tenants/onboarding/services/email_service.py`.
  - `DevConfig` sets `MAIL_SUPPRESS_SEND = True` -- no test-side
    mocking needed.

Resolution: no `pyproject.toml` edit, no `requirements/` edit, no
`config.py` SMTP block. The digest task imports `mail` from
`app.extensions` and `Message` from `flask_mail` exactly as the two
existing email services do. The "New SMTP dependency" downside is
struck from Consequences.

### R3 — 2026-11-03 — Digest opt-in lands on `users`, not `notification_preferences`

ADR-0052 D6 named `app/tenants/notifications/preferences.py` as the
extension point for `anomaly_digest_opted_in`. Two errors:

  1. `preferences.py` does not exist; the file is `models.py`.
  2. The existing `NotificationPreference` model is **member-scoped**
     (unique constraint `ux_notification_preferences_member_channel_event`,
     FK `fk_notification_preferences_member`). Digest recipients are
     **staff users** holding `anomaly.read`, not members.

Resolution: migration 0059 adds `users.anomaly_digest_opted_in`
BOOLEAN NOT NULL DEFAULT false. The digest task filters on
`User.anomaly_digest_opted_in = True AND User.email IS NOT NULL
AND has_permission(user, 'anomaly.read')`. Opt-in toggle appears on
the existing user-profile page (template detail, later turn).

### R4 — 2026-11-03 — Dedupe index does not constrain platform-scope alerts

D5 specifies `UNIQUE (tenant_id, dedupe_key) WHERE state = 'new'`.
This works for tenant-scope alerts. For platform-scope alerts
(`tenant_id = NULL`), PostgreSQL treats NULLs as distinct in unique
indexes, so two platform alerts with the same `dedupe_key` would
both insert. The dedupe contract silently does not apply.

Not fixed in migration 0059:
  - `NULLS NOT DISTINCT` (PostgreSQL 15+) requires confirming the
    production PG version before adoption.
  - Sentinel `dedupe_key` for platform alerts (e.g.
    `platform:<uuid>`) is a rule-engine concern, not a schema
    concern.

The limitation is documented in the migration 0059 docstring.
Platform-scope alerts are rare (system-category, P1). Dedupe of a
chain break within 24h is nice-to-have, not a compliance
requirement. Revisit if operational reality shows duplicate
platform alerts.

### R6 — 2026-11-03 — `access.api_key_export` deferred: no API key infrastructure

Note on numbering: R5 was drafted during initial implementation
(duplicating `get_threshold` in `transaction_rules.py`) and
retracted — the decision to import `maker_checker_service.get_threshold`
directly was already correct against D8 and required no divergence
entry. The sequence skips R5 with no lost decision.

D8 specifies `access.api_key_export` (P2, event): an API key was
created and then used to call an export endpoint within 60 seconds.

Implementation required reading found no `ApiKey` model anywhere in
`app/`. `apikeys.read` appears as a permission string at
`app/core/security/features.py:31`, but there is no storage,
key-generation, key-rotation, or key-usage code. The API surface
under `app/api/v1/` authenticates via JWT session tokens from the
identity login flow; no per-key credential path exists.

Resolution: deferred. When API keys ship, add an `ApiKey` model
(created_at, created_by_user_id, last_used_at, scopes), emit
`access.api_key_created` and `access.api_key_used` events, and add
this rule to detect "key created and used against an export endpoint
within 60s" — a credential-theft signal.

Sign-off criteria when implemented: positive test creating+using a
key within 60s against an export; negative test using it after 60s.

### R7 — 2026-11-03 — `access.cross_tenant_attempt` deferred: no access-denial audit

D8 specifies `access.cross_tenant_attempt` (P1, batch): five or more
permission-denial events for the same user in 10 minutes, where the
denied resource belongs to a different tenant.

Implementation required reading found no access-denial audit trail.
Grep for `access_denied|permission_denied|forbidden` across `app/`
returns only error-code strings in `app/api/v1/errors.py` and
`app/api/v1/middleware/rbac.py`, plus two business-logic refusal
codes. `require_permission` raises 403s that are flashed and
rendered, but never recorded as structured audit rows.

Resolution: deferred. When access-denial auditing ships, add a
`user_access_denied` signal (parallel to `app/signals.py:70`'s
`user_login_failed`), a subscriber writing
`entity='access_denied'` rows to `audit_log`, and this rule to
detect cross-tenant bursts.

Sign-off criteria when implemented: positive test with 5 cross-tenant
403s in 10 min; negative test with 4.

Note: T10 (RLS bypass) read-side detection remains open until R7 is
implemented. The `system.celery_tenant_mismatch` write-side check
(Turn 9) is the other half.
### R8 — 2026-11-03 — Anomaly dispatch uses a fresh session, not the triggering one

D3 and Alternative H specify that alert evaluation happens **after**
the triggering transaction commits, via an `after_commit` listener.
The first implementation called `AnomalyEngine.on_event` (which
commits its own alert writes) on the same scoped session that was
mid-commit. SQLAlchemy raises:

    InvalidRequestError: This session is in 'committed' state; no
    further SQL can be emitted within this transaction.

Every event dispatch failed silently (caught by the outer per-event
try/except and logged, but no alert landed). Smoke test showed
`failed_logins` advanced to 5 but `anomaly_alerts` stayed empty.

Resolution: `_post_commit_scan` now opens a **fresh** `Session` on
`db.engine` for the anomaly dispatch. The RLS listener
(`before_cursor_execute` on `Engine`) applies to the fresh session
identically — tenant context is preserved because it lives on the
contextvar, not on the session. `AnomalyEngine.on_event` and
`batch_scan` gained a `session=None` parameter: `None` means the
scoped session (tests, direct callers); an explicit session means
the caller owns the transaction boundary.

On per-event dispatch failure, `fresh.rollback()` is called before
continuing to the next event so a single bad payload cannot poison
the batch.

Revisit: if a subsequent requirement (e.g., returning alerts through
the same transaction as the trigger) forces same-session writes, D3's
post-commit contract must be renegotiated. Not on the table for v1.

### R9 — 2026-11-03 — `data.audit_export_burst` deferred: no audit-export feature

D8 specifies `data.audit_export_burst` (P3, batch): five or more
audit-log exports by the same user within 24 hours.

Implementation required reading found:

  - **No audit-export feature exists.** Grep across `app/` for
    `audit.*export|export.*audit|audit.*csv|audit.*download`
    returns zero hits. There is no route, service, or permission
    that produces a download of audit-log rows.
  - `audit_log` itself exists and is queryable via the audit
    viewer (`/audit/...` routes), but nothing aggregates it into
    an exportable artifact or logs the export action.

The rule needs an event or a persistent record of each export
(user_id, timestamp). Without the feature, there is nothing to
detect. Same rationale as R6 (`access.api_key_export`) and R7
(`access.cross_tenant_attempt`): build the detection around the
capability, not the reverse.

Resolution: deferred. When audit-export ships, add:
  - `AuditExportService.export(user_id, filters)` that writes a
    CSV/JSON and returns it; the route at `/audit/export` calls it
  - `queue_anomaly_event('data.audit_export', {'user_id': ..., 'filters': ...})`
    before the response is returned
  - This rule then batch-queries `audit_log` for `action='export'`
    OR queries a new `audit_exports` table if one is created, grouping
    by user within 24h

Sign-off criteria when implemented: a test that performs 5 exports
in 24h for one user and confirms the rule fires; and a negative test
with 4 exports that confirms silence.

### R10 — 2026-11-03 — Model-migration column parity gap in `users`; drift test blind spot

Migration 0059 added `users.anomaly_digest_opted_in` (D6 + R3). The
model `app/tenants/identity/models.py::User` was NOT updated to
declare the matching column. Every code path that reads the attribute
would have failed with `AttributeError` on first use.

Discovery: Turn 10 pre-reads surfaced the gap. Fixed in the same turn
by adding:

    anomaly_digest_opted_in = db.Column(
        db.Boolean, nullable=False, default=False
    )

**Why the drift test did not catch it.** The parity test
`tests/architecture/test_schema_matches_migrations.py::test_every_db_column_exists_in_the_metadata`
inspects `db.engine` after `create_app("test")`. The test-suite
fixtures rebuild the schema from `db.metadata` (models only), which
removes any migration-added columns that have no model counterpart.
The drift test therefore compares model-built-DB to model-metadata --
two views of the same thing, structurally blind to migration-only
additions. Production, which uses `alembic upgrade head`, has the
column; test, which uses `db.create_all()`, does not. Divergence is
invisible to every test that runs against the test DB.

**Verification of the fix.** The digest smoke test in Turn 10 exercises
`User.anomaly_digest_opted_in` against the model-built test DB (which
now has the column because the model declares it) AND against the
production-shaped access path (the attribute name). If either were
wrong, the smoke test would fail with `AttributeError` or
`ProgrammingError`.

**Structural fix deferred.** The drift test should build its
comparison DB from `alembic upgrade head` (not `db.create_all()`),
and its model fixture should reflect the migrated schema. That is a
test-infrastructure change, not a code change. Documented as
follow-up debt in the handoff's trap log. Revisit criteria: when a
second column lands in this same blind spot, prioritize the fix.

### R11 — 2026-11-03 — Anomaly permissions granted in Turn 10, not Turn 5

D9 lists four permissions (`anomaly.read`, `anomaly.manage`,
`platform.anomaly.read`, `platform.anomaly.manage`) and prescribes
role grants (tenant_admin + manager + accountant + auditor for
read; tenant_admin + manager for manage; platform_admin for the
platform-scope pair).

`app/tenants/anomalies/permissions.py` was written in Turn 5 with
the constants. `app/core/security/rbac.py` — the file that actually
maps permissions to roles — was NOT updated in Turn 5 or at any
point before Turn 10. `has_permission(user, "anomaly.read")` returned
False for every role.

Discovery: Turn 10's digest test failed at
`skipped_no_recipients=1` with the alert and user both present. Root
cause traced to `has_permission` returning False, then to the missing
`_PHASE9_ANOMALY_PERMISSIONS` block.

Resolution: added `_PHASE9_ANOMALY_PERMISSIONS` at Turn 10 in the
same shape as `_PHASE9_REGULATORY_PERMISSIONS`. Verified by asserting
`has_permission` for tenant_admin, auditor, and teller. Without this,
the digest task would run forever sending zero emails, and the
dashboard routes (Turns 11-12) would return 403 to every user
including tenant_admin.

Lesson: **a new permission constant is not a granted permission.**
`permissions.py` is a naming convention; `rbac.py` is the enforcement
graph. Both must be edited together, verified by an explicit
`has_permission` assertion, before any route gate is added.

### R14 — 2026-11-03 — Session.get() bypasses ORM tenant filter; test DB RLS gap

Discovered while writing the cross-tenant anomaly detail test (Turn 11).
The test created an alert with `tenant_id=2`, then issued
`GET /admin/anomalies/{id}` from tenant 1. The route returned 200 with
the other tenant's alert body.

Three contributing causes, all real:

**1. `Session.get()` bypasses the ORM tenant filter.** The
`_filter_by_tenant` listener on `do_orm_execute` injects
`WHERE tenant_id = current` into SELECTs. `Session.get()` in
SQLAlchemy 2.0 emits a special row-privileged SELECT that does not
fire `do_orm_execute` when the object isn't in the identity map.
Route handlers using `db.session.get(AnomalyAlert, alert_id)` are
therefore not protected by the ORM filter. Affects any route that
does cross-tenant reads through `Session.get()`.

**2. RLS not enforced in the request cycle despite the policy being
present.** Independent DB-level verification (Turn 11, Block 2) shows
`pg_class.relrowsecurity=true`, `relforcerowsecurity=true`, and a
policy `{table}_tenant_isolation` on `anomaly_alerts` -- and yet the
request returned the cross-tenant row. The mechanism is not fully
diagnosed (candidate: `SET LOCAL` in `_apply_rls_before_cursor_execute`
failing silently in the request's cursor-execute path); documented as
follow-up.

**3. `TENANT_TABLES` in `app/conftest.py` did not include the
Phase 9.2a tables** (member_dsr_requests, member_pii_escrow,
anomaly_alerts, anomaly_alert_events). The test DB, which rebuilds
from `db.create_all()` + `_apply_rls()`, had no policies on these
tables until this turn's fix. This is the second recurrence of the
exact same pattern as ADR-0049 R2 (group tables, migrations
0044-0046). Fixed in this commit by adding the four tables to
`TENANT_TABLES`. `_apply_rls()` in production migrations was already
correct; only the test infrastructure was incomplete.

**Fix applied (this commit)**:

- Added the four Phase 9.2a tables to `TENANT_TABLES`.
- Changed `app/tenants/anomalies/routes.py` detail / acknowledge /
  resolve / false_positive handlers to use
  `db.session.query(AnomalyAlert).filter_by(id=alert_id).first()`
  instead of `db.session.get(AnomalyAlert, alert_id)`. This fires
  `do_orm_execute`, allowing `_filter_by_tenant` to inject the tenant
  filter as defense in depth.

**Fix deferred**:

- Diagnosing why RLS is not filtering during the request. RLS is a
  defense-in-depth layer -- the ORM filter is the primary boundary
  for route-level reads. Both should work; for now only the ORM
  layer is confirmed. The trap is scheduled for a future hardening
  session (see R15).
- Auditing other routes for `db.session.get()` on `TenantMixin`
  models. Candidates: `app/tenants/members/routes.py`,
  `app/tenants/audit/routes.py` (DSR-related), and any DSR route that
  reads `MemberPiiEscrow` by id.

**Revisit criteria**: any route using `db.session.get()` on a
`TenantMixin` model is R14-affected until RLS is confirmed working
in the request path. The ORM-filter fix (`.query().filter_by().first()`)
is a code change per route.


### R15 — 2026-11-03 — Drift test does not check RLS policies

Following R14: there is no automated check that every `TenantMixin`
model's table has an RLS policy in either the test DB (after
`create_all` + `_apply_rls`) or a migration-built DB.

`tests/architecture/test_schema_matches_migrations.py` verifies
column, check-constraint, unique-constraint, and FK parity between
models and migration-built DB. It does **not** verify
`pg_class.relrowsecurity = true` or that `pg_policies` contains the
expected `{table}_tenant_isolation` entry.

Result: any migration adding a `TenantMixin` model without adding the
table to `TENANT_TABLES` produces a test DB with no RLS policies --
and every test passes because the ORM `TenantMixin` filter hides the
gap for `query().filter()` reads.

**Two documented incidents of this class**:
  - ADR-0049 R2: group tables (migrations 0044-0046)
  - ADR-0052 R14: DSR + anomaly tables (migrations 0057, 0059)

**Fix to schedule** (not this turn): add
`test_every_tenant_model_has_rls` to the drift test file:

  1. Enumerate ORM classes inheriting `TenantMixin`
  2. Query `pg_class.relrowsecurity` for each `__tablename__`
  3. Assert `relrowsecurity = true` OR table in a documented
     `RLS_EXEMPT_TABLES` set (`audit_log`, `tenants`, and any future
     intentional exceptions)
  4. Additionally query `pg_policies` and assert at least one policy
     per RLS-enabled table

~20 lines. Deferred pending a session dedicated to test infrastructure
hardening. **Revisit**: when the next tenant-scoped table lands, or
when Phase 9.2a closes -- whichever comes first. Two incidents is
enough; a third would be indefensible.

### R16 — 2026-11-03 — RLS not filtering during request despite being applied (CLOSED by R14 + R17)

RLS is confirmed applied at the DB level (Turn 11 Block 2 verification:
`pg_class.relrowsecurity=true`, `relforcerowsecurity=true`,
`anomaly_alerts_tenant_isolation` policy present, correct predicate).
Despite this, a request from tenant 1 could read a tenant 2 alert
before the route-level ORM filter was added (see R14).

This is a **separate finding from R14**. R14's fix (route-level
`.query().filter_by()`) restores the ORM filter as primary boundary.
But RLS -- the defense-in-depth layer that catches what the ORM layer
misses -- is not functioning in the request path. That is not the
intended behavior.

**Not diagnosed in this session**. Candidates:
  - `_apply_rls_before_cursor_execute` in `app/core/models/base.py`
    catches exceptions around `SET LOCAL app.current_tenant` and
    passes silently (`except Exception: pass`). If `SET LOCAL` fails
    inside the request's cursor-execute path (e.g., first statement
    of a fresh transaction), RLS sees `current_setting('app.current_tenant')`
    as empty and the policy predicate evaluates to NULL, which filters
    nothing for the platform-admin branch but should filter everything
    for tenant comparison... unless `is_platform_admin` is somehow
    true.
  - Alternative: `before_request` step 3 in `app/__init__.py` sets
    `SET LOCAL app.current_tenant = {tid}` on `db.session`, but the
    route query may run on a different connection.
  - Alternative: the `test_client` sets `Host:` per request, but the
    `_apply_rls_before_cursor_execute` may fire before `_before` has
    set the tenant contextvar.

**Priority**: P1 -- this is a defense-in-depth gap, not an active
exploit (route ORM filters catch it in the routes we've audited).
But "we do not know why RLS is not enforcing" is not an acceptable
end state for a compliance system.

**Fix deferred to a dedicated hardening session**. Requirements:
  - Reproduce in a controlled setting (minimal request, fresh DB
    session, instrumented listener, log `SET LOCAL` every statement)
  - Compare dev vs test behavior
  - If confirmed, fix the listener OR the policy predicate
  - Add a DB-level regression test that exercises RLS through the
    actual request path (not just direct SQL)

**Revisit criteria**: before the anomaly arc (ADR-0052) closes, or
before Phase 9.2a declares done. Not this session.

### R17 — 2026-11-04 — R16 closed by R14; RLS confirmed filtering in request path

Follow-up investigation session. The original R16 observation was
made on 2026-11-03 during Turn 11, **before** R14's `TENANT_TABLES`
fix landed. At that moment:

    pg_class.relrowsecurity = false
    pg_policies             = []  (empty)

The 200-on-cross-tenant-read was not a bug in RLS-in-request; it was
a bug in R14 (the test DB schema was built from `create_all()` and
`_apply_rls()`, and the Phase 9.2a tables weren't in `TENANT_TABLES`,
so RLS was never applied to them in the test DB).

After R14's fix (four tables added to `TENANT_TABLES`), RLS is
applied AND it filters correctly. Verified by script at HEAD
`5eb413c`:

    Tenants: A=5, B=6. Alert B id=3
    get_tenant_id(): 5
    is_platform_admin(): False
    DB current_setting('app.current_tenant'): '5'
    DB current_setting('app.is_platform_admin'): 'false'
    Session.get() sees alert B: False
    query().filter_by() sees alert B: False

Both paths filter. RLS is functioning.

**Conclusion**: R16 was a symptom of R14, not a separate bug. The
"RLS not filtering despite being applied" hypothesis was wrong --
RLS wasn't applied at the time of observation. Once applied, it
works.

**Closed by**: R14 (TENANT_TABLES fix) + verification in this revision.

**Regression protection**: `tests/security/test_rls_request_path.py`
uses `Session.get()` (which bypasses the ORM tenant filter per R14)
to test RLS alone. If RLS stops filtering in any future change, that
test fails before a cross-tenant leak can reach a real route.

**Consequence for R14's residual**: R14 said "audit every route for
`db.session.get()` on TenantMixin models." With RLS confirmed
filtering, that audit is now defense-in-depth, not a security
requirement. Routes that use `.query().filter_by()` (anomaly
dashboard, platform dashboard) are belt-and-braces. Routes that use
`Session.get()` are still safe -- RLS catches the case. The audit
remains worth doing for consistency, downgraded from P1 to P3.

**Consequence for ADR-0052 priorities**: R16 was the only P1 on the
anomaly arc's debt register. With it closed, the remaining debt
(R6, R7, R9, R15, R14-residual) is P2-P3. The next session can
proceed to the remaining Phase 9.2a deliverables (retention jobs,
egress monitoring, SBOM, breach runbook, sub-processor list,
compliance checklist) without a live P1 concern.
