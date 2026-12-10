# ADR-0058: Segregation of Duties — Materiality Gates and Operating Mode

- **Status:** Accepted (2026-11-06, Phase 10.3b)
- **Date:** 2026-11-05
- **Deciders:** Architect, Compliance Lead, Product Owner
- **Related:**
  - ADR-0017 (RBAC and permission model) — extension target
  - ADR-0025 (maker-checker approval thresholds) — the mechanism this ADR gates
  - ADR-0032 (loan approval thresholds) — per-product thresholds this ADR composes with
  - ADR-0046 (regulatory returns, S.I. 51/2020) — disclosure carrier
  - ADR-0051 (DSR endpoints) — critical-path transaction
  - ADR-0057 (governance structure) — D16 defers SoD operating mode to this ADR
  - `docs/08_security.md` §8.1 — wildcard over-grant precedents
  - `docs/23_handoff.md` §8 — Phase 6–9 debt register entries for prior failed fixes
  - Uganda Cooperative Societies Act Cap 112 (as amended 2020)
  - S.I. 51/2020 (SACCO regulations) — delegated authority and separation of duties
  - Uganda Data Protection and Privacy Act 2019 — DSR erasure requires dual control

---

## Context

### The tension

Every SACCO is expected to operate with segregation of duties (SoD): a
member cannot approve their own loan, a GL adjustment cannot be posted
by one person, a disbursement above materiality needs two signatures.

A newly registered SACCO often has 5–15 members, a chair, a treasurer,
a secretary, and one person — usually the treasurer — doing the
day-to-day work. It cannot staff a maker, a checker, and an auditor for
every transaction. If the system requires three distinct humans on every
step, the SACCO cannot use the system, and the transaction flows around
the software (WhatsApp, notebook, Excel) where no controls apply at all.

Two wrong answers:

  - **Make it soft.** Ship maker-checker that isn't enforced. Compliance
    theatre. A year later, an auditor asks "show me the dual-signature
    trail" and the tenant shows nothing. The wildcard over-grant has
    become security debt.

  - **Make it hard.** Refuse onboarding until the SACCO staffs up. The
    starting-SACCO market is excluded. The SACCO that would benefit most
    from controls can't adopt them until it has already grown past the
    stage where controls matter most.

### The failure catalogue — three prior attempts, one already-right

The codebase has tried the wrong fix three times. All three are flagged
as debt in `docs/23_handoff.md` §8:

  1. **`group_chair` holds `group.*` wildcard** (rbac.py:137-138) —
     VSLA chair can do everything. Implemented as "give the chair every
     permission" rather than "model the group's actual constitution."
     Phase 6, 7, 8, 9 debt registers. Never resolved.

  2. **`_PHASE5_REPORTS_PERMISSIONS` is defined but never applied**
     (rbac.py:785). It is the only `_PHASE{N}_*` permission dict in the
     file without the standard `for _X_role, _X_perms in ...:
     ROLE_PERMISSIONS[_X_role].update(...)` block immediately after.
     Auditor intended to get `report.view`; the mapping is orphaned.
     The opposite failure: intended read-only access silently denied.

  3. **`has_permission(*.read)` grants `members.pii.read` to auditor**
     (rbac.py:130 + rbac.py:358-378). The wildcard logic grants any
     `<resource>.read` to `*.read` holders, with no PII special-case.
     Auditor can read member PII.

The fourth "attempt" the small-SACCO analysis named — maker-checker
absent from the loan lifecycle — **is wrong on verification**. Loan
approval is fully gated: `assert_can_approve` (approval_service.py:100-130)
enforces tier-based permissions (`loans.approve` vs `loans.approve.large`),
blocks large-loan approval from `submitted` status (must pass through
`under_review`), and prevents self-approval — with one documented
exception: a `tenant_admin` may self-approve a *small* loan when the
tenant flag `allow_self_approval_small` is set.

**That exception is the pattern this ADR generalizes.** The loan module
already runs the LIMITED-vs-FULL split the small-SACCO analysis calls
for. What's missing is:
  - Disclosure of which mode the tenant operates in
  - The same pattern applied to the other critical write paths
  - A graduation prompt when staffing permits FULL mode

