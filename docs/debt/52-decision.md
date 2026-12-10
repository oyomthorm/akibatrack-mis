# [52] Decision memo -- semantic governance audit events

**Filed:** 2026-11-14 (session 48)
**Status:** DECISION PENDING -- implementation deferred to s49
**Related:** ADR-0057 D12, D15; [55] D5 soft-flag rules; [92-followup] filed s47

## Problem statement (verbatim from handoff section-8 narrative, line 2085)

> [52] [PHASE 11] Semantic governance events deferred: audit_log has no
> event_code column (append-only per-row mutation chain, no semantic
> taxonomy). governance_members row carries its own history
> (term_start/status/removed_at) sufficient for v1 user-facing
> /governance/history; D15's four named events (governance.appointed/
> .removed/.expired/.sod_overridden) need either an audit_log.event_code
> column (global chain -- out of scope) or a governance_events table
> (contradicts D12's "three tables"). Fix: Phase 11 hardening, likely
> governance_events.

## Current state (verified 2026-11-14 session 48)

- `audit_log` model: `id, tenant_id, user_id, action, entity, entity_id,
  old_value, new_value, ip_address, user_agent, request_id, prev_hash,
  row_hash`. Append-only + chained-hash design.
- `governance_members` model: has `term_start, term_end, status,
  removed_at, removed_reason` + 4 indexes + 2 constraints. Row-self-history
  is complete for the v1 `/governance/history` UI.
- Zero references to `audit_log.event_code` in production code.
- All 40+ `event_code` production references are `sms_outbox.event_code`
  (SMS subsystem, unrelated to [52]).
- No `governance_events` table exists anywhere (models or migrations).
- Migration head: 0072. No conflicts; 0073 available.
- ADR-0057 D12 says "Three new tables" (governance_members,
  position_catalogue, body_catalogue). A 4th table would contradict.
- ADR-0057 D15 specifies 4 named events. Line 853 of ADR-0057 says
  "Revisit D15; add Merkle root per term-period to audit_log."

## Options

### A. Add `audit_log.event_code` column (nullable, String(60))

**Pros:** Minimum schema change. Uses existing chained-hash table.
AuditService writes an extra param.

**Cons:** [52] narrative says "out of scope." Doesn't unblock [55]'s
relationship-register case. Chain semantics doc needs amendment (adding
a column outside the hash).

**Migration:** `0073_audit_event_code` -- `ALTER TABLE audit_log ADD COLUMN
event_code VARCHAR(60) NULL`. Plus AuditService signature change +
populate at ~15 call sites.

**Effort:** 1-2 sessions.

### B. Create `governance_events` table

**Pros:** Semantic events decoupled from generic `audit_log`. Clean domain
boundary. Matches [52] narrative's "likely governance_events."

**Cons:** Contradicts ADR-0057 D12 "three tables." Requires ADR amendment.
RLS + WIPE order + table creation + model + service + tests.

**Migration:** `0073_governance_events` -- new table with
`id, tenant_id, event_type, body_code, position_code, person_user_id,
actor_user_id, occurred_at, metadata_json`. Plus indexes, constraints,
RLS policy.

**Effort:** 2 sessions (schema + service + write-paths on
governance_members mutations).

### C. Merkle-root-per-term-period on `audit_log`

**Pros:** ADR-0057 line 853's own suggestion. Integrity primitive.

**Cons:** Solves tamper-evidence, not semantics. Doesn't unblock [55]
governance cases. Extends D15 but doesn't deliver the 4 named events.

**Migration:** `0073_audit_merkle_root` -- `ALTER TABLE audit_log ADD
COLUMN merkle_root VARCHAR(64)`. Plus period-boundary computation.

**Effort:** 2 sessions.

### D. Query-layer derivation from existing `audit_log` + `governance_members`

**Pros:** Zero migration risk. Honors D12. Uses existing chained-hash
audit_log entries + governance_members row history. New helper joins
audit_log on `entity='governance_member'` with governance_members on
`entity_id`.

**Cons:** Only works if audit_log writes for governance mutations have
sufficient `old_value`/`new_value`. If not, that's the actual smaller
debt -- fix the writers, not the schema.

**Migration:** Zero.

**Service:** New `app/tenants/governance/services/event_service.py` --
`derived_events(tenant_id, body_code, as_of) -> list[Event]`. Derives
`governance.appointed` from `action=create` on governance_member,
`governance.removed` from `action=update + status->REMOVED`,
etc.

**Effort:** 0.5 session (if audit_log writes are sufficient). 1 session
if writer enrichment needed.

## Recommendation

**Start with D.** Rationale:

1. **Zero migration risk** -- safe to land in s49 and validate against
   real data.
2. **Honors D12** ("three tables" stays).
3. **Honors [52] narrative's row-self-history claim** -- "sufficient for
   v1 user-facing /governance/history."
4. **Fast**: if it works, [52] closes s49 without schema debt.
5. **Fallback is cheap**: if D proves insufficient (audit_log writers
   don't capture enough), the required enrichment is small and *is* the
   debt. Escalate to B only if D truly fails.

If D is chosen but reveals audit_log gaps, file a sub-debt
`[52-audit-write-enrichment]` rather than committing to B.

If SACCO policy demands a queryable, indexed, first-class audit stream
(for UMRA returns or external audit), B is the honest answer -- D is a
derivation, not a source of truth.

## Open questions for SACCO (block [55])

[55] additionally requires a policy decision: "SACCO must decide to record
NIN-verified relationships." This is product/legal, not code. No fix path
resolves [55] without that decision. File separately as
`[55-policy-decision]` if not already tracked.

## Next steps (s49+)

- Read `audit_log` write call sites for governance mutations. Count how
  many capture `old_value`/`new_value` with enough detail.
- Prototype D: `derived_events()` for `governance.appointed` on a test
  tenant with 7 BOARD + 3 SUPERVISORY + 3 VETTING members. Verify derived
  events match governance_members row history.
- If D works: close [52] via service + tests, no migration.
- If D gaps: file `[52-audit-write-enrichment]`, then decide A vs B for
  the eventual schema fix.

**Do not write migration 0073 for [52] until s49 recon is complete.**
