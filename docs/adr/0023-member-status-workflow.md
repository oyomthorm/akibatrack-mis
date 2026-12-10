# ADR-0023: Member Status Workflow

- **Status:** Accepted, to be implemented in Phase 2
- **Date:** Phase 2 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Security Lead
- **Related:**
  - ADR-0020 (member numbering) — `member_no` is assigned at
    `draft` creation and never changes
  - ADR-0021 (NIN validation) — the NIN gates the `pending_kyc →
    active` transition when the tenant requires it
  - ADR-0022 (document storage layout) — the photo and NIN card
    documents gate the same transition
  - `docs/04_functional_spec_sacco.md` section 3 — the spec this
    decision formalises
  - `docs/25_phase2_plan.md` section 3 decision 5

---

## Context

A SACCO member is not a static record. They join, they are
verified, they save, they borrow, they may be suspended for
disciplinary reasons or for a KYC review, they may leave, and
eventually they die. Each of those is a distinct state, and each
state has different implications for what the member can do and
what the SACCO can do with their record.

Phase 2 is where this lifecycle enters the database. Phase 3
(savings), Phase 4 (loans), Phase 8 (member portal), and Phase 9
(compliance) all interact with it. Getting the states and
transitions right now avoids a rewrite later.

Three questions must be settled before migration `0012_members`
is written:

1. **What are the states?** The spec (section 3.1) proposes six:
   `draft`, `pending_kyc`, `active`, `suspended`, `exited`,
   `deceased`. Is that the right set?
2. **What transitions are permitted, and who may perform them?**
   Some transitions are routine (a manager activates a member);
   some are consequential (a manager suspends a member); some are
   terminal (the member dies).
3. **What reasons are required?** A state change without a reason
   is not auditable. A reason on every state change makes routine
   operations feel bureaucratic. The line must be drawn.

### Constraints

- **Regulatory.** UMRA Tier-4 rules and the DPA 2019 require the
  SACCO to maintain accurate membership records and to be able to
  demonstrate they were accurate at any point in time.
- **Financial.** Phase 3 onwards attaches money to members. A
  deposit to an `active` member is normal; a deposit to an
  `exited` member is an error that must be refused.
- **Legal.** A deceased member's account is settled to their
  beneficiaries. The state change to `deceased` is a legal event,
  not just a data field.
- **Auditable.** Every state change must be reconstructable from
  the audit log.
- **Reversible where appropriate.** A suspension is reversible. An
  exit is reversible only by a manager, with a reason. A death is
  terminal in the platform even though a medical error might
  later be corrected.
- **No hard deletes.** Members are never physically deleted. Soft
  delete is a state, not a removal.

### What is not in scope

- The settlement workflow on death. That is Phase 11.
- The loan-specific restrictions of a suspended member. Those are
  Phase 4.
- The member portal's view of status. That is Phase 8.
- The detailed regulatory retention schedule. That is Phase 9.

---

## Decision

### D1 — Six states

The `members.status` column holds one of six values:

| State | Meaning | Can transact? |
|---|---|---|
| `draft` | A partial record. Often created by bulk import when data is incomplete. | No |
| `pending_kyc` | The record is complete but KYC is not. | No |
| `active` | Verified; can save, borrow, share. | Yes |
| `suspended` | Temporarily barred. Reasons: disciplinary, KYC review, fraud investigation. | No |
| `exited` | Settled and left the SACCO. Reversible by a manager. | No |
| `deceased` | Terminal. Beneficiary settlement applies. | No |

The column is `VARCHAR(20) NOT NULL` with a `CHECK` constraint:

    CHECK (status IN (
      'draft',
      'pending_kyc',
      'active',
      'suspended',
      'exited',
      'deceased'
    ))

Default on insert: `'draft'`.

### D2 — The state machine

