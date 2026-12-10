# ADR-0049: SMS delivery pipeline

- **Status:** Accepted (implemented Phase 7, tagged v0.16.0-phase7-sms)
**Date:** 2026-10-22
**Supersedes:** None
**Superseded by:** None
**Depends on:** ADR-0048 (Celery task infrastructure bootstrap)

---

## Context

ADR-0048 establishes the Celery task infrastructure. This ADR designs the
SMS delivery pipeline that sits on top of it: schema, gateway adapter,
event taxonomy, opt-in, quota, and retry semantics.

### Pre-flight findings (verified by grep, 2026-10-22)

| Finding | Reality | Impact on this ADR |
|---|---|---|
| Africa's Talking config vars | AFRICASTALKING_USERNAME / API_KEY / SENDER in app/config.py | Gateway pre-committed; do not re-litigate |
| Member phone | phone_enc (LargeBinary) + phone_hash (String(64)), no opt-in column | Opt-in table is new; phone decrypts from phone_enc |
| Feature flag system | TenantFeatureFlag + FeatureService, fully built | SMS toggle = one flag entry ("sms_enabled") |
| notifications module | models.py, routes.py, forms.py, blueprint.py all 0 bytes | Greenfield; templates/preferences.html exists but is unreachable |
| notifications/services/sms_service.py | 0 bytes | Build from scratch inside the existing path |
| app/tasks/notification_tasks.py | 0 bytes, routed to "notify" queue | Task added here (after ADR-0048 lands the bootstrap) |
| Migration head | 0046_group_shareout_funds | Next migration is 0047 |

### Out of scope (named for clarity, not built here)

- USSD menus
- Mobile money integration (MoMo)
- Two-way SMS conversations (inbound commands)
- Per-member language preferences
- Gateway-side delivery receipts via webhook
- Multi-channel dispatch (email, push) - notification_preferences is
  designed to be reusable, but only the "sms" channel is implemented
- SACCO-edition SMS events (this ADR ships group-edition events first)

---

## Decisions

The six product/design decisions were made before drafting. Each is called
out with rationale so it can be revisited with evidence.

### Decision 1: Opt-in granularity - per-event, with critical non-opt-outable

**Choice:** Members can opt in/out per event code. Four of the five v1
events are mark "critical" and are non-opt-outable: loan_approved,
loan_overdue, fine_applied, shareout_computed. Only meeting_reminder is
fully opt-outable.

**Rationale:** Loan approval and fine notices are transactional
disclosures - the member has a right to know. Meeting reminders are
convenience. Conflating them forces a bad choice (all-or-nothing would
either spam members who only wanted transactional SMS, or deny them the
notices they need).

**Alternative rejected:** All-or-nothing. Simpler but alienates members who
turn off everything after the first reminder they did not ask for.

### Decision 2: Phone source - phone_enc, decrypt per send

**Choice:** Every outbound SMS decrypts from members.phone_enc. No plaintext
phone column is added.

**Rationale:** phone_enc is already the encryption boundary for member PII.
Adding a plaintext mirror column would leak PII through any DB dump and
break the existing encryption discipline. Decryption cost is negligible at
SMS volume.

**Implementation note:** Gateway request logs must never persist decrypted
phone numbers. The request_body column of sms_delivery_log is redacted
(phone replaced with a hash).

### Decision 3: Opt-in storage - new notification_preferences table

**Choice:** New table notification_preferences(tenant_id, member_id,
channel, event_code, opted_in, ...). No column added to members.

**Rationale:** Future-proof for email, push, in-app. A column on members
would need to be re-designed the first time a second channel is added.
Table also carries audit fields (opted_in_at, opted_out_at, source,
actor_user_id) that a column cannot express cleanly.

**Alternative rejected:** Column on members (too narrow); sms_opt_in table
(too channel-specific).

### Decision 4: Delivery log retention - 1 year

**Choice:** sms_delivery_log rows retained for 12 months, then purged by a
nightly job.

**Rationale:** Uganda UMRA regulatory questions often look back 6-12
months. 1 year is the safe minimum. 90 days would be cheaper but risks
regulatory friction. Forever would be an unbounded storage cost on an
event-heavy table.

