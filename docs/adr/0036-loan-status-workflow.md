# ADR-0036: Loan Status Workflow

- **Status:** Accepted (implemented Phase 4 Parts 3–4)
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0023 (member status workflow) — the pattern this follows
  - ADR-0032 (approval workflow) — the transitions for applications
  - ADR-0034 (arrears) — the arrears transition
  - ADR-0035 (provisioning) — the write-off transition
  - `docs/28_phase4_plan.md` section 3, decision 6

---

## Context

A loan exists in one of several states over its life. It starts as
an application, becomes a contract, is repaid, and eventually
closes. Along the way it can slip into arrears, be written off, or
(in a rare case) be reversed.

The states and transitions are a workflow. They determine:

- What operations are legal on a loan in a given state.
- Which state transitions are reversible.
- What a loan's `status` column means at any moment.

A disciplined state machine prevents:

- Disbursing an application that was rejected.
- Repaying a loan that was written off.
- Closing a loan that has an outstanding balance.
- Reopening a rejected application by editing it directly.

The pattern follows ADR-0023 (member status workflow): explicit
states, a legal transition table, a `status_reason` for any
transition that requires one.

### Two statuses, two tables

The application and the loan are **different entities** with
**different status columns**:

- `loan_applications.status` — tracks the decision lifecycle.
- `loans.status` — tracks the contract lifecycle.

The two are related (a loan is created from an approved
application) but they are distinct. An application that has been
approved and disbursed is not "approved" — it has been *used*.
The application's status is a historical fact; the loan's status
is the live state.

---

## Decision

### D1 — Application states

`loan_applications.status` is one of:

| State | Meaning |
|---|---|
| `draft` | Being prepared; not visible to approvers. |
| `submitted` | Waiting for review. |
| `under_review` | A reviewer is working on it. |
| `approved` | Approved; not yet disbursed. |
| `rejected` | Refused; may be revised. |
| `withdrawn` | Withdrawn by the applicant. |
| `disbursed` | The application's loan has been disbursed. |

`disbursed` is a distinct state from `approved`. The application
does not become disbursed the moment the loan is created; it
becomes disbursed when the loan's disbursement is posted.

### D2 — Loan states

`loans.status` is one of:

| State | Meaning |
|---|---|
| `pending_disbursement` | Approved, awaiting disbursement. |
| `active` | Disbursed; being repaid on schedule. |
| `in_arrears` | At least one installment is past due. |
| `closed` | Fully repaid; the balance is zero. |
| `written_off` | Removed from the receivable; still on the books. |
| `suspended` | Paused by a manager (a forbearance). |

`suspended` is rare. It exists for the case where a SACCO
negotiates a temporary pause with a member (e.g. after a natural
disaster). Loan operations are refused while suspended.

### D3 — The application state machine

Transitions permitted on `loan_applications.status`:

| From | To | Trigger | Requires reason? |
|---|---|---|---|
| `draft` | `submitted` | Applicant submits | No |
| `submitted` | `under_review` | Reviewer picks it up | No |
| `submitted` | `approved` | Approver approves | No |
| `submitted` | `rejected` | Approver rejects | Yes |
| `submitted` | `withdrawn` | Applicant withdraws | No |
| `under_review` | `approved` | Approver approves | No |
| `under_review` | `rejected` | Approver rejects | Yes |
| `under_review` | `withdrawn` | Applicant withdraws | No |
| `rejected` | `draft` | Applicant revises | No |
| `approved` | `disbursed` | Disbursement posts | No |
| `withdrawn` | `draft` | Within 30 days | No |

Transitions NOT permitted:

- `approved` → `rejected` (an approval is not a two-step decision)
- `disbursed` → anything (terminal)
- `draft` → `approved` (must go through `submitted`)
- `rejected` → `approved` (must go back to `draft` first)

### D4 — The loan state machine

Transitions permitted on `loans.status`:

