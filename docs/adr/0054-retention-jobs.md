# ADR-0054: Data Retention Jobs

- **Status:** Accepted (implemented 2026-11-04)
- **Deciders:** Architect, Security Lead, Compliance Lead
- **Related:**
  - `docs/08_security.md` §6.5 (Retention) — the policy this ADR implements
  - ADR-0002 (multi-tenancy via RLS) — per-tenant isolation for purge jobs
  - ADR-0051 (DSR endpoints) — `member_pii_escrow` and its `retain_until` floor
  - ADR-0052 (anomaly detection) — pattern for daily batch Celery tasks
  - S.I. 51/2020 Reg 33(1) — 10-year member-account retention floor
  - Uganda Data Protection and Privacy Act, 2019 — storage limitation principle

---

## Context

`docs/08_security.md` §6.5 declares retention windows for eight data
classes. Three are **floors** (minimums that must be met — the data
must persist at least N years). Three are **ceilings** (maximums —
the data must not persist past N years without a specific legal
basis). Two are infrastructure (backups, email logs).

Only ceilings produce purge jobs. Floors produce obligations not to
delete. Conflating the two is the primary conceptual trap this ADR
resolves.

| Class | Retention | Type | Purge job? |
|---|---|---|---|
| Member share & savings accounts | 10y min | Floor | No — keep 10y+ |
| GL, transactions, loan postings | 7y min | Floor | No — keep 7y+ |
| Audit log | 5y min | Floor (see D2) | No |
| Member PII (post-exit) | Exit + 90d, then purge | Ceiling | **Yes** — already implemented (`auto_erase_exited_members`, ADR-0051 D11) |
| Session data | 30d max | Ceiling | **Yes** — this ADR |
| SMS logs | 2y min | Ceiling (see D6) | **Yes** — this ADR |
| Email logs | 1y min | N/A | No — no table exists |
| Backups | PITR + archives | Infrastructure | No — outside app scope |

This ADR ships the two ceiling purges not yet implemented (sessions,
SMS), plus the escrow purge deferred in ADR-0051 R6. It explicitly
does **not** touch the floor classes — those are obligations to
preserve, not delete.

---

## Decision

### D1 — Scope: three purge rules across three tables

| Table | Purge rule |
|---|---|
| `user_sessions` | `expires_at < as_of - 30 days` |
| `sms_delivery_log` (then `sms_outbox`) | `created_at < as_of - 730 days` |
| `member_pii_escrow` | `retain_until < as_of - 30 days` |

Ordering within the SMS pair matters: `sms_delivery_log.outbox_id` is
`ON DELETE CASCADE` to `sms_outbox`. Purging logs first (by their own
`created_at` age) removes them cleanly; purging `sms_outbox` after
cascades any orphan log rows that somehow survived (impossible by
construction — logs are created after outboxes — but the cascade is
the safety net).

### D2 — `audit_log` is not purged

The audit hash chain is global and append-only (migration 0024
deliberately removed RLS from `audit_log` so the chain verifier can
walk it). Purging any row before 5 years or after would disconnect
the chain from its genesis — `verify_global_chain` (T13) would report
a break where there was none.

The §6.5 "5 years" is a **forensic retention target**, not a purge
schedule. Disk cost of the audit log at pilot scale is negligible.
If a future operator needs to free space, that is a signed-off
incident with an explicit chain-continuity plan, not a routine job.

Rejected alternative A: purge audit rows at 5y with chain-gap
tolerance. Rejected because chain breaks trigger P1 alerts
(`system.audit_chain_break`) and would cost on-call attention for a
non-incident.

### D3 — 10y and 7y floors are floors, not purge dates

The member-account row and the GL/transaction rows are never purged
by an automatic job. Their retention is a legal obligation. Even
post-DSR-erasure, the ledger rows survive with broken PII FKs
(pseudonymized `members` row) — that is the intent of ADR-0051 D7.

Any future feature that wants to purge these must be a specific,
documented decision per data class — not a generic retention job.

### D4 — `member_pii_escrow` purges at `retain_until + 30 days`

ADR-0051 R6 said a future retention job would purge escrow rows past
their window. This is that job.

The `retain_until` field is set to `sealed_at + 10 years` per
S.I. 51/2020 Reg 33(1). The 30-day grace lets a regulator's request
that arrives at the boundary be answered — an escrow row is not
deleted the day the 10-year window closes, but 30 days after.