**Implementation note:** The purge job is a new task in app/tasks/
(retention_tasks.py, currently 0 bytes) - Phase 7.4 or later. Not part of
this ADR's migration, but the schema supports it (created_at indexed).

### Decision 5: Cost accounting - sms_usage table

**Choice:** New sms_usage(tenant_id, period, sent_count, failed_count,
cost_ugx) aggregated by calendar month. Unique on (tenant_id, period).

**Rationale:** Auditable, drives billing, supports quota enforcement, and
survives sms_delivery_log purge (the delivery log rolls off after a year;
the usage aggregate is retained longer for billing history).

**Alternative rejected:** Quota as a column on tenant_configs. Not
auditable, no history, no per-month view.

### Decision 6: Test strategy - mock adapter, never hit Africa's Talking

**Choice:** All tests mock the AfricaTalkingAdapter class. Integration
tests use the memory:// Celery broker from the existing test config.
CI never makes a real HTTP call to Africa's Talking.

**Rationale:** Gateway outages should not fail CI. Gateway behavior is
not our contract to test. Staging / manual verification catches real
gateway integration issues.

**Implementation note:** A single manual smoke-test script is provided in
docs/14_runbook.md (send one real SMS via a tenant-scoped env var).
Not automated.
---

## Schema (migration 0047_sms_delivery)

Four new tables, all with strict RLS (tenant-scoped).

### sms_outbox

The queue of pending SMS. Each row is one message to one recipient.
Written by event sources (inside their own transaction - the outbox
pattern guarantees at-least-once delivery even if the transaction retries).

| Column | Type | Notes |
|---|---|---|
| id | BigInteger PK | |
| tenant_id | BigInteger FK tenants | RLS strict |
| recipient_member_id | BigInteger FK members nullable | Null for non-member recipients (future) |
| phone_enc_snapshot | LargeBinary | Phone at enqueue time; protects against later member phone changes |
| template_code | String(60) | e.g. "loan_approved" |
| context_json | JSONB | Template variables (member name, amount, due date, ...) |
| status | String(20) | pending / sending / sent / failed / dead_letter |
| scheduled_for | Timestamptz | Immediate = now; reminders batched to next 08:00 |
| attempt_count | SmallInteger | Increments per attempt |
| last_attempt_at | Timestamptz nullable | |
| last_error | Text nullable | Last failure reason (redacted) |
| dedupe_key | String(120) nullable | Idempotency key; unique per tenant if set |
| created_at, updated_at | Timestamptz | TimestampMixin |

Indexes: (tenant_id, status, scheduled_for) for the poller scan;
unique (tenant_id, dedupe_key) where dedupe_key is not null.

### sms_delivery_log

One row per delivery attempt. Immutable. Retained 1 year.

| Column | Type | Notes |
|---|---|---|
| id | BigInteger PK | |
| tenant_id | BigInteger FK tenants | RLS strict |
| outbox_id | BigInteger FK sms_outbox | |
| attempt_number | SmallInteger | 1, 2, 3... |
| gateway | String(30) | "africastalking" |
| gateway_message_id | String(120) nullable | From AT response |
| request_body | JSONB | Redacted (phone hashed) |
| response_body | JSONB | From AT |
| http_status | SmallInteger nullable | |
| status | String(20) | ok / error / timeout |
| error_message | Text nullable | Redacted |
| created_at | Timestamptz | Indexed for retention purge |

### notification_preferences

Per-member, per-channel, per-event opt-in. A row's presence means the
preference has been explicitly set; absence means "use the default"
(opt-in for non-critical events, opted-in-by-default for critical events
that cannot be turned off anyway).

| Column | Type | Notes |
|---|---|---|
| id | BigInteger PK | |
| tenant_id | BigInteger FK tenants | RLS strict |
| member_id | BigInteger FK members | |
| channel | String(20) | "sms" (future: "email", "push") |
| event_code | String(60) | Matches template_code; "*" for blanket |
| opted_in | Boolean | true = receive |
| opted_in_at | Timestamptz nullable | |
| opted_out_at | Timestamptz nullable | |
| source | String(30) | "web" / "officer" / "sms_reply" (future) |
| actor_user_id | BigInteger FK users nullable | Officer who changed it, if any |

Unique: (tenant_id, member_id, channel, event_code).

### sms_usage

Monthly aggregate. Retained longer than delivery log (billing history).