| From | To | Trigger | Requires reason? |
|---|---|---|---|
| `pending_disbursement` | `active` | Disbursement posts | No |
| `active` | `in_arrears` | DPD ≥ 1 | No (automatic) |
| `active` | `closed` | Balance zero | No |
| `active` | `suspended` | Manager suspends | Yes |
| `active` | `written_off` | Write-off posts | Yes |
| `in_arrears` | `active` | DPD back to 0 | No (automatic) |
| `in_arrears` | `closed` | Balance zero (paid in full) | No |
| `in_arrears` | `suspended` | Manager suspends | Yes |
| `in_arrears` | `written_off` | Write-off posts | Yes |
| `suspended` | `active` | Manager resumes | Yes |
| `suspended` | `in_arrears` | Manager resumes, DPD > 0 | Yes |
| `suspended` | `written_off` | Write-off posts | Yes |

Transitions NOT permitted:

- `closed` → anything (terminal)
- `written_off` → anything (terminal)
- `pending_disbursement` → anything except `active` (must disburse
  or be cancelled)

### D5 — Every transition is atomic and journaled

A status change is one transaction. It writes:

1. The new status on the entity.
2. A `status_reason` if the transition requires one.
3. An audit row via the existing audit listener (the model's
   `status` field change is captured automatically).

No transition is a partial update. A crash mid-transition leaves
the old state, not a mixed one.

### D6 — Reversibility

Reversible transitions:

- `submitted` ↔ `draft` (through `withdrawn` or back to draft)
- `submitted` ↔ `under_review`
- `rejected` → `draft`
- `active` ↔ `in_arrears`
- `active`/`in_arrears` ↔ `suspended`

Irreversible transitions:

- `approved` → `rejected` — no.
- `disbursed` → anything — no.
- `closed` → anything — no.
- `written_off` → anything — no.

An irreversible transition means the state is terminal. Once a
loan is closed, it is closed. Corrections are made by posting a
reversal and a new loan, not by reopening the old one.

### D7 — The `status_reason` is required for certain transitions

For applications:

- `submitted` or `under_review` → `rejected` (a rejection reason
  is mandatory — see ADR-0032 §D5).
- `withdrawn` → `draft` (no reason required, but a free-form
  note is encouraged).

For loans:

- `active` or `in_arrears` → `suspended` (a reason is required —
  the manager must say why).