The permitted transitions are:

    draft        → pending_kyc
    draft        → active         (only if kyc_requirements are satisfied; see D4)
    draft        → (soft delete)

    pending_kyc  → active
    pending_kyc  → draft          (a manager may return a record for correction)
    pending_kyc  → (soft delete)

    active       → suspended
    active       → exited

    suspended    → active
    suspended    → exited

    exited       → active         (a manager may reinstate a member)

    (any state)  → deceased
    (any state)  → (soft delete)  except active, suspended, exited

Every transition not listed is refused by the service with a
specific error code. The state machine is implemented in
`MemberService._assert_transition(from_status, to_status)`.

The transitions are not expressed as a Postgres trigger. The
service is the authority, and it can produce a friendly error
message. A database trigger would be too rigid for a workflow
that may evolve.

### D3 — Reasons required per transition

| Transition | Reason required | Reason captured in |
|---|---|---|
| `draft → pending_kyc` | No | — |
| `draft → active` | No (implicit: KYC was completed) | — |
| `pending_kyc → active` | No | — |
| `pending_kyc → draft` | Yes | `members.status_reason` |
| `active → suspended` | Yes | `members.status_reason` |
| `active → exited` | Yes | `members.status_reason` |
| `suspended → active` | Yes | `members.status_reason` |
| `suspended → exited` | Yes | `members.status_reason` |
| `exited → active` | Yes | `members.status_reason` |
| `* → deceased` | Yes | `members.status_reason` |
| `* → soft delete` | Yes | `members.deleted_reason` |

`members.status_reason` is `VARCHAR(200)`, nullable. It is
overwritten on each transition; the previous value is captured
in the audit log's `old_value`. This is deliberate: the column
holds the *current* reason, and the history is in the audit trail.