### What this ADR is and is not

**Is:** a policy contract — what "small SACCO mode" means, what stays
gated regardless of mode, how the disclosure is generated, when the
graduation prompt fires.

**Is not:** a route-level implementation plan. The grep of
`transactions.approve` enforcement points (SoD-1 recon) populates
Phase 10.3b's implementation snapshot at open, not here.

### Scope boundary

- **SACCO edition only in v1.** Group edition already ships
  `group_chair` wildcard and operates on a different constitution
  model; extending this ADR to group is Phase 11+ if at all. See
  ADR-0057 D10.

- **Moneylender edition inherits.** A one-person moneylender has the
  same structural problem as a five-person SACCO; the operating mode
  and materiality gates apply identically. The
  `current_edition()`-aware wrapper (ADR-0053 D10) is the dispatch
  mechanism.

- **Delegated authority is a separate concept.** S.I. 51/2020
  contemplates delegation (chair delegates to manager for N days).
  This ADR does NOT model delegation. If a real tenant needs it, that
  is a follow-up ADR. This ADR handles the actual small-SACCO case —
  one person holds two roles because there is no other person — not
  the medium-SACCO case — one person is temporarily authorized to
  act for another.

---

## Decision

### D1 — Posture: accommodate with disclosure, never silently

A tenant may operate below full segregation of duties. The state is:

  - **Declared** — a named operating mode, chosen at provisioning or
    switched later by the tenant admin.
  - **Disclosed** — appears on the dashboard, in the audit chain, and
    in UMRA returns (D5).
  - **Dated** — the declaration carries a timestamp and the declaring
    user's id.
  - **Audited** — the transition into and out of the mode is an audit
    event (D7).

This is the third way between "make it soft" (a compliance lie) and
"make it hard" (refuse to onboard). The system tells the truth about
what control level the tenant operates at. The regulator sees it. The
tenant sees it. The audit chain records it.

**Rejected alternative (a):** configurable soft/hard toggle without
disclosure. This is the wildcard pattern under a different name — a
permission that the tenant can quietly disable.

**Rejected alternative (b):** refuse onboarding below staffing minimum.
This excludes the market. The controls exist precisely for the tenants
that can't staff them.

### D2 — Two modes: Full and Limited (structural rules only)

`TenantConfig.settings["sod_operating_mode"]`, string enum:

  - **`FULL`** — all ADR-0057 D5 structural rules enforced
    (Board≠Supervisory, Chair≠Treasurer, Treasurer≠teller,
    Vetting≠candidate). Self-approval is never allowed on any
    transaction. Default for tenants that satisfy D6 graduation.

  - **`LIMITED`** — ADR-0057 D5 structural rules suspended. Self-approval
    allowed on transactions where ADR-0025's mechanism permits it
    (loans: yes per ADR-0032 §D4; savings: no per current behaviour;
    new critical-path transactions: no). Default for new SACCO tenants.

**Materiality thresholds are a separate axis** — the mode does not
change per-transaction thresholds. A LIMITED-mode 5-person SACCO still
requires dual control on a savings withdrawal above the tenant's
threshold. A FULL-mode 20-person SACCO requires the same. The
difference between modes is *only* structural rules and the self-
approval exception.

Critical-path transactions (D4) require dual control in **both** modes.
There is no mode where period close, DSR erasure, or PII export is
single-actor.

### D3 — Materiality thresholds

Thresholds are consulted by ADR-0025's two-step mechanism. The operating
mode (D2) does not modify a threshold — a threshold applies identically in
FULL and LIMITED modes.

| Transaction type | Default threshold | Basis |
|---|---|---|
| Loan approval / disbursement | Per-product `approval_threshold` (ADR-0032 §D1). Already implemented: `approval_service.tier_for` (L68-77) resolves small vs large | **Already enforced** — no change to thresholds |
| Savings withdrawal | Per-tenant (existing pattern at `savings/routes.py:398-465`, ADR-0025 §D9 two-step re-render) | **Already enforced** — no change to thresholds |
| Manual GL journal adjustment | n/a — model exists (`JournalAdjustment`), no routes. **Defer to Phase 11+**; do not gate in Phase 10.3b | Out of scope |

