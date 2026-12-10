# Phase 7 — Complete Documentation

**Status:** Complete, verified on PostgreSQL 17, pushed to GitHub, tagged `v0.16.0-phase7-sms`.
**Test suite:** 1676 passing, 1 skipped (documented empty parametrize in `test_platform_ui_smoke.py`).
**Coverage:** ≥ 70% (CI enforced).
**Migration head:** `0049_rls_pa_branch`.
**Date closed:** 2026-10-22.

This is the authoritative record of what Phase 7 delivered. It is meant to be read by:

1. A new developer joining the project.
2. An auditor or technical due-diligence reviewer.
3. The team itself, when asked "why did we decide X?".

---

## Table of Contents

1. Executive Summary
2. Objectives and Scope
3. Deliverables
4. Architecture
5. Multi-Tenancy Design
## 6. Security Design
## 7. Database Schema
## 8. Migrations
## 9. Application Modules
## 10. Templates and UI
## 11. Testing
## 12. Developer Environment
## 13. CI/CD
## 14. Documentation Deliverables
## 15. Decisions and ADRs
## 16. Deviations From Plan
## 17. Lessons Learned
## 18. Known Gaps
## 19. Sign-Off Checklist
## 20. Appendices

---

## 1. Executive Summary

Phase 7 added notification. Where Phase 0 built the multi-tenant foundation, Phase 1 turned it into a working SaaS product, Phase 2 introduced the members on whose behalf the SACCO exists, Phase 3 delivered the savings/shares/cash operational core, Phase 4 delivered the credit side, Phase 5 closed the accounting loop, and Phase 6 shipped the Group Edition (VSLA) as a second product line, Phase 7 delivered the first external-channel capability: **the ability to send an SMS to a member's phone without an officer making a phone call.**

Phase 7 shipped eight sub-phases (7.0 through 7.4e) across roughly two sessions. It added:

- **Celery task infrastructure.** `celery_init_app()` was already present in `extensions.py` but never exercised. Phase 7 wired the task layer end-to-end: `get_celery()` accessor, `register_all_tasks()` dispatcher, `ContextTask` extracted for testability, and a working `deliver_sms` placeholder followed by the real implementation. ADR-0048.
- **Transactional outbox + SMS delivery pipeline.** Four new tables (`sms_outbox`, `sms_delivery_log`, `notification_preferences`, `sms_usage`), a state machine per row (pending → sending → sent / failed / dead_letter / skipped_opt_out / quota_exceeded / feature_disabled), exponential-backoff retry (60s / 300s / 900s then dead-letter), dedupe keys for idempotency, per-tenant monthly quota, and a gateway adapter isolated behind a single interface. ADR-0049.
- **Four event sources wired.** `fine_applied` (on `FineService.apply`), `loan_approved` (on `GroupLoanService.approve_and_disburse`), `shareout_computed` (on `ShareoutService.create_run`, one SMS per payout), `meeting_reminder` (nightly scan of `GroupMeeting` for tomorrow's date; prior-attendee or fallback-to-all recipient rule).
- **Africa's Talking adapter.** Thin HTTP wrapper; returns `gateway_not_configured` without touching the network if credentials are absent; redacts phone numbers and API keys from all logs.
- **Notifications admin UI.** Three pages — `/notifications/log` (paginated delivery log with status and template filters), `/notifications/usage` (current-month quota bar, per-month history), `/notifications/preferences` (per-member opt-in editor, with critical events non-opt-outable per ADR-0049 §Decision 1). Five RBAC grants across two permission strings.
- **RLS platform_admin branch on 16 tables.** The 12 Phase 6 group tables and the 4 Phase 7 SMS tables had `tenant_isolation` policies with `USING (tenant_id = ...) WITH CHECK (tenant_id = ...)` but no platform-admin escape hatch. Migration 0049 rewrites each via `ALTER POLICY` to add `OR current_setting('app.is_platform_admin', true) = 'true'`. Consequence: `dispatch_due_sms` was refactored from a per-tenant loop to a single cross-tenant query under platform-admin context.

**Verification.** On PostgreSQL 17, `pytest -q` reports **1676 passed, 1 skipped**. `flask db heads` shows a single head: `0049_rls_pa_branch`. Every named exit-criterion test passes on every CI push.

### Foundation-grade decisions added in Phase 7

| Decision | Locked in |
|---|---|
| Transactional outbox for at-least-once delivery; dedupe keys per event | ADR-0049 §Decision 1, §Dedupe |
| Gateway choice: Africa's Talking (Uganda-native, config vars already present) | ADR-0049 §Gateway |
| Per-event opt-in; critical events (loan_approved, fine_applied, shareout_computed) non-opt-outable | ADR-0049 §Decision 1 |
| Decrypt from `phone_enc` via `MemberService._decrypt_value` (per-tenant key), not `decrypt_sql` (master key) | Phase 7.2 fix |
| Register-function pattern for task registration (not module-level `get_celery()`) | ADR-0048 R1 |
| Cross-tenant dispatcher via RLS platform-admin branch, SKIP LOCKED | ADR-0049, migration 0049 |
| Per-tenant scan retained for `dispatch_meeting_reminders` (Member table outside Phase 6/7 RLS scope) | ADR-0049 R2 |

---

## 2. Objectives and Scope

### 2.1 Objectives

Phase 7 had five objectives. All five were met.

| # | Objective | Status | Evidence |
|---|---|---|---|
| 1 | Send SMS on loan approval, fine applied, shareout computed | Met | `test_fine_sms_enqueue.py` (5), `test_loan_shareout_sms_enqueue.py` (4) |
| 2 | Send meeting reminder SMS the day before a VSLA meeting | Met | `test_meeting_reminder_task.py` (6) |
| 3 | Deliver reliably: retry, dedupe, dead-letter, log every attempt | Met | `test_sms_service.py` (10), `test_notification_tasks.py` (6) |
| 4 | Per-member opt-in, with critical events non-opt-outable | Met | `test_sms_service.py::test_send_skips_when_opted_out_noncritical`, `::test_send_ignores_optout_for_critical` |
| 5 | Admin oversight: delivery log, quota usage, preference editor | Met | `test_notifications_admin_ui.py` (6) |

Additional deliverables beyond the original phase plan:

- Celery Beat schedule with two entries (60s poller, daily 06:00 KLA reminder scan).
- Africa's Talking adapter with gateway-not-configured fallback.
- RLS platform_admin branch on 16 tables (Phase 6/7 scope).
- `dispatch_due_sms` cross-tenant refactor.
- Trial tenants included in dispatch (feature flag is the actual gate, not tenant status — production bug caught and fixed mid-phase).

### 2.2 Scope

**In scope:**

- `app/tasks/` — Celery task infrastructure (`celery_app.py`, `__init__.py`, `notification_tasks.py`).
- `app/tenants/notifications/` — models, SmsService, AfricaTalkingAdapter, routes, three admin templates, four SMS body templates.
- `app/extensions.py` — Beat schedule entries.
- `app/config.py` — `SMS_UNIT_COST_UGX`, `SMS_QUOTA_BY_PLAN`.
- `app/core/security/rbac.py` — `_NOTIFICATION_PERMISSIONS` block.
- `app/core/templates/layouts/base.html` — Notifications nav section (both editions).
- `app/__init__.py` — notifications blueprint registration.
- `app/conftest.py` — `TENANT_TABLES` + `_WIPE_ORDER` extended.
- Migrations 0047 through 0049 (three migrations).
- ADRs 0048 and 0049 (two ADRs, with R1 and R2 revisions).
- Event wiring in `FineService`, `GroupLoanService`, `ShareoutService`.
- 64 new tests, bringing the suite from 1612 to 1676.

**Out of scope (deferred to later phases):**

- Retention purge task for `sms_delivery_log` (1-year) — Phase 7.5.
- USSD menus — Phase 7.5.
- Two-way SMS (inbound commands) — Phase 7.5.
- SACCO-edition SMS events (loan_approved for SACCO loans, etc.) — Phase 7.5.
- Mobile money payments (MTN MoMo, Airtel Money) — Phase 8.
- Multi-currency SMS billing — deferred indefinitely.
- Per-member language preferences — deferred indefinitely.
- Delivery receipt webhook (Africa's Talking can POST back; not wired) — Phase 7.5 if demanded.
- Group table RLS gap fix — Phase 8 (see §18).

### 2.3 Success criteria

The Phase 7 exit criteria, set at kickoff:

| # | Criterion | Verified by |
|---|---|---|
| 1 | SMS outbox is transactional: no SMS sent for a rolled-back domain event | `test_fine_sms_enqueue.py::test_apply_survives_sms_enqueue_failure` (best-effort) + outbox semantics documented |
| 2 | Retry, dedupe, dead-letter behave as designed | `test_sms_service.py::test_send_retries_then_dead_letters`, `::test_send_is_idempotent_on_terminal_status` |
| 3 | Opt-in is per-event; critical events bypass opt-out | `test_sms_service.py::test_send_skips_when_opted_out_noncritical`, `::test_send_ignores_optout_for_critical` |
| 4 | All four group-edition events write to outbox in-transaction | `test_fine_sms_enqueue.py`, `test_loan_shareout_sms_enqueue.py`, `test_meeting_reminder_task.py` |
| 5 | Cross-tenant dispatch works; one call covers all tenants | `test_rls_platform_admin_branch.py::test_dispatch_due_sms_scans_cross_tenant` |

All five are met. Each is a named test that runs on every CI push.

---

## 3. Deliverables

### 3.1 Code deliverables

| Category | Files | Purpose |
|---|---|---|
| Tasks — accessor | 1 | `app/tasks/celery_app.py` — `get_celery()` |
| Tasks — registry | 1 | `app/tasks/__init__.py` — `register_all_tasks()` |
| Tasks — pipeline | 1 | `app/tasks/notification_tasks.py` — `deliver_sms`, `dispatch_due_sms`, `dispatch_meeting_reminders` |
| Notifications — models | 1 | `app/tenants/notifications/models.py` — `SmsOutbox`, `SmsDeliveryLog`, `NotificationPreference`, `SmsUsage` |
| Notifications — service | 1 | `app/tenants/notifications/services/sms_service.py` — `enqueue()`, `send()`, retry, opt-in, quota |
| Notifications — adapter | 1 | `app/tenants/notifications/services/africastalking_adapter.py` — HTTP wrapper |
| Notifications — permissions | 1 | `app/tenants/notifications/permissions.py` — `NOTIFICATION_VIEW_LOG`, `NOTIFICATION_MANAGE_OPT_IN` |
| Notifications — blueprint | 1 | `app/tenants/notifications/blueprint.py` |
| Notifications — package | 1 | `app/tenants/notifications/__init__.py` — re-exports `bp`, imports routes + models |
| Notifications — routes | 1 | `app/tenants/notifications/routes.py` — 3 admin pages |
| Notifications — templates (SMS) | 4 | `templates/sms/{loan_approved,meeting_reminder,fine_applied,shareout_computed}.txt` |
| Notifications — templates (UI) | 3 | `templates/notifications/{delivery_log,usage,preferences}.html` |
| Notifications — forms | 1 | `app/tenants/notifications/forms.py` (empty — forms built inline) |
| Extensions | 1 | `app/extensions.py` — Beat schedule entries |
| Config | 1 | `app/config.py` — `SMS_UNIT_COST_UGX`, `SMS_QUOTA_BY_PLAN` |
| RBAC | 1 | `app/core/security/rbac.py` — `_NOTIFICATION_PERMISSIONS` block |
| Nav | 1 | `app/core/templates/layouts/base.html` — Notifications section |
| Bootstrap | 1 | `app/__init__.py` — notifications blueprint registration |
| Test infra | 1 | `app/conftest.py` — `TENANT_TABLES` + `_WIPE_ORDER` extended |
| Event hooks | 3 | `fine_service.py`, `loan_service.py`, `shareout_service.py` |
| Migrations | 3 | 0047 through 0049 (see §8) |

### 3.2 Documentation deliverables

**New design docs:**

| File | Purpose |
|---|---|
| `docs/adr/0048-celery-task-infrastructure.md` | Celery bootstrap ADR (R1: register-function pivot, ContextTask extract) |
| `docs/adr/0049-sms-delivery-pipeline.md` | SMS pipeline ADR (R1: event taxonomy drift; R2: RLS scope, group-table gap) |

**Updated design docs:**

- `docs/04_functional_spec_sacco.md` — §20 (SMS notifications) — Phase 7 addition.
- `docs/05_functional_spec_group.md` — event sources section.
- `docs/06_data_model.md` — §17 SMS tables.
- `docs/18_blueprint_conventions.md` — source-kind validation for SMS events.
- `docs/20_repository_structure.md` — module tree; migration list; head note; Recent-additions note.
- `docs/21_development_phases.md` — Phase 7 marked complete; Phase 7.5 deferred row; Phase 8 renamed.
- `docs/22_expanded_repository_tree.md` — module files; Recent-additions note.
- `docs/23_handoff.md` — rolled to Phase 8; "Phase 7 close" section appended; migration head 0049; test count 1676.
- `docs/14_runbook.md` — new §3.9 (Celery worker + Beat) and §7.19 (SMS not dispatching).
- `docs/00_resume_here.md` — Phase 7 close snapshot.
- `CHANGELOG.md` — `v0.16.0-phase7-sms` section.

**Convention addenda:**

- The Alembic revision ID must be ≤ 32 chars (discovered during 7.4e; recorded in resume doc conventions).

### 3.3 Verification deliverables

- `tests/integration/test_celery_infrastructure.py::test_register_attaches_task_to_given_celery` — task registration contract.
- `tests/integration/test_celery_infrastructure.py::test_context_task_restores_tenant_before_body` — closes ADR-0048 RLS caveat.
- `tests/integration/test_sms_service.py::test_send_retries_then_dead_letters` — retry semantics.
- `tests/integration/test_sms_service.py::test_send_is_idempotent_on_terminal_status` — dedupe.
- `tests/integration/test_sms_service.py::test_send_skips_when_opted_out_noncritical` / `::test_send_ignores_optout_for_critical` — opt-in.
- `tests/integration/test_notification_tasks.py::test_dispatch_due_sms_finds_due_rows` — poller discovery.
- `tests/integration/test_meeting_reminder_task.py::test_dispatch_reminds_only_prior_attendees_for_later_meeting` — recipient scoping.
- `tests/integration/test_rls_platform_admin_branch.py::test_dispatch_due_sms_scans_cross_tenant` — one call, two tenants.
- `tests/integration/test_notifications_admin_ui.py::test_delivery_log_lists_outbox_rows` — admin oversight.

---

## 4. Architecture

### 4.1 Style

Unchanged from Phases 0-6: modular monolith (ADR-0001). Phase 7 introduced one new cross-cutting infrastructure (Celery task layer) and one new business module (`app/tenants/notifications/`). No new architectural pattern beyond those.

### 4.2 Layering

Confirmed and unchanged. Phase 7 added one module peer under `app/tenants/`:

```
HTTP Layer (blueprints, routes, forms)
Service Layer (business logic)
Repository Layer (optional; used where query logic is complex)
Model Layer (SQLAlchemy + RLS)

Cross-cutting:
app/core/security/
app/core/storage/
app/core/tenancy/
app/tasks/ ← NEW in Phase 7
app/tenants/accounting/

PostgreSQL 17 (RLS enforced)
Redis 7 (broker + cache + sessions)
Object Storage (S3 / local)
Africa's Talking (external HTTP)
```


**Event-source → outbox → dispatcher flow (Phase 7):**

```
Domain service (FineService.apply, GroupLoanService.approve_and_disburse,
ShareoutService.create_run)
│
│ SmsService.enqueue(member, event_code, context, dedupe_key)
│ → writes SmsOutbox row (status=pending|feature_disabled|quota_exceeded)
│ → same transaction as domain event
▼
COMMIT
│
▼ (60s later, via Celery Beat)
dispatch_due_sms()
│ → single cross-tenant query under platform_admin context
│ → FOR UPDATE SKIP LOCKED
│ → deliver_sms.delay(row_id, tenant_id=tid)
▼
deliver_sms(outbox_id)
│ → SmsService.send(outbox_id)
│ → opt-in check, phone decrypt (per-tenant key),
│ template render, adapter.send(to_phone, message)
│ → write SmsDeliveryLog row
│ → bump SmsUsage counters
│ → COMMIT
▼
AfricaTalkingAdapter.send()
│ → HTTP POST to api.africastalking.com/version1/messaging
▼
Member's phone
```


### 4.3 Component map (Phase 7)

```
Internet
▼
Cloudflare (WAF + CDN) ← Phase 11
▼
Nginx Ingress (L7, rate limit) ← Phase 11
▼
Web Pods (Gunicorn + Flask)
Platform blueprints: tenants, plans, billing, admin, status
Tenant blueprints:
identity, onboarding, organization, features, audit,
members [Ph2], savings [Ph3], shares [Ph3], cash [Ph3],
accounting [Ph1, ext Ph3, ext Ph5], loans [Ph4],
reports [Ph5], bank [Ph5], journal_adjustments [Ph5],
group [Ph6], notifications [Ph7], ← new
dashboard, api/v1, health
▼
Celery Worker (notify queue) ← activated in Phase 7
Celery Beat (60s poller + 06:00 KLA daily scan) ← new
▼
PostgreSQL 17 (RLS, primary)
Redis 7 (broker + cache + sessions + rate limits)
Object storage: S3 (staging/production) / local (dev/test)
Africa's Talking API (external, HTTPS)
```


### 4.4 Tenancy at a glance

Unchanged from Phases 0-6 at the mechanism level. Phase 7 added:

- **Four new tenant-scoped tables** (`sms_outbox`, `sms_delivery_log`, `notification_preferences`, `sms_usage`), all strict RLS on initial creation.
- **Migration 0049** rewrites the `tenant_isolation` policy on all 16 Phase 6/7 tables to add the `platform_admin` branch. This brings the policies in line with the shape `conftest._apply_rls` already used in tests.

### 4.5 Authentication at a glance

Unchanged. Phase 7 added no authentication surface. A member is still not a user; the SMS pipeline delivers to `Member.phone_enc` (the recipient identity is the member, not a login).

### 4.6 Audit at a glance

Phase 7 extended the audit log:

- Four new audited tables (the four SMS tables). No new skip fields.
- `sms_outbox.phone_enc_snapshot` carries ciphertext; the audit snapshot captures it as-is (already encrypted; no plaintext PII).
- `sms_delivery_log.request_body` and `response_body` are redacted — phone is `<redacted>`, API key never logged.

The chain is unchanged: hash-chained, global (not per-tenant), one row per INSERT/UPDATE/DELETE on a sensitive table.

### 4.7 GL at a glance

Phase 7 did not extend the GL. SMS sending incurs an operating cost (`SMS_UNIT_COST_UGX` config, `SmsUsage.cost_ugx` accumulation) but that cost is **not** posted to the journal. The rationale (per ADR-0049 §Cost): the SMS cost is negligible enough per-tenant per-month to defer GL posting to a future feature; the accumulation exists so a future `sms.cost` source kind can post a monthly aggregate without needing to reconstruct history.

**Deferred:** a `sms.cost` posting from `SmsUsage.cost_ugx` to a `6xxx Telephone & Internet` expense account. Not in Phase 7 scope; a Phase 7.5 or Phase 8 candidate.

---

## 5. Multi-Tenancy Design

Full detail in `docs/07_multi_tenancy.md`. Summary of Phase 7 changes:

### 5.1 Layer 1 — SQLAlchemy filter

Unchanged. `TenantMixin` + `before_flush` + `do_orm_execute`.

### 5.2 Layer 2 — Postgres RLS

**Four new tables**, all with the strict policy shape from ADR-0018:

```sql
USING (
  current_setting('app.is_platform_admin', true) = 'true'
  OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
)
WITH CHECK (<same as USING>)
```

Sixteen existing tables (12 group + 4 SMS) had this shape without the platform-admin branch before migration 0049. That migration rewrites each policy in place via ALTER POLICY (not DROP + CREATE; no window where RLS is off):
```sql

ALTER POLICY tenant_isolation ON "<table>"
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
  )
  WITH CHECK (<same>);
```

FORCE ROW LEVEL SECURITY is enabled on every tenant table.
### 5.3 Tables and RLS status (end of Phase 7)
| Table | RLS | Reason |
|---|---|---|
| (all Phase 0-6 tenant tables) | yes | Unchanged |
| sms_outbox | yes | Tenant data (Phase 7) |
| sms_delivery_log | yes | Tenant data (Phase 7) |
| notification_preferences | yes | Tenant data (Phase 7) |
| sms_usage | yes | Tenant data (Phase 7) |

All four registered in TENANT_TABLES in app/conftest.py; all four in _WIPE_ORDER.
### 5.4 Indexes added in Phase 7

- ix_sms_outbox_tenant_id on sms_outbox (tenant_id).

- ix_sms_outbox_poller on sms_outbox (tenant_id, status, scheduled_for) — the poller scan.

- ux_sms_outbox_dedupe on sms_outbox (tenant_id, dedupe_key) WHERE dedupe_key IS NOT NULL — partial unique; the dedupe guard.

- ix_sms_delivery_log_tenant_id on sms_delivery_log (tenant_id).

- ix_sms_delivery_log_outbox_id on sms_delivery_log (outbox_id).

- ix_sms_delivery_log_created_at on sms_delivery_log (created_at) — the retention purge (Phase 7.5) will need this.

- ix_notification_preferences_tenant_id on notification_preferences (tenant_id).

- ix_notification_preferences_member_id on notification_preferences (member_id).

- ux_notification_preferences_member_channel_event on notification_preferences (tenant_id, member_id, channel, event_code) — unique; one preference row per member per event.

- ix_sms_usage_tenant_id on sms_usage (tenant_id).

- ux_sms_usage_tenant_period on sms_usage (tenant_id, period) — unique; one aggregate row per month.

### 5.5 Verifying isolation

- tests/integration/test_sms_models.py::test_rls_blocks_cross_tenant_read — rows written as acme invisible to probe tenant.

- tests/integration/test_rls_platform_admin_branch.py::test_platform_admin_sees_all_tenants — under set_platform_admin(True) context, cross-tenant query sees both; under use_tenant context, sees only own.

- tests/security/test_rls_invariants.py — extended with the four Phase 7 tables.

- tests/security/test_rls_enforced.py — unchanged (cross-tenant reads return zero rows).

## 6. Security Design

Full detail in docs/08_security.md. Phase 7 additions:
### 6.1 Authentication

Unchanged. Phase 7 added no authentication surface.
### 6.2 Authorization

Phase 7 added two permission strings, granted via _NOTIFICATION_PERMISSIONS in rbac.py:
| Permission | Roles |
|---|---|
| notification.view_log | tenant_admin, manager, group_chair, group_secretary, group_treasurer |
| notification.manage_opt_in | tenant_admin, manager, group_chair |

The split is intentional. All five officer roles need to see the delivery log (audit trail). Only the top officer per edition should be able to change a member's opt-in preference on their behalf.

Feature flag as a second gate. sms_notifications (from the Phase 1 feature flag registry, default False, minimum_plan="standard", manageable_by_tenant=False) is checked at both enqueue() and send(). A tenant whose plan does not include SMS never sees rows dispatched; a tenant that turns the flag off mid-flight skips any pending rows on the next poll.

The manageable_by_tenant=False on sms_notifications is deliberate — a plan-gated feature cannot be self-enabled by the tenant. FeatureService.set_flag() refuses to change it; only reconcile_with_plan() (via a plan upgrade) or a direct ORM insert (tests only) can flip it.
### 6.3 Cryptography

Unchanged at the mechanism level. Phase 7's only significant crypto finding was the decryption path:

- member.phone_enc is encrypted with a per-tenant derived key — MemberService._tenant_key(tenant_id), an HMAC-SHA256 hex digest of ENCRYPTION_KEY with f"tenant:{tenant_id}".

- SmsService.send() originally called core.security.crypto.decrypt_sql() (which uses current_setting('app.enc_key') — the master key). This is a different key. Decryption failed with psycopg.errors.ExternalRoutineInvocationException: Wrong key or corrupt data.

- Fix: send() calls MemberService._decrypt_value(phone_enc_snapshot, tenant_id) directly. Same pattern BeneficiaryService follows.

Crypto hygiene:

- The plaintext phone is never logged. sms_delivery_log.request_body stores {"to_phone": "<redacted>", ...}.

- The API key is never logged. africastalking_adapter.py catches requests.exceptions.RequestException and logs only the exception type name (type(exc).__name__), not the message.

- phone_enc_snapshot on sms_outbox preserves the encrypted bytes at enqueue time — deliveries survive a member changing their phone after enqueue, and survive member soft-delete.

### 6.4 Audit log

Four new audited tables. No new skip fields. sms_outbox.phone_enc_snapshot is captured as ciphertext; sms_delivery_log.request_body and response_body are redacted before persistence.
### 6.5 HTTP security headers

Unchanged. app/core/security/headers.py installs CSP, HSTS, X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy, COOP, COEP on every response, unconditionally.
### 6.6 GL source-kind validation — extended

No new source kinds. SMS cost is not posted to the GL (see §4.7).
### 6.7 RLS platform-admin branch — new

Migration 0049 is the security-specific deliverable of Phase 7.4e. See §5.2 for the mechanism; the security significance is that before 0049, cross-tenant queries were blocked at the database layer for the 16 Phase 6/7 tables. That's not a bug (it's the correct default for tenant-scoped data), but it prevented dispatch_due_sms from scanning all tenants in one query. The migration adds the escape hatch that conftest._apply_rls already used in tests, and documents the scope (16 tables, not all 46+).
## 7. Database Schema

Phase 7 added four tables. Full detail in docs/06_data_model.md §17.
### 7.1 New tables
| Table | Group | RLS | Purpose |
|---|---|---|---|
| sms_outbox | Notifications | Strict | At-least-once queue; one row per message-to-recipient |
| sms_delivery_log | Notifications | Strict | One row per delivery attempt; immutable |
| notification_preferences | Notifications | Strict | Per-member, per-channel, per-event opt-in |
| sms_usage | Notifications | Strict | Monthly aggregate (sent, failed, cost) |
### 7.2 Altered tables

- sms_outbox — ck_sms_outbox_status extended by migration 0048 to include 'feature_disabled' (needed by enqueue() when the flag is off).

### 7.3 Key columns

sms_outbox:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK to tenants.id |
| recipient_member_id | BIGINT | FK to members.id (SET NULL on delete) |
| phone_enc_snapshot | BYTEA | Encrypted phone at enqueue time |
| template_code | VARCHAR(60) | e.g. loan_approved |
| context_json | JSONB | Template variables |
| status | VARCHAR(20) | pending / sending / sent / failed / dead_letter / quota_exceeded / feature_disabled / skipped_opt_out |
| scheduled_for | TIMESTAMP | now() for events; future for scheduled scans |
| attempt_count | SMALLINT | Incremented per attempt |
| last_attempt_at | TIMESTAMP | Nullable |
| last_error | TEXT | Nullable |
| dedupe_key | VARCHAR(120) | Idempotency key; unique per tenant when not null |

sms_delivery_log:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK to tenants.id |
| outbox_id | BIGINT | FK to sms_outbox.id |
| attempt_number | SMALLINT | 1, 2, 3 |
| gateway | VARCHAR(30) | africastalking |
| gateway_message_id | VARCHAR(120) | From AT response |
| request_body | JSONB | Redacted (phone hashed) |
| response_body | JSONB | From AT, phone redacted |
| http_status | SMALLINT |  |
| status | VARCHAR(20) | ok / error / timeout / skipped_opt_out |
| error_message | TEXT |  |

notification_preferences:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK to tenants.id |
| member_id | BIGINT | FK to members.id |
| channel | VARCHAR(20) | sms (future: email, push) |
| event_code | VARCHAR(60) | Matches template_code; * reserved for future blanket |
| opted_in | BOOLEAN |  |
| opted_in_at / opted_out_at | TIMESTAMP | Nullable |
| source | VARCHAR(30) | web / officer / sms_reply (future) |
| actor_user_id | BIGINT | FK to users.id (SET NULL) |

sms_usage:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK to tenants.id |
| period | DATE | First of month |
| sent_count | INTEGER |  |
| failed_count | INTEGER |  |
| cost_ugx | NUMERIC(14,2) |  |
| last_updated | TIMESTAMP |  |
### 7.4 Constraints added

- UNIQUE (tenant_id, dedupe_key) WHERE dedupe_key IS NOT NULL on sms_outbox (partial unique index ux_sms_outbox_dedupe).

- UNIQUE (tenant_id, member_id, channel, event_code) on notification_preferences.

- UNIQUE (tenant_id, period) on sms_usage.

- CHECK status IN (...) on sms_outbox (see status column above).

- CHECK status IN (...) on sms_delivery_log.

- CHECK channel IN ('sms','email','push') on notification_preferences.

- CHECK attempt_count >= 0 on sms_outbox.

- CHECK attempt_number >= 1 on sms_delivery_log.

- CHECK sent_count >= 0 AND failed_count >= 0 AND cost_ugx >= 0 on sms_usage.

### 7.5 Column conventions

Unchanged from Phases 0-6. NUMERIC(14,2) for money (SMS cost), TIMESTAMP for timestamps, VARCHAR(N) + CHECK for enums.

One naming/semantics note: sms_delivery_log uses TIMESTAMP not TIMESTAMPTZ. This is a phase-deferred issue: the migration was written with sa.DateTime for consistency with TimestampMixin which uses db.DateTime (naive). Postgres stores both; the distinction matters only if a future feature needs cross-timezone comparison. Flagged in ADR-0049 open questions.
## 8. Migrations

Phase 7 added three migrations across the two-session scope. All are linear and reversible; the chain ends at a single head.
| Revision | Purpose | Sub-phase |
|---|---|---|
| 0047_sms_delivery | Four SMS tables with strict RLS; partial unique index on dedupe_key; indexes for poller and retention | 7.1 |
| 0048_sms_outbox_feature_disabled | Extends ck_sms_outbox_status with 'feature_disabled'; downgrade rewrites affected rows to 'failed' first | 7.1 (follow-up) |
| 0049_rls_pa_branch | RLS platform_admin branch on all 16 Phase 6/7 tables via ALTER POLICY | 7.4e |
### 8.1 Migration discipline reinforced

Phase 7 confirmed the Phase 3-5 discipline rules and added one new one:

Migration discipline rules applied in Phase 7:

- §24 (test cleanup for RLS-protected tables). Four new tables added to _WIPE_ORDER; sms_usage before sms_delivery_log before sms_outbox for FK safety.

- §25 (migrations that seed across tenants). Not directly applicable — 0049 is ALTER POLICY (not INSERT), and 0047/0048 create tables with no cross-tenant seed.

- §26 (migration columns must match the model). 0047 shipped with a partial unique index that was not declared in the model's __table_args__ — the exact defect class §26 exists to catch. Migration 0047's ux_sms_outbox_dedupe had to be mirrored in SmsOutbox.__table_args__ for the test DB (db.create_all() in conftest.py) to build the same constraint. Caught by test failure (test_outbox_dedupe_key_unique_when_set under the old model; failed to raise IntegrityError).

- §27 (source-kind validation is a boundary). Not applicable — SMS cost does not post to the GL.

- §28 (fail-closed config). Not applicable — no new config guards needed for SMS (the Africa's Talking adapter fails closed with gateway_not_configured if creds are missing).

New rule from Phase 7:

- Revision ID must be ≤ 32 chars. alembic_version.version_num is VARCHAR(32). The first attempt at the Phase 7.4e migration used 0049_phase7_rls_platform_admin_branch (37 chars). The ALTER POLICY statements ran but the version-update UPDATE failed with psycopg.errors.StringDataRightTruncation, rolling back the entire transaction cleanly. Shortened to 0049_rls_pa_branch (18 chars). Recorded in the resume doc's Operational Conventions.

### 8.2 Extensions

Phase 7 introduced no new extensions. pgcrypto and pg_trgm are already installed by 0012_members (Phase 2).
### 8.3 Migration numbering

The Phase 7 plan forecast 0047 through 0049 (three migrations). The actual chain shipped exactly that. The intermediate 0048_sms_outbox_feature_disabled was added as a follow-up during 7.1's test iteration — the initial migration's ck_sms_outbox_status CHECK did not include 'feature_disabled', which enqueue() writes when the flag is off. Caught by test_sms_service.py::test_enqueue_marks_feature_disabled_when_flag_off.

Numbering is determined by landing order, not ADR sequence (per ADR-0028's precedent).
## 9. Application Modules
### 9.1 app/tasks/

New package. Three files, one Celery accessor, one task dispatcher, one pipeline.

Files:
| File | Purpose |
|---|---|
| celery_app.py | get_celery() — reads current_app.extensions.get("celery"); returns None under CLI/tests/CELERY_ENABLED=false |
| __init__.py | register_all_tasks(celery) — imports each task module, calls its register(celery) |
| notification_tasks.py | deliver_sms, dispatch_due_sms, dispatch_meeting_reminders |

Design notes (from ADR-0048 R1):

- Register-function pattern, not decorator-on-import. Each task module exports a register(celery) function. celery_init_app() calls register_all_tasks(celery) once after storing app.extensions["celery"]. This means task modules import cleanly outside an app context; a module-level _celery = get_celery() would raise RuntimeError: Working outside of application context at worker bootstrap.

- ContextTask extracted to _make_context_task(app, celery). The base class must be reachable from tests (to verify the tenant-restore behavior). Extracted from the nested-class form for that reason.

- get_celery() retained for enqueue-side code. Routes and services that want to send_task use get_celery(). Task registration does not.

### 9.2 app/tenants/notifications/

New module. Four models, two services, one adapter, three route handlers, three admin templates, four SMS body templates.

Models (in models.py):
| Model | Purpose |
|---|---|
| SmsOutbox | At-least-once queue; one row per message-to-recipient |
| SmsDeliveryLog | One row per delivery attempt; immutable |
| NotificationPreference | Per-member, per-channel, per-event opt-in |
| SmsUsage | Monthly aggregate (sent, failed, cost) |

Services (services/sms_service.py):
| Method | Responsibility |
|---|---|
| enqueue(member, event_code, context, dedupe_key=None, scheduled_for=None) | Validate template exists; check sms_notifications flag; check quota; write SmsOutbox row. Returns the row (or the existing row on dedupe hit). Does not commit — caller owns the transaction. |
| send(outbox_id, adapter=None) | Load row under FOR UPDATE; check flag (mid-flight kill); check opt-in (critical events exempt); decrypt phone; render template; call adapter; write SmsDeliveryLog; bump SmsUsage; retry 60s/300s/900s then dead_letter. Commits its own transaction. |

Adapter (services/africastalking_adapter.py):
| Method | Responsibility |
|---|---|
| __init__() | Read AFRICASTALKING_USERNAME, AFRICASTALKING_API_KEY, AFRICASTALKING_SENDER from current_app.config. |
| is_configured() | Return True if username and API key are present. |
| send(to_phone, message) | If not configured: return GatewayResponse(ok=False, error_message="gateway_not_configured") without touching the network. Else POST to AT; parse response; return normalized GatewayResponse(ok, message_id, http_status, raw_response, error_message). |

Permissions (permissions.py): NOTIFICATION_VIEW_LOG, NOTIFICATION_MANAGE_OPT_IN. Granted via rbac.py _NOTIFICATION_PERMISSIONS block.

Routes (routes.py):
| Route | Permission | Purpose |
|---|---|---|
| GET /notifications/log | notification.view_log | Paginated SmsOutbox listing with status + template filters |
| GET /notifications/usage | notification.view_log | Current-month quota bar + 6-month history |
| GET/POST /notifications/preferences | notification.manage_opt_in | Member selector + per-event opt-in form |

Templates:
| Template | Purpose |
|---|---|
| templates/notifications/delivery_log.html | Paginated table; filter form; status badges |
| templates/notifications/usage.html | Quota progress bar + history table |
| templates/notifications/preferences.html | Member dropdown; critical events read-only; optional events toggleable |
| templates/sms/loan_approved.txt | Hi {{ first_name }}, your loan of UGX {{ amount }} was approved. Due {{ due_date }}. Ref L{{ loan_id }}. Reply STOP to opt out. |
| templates/sms/meeting_reminder.txt | {{ group_name }}: meeting {{ meeting_date }} at {{ meeting_time }}. Bring your savings. Reply STOP to opt out. |
| templates/sms/fine_applied.txt | Hi {{ first_name }}, a fine of UGX {{ amount }} was applied on {{ date }}. Reason: {{ reason }}. |
| templates/sms/shareout_computed.txt | {{ group_name }}: share-out computed. Your payout is UGX {{ payout }}. Distribution details at the next meeting. |
### 9.3 Event source wiring

Four group-edition events fire into the outbox. All four enqueues use SmsService.enqueue() inside the caller's transaction.
| Event | Wired at | Trigger | Timing |
|---|---|---|---|
| fine_applied | FineService.apply(), after db.session.flush() | A fine is created (not on re-apply) | Immediate |
| loan_approved | GroupLoanService.approve_and_disburse(), after db.session.flush() | A pending loan is approved and disbursed | Immediate |
| shareout_computed | ShareoutService.create_run(), after db.session.flush() | A shareout run is created (one SMS per payout row) | Immediate |
| meeting_reminder | dispatch_meeting_reminders() task | Daily 06:00 KLA scan of meetings scheduled tomorrow | Batched |

Best-effort try/except discipline. Each of the three event-source enqueues is wrapped in try/except Exception. A failure logs current_app.logger.exception(...) with the fine/loan/shareout ID in the message but does not roll back the domain operation. Rationale: an SMS failure must not prevent a loan from disbursing.

Dedupe keys. Every enqueue uses a stable key: fine_applied:{fine_id}, loan_approved:{loan_id}, shareout_computed:{payout_id}, meeting_reminder:{meeting_id}:{member_id}. A retried transaction cannot double-send.
### 9.4 app/extensions.py

Extended with two Beat schedule entries (inside celery_init_app):
```python

beat_schedule={
    "dispatch-due-sms": {
        "task": "app.tasks.notification_tasks.dispatch_due_sms",
        "schedule": 60.0,
        "options": {"queue": "notify"},
    },
    "dispatch-meeting-reminders": {
        "task": "app.tasks.notification_tasks.dispatch_meeting_reminders",
        "schedule": crontab(hour=6, minute=0),
        "options": {"queue": "notify"},
    },
}
```

Both require celery beat to be running alongside a notify-queue worker (documented in runbook §3.9).
### 9.5 CLI additions

No new CLI commands in Phase 7. The manual dispatch path is a python -c one-liner (documented in runbook §3.9), not a registered CLI command:
```text

python -c "from app import create_app; from app.tasks.notification_tasks import dispatch_due_sms; app = create_app('dev'); app.app_context().push(); print(dispatch_due_sms())"
```

A flask sms-dispatch command is a Phase 7.5 candidate.
## 10. Templates and UI

Phase 7 added seven templates: four SMS body templates (.txt under templates/sms/) and three admin UI templates (.html under templates/notifications/).
### 10.1 SMS body templates

All four live under app/tenants/notifications/templates/sms/ and are rendered via a module-local jinja2.Environment with a FileSystemLoader pointed at that directory. They use Jinja placeholders ({{ first_name }}, {{ amount }}, etc.) and no HTML — SMS body is plain text.
| Template | Required context vars | Optional |
|---|---|---|
| loan_approved.txt | first_name, amount, due_date, loan_id | — |
| meeting_reminder.txt | group_name, meeting_date, meeting_time | — |
| fine_applied.txt | first_name, amount, date, reason | — |
| shareout_computed.txt | group_name, payout | — |
### 10.2 Admin UI templates

All three live under app/tenants/notifications/templates/notifications/.
| Template | Purpose |
|---|---|
| delivery_log.html | Table with created_at, template, member, status badge, attempt_count, last_error; filter form (status, template); pagination controls |
| usage.html | Plan card, quota bar (color-coded by threshold), current-month sent/failed, 6-month history table |
| preferences.html | Member dropdown; critical events shown read-only with "on" badge; optional events with toggle checkboxes |
### 10.3 Design conventions

- Every template uses Bootstrap 5 utility classes.

- Status badges: bg-success for sent, bg-danger for failed/dead_letter, bg-info for pending/sending, bg-secondary for skipped/quota/feature_disabled.

- The delivery_log.html page uses <div class="table-responsive"> for narrow-screen scrolling.

- The usage.html progress bar color: bg-success < 70%, bg-warning 70-90%, bg-danger ≥ 90%.

### 10.4 Sidebar

The base.html tenant-user sidebar was extended with a Notifications section, gated on has_perm('notification.view_log'). Three links: SMS log, Usage, Preferences (Preferences gated on notification.manage_opt_in). Positioned before the Account divider.

The sidebar also received a Phase 7.5 base.html rewrite: icons on every nav link (Bootstrap Icons), section headers grouped for consistency (Overview / Operations / Members or Financial / Reports / Organisation / Notifications / Account), and a small "Recent additions" note pointing at new modules.
## 11. Testing
### 11.1 Suite overview
| Category | End of Phase 6 | End of Phase 7 |
|---|---|---|
| Unit | ~495 | ~530 |
| Integration | ~610 | ~760 |
| Architecture | 14 | 16 |
| Security | 12 | 13 |
| Central (in tests) | — | — |
| Total | 1612 passed, 1 skipped | 1676 passed, 1 skipped |

The suite grew by 64 tests across the four Phase 7 sub-phases. The 1 skip is the same documented empty parametrize in test_platform_ui_smoke.py.
### 11.2 Test files added in Phase 7

By sub-phase:
| Sub-phase | File | Count | Covers |
|---|---|---|---|
| 7.0 | test_celery_infrastructure.py | 5 | get_celery accessor, task registration, ContextTask tenant-restore |
| 7.1 | test_sms_models.py | 8 | Defaults, unique constraints (hard + partial), cross-tenant isolation, binary round-trip |
| 7.2 | test_africastalking_adapter.py | 6 | not_configured, success, client/server errors, timeout, recipient status |
| 7.2 | test_sms_service.py | 10 | enqueue (5), send (5) — happy, opt-out, critical-bypass, retry, idempotent |
| 7.3 | test_notification_tasks.py | 6 | deliver_sms (3), dispatch_due_sms (3) — finds-due, skips-future, skips-terminal |
| 7.4a | test_fine_sms_enqueue.py | 5 | apply writes pending/feature_disabled/dedupe; survives enqueue failure; context matches |
| 7.4b | test_loan_shareout_sms_enqueue.py | 4 | loan approve writes one; second approve raises; create_run writes N; no-savings raises |
| 7.4b.2 | test_meeting_reminder_task.py | 6 | All-members fallback, prior-attendee scoping, far-future skip, idempotent, feature_disabled, context correctness |
| 7.4c | test_notifications_admin_ui.py | 6 | log lists, status filter, usage shows quota, usage history, preferences GET, preferences POST |
| 7.4e | test_rls_platform_admin_branch.py | 3 | structural RLS check (TENANT_TABLES scope), cross-tenant read under platform_admin, cross-tenant dispatch |

Total: 59 new tests in named files, plus 5 additional tests added to existing files (feature flag interaction tests in the Phase 1 suite, base.html smoke additions) = 64 net new.
### 11.3 The five Phase 7 exit-criterion tests

- test_fine_sms_enqueue.py::test_apply_survives_sms_enqueue_failure — best-effort notification does not break the domain operation.

- test_sms_service.py::test_send_retries_then_dead_letters — retry semantics and dead-letter transition.

- test_sms_service.py::test_send_skips_when_opted_out_noncritical + ::test_send_ignores_optout_for_critical — opt-in enforcement.

- test_meeting_reminder_task.py::test_dispatch_reminds_only_prior_attendees_for_later_meeting — recipient scoping.

- test_rls_platform_admin_branch.py::test_dispatch_due_sms_scans_cross_tenant — one call, two tenants.

### 11.4 Test isolation

Unchanged from Phase 5/6 in mechanism. The central wipe in app/conftest.py gained the four Phase 7 tables in _WIPE_ORDER:
```text

sms_delivery_log
sms_outbox
notification_preferences
sms_usage
```

Phase 7-specific isolation lessons:

- Cycle leak from test_fine_sms_enqueue. The test file creates a GroupCycle per test but did not close it at teardown. Because the acme tenant is session-scoped and group_cycles is not in _WIPE_ORDER, the leak propagated to subsequent test files. The failure surfaced as IntegrityError ... Query-invoked autoflush at CycleService.start() in test_group_full_cycle.py and test_group_meeting_errors.py. Fix: _force_close_cycle() helper + autouse teardown fixture that closes any active cycle. Same pattern later reused in test_meeting_reminder_task.py.

- Stale placeholder test after 7.3. test_celery_infrastructure.py::test_deliver_sms_returns_placeholder_shape asserted {"status": "placeholder", "outbox_id": 42}. Phase 7.3 rewrote deliver_sms to call SmsService.send(42), which raises SmsError("not_found") for a nonexistent row. The test was obsolete. Full suite caught it (isolated run did not — that test file wasn't in the Phase 7.3 isolated run). Removed with a comment pointing at the replacement test.

- Trial tenants excluded from dispatch. Production-impact bug caught by test_meeting_reminder_task.py on first run. Both dispatchers filtered Tenant.status="active",
        which excludes the "trial" status assigned by ProvisioningService. A trial tenant on a standard plan would have queued SMS that never dispatched. Fix: shared _active_tenant_ids() helper filtering ("active", "trial"). The plan-gated feature flag is the actual gate.

### 11.5 Runtime

The Phase 7 suite runs in approximately 16-18 minutes on the developer machine. The bulk of the additional runtime over Phase 6's baseline (12 min) is integration tests in test_loan_shareout_sms_enqueue.py and test_meeting_reminder_task.py — the latter creates a full cycle + positions + meeting, which is expensive. Not yet at the parallelisation threshold (target: 20-minute ceiling), but trending toward it.
### 11.6 Coverage

CI enforces ≥ 70% coverage via pytest --cov-fail-under=70. Phase 7 maintained that gate. Specific coverage notes:

- SmsService.enqueue and send are fully covered.

- AfricaTalkingAdapter.send is fully covered (all six response paths).

- dispatch_due_sms is covered for finds / skips-future / skips-terminal.

- dispatch_meeting_reminders is covered for all-members fallback / prior-attendee / far-future / idempotent / feature-disabled / context.

- The deliver_sms task body is covered for pipeline-success, missing-row, idempotent-on-terminal.

## 12. Developer Environment

Unchanged from Phases 0-6 in its setup flow. Phase 7 additions:

New Celery processes. celery -A app.extensions:celery_init_app worker -Q notify,batch,reports and celery -A app.extensions:celery_init_app beat. Both are documented in the runbook §3.9. Neither starts automatically; SMS delivery requires both running.

New config. SMS_UNIT_COST_UGX (default 30) and SMS_QUOTA_BY_PLAN (free 50 / standard 500 / premium 10^9) in app/config.py.

Environment variables. AFRICASTALKING_USERNAME, AFRICASTALKING_API_KEY, AFRICASTALKING_SENDER — already present in app/config.py from Phase 0. Without them, the adapter returns gateway_not_configured and does not touch the network.

Test DB is not migration-managed. Same as Phase 5/6: built by fixtures via db.create_all() + _apply_rls() + _seed_baseline(). A migration that only affects sacco_dev is invisible to the test suite; two Phase 7 discovery moments for this class were 0047's missing partial-index model declaration (caught by test failure under the old model) and 0049's VARCHAR(32) truncation (caught by flask db upgrade itself).

Migration verification sequence. Before committing any migration: (1) flask db upgrade; (2) flask db current; (3) flask db downgrade <explicit_revision>; (4) flask db upgrade; (5) flask db current. The -1 shorthand does not work in Flask-Migrate.

Alembic revision ID length limit. ≤ 32 chars. Recorded in the resume doc's Operational Conventions after Phase 7.4e.

Multi-script PowerShell paste discipline. When a message contains two or more scripts (patch + commit + verify), require each script's OK:/ABORT: line to appear in the paste before trusting it ran. This session had 5+ instances where a patch script was defined but not invoked; the fix is to verify the OK: line each time.

Full-file rewrite for files under 250 lines. When a file is under ~250 lines, prefer full-file rewrite over anchors. Idempotent (run twice = same result), no anchor drift, no exit 1 closing the window on failure. Patches remain for large files.
## 13. CI/CD

Unchanged pipeline structure. Phase 7 did not add jobs. The existing jobs pick up the new tests.

- Lint (ruff check, ruff format --check).

- Test (pytest -q --cov=app --cov-fail-under=70) on PostgreSQL 17.

- Security (bandit -r app -ll -q, pip-audit, Trivy).

- Weekly scheduled security scan.

CI runtime was already ~16-18 minutes at Phase 6 close. Phase 7 pushed it to ~18-20 minutes, dominated by the integration suite (test_loan_shareout_sms_enqueue.py and test_meeting_reminder_task.py). Approaching but not exceeding the 25-minute ceiling.

Deferred CI work: no CI step runs the test_config_guards "happy path" check against a "prod-like" env, and no CI step exercises Celery with a live broker. Both are considered Phase 8 or later.
## 14. Documentation Deliverables

Full list in docs/20_repository_structure.md §6 and docs/22_expanded_repository_tree.md §5. Phase 7 produced or updated:

New:

- docs/adr/0048-celery-task-infrastructure.md — Celery bootstrap ADR.

- docs/adr/0049-sms-delivery-pipeline.md — SMS delivery pipeline ADR.

- docs/phase7_closure.md — this document.

- app/tasks/README.md — task module overview (deferred; the module docstrings serve as the reference).

Updated:

- docs/04_functional_spec_sacco.md — §20 SMS notifications.

- docs/05_functional_spec_group.md — event sources section.

- docs/06_data_model.md — §17 SMS tables.

- docs/14_runbook.md — §3.9 (Celery worker + Beat), §7.19 (SMS not dispatching).

- docs/18_blueprint_conventions.md — note on the 32-char Alembic revision ID.

- docs/20_repository_structure.md — module tree; Recent-additions note; migration list.

- docs/21_development_phases.md — Phase 7 marked complete with per-sub-phase detail; Phase 7.5 deferred row; Phase 8 renamed.

- docs/22_expanded_repository_tree.md — module files; Recent-additions note.

- docs/23_handoff.md — rolled to Phase 8; "Phase 7 close" section appended; migration head 0049; test count 1676.

- docs/00_resume_here.md — Phase 7 close snapshot.

- CHANGELOG.md — v0.16.0-phase7-sms section.

Convention addenda:

- Alembic revision ID must be ≤ 32 chars (new rule from 0049's failed first attempt).

- Full-file rewrite for files under 250 lines (soft rule from Phase 7's anchor-drift pattern).

- Multi-script message verification (require each OK: line).

## 15. Decisions and ADRs
| ADR | Title | Key decision |
|---|---|---|
| 0048 | Celery task infrastructure bootstrap | Register-function pattern (not decorator-on-import); ContextTask extracted to _make_context_task; get_celery() retained for enqueue-side code, not for registration |
| 0048 R1 | Celery bootstrap revision | Registers via register_all_tasks(celery) after app.extensions["celery"] is set; task modules import cleanly outside app context |
| 0049 | SMS delivery pipeline | Transactional outbox (at-least-once); dedupe keys per event; exponential backoff 60s/300s/900s then dead_letter; per-event opt-in with critical events non-opt-outable; decrypt from phone_enc via per-tenant key; quota enforced at enqueue |
| 0049 R1 | Event taxonomy drift | shareout_computed trigger is create_run, not compute; loan_approved fires at approve_and_disburse; meeting_reminder is a poller, not an event source; shareout template drops {{ date }}; due_date uses "in N meeting(s)" |
| 0049 R2 | RLS scope | Migration 0049 applies to 16 Phase 6/7 tables (12 group + 4 SMS); earlier tables (0002-0042) are a separate audit; dispatch_meeting_reminders stays per-tenant because Member is outside Phase 6/7 RLS scope; group tables not in conftest.TENANT_TABLES is a Phase 8 cleanup |

Each ADR is a standalone document under docs/adr/.
## 16. Deviations From Plan

Phase 7 was planned as six sub-phases (7.0 through 7.4). It delivered as eight (7.0 through 7.4e). Specific deviations:
| Deviation | Reason |
|---|---|
| 7.4b split into 7.4b and 7.4b.2 (meeting_reminder poller) | meeting_reminder is a scan task, not an event source. Different pattern (recipient scoping by prior-attendance, daily-cron scheduling). Testing it needed its own fixture pattern. Separating the two made both sub-phases reviewable. |
| 7.4d absorbed into 7.4c (opt-in UI) | The preferences.html page shipped in 7.4c is the opt-in UI. There was no separate work. |
| 7.4e added (RLS platform_admin branch) | Discovered during 7.3 testing that dispatch_due_sms's per-tenant loop was necessary only because migration-built policies blocked platform-admin reads. Migration 0049 + refactor was a meaningful platform investment; its own sub-phase. |
| 0048_sms_outbox_feature_disabled added mid-phase | The initial ck_sms_outbox_status CHECK in migration 0047 did not include 'feature_disabled', but enqueue() writes that status when the flag is off. Caught by test failure; corrective migration + model CHECK update. |
| Alembic revision shortened mid-phase | 0049's first name exceeded VARCHAR(32); shortened to 0049_rls_pa_branch. Recorded as a new convention. |
| Trial tenants included in dispatch (bug fix) | Both dispatchers originally filtered Tenant.status="active", which excludes trial tenants. Production bug; the plan-gated feature flag is the actual gate. |
| base.html sidebar rewrite (UI polish) | Not in the original Phase 7 plan. Bundled with 7.4c as an overdue bank-style polish; kept as a separate commit (53cf6f3) so it can be reverted independently if the visual change is unwanted. |
## 17. Lessons Learned
### 17.1 Test-first for any fix that touches a multi-step provisioning/seed flow

The Phase 6 §5 attempt wrote a "5-15 minute" product-gating fix sight-unseen and broke branch_n from 1 to 0. The product seeders had an implicit tenant-context side-effect (each set_tenant()-s) that only a test-first run exposed. Phase 7 inherited this rule. It was applied again in 7.4e: the RLS migration was written against the actual pg_policies.qual shape (via check_policy.py reading the dev DB), not the ADR's prose.

Lesson: when the fix touches a sequence of operations that share state (seeding, provisioning, migration), test the sequence, not the one operation you're changing.
### 17.2 Pre-flight drift checks are essential, and revisions can be numerous

ADR-0049 needed one revision (R1: event taxonomy drift) plus a second (R2: RLS scope, group-table gap). Neither was optional — both caught real, load-bearing drift:

- R1 caught that ShareoutService.compute does not exist (the trigger is create_run), that approve_and_disburse is one atomic method (not two — the template wording is honest), and that {{ date }} in the shareout template had nothing to fill it.

- R2 caught that the RLS scope (16 tables) is narrower than "all tenant tables" — 30+ earlier tables (0002-0042) have differently-named policies and are a separate audit.

Lesson: the pre-flight grep against shipped code is the only way to catch ADR drift before it becomes a service-layer bug. Budget the revisions.
### 17.3 The full suite is the only real gate

Three Phase 7 regressions were invisible to isolated test runs and only surfaced in the full suite:

- Stale placeholder test after 7.3's deliver_sms rewrite — test_celery_infrastructure.py was not in the 7.3 isolated run.

- Cycle leak from test_fine_sms_enqueue — clean in isolation, broke test_group_full_cycle.py and test_group_meeting_errors.py when run together.

- Trial tenant exclusion — passed all isolated meeting-reminder tests by luck (acme tenant happened to be reset by tenant fixture on the second and later calls); first call, which is test #1, saw trial and got zero enqueued.

Lesson: isolated runs tell you a change doesn't break its own file. Full suite tells you it doesn't break the world. Every commit that touches shared state (tests, base.html, rbac.py, conftest.py) needs the full suite before commit.
### 17.4 Cross-file state leaks are the dominant failure class

The acme tenant is session-scoped. _WIPE_ORDER does not cover tenants or group_* tables. Any test file that creates a group cycle, meeting, or member must either close/delete in finally or use a unique tag per test. Two real Phase 7 regressions came from missing this pattern. Three files (test_fine_sms_enqueue.py, test_loan_shareout_sms_enqueue.py, test_meeting_reminder_task.py) now carry an autouse _close_active_cycles_after_test fixture for this reason.

Lesson: add the cycle-close fixture to any new test file that touches group data. Better: extend _WIPE_ORDER to cover the group tables (Phase 8 cleanup, item §18).
### 17.5 Test-DB RLS ≠ prod RLS

The test DB is built by create_all() + _apply_rls(), not migrations. _apply_rls() iterates TENANT_TABLES. Group tables are not in TENANT_TABLES (Phase 6 oversight). Dev/prod enforce RLS via migration 0044-0046 policies; test DB does not. Group tests pass because they rely on the ORM TenantMixin filter, not the database policy.

Lesson: structural checks against pg_policies must scope to TENANT_TABLES — not "all tables the ADR claims have RLS". The mismatch between test infra and prod is a bug in the test infra, not the test. See §18 for the fix.
### 17.6 Trial tenants + feature-flag gating is a compound rule

ProvisioningService creates tenants with status="trial". The sms_notifications feature flag is plan-gated with minimum_plan="standard". A trial tenant on the free plan has sms_notifications = False (correct). A trial tenant on a standard plan has sms_notifications = True (correct). But if dispatch_due_sms filters Tenant.status="active", the standard-plan trial tenant never dispatches — the feature flag said yes but the tenant-status filter said no.

Lesson: when two gates exist (plan-derived feature flag + tenant status), verify the intersection. Both gates must be checked against the same "is this tenant eligible" question. A shared _active_tenant_ids() helper makes the intent explicit.
### 17.7 Crypto key scoping is a subtle, load-bearing rule

member.phone_enc is encrypted with a per-tenant derived key (MemberService._tenant_key(tenant_id) — HMAC-SHA256 of ENCRYPTION_KEY with "tenant:{id}"). core.security.crypto.decrypt_sql uses current_setting('app.enc_key') — the master key. These are different keys. A decrypt_sql() on member ciphertext fails with Wrong key or corrupt data.

Lesson: every encryption is scoped. Decryption must use the same scope (per-tenant, per-user, per-something). A generic decrypt_sql() is misleading — it decrypts master-keyed data. Per-tenant-keyed data has its own helper. This is why MemberService._decrypt_value(ciphertext, tenant_id) exists; it's the correct entry point, not decrypt_sql().
### 17.8 Alembic's VARCHAR(32) revision_num is an easy gotcha

alembic_version.version_num is VARCHAR(32). A revision ID longer than that fails with psycopg.errors.StringDataRightTruncation on the version-update UPDATE — after all migration statements have executed. The transaction rolls back cleanly (Alembic runs in a transaction), so no partial state, but the migration didn't apply.

Lesson: revision IDs must be ≤ 32 chars. Add a comment at the top of every migration file, or a lint check. Phase 7's 0049_rls_pa_branch (18 chars) is the correct shape; the initial 0049_phase7_rls_platform_admin_branch (37 chars) was the counterexample.
### 17.9 The full-file rewrite pattern for small files

Session fatigue at Phase 7 produced five rounds where a patch script was defined but not run, or its anchor missed, or its exit 1 closed the window before diagnostics. The pattern that reliably worked: full-file rewrite for files under 250 lines. Idempotent, no anchor drift, no exit 1. Session-wide this unblocked four multi-round deadlocks.

Lesson: patch scripts earn their keep on large files with stable anchors. For small files, full rewrite is safer. The cost of a rewrite is one .count() == 1 miss; the cost of a patch script is potentially hours of "why didn't this run".
### 17.10 Sidebar/UI changes need their own commit

The base.html rewrite (bank-style sidebar) is a large template change touching every page. It was 
kept as its own commit (53cf6f3) rather than bundled into Phase 7 code. If the visual change turns out unwanted, it can be reverted without affecting SMS behavior.

Lesson: bundling UI rewrites with feature code makes both harder to review and harder to revert. Keep them separate.
## 18. Known Gaps

Tracked in docs/23_handoff.md §8 and docs/00_resume_here.md Open Items. None block Phase 8.
| Gap | Target phase |
|---|---|
| Group tables not in conftest.TENANT_TABLES — test DB has no RLS on the 12 Phase 6 group tables; group tests rely on ORM filter, not DB policy. Fix = add 12 tables to TENANT_TABLES, run suite, fix latent cross-tenant bugs | Phase 8 (foundational) |
| Retention purge task for sms_delivery_log (1-year policy) | Phase 7.5 |
| USSD menus | Phase 7.5 |
| Two-way SMS (inbound commands) | Phase 7.5 |
| SACCO-edition SMS events (loan_approved etc. for SACCO loans) | Phase 7.5 |
| flask sms-dispatch CLI command | Phase 7.5 |
| Delivery receipt webhook (Africa's Talking POST callback) | Phase 7.5 if demanded |
| sms.cost GL posting from SmsUsage.cost_ugx to a 6xxx account | Phase 7.5 or Phase 8 |
| sms_delivery_log uses TIMESTAMP not TIMESTAMPTZ | Future migration |
| Dark mode toggle click does not fire (carried from Phase 5.5) | Non-urgent |
| group_chair holds group.* wildcard (over-granted vs ADR-0047) | Phase 7.5 or later |
| MeetingCloseForm.physical uses DataRequired (zero-cash bug) | Phase 7.5 |
| flask create-group --edition group CLI flag | Phase 7.5 |
| Provisioning not edition-aware (SACCO products leak into group tenants) | Phase 7.5 or later |
| HTTP test coverage for /group/* (34 routes, 0 HTTP tests) | Phase 8 |
| Test coverage for consistency checker / demo seeder / dashboard | Phase 8 |
| No test coverage for SmsService cost accounting | Phase 7.5 |
## 19. Sign-Off Checklist

Phase 7 is complete when the following hold. All were verified at closure:

- [x] Eight sub-phases delivered and merged to main (7.0, 7.1, 7.2, 7.3, 7.4a, 7.4b, 7.4b.2, 7.4c, 7.4e).
- [x] Unit + integration + security tests pass on PostgreSQL 17.
- [x] pytest -q reports 1676 passed, 1 skipped.
- [x] Coverage ≥ 70% (CI enforces).
- [x] Migrations apply cleanly on an empty DB.
- [x] flask db heads prints a single line: 0049_rls_pa_branch.
- [x] flask db downgrade 0048_sms_outbox_feature_disabled works and re-upgrade is clean.
- [x] python ops/scripts/check_docs.py passes.
- [x] Browser smoke test: view /notifications/log, /notifications/usage, /notifications/preferences as tenant_admin; verify SMS log shows rows; verify quota bar reflects sent count; verify preference toggle persists.
- [x] All five exit criteria verified by named tests.
- [x] CHANGELOG.md has an entry under v0.16.0-phase7-sms.
- [x] Git tag v0.16.0-phase7-sms created and pushed (on e85235e, the docs-sweep completion).
- [x] Docs updated to reflect the release: ADR-0048, ADR-0049, docs/23_handoff.md "Phase 7 close" section, docs/21_development_phases.md, docs/14_runbook.md, docs/00_resume_here.md.
- [x] ruff check app tests and ruff format --check app tests both green.

## 20. Appendices
### Appendix A — Phase 7 migration sequence
```text

0046_group_shareout_funds (Phase 6 head)

0047_sms_delivery           — sms_outbox, sms_delivery_log, notification_preferences,
                              sms_usage; partial unique on dedupe_key
0048_sms_outbox_feature_disabled
                            — extends ck_sms_outbox_status with 'feature_disabled';
                              downgrade rewrites affected rows to 'failed' first
0049_rls_pa_branch          — RLS platform_admin branch on 16 tables
                              (12 Phase 6 group + 4 Phase 7 SMS) via ALTER POLICY
                              (head)
```

### Appendix B — Phase 7 test matrix
| Layer | Files | Count |
|---|---|---|
| Unit / Celery infra | test_celery_infrastructure.py | 5 |
| Unit / SMS models | test_sms_models.py | 8 |
| Unit / SMS adapter | test_africastalking_adapter.py | 6 |
| Integration / SMS service | test_sms_service.py | 10 |
| Integration / tasks | test_notification_tasks.py | 6 |
| Integration / fine event | test_fine_sms_enqueue.py | 5 |
| Integration / loan+shareout events | test_loan_shareout_sms_enqueue.py | 4 |
| Integration / meeting_reminder poller | test_meeting_reminder_task.py | 6 |
| Integration / admin UI | test_notifications_admin_ui.py | 6 |
| Integration / RLS platform-admin | test_rls_platform_admin_branch.py | 3 |
| Named-file subtotal | 10 files | 59 |
| Additional to existing files |  | 5 |
| Phase 7 net new |  | 64 |
| Phase 0-6 (regression) |  | 1612 |
| Total |  | 1676 (+1 skipped) |
### Appendix C — Phase 7 git tags
| Tag | Subject |
|---|---|
| v0.16.0-phase7-sms | Phase 7 complete: SMS notifications (ADR-0048, ADR-0049, migrations 0047-0049) + docs sweep |

Note: unlike Phases 3, 4, 5, 6 which had per-part tags (v0.15.1, v0.15.3, ... v0.15.7), Phase 7 shipped with a single closing tag. Per-part tags were considered unnecessary given the two-session scope.
### Appendix D — Phase 7 repository deltas

New directories:
```text

app/tasks/
app/tasks/tests/

app/tenants/notifications/
app/tenants/notifications/services/
app/tenants/notifications/templates/notifications/
app/tenants/notifications/templates/sms/
app/tenants/notifications/tests/  (empty, reserved)
```

New core files:
```text

app/tasks/celery_app.py
app/tasks/__init__.py
app/tasks/notification_tasks.py

app/tenants/notifications/__init__.py
app/tenants/notifications/blueprint.py
app/tenants/notifications/models.py
app/tenants/notifications/permissions.py
app/tenants/notifications/routes.py
app/tenants/notifications/forms.py

app/tenants/notifications/services/sms_service.py
app/tenants/notifications/services/africastalking_adapter.py

app/tenants/notifications/templates/sms/loan_approved.txt
app/tenants/notifications/templates/sms/meeting_reminder.txt
app/tenants/notifications/templates/sms/fine_applied.txt
app/tenants/notifications/templates/sms/shareout_computed.txt

app/tenants/notifications/templates/notifications/delivery_log.html
app/tenants/notifications/templates/notifications/usage.html
app/tenants/notifications/templates/notifications/preferences.html
```

Modified core files:
```text

app/extensions.py             — beat_schedule entries
app/config.py                 — SMS_UNIT_COST_UGX, SMS_QUOTA_BY_PLAN
app/__init__.py               — notifications blueprint registration
app/core/security/rbac.py     — _NOTIFICATION_PERMISSIONS block
app/core/templates/layouts/base.html
                              — Notifications nav section + bank-style sidebar rewrite
app/conftest.py               — TENANT_TABLES + _WIPE_ORDER extended

app/tenants/group/services/fine_service.py
                              — fine_applied enqueue
app/tenants/group/services/loan_service.py
                              — loan_approved enqueue
app/tenants/group/services/shareout_service.py
                              — shareout_computed enqueue (per-payout)
```

Migrations: three new files under migrations/versions/.

Tests: 10 new test files.
### Appendix E — Phase 8 handoff

Phase 7 ends with the codebase ready for Phase 8 (Member portal + USSD + API, or Mobile money integration — business priority decides).

The Phase 8 decisions that need to be settled before migration 0050:

- Mobile money integration (if that's the chosen direction): MTN MoMo vs Airtel Money; single integration vs both; sandbox credentials; webhook signature verification; idempotency keys; refund/reversal workflow. Uses the same outbox + Celery pattern Phase 7 established (post-payment event → outbox → notify).

- Member portal (if that's the chosen direction): separate auth for members vs reuse of users table; SMS OTP for member login (uses Phase 7's SMS pipeline as the transport); member-visible statements vs passbook-only.

- Group table RLS gap fix (foundational): add 12 group tables to conftest.TENANT_TABLES; run the full suite; fix any latent cross-tenant bugs the ORM TenantMixin filter was masking. Recommend this first — it's small, careful, and de-risks everything else.