| Column | Type | Notes |
|---|---|---|
| id | BigInteger PK | |
| tenant_id | BigInteger FK tenants | RLS strict |
| period | Date | First of month, e.g. 2026-10-01 |
| sent_count | Integer | Successful sends |
| failed_count | Integer | Failed and dead-lettered |
| cost_ugx | Numeric(12, 2) | Accumulated cost |
| last_updated | Timestamptz | |

Unique: (tenant_id, period).

---

## Event taxonomy v1 (four events, group edition)

Start small. Four events cover the real ROI. Adding events later is a
one-file template change plus an enqueue call - cheap. Starting with 20
events locks the design before real usage.

| Event | Trigger | Timing | Critical? |
|---|---|---|---|
| loan_approved | GroupLoanService.approve_and_disburse, post-commit | Immediate | Yes |
| meeting_reminder | GroupMeeting scheduled 24h before, nightly batch | Daily 08:00 | No (opt-outable) |
| fine_applied | FineService.apply, post-commit | Immediate | Yes |
| shareout_computed | ShareoutService.compute, post-commit | Immediate | Yes |

loan_overdue was in the earlier list but pushes to v2 - it needs its own
nightly job design (which days trigger, escalating messages) and is
better scoped after v1 is live.

SACCO-edition events (loan approval for SACCO loans, etc.) are v2. They
reuse the same tables and adapter; only the enqueue call site differs.

### Enqueue call site pattern

Every event source enqueues inside its own transaction, immediately before
commit:

    sms_outbox = SmsOutbox(
        tenant_id=_tid(),
        recipient_member_id=member.id,
        phone_enc_snapshot=member.phone_enc,
        template_code="loan_approved",
        context_json={"amount": str(loan.principal), "due": ...},
        status="pending",
        scheduled_for=datetime.now(timezone.utc),
        dedupe_key=f"loan_approved:{loan.id}",
    )
    db.session.add(sms_outbox)
    # ... existing commit

If the commit fails, no SMS is sent. If the commit succeeds, the outbox
row exists and Celery eventually delivers it (at-least-once).

### Dedupe semantics

dedupe_key prevents double-sends on retried transactions. Format:
"{event_code}:{entity_id}". For loan_approved the key is
"loan_approved:42" - a second enqueue for the same loan is a no-op via
the unique constraint (or pre-check).

---

## Gateway adapter design

### SmsService (notifications/services/sms_service.py)

Channel-agnostic entry points:

- enqueue(event_code, member, context, dedupe_key=None) - writes sms_outbox row
- send(outbox_id) -> DeliveryResult - called by the Celery task; reads
  outbox row, checks opt-in, decrypts phone, calls adapter, writes log,
  updates outbox, updates usage

send() checks opt-in before dialing the gateway. A member who opted out
of meeting_reminder still gets a delivery_log row with status="skipped_opt_out"
(useful audit trail; no cost incurred).

### AfricaTalkingAdapter (notifications/services/africastalking_adapter.py)

Thin wrapper. Single method:

    class AfricaTalkingAdapter:
        def send(self, to_phone: str, message: str) -> GatewayResponse:
            ...

Responsibility: HTTP call to AT, parse response, return a normalized
GatewayResponse (message_id, http_status, raw_response, error). No retry
logic inside the adapter - the Celery task owns retry.

Credential source: AFRICASTALKING_USERNAME, AFRICASTALKING_API_KEY,
AFRICASTALKING_SENDER from app.config (already present).

Secret discipline: request_body / response_body logs redact both the API
key and the plaintext phone. Test asserts the redaction.

### Template storage

File-based Jinja templates under
app/tenants/notifications/templates/sms/{event_code}.txt.

Example - loan_approved.txt:

    Hi {{ first_name }}, your loan of UGX {{ amount }} has been approved.
    Due {{ due_date }}. Reply HELP for options.

Rationale: templates are content, but Jinja files are testable and
version-controlled. Per-tenant override via DB is a v2 feature. The
templates/preferences.html file that exists in the module is preserved
as the opt-in UI (reached via new routes in this ADR).
---

## Retry semantics

The Celery task deliver_sms(outbox_id) runs in the "notify" queue.

Attempt 1: immediate after enqueue (or scheduled_for).

On failure (HTTP error, timeout, or AT 4xx/5xx):