- `active` or `in_arrears` → `written_off` (a reason is required
  — the board's decision is recorded).
- `suspended` → `active` or `in_arrears` (a resume reason).

`status_reason` is a `TEXT` column with a `VARCHAR(200)` code
component on the entity for report grouping.

### D8 — A closed loan cannot be repaid

Once `loans.status = 'closed'`, the repayment route refuses. The
error is `loan_closed`. A member cannot "top up" a closed loan;
they apply for a new one.

### D9 — A written-off loan cannot be disbursed

Trivially true, but it is worth saying: a written-off loan has no
outstanding balance, and the disbursement operation on it is
refused.

### D10 — A suspended loan refuses all operations except resume

While `loans.status = 'suspended'`:

- Repayments are refused.
- Interest does **not** accrue (a suspended loan is frozen).
- Penalty does **not** accrue.
- Provisioning continues to bucket the loan based on its DPD at
  suspension.

The DPD at suspension is frozen. When the loan resumes, the DPD
resumes from where it was, not from the suspend date.

This is the "forbearance" pattern. A SACCO that negotiates a
60-day pause for a member in arrears does not want the loan to
look 60 days *more* delinquent at resume.

### D11 — Status changes are logged with timestamps

Every application and every loan has a `status_changed_at`
timestamp updated with each transition. The audit log keeps the
full history.

A report "loans that moved into arrears in the last 30 days" is a
query against the audit log, filtered by the status change event.

### D12 — A partial payment does not change status

A partial payment reduces the loan's balances but does not change
its status. A loan in `in_arrears` with a partial payment is
still `in_arrears`. The status changes only when the DPD returns
to zero, or when the balance is fully paid.

This is important: a small payment is a signal, not a resolution.
A member who pays 10% of what is due is still in arrears.

---

## Consequences

### Positive

- **Operations are gated by state.** No route needs to remember
  "don't repay a written-off loan" — the state machine refuses it.
- **The history is auditable.** Every transition is timestamped
  and captured.
- **The application lifecycle is separate from the loan
  lifecycle.** Two distinct concerns, two distinct state
  machines.
- **The suspension pattern is real.** A SACCO that negotiates a
  pause has an operation to record it.

### Negative

- **Two state machines is twice the transition-table surface.**
  Each is small, but the tests double.
- **The suspension semantics are subtle.** DPD frozen at
  suspension is the right choice for a forbearance but is
  surprising to a reader who expects it to keep counting.
- **`disbursed` on the application is a distinct state.** Some
  might argue the application should stay `approved` forever and
  the loan is where the status lives. The split is cleaner.

### Neutral

- **The rejection reason is mandatory.** Slight friction; worth
  the audit trail.

---

## Alternatives rejected

### A — A single status field on the loan, no application state

Simpler. **Rejected** — the application and the loan are different
entities with different lifecycles. Collapsing them makes
"approved but not disbursed" invisible.

### B — No suspension state

Skip the forbearance pattern. **Rejected** — a SACCO that
negotiates a pause with a member has no way to record it, and the
DPD keeps climbing, which misrepresents the relationship.

### C — Reopening written-off loans

Allow a written-off loan to be reopened on recovery. **Rejected**
— a written-off loan's place on the books is a historical fact. A
recovery is a separate event (ADR-0035 §D8).

### D — Application stays `approved` after disbursement

No `disbursed` state. **Rejected** — the state would be ambiguous
("approved but maybe disbursed?") and reporting would need a join
to figure out the truth.

### E — DPD continues while suspended

A suspended loan's DPD keeps climbing. **Rejected** — a
forbearance would look like a default, and the member would be
penalized for the pause the SACCO granted.

---

## Implementation snapshot

| File | Role | Status |
|---|---|---|
| `app/tenants/loans/models.py` | `status` and `status_reason` columns | done (Part 2) |
| `app/tenants/loans/services/application_service.py` | Application transitions (`_VALID_TRANSITIONS` table + methods) | Part 2 (draft→submitted, submitted/under_review→withdrawn, withdrawn→draft); Part 3 (the rest) |
| `app/tenants/loans/services/approval_service.py` | Approve / reject / review, tier logic | Part 3 |
| `app/tenants/loans/services/loan_service.py` | Loan transitions | Part 4 |
| `tests/unit/test_application_service.py` | Application state machine | Part 2 |
| `tests/integration/test_loan_applications.py` | Application flow through HTTP | Part 2 |
| `tests/unit/test_loan_state_machine.py` | Loan state machine (both matrices) | Part 4 |
| `tests/integration/test_loan_lifecycle.py` | Full loan lifecycle through HTTP | Part 4 |

Note on the transition table's location. Part 2 landed `_VALID_TRANSITIONS` inside `application_service.py` rather than in a separate `transition.py` module. The table is small enough (7 states) that a dedicated module would be overhead. If the loan state machine in Part 4 grows large enough to justify the separation, move both tables into `transition.py` at that time — the split is easy because the application transitions are already isolated.

---

## Revisit criteria

- A SACCO requires a **reopening** path for closed loans (a
  specific operational need). Follow-up ADR introduces it as a
  distinct reversal operation.
- A regulator requires a specific state name or a specific
  transition. Adjust the labels; the code does not change.
- A SACCO requires **partial suspension** (pausing a specific
  installment rather than the whole loan). Follow-up ADR.

---

## References

- `docs/28_phase4_plan.md` section 3, decision 6
- ADR-0023 — member status workflow (the pattern)
- ADR-0032 — approval workflow (application transitions)
- ADR-0034 — arrears (the `in_arrears` transition)
- ADR-0035 — provisioning (the `written_off` transition)
- `docs/04_functional_spec_sacco.md` — section 15 (Loans)