**Removed from D3:** shares certificate issue (read-only view, not a
transaction); GL adjustment (no routes — model orphaned or CLI-only,
verified at HEAD).

### D4 — Critical path always requires dual control

Three transactions require two distinct authenticated users in **both
modes**, with no threshold and no override.

| Critical path | Current enforcement | 10.3b work |
|---|---|---|
| **Period close** | `accounting/routes.py:116` single `PERIOD_CLOSE` permission. `closed_by_user_id` set at `period_close_service.py:173-174` without second-actor requirement | Extend ADR-0025 §D9 two-step pattern |
| **DSR erasure** | `members/routes.py:798-823` typed "ERASE" confirm, single permission holder | Extend ADR-0025 §D9 two-step pattern |
| **Member PII export** | `members/routes.py:827` `dsr_export`, single permission holder | Extend ADR-0025 §D9 two-step pattern |

`[TBD-VERIFY]` S.I. 51/2020 clauses for the specific critical-path set
when the text is on file. These three are the DPA 2019 + fraud-control
floor; regulation may name others.

### D5 — Disclosure in UMRA returns

Every UMRA return generated while the tenant is in LIMITED mode carries
a disclosure block:

    Operating mode:       LIMITED
    Declared on:          <date>
    Declared by:          <user full name>, <role>
    Structural rules:     SUSPENDED (Chair may also be Treasurer, etc.)
    Materiality bands:    <per-transaction-type thresholds>
    Critical-path dual control:  ENFORCED (D4)

FULL-mode returns carry a positive statement:

    Operating mode:       FULL
    Structural rules:     ENFORCED

The disclosure is a first-class return field, not a footnote.
`[TBD-VERIFY]` which UMRA return section carries it (likely Periodic
Return Form 1).

### D6 — Graduation prompt (FULL mode transition)

Count of distinct privileged users with non-overlapping roles.
**Default trigger: 3** (`[TBD-POLICY]` marker removed — 3 is the
minimum that can satisfy Chair + Treasurer + teller independence, which
are the three structural rules D5 enforces. A tenant with 3 privileged
users holding distinct roles can operate FULL.)

Tenant-overridable upward (5, 7) but not downward (2). A tenant that
wants to graduate at 4 is allowed; one that wants to graduate at 2 is
not, because 2 privileged users cannot satisfy the structural rules
regardless of how the tenant feels about it.

The system tracks, per tenant, the count of distinct privileged users
holding non-overlapping roles. When the count reaches 3 (or the tenant-
configured override 4 / 5 / 7):

  - The dashboard shows a banner: "You can now enable full segregation
    of duties. This closes your LIMITED-mode disclosure obligation and
    removes the structural-rule suspension from your governance model.
    Enable now?"

  - The prompt is non-blocking. The tenant can dismiss.

  - Dismissal is recorded. The prompt re-appears every 90 days until
    enabled or the tenant documents a policy reason.

  - Enabling is dated, audited, and irreversible from within the UI.

Rationale: the graduation prompt is the "grow with them" half of the
posture. The dismissal record is the audit artifact for "this tenant
was told and chose not to."

### D7 — Audit, storage, and the retirement of `allow_self_approval_small`

Two new audit events:
  - `sod.mode_changed` — FULL ↔ LIMITED transition
  - `sod.threshold_changed` — per-transaction-type threshold change

Two new fields in `TenantConfig.settings` (JSON, no migration):
  - `sod_operating_mode`: `"FULL"` | `"LIMITED"`
  - `sod_materiality`: per-transaction-type threshold values

**`allow_self_approval_small` migration (10.3b):**

The current loans flag `TenantConfig.settings["allow_self_approval_small"]`
is the sole existing implementation of "LIMITED-mode-like behaviour,"
but it is undisclosed — no audit on change, no dashboard, no UMRA
disclosure. It is a debt item, not a pattern to replicate.