- attempt_count increments; last_attempt_at and last_error set
- status stays "pending"
- Re-enqueue with exponential backoff: 60s, then 300s, then 900s
- After 3 failed attempts: status = "dead_letter", no more retries
- dead_letter surfaces in the admin UI (Phase 7.4); officers can manually
  retry per-row

Success: status = "sent"; delivery_log row added; sms_usage.sent_count += 1;
sms_usage.cost_ugx += per-SMS price.

Failure that is permanent (invalid phone format, opted-out at send time):
status = "failed" or "skipped_opt_out" (as appropriate); no retry.

Retry budget: 3 attempts over ~21 minutes. Worse cases than that are
better handled by the officer via the admin UI than by the poller.

### Poller behavior

Two sources enqueue:

1. Event sources (loan approval etc.) - immediate, scheduled_for = now()
2. Nightly batch (meeting reminders) - enqueued with scheduled_for = next
   08:00, picked up by the same poller

Poller task: every 60 seconds, scan sms_outbox for status=pending AND
scheduled_for <= now(). For each row, dispatch deliver_sms.delay(row_id).
Use select-for-update-skip-locked to prevent duplicate dispatch on
multiple workers.

---

## Quota and cost

Per-tenant monthly quota enforced at enqueue time (not send time).
Enqueueing an SMS that would push the tenant over quota marks the row
status="quota_exceeded" and does not dispatch.

Quota tiers:

| Plan | SMS/month |
|---|---|
| free | 50 |
| standard | 500 |
| pro | unlimited (soft cap alerts at 5000) |

Per-SMS price (Uganda AT rates): 30 UGX (roughly). Configurable via
config.SMS_UNIT_COST_UGX. Accumulated to sms_usage.cost_ugx.

Quota check reads sms_usage for the current period. On the first
enqueue of a period, if no row exists, insert one with zero counts.

### Kill switches

Tenant-level: TenantFeatureFlag("sms_enabled") - default off; officer
turns on when ready. FeatureService.is_enabled() check inside
SmsService.enqueue().

Global: config.SMS_ENABLED (default true in prod, false in test).
Second kill switch for emergency rollback.

---

## Rollout plan (Phase 7.1 - 7.4)

Each sub-phase is one commit, tested in isolation before the next.

**7.1** - Migration 0047_sms_delivery + models. No service code. Test:
create one of each row type, verify RLS strict, verify defaults.

**7.2** - SmsService + AfricaTalkingAdapter + templates. No Celery
integration yet - SmsService.send() callable synchronously. Test: mock
adapter, assert enqueue and send round-trip.

**7.3** - app/tasks/notification_tasks.py: deliver_sms task + poller.
Integration test: enqueue, run poller eagerly, mock adapter, assert
delivery_log row.

**7.4** - Wire enqueue calls into four event sources. One commit each.
Admin UI: quota dashboard, delivery log viewer, per-member opt-in toggle
built around the existing templates/preferences.html.

**7.5 (optional, later)** - Retention purge task; SACCO-edition events;
two-way SMS commands; USSD.

---

## Test strategy

- **Unit (services)**: mock AfricaTalkingAdapter at the boundary.
  - SmsService.enqueue writes correct sms_outbox row
  - SmsService.send respects opt-in (asserts status="skipped_opt_out")
  - SmsService.send updates sms_usage counts
  - Quota enforcement blocks enqueue at limit
- **Unit (adapter)**: HTTP call is mocked (requests.post patched);
  response parsing, error handling, redaction logic
- **Integration (Celery)**: memory:// broker, task_always_eager=True
  - deliver_sms executes against mocked adapter
  - Poller picks up scheduled_for <= now() rows
  - Retry produces attempt_count increments
  - Dead-letter after 3 failures
- **Integration (end-to-end)**: one test per event source
  - Approve a loan, assert sms_outbox has loan_approved row
  - Compute shareout, assert sms_outbox has shareout_computed row
  - This test uses GroupSecretary + a real meeting lifecycle
- **Never in CI**: real Africa's Talking calls. Manual smoke script in
  docs/14_runbook.md asserts one real send works, run by an operator with
  a live API key on staging only.

Test count forecast: ADR-0049 implementation adds ~25-30 tests across
Phase 7.1-7.4.

