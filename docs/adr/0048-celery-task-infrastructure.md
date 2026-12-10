# ADR-0048: Celery task infrastructure bootstrap

- **Status:** Accepted (implemented Phase 7)
**Date:** 2026-10-22
**Supersedes:** None
**Superseded by:** None

---

## Context

Phase 7 (SMS notifications) requires an asynchronous task layer. Pre-flight
revealed that the Celery factory is complete and well-designed, but no task
exists and no test exercises it.

### What already exists (verified by grep, 2026-10-22)

| Asset | Location | Status |
|---|---|---|
| celery_init_app(app) factory | app/extensions.py | Complete |
| Call site in create_app | app/__init__.py:121 | Wired |
| Broker default (dev) | app/config.py:140 | redis://localhost:6379/1 |
| Broker default (test) | app/config.py:273 | memory:// |
| Queue routing (9 modules) | extensions.py:103-113 | Configured |
| ContextTask for tenant restore | extensions.py inside factory | Complete |
| Kill switches | CLI, TESTING, CELERY_ENABLED env | Complete |

### What is missing

- app/tasks/celery_app.py is 0 bytes; task modules have no canonical place
  to import the Celery instance from
- No shared_task or celery.task decorator exists anywhere in the codebase
- No test exercises the factory, task registration, or ContextTask behavior
- 12 zero-byte task files in app/tasks/ document intended module boundaries
  but contain no code

---

## Decision

Wire Celery task infrastructure so Phase 7 (SMS) and future batch work
(interest accrual, reminders, reports) can land without re-inventing task
infrastructure.

### Phase 7.0 scope

**1. Fill app/tasks/celery_app.py.** Replace the 0-byte stub with a
**get_celery()** helper that reads **current_app.extensions.get("celery")**.
Task modules use this helper to register themselves; if it returns None
(tests / CLI), tasks no-op gracefully. Tests that need to exercise task
bodies call the underlying service directly, not enqueue.

**2. Fill app/tasks/notification_tasks.py.** First real task. Define a
**deliver_sms(outbox_id)** function that logs a placeholder and returns
{"status": "placeholder"}; register it as a Celery task with name
**app.tasks.notification_tasks.deliver_sms** (matching the queue routing
already in extensions.py). Actual delivery comes in Phase 7.2.

**3. Test infrastructure.** tests/integration/test_celery_infrastructure.py:

- Build a throwaway Celery instance with broker="memory://" and
  task_always_eager=True
- Register a trivial task, call it, assert the return value
- Test ContextTask with __tenant_id__ kwarg: set tenant in the test,
  verify the task sees get_tenant_id() inside

**4. Runbook addition.** docs/14_runbook.md: document how to start a worker
in dev. The exact invocation depends on how the worker discovers the app;
verify in Phase 7.0.

### Out of scope (deferred to later phases)

- SMS delivery logic (Phase 7.2)
- Business tasks (interest, reminders, reports, reconciliation). Stubs stay
  0-byte until their respective phases.
- Multi-worker deployment topology
- Task result persistence / Flower monitoring
- Celery Beat scheduler setup 
---

## ContextTask RLS caveat (resolved in R1; extended in R2)

**Status: resolved.** R1 (below) added the test that closed this caveat.
R2 records the T10 hardening (`try/finally clear_all()`) added 2026-11-03.
The analysis below is preserved as historical context.

The ContextTask.__call__ method inside celery_init_app does two things in
sequence:

1. Enters an app context.
2. If a __tenant_id__ kwarg is present, calls
   set_tenant(db.session.get(Tenant, tenant_id)) before invoking the task
   body.

The **db.session.get(Tenant, ...)** call runs before set_tenant() is invoked.
Under RLS, this read happens with the worker's default session state, which
is neither platform-admin nor tenant-scoped. If the RLS policy on **tenants**
blocks such reads, the task will fail to load the Tenant row and raise.

Two possible fixes:

- **A**: Wrap the lookup in use_platform_admin() (currently a test-only
  context manager in app/conftest.py; would need to be promoted to
  production code in app/core/tenancy/context.py).
- **B**: Skip the Tenant lookup entirely. Task arguments pass tenant_id and
  the task body calls a new set_tenant_by_id(tenant_id) helper directly. No
  admin elevation needed.