The related `member_dsr_requests` row is **not** purged. It records
that an erasure occurred (with `request_kind='erase', status='completed'`)
but holds no PII — the `pii_blob` lives only in `member_pii_escrow`.
After escrow purge, the DSR request survives as a compliance record
without content.

### D5 — `user_sessions` purges at `expires_at + 30 days`

§6.5 says "until expiry (30 days max)". A session's `expires_at` is
the authoritative end-of-validity; the 30-day grace matches the
"max" language — a session that expired 30 days ago is definitively
past its useful life.

Revoked sessions (`revoked_at IS NOT NULL`) are purged on the same
30-day rule — the revocation timestamp does not extend their life;
`expires_at` remains the ceiling.

### D6 — SMS logs purge at 2 years, hard delete

`sms_outbox` and `sms_delivery_log` rows older than 730 days are
hard-deleted. Two years is the §6.5 target; 730 is chosen over 365×2
for calendar drift safety (never purges early).

No archival step in v1 — a compliance officer asking "what did we
send on 2023-11-04?" in 2026 gets no answer. That is documented
debt, not an oversight. Archiving (S3 export before delete) is a
future feature if a real audit demands it.

Reasoning for hard delete rather than NULL-out: SMS bodies contain
PII (phone numbers, names, message text). Retaining a
`<redacted>` shell past the retention window serves no compliance
purpose. Retention ceiling = deletion, not redaction.

### D7 — Application-log evidence, not audit-log rows

Each purge run logs one structured line per (table, tenant, run):

    retention_purge: table=user_sessions tenant=5 purged=42 cutoff=2026-10-05

The application logger is the audit evidence. **No `AuditLog` row is
inserted** for retention purges.

Rationale:
- Retention is a *scheduled system operation*, not a user action.
  `AuditLog.user_id` has no meaningful value ("system" isn't a
  user account).
- The audit chain is deliberately fragile to write-side changes;
  constructing an `AuditLog` row by hand outside the listener (at
  `app/core/security/audit.py:493`) risks hash divergence. The
  helper that would make this safe does not exist and adding it
  touches critical path.
- §6.5 does not require DB-level evidence per purge. Compliance can
  answer "did the job run?" from the log stream and from observable
  row-count drop.
- If a future auditor demands a DB evidence trail, add a
  `retention_runs` table (append-only, `(run_at, table, tenant_id,
  purged_count)`) and write one row per (table, tenant) — a schema
  change, not a chain-touching change.

Rejected alternative B: `record_audit_event()` public helper in
`audit.py`, called once per (table, tenant, run). Rejected for v1
because it couples retention to the chain's write path for a
non-user action. Reconsiderable if DB evidence is later mandated.

### D8 — Daily Celery task at 05:00 KLA, `batch` queue

Fits the existing schedule without overlap:

    02:00  verify_audit_chain
    03:00  auto_erase_exited_members
    04:00  batch_scan_all_tenants
    05:00  purge_expired_records        <- new
    06:00  dispatch_meeting_reminders
    07:00  daily_digest

Every hour is distinct. Any single job can run long without
queueing behind the next; only two jobs at once would collide, and
none do.

### D9 — Per-tenant isolation via `set_platform_admin` + `tenant_context`

Same pattern as `auto_erase_exited_members` (ADR-0051 D11) and
`batch_scan_all_tenants` (ADR-0052 D3):

    clear_all()
    set_platform_admin(True)
    tenant_ids = [...]  # enumerate
    clear_all()

    for tid in tenant_ids:
        with tenant_context(tenant):
            # purge for this tenant only

Rationale: RLS must be enforced *during* the DELETE (not bypassed)
so a bug in the iteration cannot cross tenant boundaries. Platform-
admin mode is used only for enumeration; the per-tenant purge runs
under strict tenant context. Same discipline that closed R14.

### D10 — Idempotency via `as_of` + age filters

The service takes `as_of: date | None`. Tests inject a fixed date;
the Celery task uses `date.today()`.

Every purge is `WHERE <age_column> < as_of - <window>`. Re-running
with the same `as_of` is a guaranteed no-op — the rows that were
eligible the first time have been deleted, and the age predicate is
stable across runs on the same `as_of`.

The 30-day and 730-day windows are conservative on the boundary:
730d is calendar-safe; 30d matches §6.5's "30 days max" literally.

### D11 — No new migration required