Migration:
  - `allow_self_approval_small = True` → `sod_operating_mode = "LIMITED"`
  - `allow_self_approval_small = False` or absent → `sod_operating_mode = "FULL"`
  - Retire the old flag with one final audit event recording the
    effective mode transition

`_self_approval_allowed` (approval_service.py:141-151) is rewritten
to consult `current_sod_mode()` instead of `_tenant_flag(...)`.

### D8 — Enforcement mechanism: extend ADR-0025, not a new decorator

ADR-0025 §D9 already specifies the two-step form pattern:

  1. User submits transaction.
  2. Below threshold: single-actor post.
  3. Above threshold: re-render with approver credential section.
  4. Approver credentials submitted → validated (distinct user,
     required approve permission, valid credentials).
  5. Transaction posted with both actor ids recorded.

Already implemented twice:

  - **Loans**: `approval_service.assert_can_approve` (L100-130) +
    `loans/routes.py:580`. Tier resolution at `tier_for` (L68-77).
    Self-approval prevention at `_is_self_approval` (L133-138) with
    the ADR-0032 §D4 small-loan exception (L141-151, gated by
    tenant flag `allow_self_approval_small`).

  - **Savings**: `savings/routes.py:377-465`. Two-step re-render at
    L398-400. Self-approval always refused (`self_approval_refused`
    at L460-461). No ADR-0032 §D4 equivalent.

This ADR extends ADR-0025's mechanism to three critical-path
transactions that lack it, and migrates the loans-path flag to a
mode-driven vocabulary. No new decorator. No new permission.

**Phase 10.3b work — three critical paths:**

| Transaction       | Route                        | Work |
|-------------------|------------------------------|------|
| Period close      | `accounting/routes.py:116`   | Add approver step before `period_close_service.close()` commits |
| DSR erasure       | `members/routes.py:798-823`  | Add approver step after typed-ERASE confirm, before `DsrService.erase()` |
| Member PII export | `members/routes.py:827`      | Add approver step before `DsrService.export()` |

**Implementation shape — extract shared helper:**

The inline approver-validation logic in `savings/routes.py` becomes
`app/core/security/maker_checker.py::validate_approver(form,
originator, required_permission)`. Each critical-path route:

```python
if not form.approver_username.data:
    return render_template(..., approval_required=True)
approver = validate_approver(form, current_user, "<tx>.approve")
if approver is None:
    return render_template(..., approval_required=True)
service.do_thing(..., actor=current_user, approver=approver)
```

**Loans-path migration — retire `allow_self_approval_small`:**

`approval_service._self_approval_allowed` (L141-151) currently reads
`TenantConfig.settings["allow_self_approval_small"]`. Rewritten to
read `current_sod_mode()` per D7:

```python
def _self_approval_allowed(actor, application, tier):
    if tier != TIER_SMALL:
        return False
    if current_sod_mode() == "FULL":
        return False
    role_name = getattr(getattr(actor, "role", None), "name", None) \
                or getattr(actor, "role", None)
    if role_name != "tenant_admin":
        return False
    return True
```

Savings behaviour unchanged (self-approval never allowed).

## Alternatives rejected
### A1 — Extend group_chair wildcard pattern to SACCO

Give the SACCO chair every permission, on the reasoning that "small
SACCOs can't staff three roles anyway." This is exactly the failure
already logged in Phase 6–9 debt registers. It removes controls that
the medium-SACCO market requires, and it makes the disclosure
impossible (a wildcard can't be disclosed as a specific operating
mode). Rejected.
### A2 — Configurable soft/hard toggle without disclosure

A settings switch: maker_checker_enforced = true|false. Simple.
Wrong. This is the wildcard under a different name — a control the
tenant can quietly disable with no audit trail and no regulatory
consequence. The system would claim enforcement in its sales copy and
deliver nothing. Rejected.
### A3 — Refuse onboarding below staffing minimum