**Recommendation (original):** Test in Phase 7.0. If the RLS read fails, choose fix B
(simpler, no admin elevation in worker). Record the choice in this ADR as a
revision.

**Outcome:** R1 added `test_context_task_restores_tenant_before_body` (see
`tests/integration/test_celery_infrastructure.py`). The test confirmed the
pre-`set_tenant()` `db.session.get(Tenant, ...)` succeeds -- `tenants` RLS
permits the read. Neither fix A nor fix B was required; the original design
was correct.

---

## Consequences

**Positive:**

- Phase 7 (SMS) has a landing pad.
- Future batch work uses the same pattern.
- Test infrastructure exists before the first real task.
- No new architectural decisions deferred to implementation.

**Negative / risk:**

- The get_celery() pattern requires task modules to guard against None;
  adds small boilerplate.
- Worker deployment (how to run celery worker alongside Flask) is out of
  scope; Phase 7.3 will cover it.
- ContextTask RLS behavior verified in R1 (see
  `tests/integration/test_celery_infrastructure.py`). Phase 7.2+ can depend on it.

---

## Rollout

No feature flag - this is internal infrastructure. Tasks are dormant until
Phase 7.2+ enqueues them. Production worker only starts once Phase 7.3 lands.

---

## Revision history

| Rev | Date | Change |
|---|---|---|
| (draft) | 2026-10-22 | Initial draft after pre-flight greps |
---

## R1 (2026-10-22): Task registration pattern changed

The draft said task modules do `_celery = get_celery()` at module level.
That does not work: `get_celery()` reads `current_app.extensions` and
raises `RuntimeError: Working outside of application context` when the
task module is imported before any app context exists (which is exactly
the worker bootstrap path).

**Replacement**: each task module exports a `register(celery)` function.
`celery_init_app` calls `register_all_tasks(celery)` once, after storing
`app.extensions["celery"]`. Task modules import cleanly anywhere; tasks
are plain functions, callable synchronously in tests.

**Also**: `ContextTask` moved out of the factory to a module-level
`_make_context_task(app, celery) -> type`. Enables the ContextTask test
that §Phase 7.0 step 3 promised. Factory calls
`celery.Task = _make_context_task(app, celery)`.

`get_celery()` is retained for enqueue-side code (routes, services,
CLI) that wants to `send_task`. Task registration no longer uses it.

Files added/changed in Phase 7.0:
- `app/tasks/__init__.py` — register_all_tasks dispatcher
- `app/tasks/celery_app.py` — get_celery accessor (enqueue-side)
- `app/tasks/notification_tasks.py` — register(celery) + deliver_sms
- `app/extensions.py` — register_all_tasks call + _make_context_task extract
- `tests/integration/test_celery_infrastructure.py` — 5 tests, incl.
  ContextTask tenant-restore verification (closes the caveat flagged
  in the draft)

## R2 (2026-11-03): ContextTask clears tenant + platform_admin on task exit

**Triggered by:** T10 audit against the threat model (docs/13_threat_model.md).
Residual: prior to this revision, `ContextTask.__call__` set the tenant
contextvar before the body but did not clear it afterwards. On a long-lived
worker thread, a task that received `__tenant_id__=N` left the contextvar
set to N for the next task on the same thread. A subsequent task that did
not pass `__tenant_id__` (a legitimate pattern for Beat-scheduled global
tasks like `dispatch_due_sms`) then ran with the prior task's tenant
context -- a cross-tenant leak until the next task body set context.

**Fix:** wrap the task body in `try/finally`; the `finally` calls
`clear_all()` (which clears both the tenant contextvar and the
platform_admin flag) on every task exit -- success or exception.

**Tests:** `test_context_task_clears_tenant_after_body` and
`test_context_task_clears_platform_admin_even_if_task_forgot` in
`tests/integration/test_celery_infrastructure.py`. Both use eager mode;
no Redis, no DB.

**Files changed in this revision:**
- `app/extensions.py` -- `_make_context_task` adds `try/finally: clear_all()`
- `tests/integration/test_celery_infrastructure.py` -- 2 new tests
- `docs/13_threat_model.md` -- T10 status flipped from adr-cited to
  code-verified for coverage

**Interaction with fix A/B discussion above:** none. The RLS caveat was
about reading `Tenant` before `set_tenant()`; this revision is about
*clearing* the context after. Independent concerns; both verified.