---

## Consequences

**Positive:**
- At-least-once SMS delivery via outbox - no lost messages on transaction
  retries
- Audit trail satisfies regulator questions ("did you notify member X?")
- Cost/quota model is auditable and drives billing
- Opt-in per-event is member-friendly; critical notices cannot be
  accidentally disabled
- Adapter isolation means swapping Africa's Talking for Twilio/Vonage is
  a single-file change

**Negative / risk:**
- Retry semantics are at-least-once, not exactly-once - duplicate SMS
  possible in rare edge cases (worker crash mid-send). Mitigation:
  dedupe_key + AT-side idempotency (AT does not support idempotency
  tokens today; acceptance is documented)
- Cost of SMS at scale: 1000 VSLAs x 19 meetings x 20 members x 30 UGX =
  11.4M UGX/month of reminders. Quota model prevents runaway spend but
  does not solve economics - pricing discussion is a business decision,
  not an ADR decision
- sms_delivery_log at 1 year retention is still a large table; index on
  created_at is required
- Gateway outage blocks all sends; retry budget is ~21 minutes. Longer
  outages require manual officer intervention via admin UI

---

## Open questions

These do not block Phase 7.1 but should be resolved before Phase 7.4:

1. Does Africa's Talking return a delivery receipt (delivered vs failed
   downstream)? If yes, v2 adds a webhook endpoint to update
   delivery_log.status - not in this ADR.
2. How does quota reset interact with tenant billing cycle? Calendar
   month vs fiscal month vs billing day. Default: calendar month for
   simplicity; revisit if billing demands otherwise.
3. Should officers see per-member delivery history (member detail page
   with SMS log) or only aggregate delivery log? v1: aggregate only.
4. Meeting reminders - one SMS 24h before, or two (48h + 2h)? Default
   one 24h before; measure response rate; adjust in v2.

---

## Revision history

| Rev | Date | Change |
|---|---|---|
| (draft) | 2026-10-22 | Initial draft after pre-flight + six decisions |
---

## R1 (2026-10-22): event-source reality check

Implemented in Phase 7.4a (fine_applied) and 7.4b (loan_approved,
shareout_computed). Two drift corrections against the Decision /
Event-taxonomy text above:

1. **`shareout_computed` trigger is `ShareoutService.create_run`, not
   `compute`.** No `compute()` method exists; `create_run()` is the
   entry point that computes the pool, runs Hamilton allocation, and
   writes `GroupShareoutPayout` rows. The event name is retained for
   code stability; only the trigger point in this ADR's table is
   corrected.

2. **`loan_approved` fires at `approve_and_disburse`.** There is no
   separate approval-only method — approval and disbursement are one
   atomic operation. The template reads "was approved"; cash is
   disbursed in the same transaction, so this is honest. A future
   split into two events (approved → notified; disbursed → separately
   notified) would double SMS volume per loan for negligible member
   value; not pursued.

3. **Meeting reminder cadence** deferred. ADR text describes a nightly
   batch enqueuing 24h before each meeting. That is a **poller task**
   (like `dispatch_due_sms`), not an event source — it scans
   `group_meetings` for tomorrow's dates and enqueues per member.
   Ships separately from Phase 7.4b because it needs its own
   pre-flight (meeting date/time field names, group-name source, RSVP
   vs no-RSVP).