Every column the purge queries already exists:

- `user_sessions.expires_at` — since migration 0001.
- `sms_outbox.created_at` and `sms_delivery_log.created_at` — from
  `TimestampMixin`.
- `member_pii_escrow.retain_until` — added in migration 0057, with
  index `ix_member_pii_escrow_tenant_retain_until` already declared
  in the model (ADR-0051 D5).

Query shape on each:

    DELETE FROM user_sessions
    WHERE tenant_id = :tid
      AND expires_at < :cutoff;

    DELETE FROM sms_delivery_log
    WHERE tenant_id = :tid
      AND created_at < :cutoff;

    DELETE FROM sms_outbox
    WHERE tenant_id = :tid
      AND created_at < :cutoff;

    DELETE FROM member_pii_escrow
    WHERE tenant_id = :tid
      AND retain_until < :cutoff_date;

`user_sessions` lacks an explicit index on `expires_at` — the number
of live sessions per tenant is small (low thousands), so a
sequential scan per tenant per day is acceptable. If a future tenant
grows past ~10^5 sessions, add `(tenant_id, expires_at)`.

---

## Consequences

### Positive

- **§6.5 ceilings are enforced.** Session and SMS retention is now
  automatic, not aspirational. Data Protection Act storage-limitation
  principle is met for these two classes.
- **ADR-0051 R6 residual closes.** The escrow purge deferred during
  the DSR arc lands here, closing the "escrow must eventually purge"
  note.
- **Reuses the three established patterns.** `set_platform_admin`
  enumeration, `tenant_context` isolation, `as_of` idempotency —
  identical to the DSR and anomaly batch jobs. No new pattern.
- **No migration.** Deployment is a code drop + restart.
- **No audit chain impact.** Zero writes to `audit_log`. T13 remains
  green. No risk to `verify_global_chain`.

### Negative

- **Log-only evidence.** A regulator who demands a DB-level "show me
  the purge ran on date X for tenant Y" gets log lines, not a
  table. Mitigation: the purged counts appear in the daily Celery
  task result backend; `retention_runs` table is a follow-up if
  demanded (see D7).
- **No SMS archive.** Post-2y SMS delivery is unanswerable. The
  2-year window matches §6.5; an archive-before-delete feature is
  future scope. Debt-registered.
- **Boundary approximations.** 730d (not exactly 2 calendar years)
  and 30d (not exactly 1 calendar month) are conservative; the
  former never purges early, the latter is §6.5's stated window
  exactly. Any drift is on the "keep longer" side, not the "delete
  early" side.

### Neutral

- Purge jobs run at pilot scale (a few hundred sessions/SMS per
  tenant per day) complete in <100ms per tenant. Full-tenant
  iteration is ~1s. No tuning needed.
- An operator watching the logs sees one line per (table, tenant) per
  day. The pattern is predictable.

---

## Alternatives rejected

**A — Purge `audit_log` at 5y** — see D2. Breaks chain.

**B — Public `record_audit_event()` helper + DB audit row per purge** —
see D7. Couples retention to the chain's fragile write path for a
non-user action.

**C — Archive SMS to S3 before delete** — out of v1 scope. Adds a
storage dependency, a restore path, and a new audit trail. If a
tenant needs it, that is a per-tenant feature, not a default.

**D — Real-time purge on `expires_at` (delete the moment a session
expires)** — rejected. Couples the write path to retention; makes
session expiry latency-dependent on purge throughput. Batch at
05:00 is simpler and equally compliant.

**E — Wall-clock purge (delete anything older than N years on each
run without `as_of`)** — rejected. Test idempotency requires a fixed
`as_of`. Wall-clock purges are non-reproducible in CI and hard to
reason about during incident review.

**F — Reuse `_wipe_tenant_tables` (test fixture) for retention** —
rejected. Test fixtures deliberately wipe everything between tests;
retention purges a specific age-bounded slice. Different semantics,
different correctness criteria.

**G — Per-tenant configurable retention windows** — deferred. §6.5
gives one window per class. A tenant asking for longer retention
(or shorter — illegal per Reg 33(1) floors) would be a policy change
per tenant. Out of v1.

**H — Purge `member_dsr_requests` at the same time as escrow** —
rejected. The DSR request row records *that* an erasure happened
(no PII), and regulator questions about "how many DSRs did you
process?" need it beyond the escrow window. Escrow purges at
`retain_until`; the request row is retained.