The reason is a short free-text field, not an enum. Enums would
be nicer to report on but too rigid for the range of real
situations ("member moved to Kampala", "KYC review by UMRA
inspector", "resigned from the SACCO per by-laws").

### D4 — KYC gates the transition to `active`

The `pending_kyc → active` transition (and the shortcut
`draft → active`) requires the member's KYC to satisfy the
tenant's policy. The policy lives in
`TenantConfig.settings.kyc_requirements`:

    {
      "nin_required": true,
      "photo_required": true,
      "next_of_kin_required": true,
      "beneficiary_required": false
    }

Each key gates a specific check:

| Key | If `true`, requires |
|---|---|
| `nin_required` | `members.nin_enc IS NOT NULL` |
| `photo_required` | At least one non-deleted `member_documents` row of kind `photo` |
| `next_of_kin_required` | At least one non-deleted `next_of_kin` row for this member |
| `beneficiary_required` | At least one non-deleted `beneficiaries` row, summing to 100% |

If a required condition is not met, the transition is refused
with a specific error the UI can display. The UI shows the
outstanding requirements as a checklist on the member detail
page.

The default policy has `nin_required = true`, `photo_required =
true`, `next_of_kin_required = true`, `beneficiary_required =
false`. This matches the UMRA expectation that a SACCO knows its
members.

A tenant may relax any of these. A SACCO whose members are
refugees without NINs may set `nin_required = false`. A SACCO
that does not record next of kin may set that false. The platform
does not impose a floor beyond what the tenant's regulator
requires.

### D5 — `suspended` does not change the underlying record

A suspended member's record is unchanged. They still have a
member number, a NIN, a branch, and (from Phase 3) savings and
shares. The suspension only blocks transactions.

- The member cannot save, borrow, or share.
- The member's accounts remain open.
- Interest (Phase 3) continues to accrue.
- Loan repayments (Phase 4) are still accepted; a suspension
  does not freeze debt.
- The member is shown with a prominent badge in the UI.

This is deliberate. Suspension is a temporary state, not a
freeze. A member suspended for a KYC review should not lose
their savings interest or default on a loan.

### D6 — `exited` implies accounts settled

The `active → exited` transition is refused if the member has
any open accounts with a non-zero balance. In Phase 2, no
accounts exist yet, so the check is a no-op. From Phase 3
onwards, `MemberService` calls `SavingsService.assert_no_open_balances(member_id)`
and `LoansService.assert_no_outstanding_debt(member_id)` before
permitting the transition.

The reverse transition (`exited → active`) is permitted by a
manager with a reason. It is used when a member leaves
temporarily and returns, or when an exit was recorded in error.
The reversed transition does not reopen accounts; those are
reopened in Phase 3 by the savings service.

### D7 — `deceased` is terminal from the member's perspective

A member in `deceased` cannot transition to any other state. If
the death record was entered in error, the platform does not
support an undo. The SACCO's remedy is to create a new member
record. This is deliberately harsh: a death record is a legal
event, and the platform should not silently reverse one.

The `deceased` transition requires a reason. It also triggers a
signal `member.deceased`, which Phase 11's beneficiary
settlement workflow will subscribe to.

### D8 — Soft delete is a state, not a column

The `members` table has `deleted_at TIMESTAMPTZ NULL` and
`deleted_by BIGINT NULL` (from `SoftDeleteMixin`). A soft-deleted
member is one whose `deleted_at` is not null. They are excluded
from every normal list and search by a `WHERE deleted_at IS NULL`
filter applied automatically by the model.

The distinction from `status`:

- **`status` describes the member's relationship with the
  SACCO.** A member can be `active`, `suspended`, `exited`, or
  `deceased` — all are real relationships.
- **`deleted_at` describes whether the record is visible.** A
  soft-deleted record was created in error (bulk import mistake,
  duplicate) or has been removed by a manager.

A soft-deleted member retains their `member_no`. The number is
never reused (ADR-0020 D4).

Only `draft` and `pending_kyc` members may be soft-deleted. An
`active`, `suspended`, `exited`, or `deceased` member must go
through the exit or deceased transitions instead. This prevents
a manager from erasing a member who has real financial history.

### D9 — Who may perform each transition

| Transition | Required permission |
|---|---|
| `draft → pending_kyc` | `members.write` |
| `draft → active` | `members.write` |
| `pending_kyc → active` | `members.write` |
| `pending_kyc → draft` | `members.write` |
| `active → suspended` | `members.write` |
| `suspended → active` | `members.write` |
| `active → exited` | `members.write` |
| `suspended → exited` | `members.write` |
| `exited → active` | `members.write` |
| `* → deceased` | `members.write` |
| `* → soft delete` | `members.delete` |

`members.delete` is a stricter permission than `members.write`;
it is granted to `tenant_admin` and `manager` only. An exit or a
suspension is `members.write` because it is reversible.

The service enforces the permission check; the route's decorator
enforces that the caller is authenticated and holds the
permission at the route level. Belt and braces.

### D10 — Every transition is audited

Every state change writes an audit row. The row records:

- `entity`: `members`
- `entity_id`: the member's id
- `action`: `update`
- `old_value`: JSON containing the prior `status` and
  `status_reason`
- `new_value`: JSON containing the new `status` and
  `status_reason`
- `user_id`: the actor
- `request_id`, `ip_address`, `user_agent`

The audit listener writes this automatically because `members`
is in `AUDITED_TABLES`. No route-specific code is needed.

A query "what was this member's status on 2026-03-15?" is
answered by scanning the audit log for the member, ordered by
`created_at`, and finding the last row whose `new_value.status`
exists. This is the report the SACCO produces when an inspector
asks.

### D11 — Status affects login, not the other way around

A member is not a system user. They have no login. The status
workflow is entirely independent of the `users` table and the
authentication system.

When Phase 8 introduces the member portal, a member with a
`draft`, `pending_kyc`, `suspended`, `exited`, or `deceased`
status will be unable to log in. The check will be performed by
the member portal's authentication service, not by the identity
module. This ADR reserves the semantics; Phase 8 wires them.

### D12 — Status is not bulk-editable

There is no "bulk suspend" or "bulk activate" route. Each
transition is a discrete, reason-bearing, audited action on one
member.

Bulk operations are a real SACCO need (e.g., suspending an entire
branch's members after a fraud incident), but they are a Phase 9
concern. A bulk tool would write one audit row per affected
member, not a single bulk row, to preserve the per-member
history.

### D13 — The state machine is tested exhaustively

Every permitted transition has a test. Every refused transition
has a test. The refused tests assert both that the transition is
refused and that the error code is stable and documented.

The full set of transitions (6 states × 6 states = 36 ordered
pairs, minus the 13 permitted) yields 23 refused transitions to
test. Combined with the 13 permitted ones, the state machine has
36 tests, plus tests for the KYC gate, the permission gate, and
the reason requirement.

This is deliberate. A state machine is one of the few places
where a bug is silent and consequential. Testing every cell is
cheap and finds bugs at the edges.

---

## Consequences

### Positive

- **The lifecycle is explicit.** Every state has a name, a
  meaning, and a set of permitted transitions. A staff member
  reading the UI, or a developer reading the code, or an
  auditor reading the audit log, sees the same model.
- **Rules are enforced in one place.** `MemberService` holds the
  state machine. Routes call the service. No route can bypass
  the rules.
- **The audit trail is complete.** Every state change is a
  transition. There is no way to change `status` without going
  through the service, and the service always writes a reason
  where required.
- **Phase 3 onwards can rely on the model.** `SavingsService`
  refuses a deposit to a non-`active` member with a stable error
  code. `LoansService` does the same. Neither re-implements the
  check.
- **Tenant policy is configurable.** A SACCO with unusual KYC
  requirements can relax them without breaking the model.
- **Bulk import slots in cleanly.** Imported records go to
  `draft` or `pending_kyc`, never directly to `active`. The KYC
  workflow then brings them to `active` when ready.
- **The soft-delete rule is clear.** A member with financial
  history cannot be erased; a manager must exit them instead.

### Negative

- **Six states is a lot.** A simpler model would be three
  (`active`, `inactive`, `deceased`). The six-state model is
  more expressive but imposes more rules on the developer and
  the staff member.
- **The `status_reason` column is overwritten.** Each transition
  overwrites it. The history is in the audit log. A staff member
  who wants to see the previous reason must look at the audit
  log, which is not a familiar UI for most SACCO staff.
  Mitigation: the member detail page shows the last three status
  changes from the audit log inline.
- **`deceased` is not reversible.** If a staff member
  accidentally marks a member `deceased`, the only remedy is to
  contact the platform operator, who would need a manual data
  correction with a signed request. This is deliberate but
  could be a source of friction.
- **The KYC gate is tenant-configurable, which creates
  inconsistency.** Two SACCOs on the platform may have different
  meanings for "active". This is intentional — the platform
  serves many SACCOs with different by-laws — but it means
  platform-level reports ("how many active members across the
  platform?") are comparing apples to apples only if the tenants
  configure consistently.
- **The exit transition is currently a no-op check.** In Phase 2,
  no accounts exist, so `active → exited` is always permitted if
  the reason is provided. From Phase 3 onwards, the check
  becomes meaningful. This is a forward-compatibility burden
  carried in Phase 2.

### Neutral

- The status column is a string, not an enum type. Postgres
  enums are awkward to migrate; a `CHECK` constraint gives the
  same integrity with a simpler migration path.
- The state machine does not model time-bounded states (e.g.,
  "suspended for 90 days"). A suspension has no automatic
  expiry; a manager must reactivate. This matches SACCO practice
  — a suspension is a decision, not a timer.
- A member's `joined_at` is independent of their status. A
  member may join the SACCO (`joined_at` set) but remain in
  `pending_kyc` for weeks. The two fields are orthogonal.

---

## Alternatives rejected

### A. A single boolean `active`

Rejected. Cannot express the difference between a member who has
never been verified, one who is temporarily barred, one who left,
and one who died. All four have different implications for loans,
reports, and beneficiaries.

### B. Four states: `pending`, `active`, `inactive`, `deceased`

Considered. Merges `draft` and `pending_kyc` into `pending`, and
`suspended` and `exited` into `inactive`. Simpler, but loses:

- The ability to distinguish a bulk-imported stub from a
  complete-but-unverified record.
- The ability to distinguish a temporary suspension from a
  permanent exit.
- The regulatory distinction between a member who left and one
  who was barred.

Rejected in favour of the six-state model.

### C. Two columns: `status` and `kyc_status`

Separate the KYC lifecycle from the membership lifecycle. The
spec deliberately does not do this: KYC is a *phase* of the
member's journey, not an orthogonal axis. A member who is
`active` is one whose KYC is complete. Splitting the columns
allows a state like "active but KYC incomplete", which is
exactly the situation the model is designed to prevent.

Rejected. One column, one lifecycle.

### D. A `status_history` table

Store every status change in a dedicated table rather than (or in
addition to) the audit log.

Rejected for Phase 2. The audit log already captures every change
with actor, timestamp, IP, and reason. A `status_history` table
would duplicate that. If Phase 5's reporting needs a
denormalised status history for performance, it can be added as a
materialised view over the audit log.

### E. Postgres enum type

Rejected. Adding a value to a Postgres enum requires `ALTER
TYPE ... ADD VALUE`, which in older Postgres versions could not
run inside a transaction. `VARCHAR` with a `CHECK` constraint is
easier to migrate and equally safe.

### F. A trigger to enforce the state machine

Rejected. The state machine is business logic, not data
integrity. A trigger cannot produce a friendly error message; it
can only raise a generic exception. The service holds the logic;
the `CHECK` constraint on the column is the only DB-level guard.

### G. No state machine; free transitions

Rejected. Without a state machine, any state can transition to
any other, and the semantics of each state become advisory.
Phase 3 would then have to re-implement the rules, Phase 4 would
re-implement them again, and the platform would slowly accumulate
inconsistent interpretations.

### H. Make `deceased` reversible with a strong permission

Rejected. A death record is a legal event. Reversing it silently
would undermine the audit trail. The remedy for an error is a
manual correction by the platform operator, with a signed
request — a heavier process, deliberately.

### I. Require a reason on every transition

Rejected. Routine operations (a new member is activated) do not
need a reason. Requiring one turns a one-click flow into a form
and trains staff to type "ok" in every reason box, defeating the
purpose.

### J. Store the previous status in a `previous_status` column

Considered for convenience. Rejected because the audit log
already holds the history, and a `previous_status` column would
be a denormalised cache that could drift. The audit log is the
authority.

### K. Allow soft delete from any status

Rejected. An `active`, `suspended`, `exited`, or `deceased`
member has financial history (from Phase 3 onwards). Erasing
them would break the SACCO's books. A member with history must
be exited or marked deceased, not deleted.

---

## Implementation snapshot

Files affected in Phase 2:

| File | Role |
|---|---|
| `app/tenants/members/models.py` | `Member.status`, `Member.status_reason`, `Member.deleted_at`, `Member.deleted_by` |
| `app/tenants/members/services/member_service.py` | `_assert_transition()`, `transition(member, to_status, reason, actor)` |
| `app/tenants/members/services/kyc_service.py` | `assert_kyc_satisfied(member, policy)` |
| `app/tenants/members/routes.py` | `POST /members/<id>/status`, `POST /members/<id>/delete` |
| `app/tenants/members/forms.py` | `StatusChangeForm` (target status + reason) |
| `app/tenants/members/templates/members/detail.html` | Status badge; status-change form; KYC checklist |
| `migrations/versions/0012_members.py` | `status`, `status_reason`, `deleted_at`, `deleted_by`; `CHECK` constraint |
| `app/signals.py` | `member.activated`, `member.suspended`, `member.exited`, `member.deceased` |
| `tests/integration/test_members_crud.py` | Every permitted and refused transition |

`MemberService._assert_transition` in outline:

    ALLOWED = {
        "draft":       {"pending_kyc", "active"},
        "pending_kyc": {"active", "draft"},
        "active":      {"suspended", "exited"},
        "suspended":   {"active", "exited"},
        "exited":      {"active"},
        "deceased":    set(),
    }

    REASON_REQUIRED = {
        ("pending_kyc", "draft"),
        ("active", "suspended"),
        ("active", "exited"),
        ("suspended", "active"),
        ("suspended", "exited"),
        ("exited", "active"),
    }

    @classmethod
    def _assert_transition(cls, from_status, to_status):
        if from_status == to_status:
            raise MemberError("no_op_transition")
        allowed = cls.ALLOWED.get(from_status, set())
        if to_status not in allowed:
            raise MemberError(
                f"transition_not_allowed:{from_status}->{to_status}"
            )

    @classmethod
    def transition(cls, member, to_status, reason=None, actor=None):
        cls._assert_transition(member.status, to_status)

        if to_status == "deceased":
            if not reason:
                raise MemberError("reason_required")
        elif (member.status, to_status) in cls.REASON_REQUIRED:
            if not reason or not reason.strip():
                raise MemberError("reason_required")

        if to_status == "active":
            policy = cls._kyc_policy(member.tenant_id)
            KycService.assert_kyc_satisfied(member, policy)

        if to_status == "exited":
            cls._assert_no_open_balances(member)
            cls._assert_no_outstanding_debt(member)

        member.status = to_status
        member.status_reason = reason
        db.session.add(member)
        cls._emit_signal(member, to_status, actor)
        # Audit row is written automatically by the listener.

`_assert_no_open_balances` and `_assert_no_outstanding_debt` are
no-ops in Phase 2. They are called unconditionally so that Phase
3 and Phase 4 do not have to modify this method.

Verified at Phase 2 sign-off:

- Every permitted transition succeeds with the required inputs.
- Every refused transition raises the correct error code.
- A transition without a required reason is refused.
- A `pending_kyc → active` transition with `nin_required = true`
  and no NIN is refused with `kyc_nin_missing`.
- The same transition with a NIN but no photo (when
  `photo_required = true`) is refused with `kyc_photo_missing`.
- The same transition with all requirements met succeeds.
- A soft delete of an `active` member is refused with
  `cannot_delete_active_member`.
- A soft delete of a `draft` member succeeds and sets
  `deleted_at`.
- `member.deceased` signal fires on the terminal transition.
- The audit log holds one row per transition with the correct
  `old_value.status` and `new_value.status`.

---

## Revisit criteria

This decision should be revisited if:

- **A regulator mandates a specific set of states.** UMRA has not
  published one. If it does, the state set is adjusted and a
  migration maps existing members to the mandated states.
- **A seventh state becomes necessary.** For example, a "dormant"
  state for a member who has not transacted in a year but has
  not exited. If it does, it slots into the machine as a
  transition from `active`.
- **Bulk status operations become necessary** (Phase 9). The
  single-member model is preserved; a bulk tool iterates.
- **The `status_reason` overwrite proves to be a usability
  problem.** The audit log already holds the history; a
  denormalised `status_history` view is a Phase 5 reporting
  concern.
- **`deceased` reversibility becomes a real operational need.**
  A documented exception process with a strong permission is
  the likely answer. A new ADR would be written.

None of these is on the roadmap.

---

## References

- `docs/04_functional_spec_sacco.md` section 3 — the source spec
- `docs/25_phase2_plan.md` section 3 decision 5
- `docs/06_data_model.md` — `members` table
- `docs/08_security.md` — audit rules, PII handling
- `docs/03_domain_glossary.md` — member, KYC definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0020 — member numbering (the number is independent of
  status)
- ADR-0021 — NIN validation (the NIN gates `active`)
- ADR-0022 — document storage layout (the photo gates `active`)
- `app/core/models/base.py` — `SoftDeleteMixin`
- `app/core/security/audit.py` — `AUDITED_TABLES`, the
  audit listener
- Uganda Data Protection and Privacy Act, 2019
- UMRA Tier-4 SACCO regulations