4. **Shareout template drops `{{ date }}`.** Distribution date is not
   known at compute time (it's set when the run is distributed). The
   template now reads "Distribution details at the next meeting" — no
   placeholder that can't be filled reliably.

5. **`loan_approved` context uses `due_date = "in N meeting(s)"`, not
   an ISO date.** VSLA loans mature by meeting number, not calendar
   date. The `maturity_meeting_id` is set but the maturity meeting's
   scheduled date is not always available (e.g. maturity falls outside
   the cycle's meeting window). The meeting-count phrasing is both
   accurate and always available.
### R1 extension (2026-10-22): meeting_reminder timing

The ADR text above says "meeting reminder ... 24h before". Implementation
fires the scan **daily at 06:00 Africa/Kampala** for meetings scheduled
**on tomorrow's date**, enqueuing with `scheduled_for = now()`. Effective
send time is ~06:01 the day before the meeting — roughly 28h ahead of a
10:00 meeting, not exactly 24h.

Why: a 24h-exact trigger for a 10:00 meeting fires at 10:00 the day
before, which is mid-working-day for many members and near-officer
activity. The 06:00 daily scan is simple (one cron entry, no rolling
window), human (morning-before notification), and integrated with the
existing `dispatch_due_sms` poller (no new delivery path).

Recipients: prior-meeting attendees in the same cycle if any exist;
else all tenant members (first-meeting fallback). Member has no
soft-delete column, so "all members" is unconditionally every row in
the tenant.
---

## R2 (2026-10-22): RLS platform_admin branch - scoped to Phase 6/7 tables

Phase 7.4e added the platform_admin branch to RLS policies on the 16
tables created in migrations 0044-0047 (migration 0049_rls_pa_branch).
Verified on dev DB: 16/16 tables have the branch on both USING and
WITH CHECK.

Consequences:

- `dispatch_due_sms` was refactored from a per-tenant loop into a single
  cross-tenant query under set_platform_admin(True). It only touches
  `sms_outbox` (covered by 0049), so flattening works cleanly.

- `dispatch_meeting_reminders` remains a per-tenant loop. It queries
  `Member` (migration 0012), which is outside the Phase 6/7 table set
  and does not have the platform_admin branch in migration-built DBs
  (only users/user_sessions got that branch in migration 0010). A
  cross-tenant Member scan would 0-row under platform_admin context.
  Flattening requires a separate RLS audit covering 0002-0042 tables.

- The migration intentionally scopes to the 16 Phase 6/7 tables. The
  30+ earlier tables (0002-0042, prefixed policy names
  `{table}_tenant_isolation`) are a distinct audit. If and when a
  cross-tenant feature needs those tables, that audit becomes required.

### R2-adjacent discovery: test-DB RLS gap on group tables

While writing `test_rls_platform_admin_branch.py`, discovered the 12
group_* tables created by migrations 0044-0046 are NOT in
`app/conftest.py` `TENANT_TABLES`. This means:

- Dev/prod: RLS enforced by migration 0044-0046 policies (verified)
- Test DB: NO RLS on group tables - `_apply_rls()` only applies to
  TENANT_TABLES entries

Group tests currently pass because they rely on the ORM TenantMixin
filter (per-query WHERE clause) rather than DB-level policy. This is a
real test-infra gap, not a correctness bug in group services, but any
future group table addition should probably include both: a migration
policy AND a TENANT_TABLES entry.

Not fixed here: adding 12 tables to TENANT_TABLES would surface any
latent cross-tenant bugs in group tests that the ORM filter was hiding.
That is a separate, careful investigation - a good Phase 7.5 or Phase 8
cleanup candidate.

---

## R3 (2026-10-23): group_* tables added to TENANT_TABLES - discovery resolved

Resolves the R2-adjacent discovery above (commit `26390a6`).

The 12 `group_*` tables from migrations 0044-0046 are now listed in
`app/conftest.py` `TENANT_TABLES`. The test DB (built with `create_all()`
+ `_apply_rls()`) now creates FORCE RLS policies on them, matching
dev/prod.

Verification:

- New test `tests/integration/test_rls_group_tables.py`:
  - `test_group_cycles_do_not_leak_across_tenants_via_raw_sql` -
    creates a cycle under a probe tenant, reads it raw under a
    *different* tenant's GUC, asserts the row is invisible.
    **RED before the fix** (proved the leak), **GREEN after**.
  - `test_group_cycles_are_visible_to_their_own_tenant_via_raw_sql`
    - guard: reads the same row under its *owning* tenant's GUC and
    asserts it IS visible. Prevents the leak test from passing on a
    broken read path.

- Full suite after the fix: **1678 passed, 1 skipped** (was 1676).
  The 2 new tests are the delta.

- **No latent cross-tenant bugs surfaced.** The prediction in R2
  ("adding 12 tables would surface any latent cross-tenant bugs in
  group tests that the ORM filter was hiding") did not materialise:
  the ORM `TenantMixin` filter was correctly applied throughout, and
  no group service relied on the gap being present.

Test-DB RLS now matches prod RLS on all Phase 6 tables. The R2-adjacent
discovery's "careful investigation" recommendation is complete; the
`TENANT_TABLES` list is authoritative for both environments.