Require N distinct privileged users with non-overlapping roles before
a tenant can be provisioned. Enforced at signup. Excludes the starting-
SACCO market entirely. The controls exist because small SACCOs need
them, and this rejects the SACCOs that need them most. Rejected.
### A4 — Model delegation instead of operating mode

S.I. 51/2020 contemplates delegated authority (the chair may delegate
to a manager for a defined period). A delegation model would let one
person act "for" another. This is genuinely a real concept, but it
solves a different problem: the medium SACCO where one person is
temporarily authorized. The starting SACCO has no second person to
delegate from. Delegation is additive — if a real tenant needs it,
it's a follow-up ADR. Not a substitute for operating mode. Rejected
for this ADR's scope.
### A5 — Hard-code thresholds (no tenant override)

Set the materiality thresholds once in code, no per-tenant override.
Simpler, but wrong: a tenant's branch policy may legitimately require
a lower threshold than the default (a large SACCO choosing to be
conservative), and a tiny SACCO may legitimately need a higher
threshold than the default (a 5-person SACCO disbursing 200k UGX
microloans can't get two signatures on every one). Rejected.
### A6 — Materiality thresholds in a new table

A dedicated sod_thresholds table, tenant-scoped, with audit trail.
Correct in principle but premature: the JSON settings precedent
(member_label) is established, no query pattern needs SQL filtering
on thresholds, and no per-branch or per-product dimension exists yet.
Add the table when a real dimension surfaces. Rejected for v1.
### A7 — Disclosure as a footnote, not a first-class return field

Render the operating mode in a template footer instead of as a UMRA
return field. Cheaper, but wrong: the regulatory obligation is to
disclose reduced controls in the filings, not on the website.
Rejected.
## Consequences
### Positive
    The starting-SACCO market is served. A 5-person SACCO can onboard
    day one, with full controls on the three critical-path transactions
    and disclosed materiality gates everywhere else.

    The wildcard pattern is not extended to SACCO. group_chair's
    over-grant remains a group-edition issue; it does not become the
    default SACCO model. This is the fourth time this class of fix has
    been proposed and the first time it has been answered with an
    explicit operating mode rather than a wildcard.

    The disclosure is honest. A SACCO filing returns under LIMITED
    mode says so. An auditor reading the return knows exactly what
    controls were in force. The system's claim matches the system's
    behaviour.

    The graduation prompt grows the tenant. A tenant that adds a
    third privileged user is told it can now enable FULL mode. The
    upgrade is opt-in, dated, audited. Tenants grow into compliance
    rather than being locked out or locked in.

    Moneylender inherits free. The ADR-0025 two-step mechanism
    is edition-agnostic. A one-person moneylender gets the same
    protections as a five-person SACCO — the rules don't fork by edition.

### Negative / accepted
    Threshold tuning is imperfect. The default thresholds
    will be wrong for some tenant. Expect R2 with
    corrections after the first pilot SACCO configures their own.

    The graduation trigger count is heuristic. "3 distinct privileged
    users with non-overlapping roles" is a policy guess. A tenant could
    have 3 privileged users and still not exercise full SoD. The prompt
    is non-blocking precisely because it is a heuristic, not a proof.

    No delegation model. S.I. 51/2020 delegation is real; a tenant
    that genuinely needs it in v1 gets the LIMITED mode instead. If the
    pilot surfaces the need, delegation is a follow-up ADR.

    The sod.mode_changed audit event is not Merkle-chained.
    Consistent with ADR-0055 D4 and ADR-0057 D15 precedent — the audit
    chain carries the event, the tenant's operating mode JSON does not
    itself participate in hash chaining.

    UMRA return format [TBD-VERIFY-SI]. The specific return line that
    carries the disclosure is unresolved. Likely the Periodic Return
    (Form 1) disclosure section; verify with ADR-0046 return definitions
    before implementing.

### Neutral
    No new decorator (the mechanism is an ADR-0025 §D9 extension).
    No new permissions — the mechanism composes existing loans.approve /
    loans.approve.large and the savings approver permission.

    Existing tenants get their mode from the D7 migration: True -> LIMITED;
    False or absent -> FULL. Tenants already relying on the small-loan
    self-approval exception become LIMITED (matching current behaviour);
    tenants not relying on it become FULL (matching current behaviour).
    No behaviour change — the change is vocabulary plus a disclosure
    obligation starting at the next UMRA filing. No DB migration;
    tenant_configs.settings is JSON.

## Revisit criteria
    Pilot SACCO surfaces a threshold that is systematically wrong.
    Adjust the default; R2 records it. Not a schema or code change.

    A tenant genuinely needs delegated authority (chair delegates to
    manager for N days). Follow-up ADR. This one does not scope it.

    Per-branch materiality thresholds surface. Revisit D7 storage —
    JSON settings cannot hold branch-scoped state legibly. Dedicated
    table.

    S.I. 51/2020 amendments alter the critical-path set (D4). R2
    updates the D4 list.

    A group edition customer requests this model. Extend group_chair
    fix path. Not for v1.

    A moneylender needs a different critical-path set (e.g. no DSR,
    since a moneylender's "members" are customers). Revisit D4 with
    ADR-0053 R2.

    group_chair wildcard is finally fixed. Whichever ADR does it
    (none is scoped today), the fix should adopt the operating-mode
    pattern established here, not invent a fifth wildcard variant.

## Implementation snapshot (Phase 10.3b)

Filled from SoD-1 through SoD-13 recon (2026-11-05). All provisional
recon markers resolved — the only open items are `[TBD-VERIFY-SI]` (S.I.
51/2020 clause citations, resolved when regulation text is on file).

| File | Role |
|---|---|
| `app/core/security/maker_checker.py` (new) | `validate_approver(form, originator, required_permission)` — extracted from `savings/routes.py` inline helper |
| `app/core/security/sod.py` (new) | `current_sod_mode()`, `threshold_for(tx_type)` — read from `TenantConfig.settings` |
| `app/platform/tenants/models.py` | No change — `settings` JSON carries `sod_operating_mode` + `sod_materiality` |
| `app/platform/tenants/services/provisioning_service.py` | Seed `sod_operating_mode`: `"LIMITED"` for SACCO, `"FULL"` for staffed moneylender |
| `app/tenants/loans/services/approval_service.py` | `_self_approval_allowed` (L141-151) reads `current_sod_mode()` instead of `_tenant_flag("allow_self_approval_small")` |
| `app/tenants/accounting/routes.py:116` | Add approver-credential step before `period_close_service.close()` commits |
| `app/tenants/accounting/services/period_close_service.py` | Accept `approver` kwarg; record `approved_by_user_id` alongside `closed_by_user_id` |
| `app/tenants/members/routes.py:798-823` | Add approver-credential step after typed-ERASE confirm, before `DsrService.erase()` |
| `app/tenants/members/routes.py:827` | Add approver-credential step before `DsrService.export()` |
| `app/tenants/members/services/dsr_service.py` | Accept `approver` kwarg on `erase()` and `export()`; record second actor |
| `app/tenants/regulatory/returns/<periodic>.py` | Add disclosure block field (`[TBD-VERIFY-SI]` which return) |
| `app/tasks/graduation_prompt_tasks.py` (new) | Weekly task: for LIMITED tenants ≥ trigger count, flag prompt |
| `app/core/security/audit.py` | `AUDITED_TABLES` unchanged — audit events, not table-level |
| Tests | `tests/unit/security/test_maker_checker.py`, `tests/integration/test_sod_modes.py`, `tests/integration/test_sod_disclosure.py`, `tests/integration/test_sod_graduation.py`, `tests/integration/test_critical_paths_dual_control.py` |
| Data migration (10.3b first commit) | Idempotent CLI: read each `tenant_configs.settings`, set `sod_operating_mode` per D7, retire `allow_self_approval_small` with one audit event |

### Verification at 10.3b sign-off
- A fresh SACCO tenant is provisioned in LIMITED mode. The dashboard shows the disclosure.
- A loan application below `approval_threshold`, by a `tenant_admin`, self-approved → allowed (LIMITED mode exception). Same loan after graduation to FULL → refused `self_approval_refused`.
- A savings withdrawal above tenant threshold without a distinct approver → `self_approval_refused` (unchanged; savings never allowed self-approval).
- Period close without a second distinct approver → refused.
- DSR erasure without a second distinct approver → refused, regardless of typed-confirm success.
- Member PII export without a second distinct approver → refused.
- UMRA return generation emits the disclosure block with the tenant's actual operating mode.
- Adding a 3rd privileged user triggers the graduation prompt; adding a 4th while Supervisory body is populated does the same.
- A `sod.mode_changed` audit event appears in the audit chain after enabling FULL mode.
- Full suite green; `ops/scripts/check_docs.py` green.

## Revision log

R0 — 2026-11-05 — initial draft. Provisional markers for threshold
values, enforcement-point enumeration, and UMRA return line. Resolved
in R1.

---
R1 — 2026-11-05 — Phase 10 scoping recon corrections (SoD-1 through
SoD-13). Six material changes:

  - **D2 semantics corrected**: FULL vs LIMITED controls *structural
    rules only*. Materiality thresholds are a separate axis applying
    identically in both modes. Prior draft conflated the two into one
    enum; the savings self-approval example (never allowed) would have
    been inconsistent with an "LIMITED relaxes all thresholds" reading.

  - **D8 mechanism corrected**: the `require_dual_control` decorator
    is dropped. Two implementations of ADR-0025 §D9 already exist
    (loans via `assert_can_approve`, savings via two-step re-render in
    `savings/routes.py:377-465`). The ADR extends ADR-0025's mechanism
    to the three critical paths rather than introducing a parallel one.

  - **D4 critical-path set reduced from 4 to 3**: GL adjustment removed.
    `JournalAdjustment` model exists but has zero routes or service
    callers at HEAD (orphaned / CLI-only). Deferred to Phase 11+.

  - **D3 scope reduced**: shares certificate issue removed (read-only
    GET, not a transaction). Savings and loans thresholds are already
    enforced; no new defaults to invent.

  - **Failure catalogue corrected**: prior draft listed loan maker-
    checker absence as a fourth failure. Recon shows loan approval is
    fully gated by `assert_can_approve` — the actual gap is the
    undisclosed `allow_self_approval_small` flag and the pattern not
    being applied elsewhere. Loans becomes the reference implementation,
    not the failure.

  - **Implementation snapshot rewritten** with named routes and file
    paths from SoD-1 through SoD-13. Only `[TBD-VERIFY-SI]` markers
    (S.I. 51/2020 clause citations) carry to 10.3b open.

Formatting fixes applied in same pass: D3 header collapsed to one
line; D8 code fences closed; section headers restored on Alternatives,
Consequences, Revisit criteria, Implementation snapshot, Revision log.

R2 — 2026-11-06 — Phase 10.3b implementation record. Status → Accepted.

  What shipped (Phase 10.3b, three sessions; commits f43f58c → 20a6db9
  → 10.3b-3 final):

  - **D7 mode storage**: `TenantConfig.settings["sod_operating_mode"]`
    (JSON, per-tenant, no dedicated model or migration). Default
    `LIMITED`. Read via `sod.py:current_sod_mode(tid)`; write via
    `sod.py:set_sod_mode(tid, mode, actor_user_id=None)` which flushes,
    emits `sod.mode_changed`, and leaves commit to the caller. **No
    global config** — `/governance/mode` is tenant-scoped, routes read
    `get_tenant_id()` and abort on `None` (platform-admin context).

  - **D4 critical-path dual control** (three paths per R1 correction):
      * `app/tenants/accounting/routes.py:147` — `periods_close`
        two-step with `validate_approver(required_permission=PERIOD_CLOSE)`
      * `app/tenants/members/routes.py:855` — `dsr_erase_execute` two-step
      * `app/tenants/members/routes.py:948` — `dsr_export` GET+POST
    Migration `0065_sod_dual_control`: `approved_by_user_id` BIGINT
    nullable, no FK, on `accounting_periods` and `member_dsr_requests`
    (ADR-0051 D11 precedent — survives user deletion as audit artifact).
    Services accept `approver_id=None` and refuse self-approval as
    defense-in-depth. Routes enforce the requirement.

  - **`sod.critical_path_approved` emission**: all three paths emit
    post-approval, pre-service-call, at route layer (not service).
    `entity_id=None` — the route commits for period close; the services
    commit internally for DSR erase/export (at `dsr_service.py:148` and
    `:203`); emission rides the same transaction either way. `new_value`
    carries `operation`, `initiated_by`, `approved_by`, and
    entity-specific identity (`period_type`/`year`/`month` or
    `member_id`). `actor_user_id=approver_id` — the audit row's
    `user_id` is the approver, not the initiator.

  - **Graduation prompt**: `app/tasks/graduation_prompt_tasks.py` (new)
    — `emit_graduation_prompts()`, Monday 06:00 KLA, `batch` queue.
    Emits `sod.graduation_ready` for LIMITED tenants with
    `privileged_user_count >= DEFAULT_GRADUATION_TRIGGER` (=3).
    Advisory only; does **not** flip the mode.

  - **`/governance/mode` page**: GET (`governance.read`) reads current
    mode, privileged count, eligibility. POST
    `/governance/mode/change` (`governance.manage`) calls
    `set_sod_mode` with a pre-read comparison for idempotent flash.
    No threshold gate on action — operator may graduate below
    threshold knowingly.

  **Corrections to R1 Implementation snapshot** (verified against code
  at 2026-11-06):

  - `threshold_for(tx_type)` did not ship. Materiality thresholds
    continue to live in the domain-specific services (ADR-0025/0032/
    0044/0051); this ADR composes with them but does not centralize
    them. The R1 table entry for `sod.py` claiming
    `threshold_for(tx_type)` is superseded.
  - `settings["sod_materiality"]` is not present in `TenantConfig`
    settings. D6 per-tenant upward trigger override (4/5/7) is
    deferred — `is_graduation_eligible` accepts a `trigger` kwarg
    but no caller passes it. Recorded as open follow-up.
  - `validate_approver` is a kwarg-based function, not the
    `(form, originator, required_permission)` signature R1 drafted.
    Actual signature returns `approver_id` on success or raises
    `ApproverError(code)`.
  - Test filenames: R1 listed `test_critical_paths_dual_control.py`,
    `test_sod_modes.py`, `test_sod_graduation.py`,
    `test_sod_disclosure.py`. Actuals shipped: `test_sod_critical_paths.py`,
    `test_governance_mode.py`, plus `test_sod_retirement.py` and
    `test_sod_self_approval.py` from 10.3b-1, plus unit tests
    `test_sod.py` and `test_maker_checker.py`. Graduation and
    disclosure tests did not ship (see deferred list).
  - `provisioning_service.py` path is `app/core/tenancy/provisioning.py`
    (seeds `sod_operating_mode="LIMITED"` at :337), not
    `app/platform/tenants/services/`.
  - Line numbers in R1 (`routes.py:116`, `:798-823`, `:827`) are
    pre-implementation planning references; actual post-implementation
    line numbers are recorded above.

  **Deferred to Phase 11** (unchanged from R1, or newly deferred):

  - UMRA SoD disclosure — no regulatory return integration yet;
    tax/filing period alignment unresolved (debt [62]).
  - D6 upward trigger override (4/5/7) — no storage for per-tenant
    override; `is_graduation_eligible` accepts a `trigger` kwarg but
    no caller supplies it.
  - `sod.threshold_changed` audit event — D7 names it; only
    `sod.mode_changed` ships (debt [64]).
  - Graduation task test coverage — registration verified via mock;
    runtime behavior unverified (debt [71]).
  - `/members/<id>/dsr/erase/confirm` GET HTTP test — export GET is
    covered, erase-confirm GET is not (debt [67b]).

  **Verification at 10.3b sign-off**: full suite green; check_docs
  green; critical-path and governance-mode tests assert emission,
  distinct-approver, and mode persistence.