---

## Implementation snapshot

Files affected in Phase 9.2a:

| File | Role |
|---|---|
| `app/tenants/compliance/services/retention_service.py` | New. `RetentionService.purge_sessions`, `.purge_sms`, `.purge_escrow`, `.run_all(as_of)` |
| `app/tasks/retention_tasks.py` | New. Daily `purge_expired_records` task wrapping `RetentionService.run_all` |
| `app/tasks/__init__.py` | Register the new task module |
| `app/extensions.py` | Beat entry `purge-expired-records` at 05:00 KLA, `batch` queue |
| `tests/unit/compliance/test_retention_service.py` | 6 tests: positive/negative per rule + idempotency + tenant isolation |
| `tests/integration/test_retention_task.py` | 2 tests: task runs clean, task is idempotent |
| `docs/08_security.md §6.5` | Pointer to this ADR after implementation |

`RetentionService.purge_sessions` outline:

    @classmethod
    def purge_sessions(cls, tenant_id: int, as_of: date) -> int:
        """Delete expired sessions. Returns count purged."""
        cutoff = datetime.combine(
            as_of - timedelta(days=_SESSION_GRACE_DAYS),
            datetime.min.time(),
            tzinfo=UTC,
        )
        n = (
            db.session.query(UserSession)
            .filter(UserSession.tenant_id == tenant_id)
            .filter(UserSession.expires_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.session.commit()
        return n

`RetentionService.run_all` outline:

    @classmethod
    def run_all(cls, as_of: date | None = None) -> dict:
        as_of = as_of or date.today()
        clear_all()
        set_platform_admin(True)
        try:
            tenant_ids = [
                t.id for t in db.session.query(Tenant)
                .filter(Tenant.status.in_(("active", "trial", "suspended")))
                .all()
            ]
        finally:
            clear_all()

        totals = {"sessions": 0, "sms_logs": 0, "sms_outbox": 0, "escrow": 0}
        for tid in tenant_ids:
            tenant = db.session.get(Tenant, tid)
            if tenant is None:
                continue
            with tenant_context(tenant):
                n = cls.purge_sessions(tid, as_of)
                totals["sessions"] += n
                current_app.logger.info(
                    "retention_purge: table=user_sessions tenant=%d purged=%d cutoff=%s",
                    tid, n, as_of,
                )
                # ... same for sms pair and escrow
        return totals

Verified at sign-off (`tests/unit/compliance/test_retention_service.py`):

- Session older than `expires_at + 30d` is purged; younger is not.
- SMS log + outbox older than 730d are purged; younger are not.
- Escrow older than `retain_until + 30d` is purged; younger is not.
- Re-run with same `as_of` purges 0 (idempotent).
- Tenant A's purge does not touch tenant B's rows.
- Escrow purge leaves `member_dsr_requests` untouched.

`tests/integration/test_retention_task.py`:

- Task runs across all seeded tenants and returns expected total dict.
- Task re-run purges 0 (idempotent at task level).

---

## Revisit criteria

- **Purge time exceeds 5 seconds per tenant** — add
  `(tenant_id, expires_at)` index on `user_sessions`. Unlikely at
  pilot scale.
- **A regulator demands pre-2y SMS delivery proof** — reverse D6,
  ship the S3 archive-before-delete feature.
- **A tenant requests per-tenant retention windows** — extend D9
  with `TenantConfig.settings.retention.*` overrides. Floor still
  enforced at D3.
- **A compliance reviewer requires DB-level purge evidence** —
  add `retention_runs` table per D7 note.
- **A silent purge failure hides for days** — add
  `system.retention_purge_failed` anomaly rule in
  `app/core/anomaly/rules/system_rules.py`; the daily job can
  dispatch on nonzero error count.
- **A new data class appears in §6.5** — new decision per class; do
  not add to a generic "purge everything" job.

---

## References

- `docs/08_security.md` §6.5 (Retention) — the policy
- `docs/08_security.md` §6.6 (DSR) — the access/correction/erasure flow
- ADR-0002 — multi-tenancy via RLS
- ADR-0051 — DSR endpoints and the escrow contract (D5, R6)
- ADR-0052 — anomaly detection (batch-task pattern)
- S.I. 51/2020 Reg 33(1) — 10-year member-account retention
- Uganda Data Protection and Privacy Act, 2019 — storage limitation