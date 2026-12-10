# ADR-0032: Loan Approval Workflow

- **Status:** Accepted, implemented in Part 3
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0025 (maker-checker) — the sibling control
  - ADR-0036 (loan status workflow) — the state machine
  - `docs/28_phase4_plan.md` section 3, decision 2

---

## Context

A loan application is a request from a member to borrow money.
Somebody at the SACCO has to decide whether to grant it. The
workflow for that decision is a control: it determines who can
say yes, how many yeses are needed, and what happens when the
answer is no.

Four questions must be settled:

1. **Is there a tier structure?** A single approver for all loans,
   or different approvers for different loan sizes?
2. **Which permission gates each tier?** Reuse
   `transactions.approve` from ADR-0025, or declare a new one?
3. **Is there a committee step?** Ugandan SACCOs often have a loan
   committee that meets weekly to review larger loans.
4. **What is the failure mode?** Rejection is final? Can an
   application be revised and resubmitted?

### Ugandan SACCO practice

- **Small loans go through fast.** A member who needs 100,000 UGX
  for a medical emergency does not wait for the committee. The
  loan officer or manager approves on the spot.
- **Large loans go to committee.** The threshold varies — 500,000
  or 1,000,000 UGX are common. Above the threshold, the loan
  officer prepares a memo, the committee meets, and the decision
  is recorded in minutes.
- **The tier is measured by the loan amount.** Not the member's
  history, not the product. The amount alone.
- **Approval is a positive act.** Silence is not approval. A
  pending loan is not a granted loan.
- **Rejection requires a reason.** Even when the SACCO dislikes
  the member, the reason is written down. This is partly
  compliance, partly fairness.
- **A rejected application can be revised.** A member who was
  declined for 500,000 UGX can come back for 200,000 UGX, or with
  a guarantor, or after six months of savings. The application is
  editable after rejection if the member asks.

The maker-checker control from ADR-0025 is a sibling: both are
"second person confirms" controls. They differ in scope. A
withdrawal approval is a moment-in-time check on a single
transaction. A loan approval is a decision on a contract that
will exist for years.

---

## Decision

### D1 — Two tiers, by amount

Every loan product has an `approval_threshold` in UGX. Default:
`500,000.00`.

- **At or below the threshold:** single-approver workflow. A user
  with `loans.approve` approves or rejects. No committee step.
- **Above the threshold:** committee workflow. A user with
  `loans.approve.large` approves or rejects on behalf of the
  committee. The name of the committee's decision-making user is
  recorded.

The threshold is a product parameter, so a SACCO can have one
product with a 200,000 threshold and another with 2,000,000.

### D2 — Four new permissions

- `loans.approve` — approves loans at or below the threshold.
- `loans.approve.large` — approves loans above the threshold.
- `loans.review` — moves an application from `submitted` to
  `under_review`; prepares the memo.
- `loans.reject` — rejects an application.

Role mapping:

| Permission | Roles |
|---|---|
| `loans.review` | `loan_officer`, `manager`, `tenant_admin` |
| `loans.approve` | `loan_officer`, `manager`, `tenant_admin` |
| `loans.approve.large` | `tenant_admin`, `manager` |
| `loans.reject` | `loan_officer`, `manager`, `tenant_admin` |

`tenant_admin` holds all four by default. A SACCO that wants the
loan officer to have approval authority grants it; one that does
not revokes it. The default role map is the recommended posture.

**Reuse of `transactions.approve` is rejected.** The maker-checker
permission from ADR-0025 approves a withdrawal by a second person
in the moment. Loan approval is a decision to create a contract.
Different audit meaning, different roles, different thresholds.
Two controls.

### D3 — The workflow

An application moves through these states (see ADR-0036 for the
full state machine):

```
draft → submitted → under_review → approved → disbursed
          │              │
          └──────┬───────┘
                 ↓
              rejected ──→ draft  (revise and resubmit)

withdrawn (from submitted or under_review) ──→ draft  (within 30 days)
```

Transitions and the permission required:

| From | To | Who | Notes |
|---|---|---|---|
| `draft` | `submitted` | applicant (loan_officer) | Requires all fields |
| `submitted` | `under_review` | `loans.review` | A review action; may be skipped |
| `submitted` | `approved` | `loans.approve` or `.large` | Small loans can skip review |
| `under_review` | `approved` | `loans.approve` or `.large` | The normal path for large loans |
| `submitted` or `under_review` | `rejected` | `loans.reject` | Requires a reason |
| `submitted` or `under_review` | `withdrawn` | applicant | The member changed their mind |
| `rejected` | `draft` | applicant | To revise and resubmit |
| `approved` | `disbursed` | `loans.disburse` | See Part 4 |

A small loan (`amount ≤ threshold`) may go from `submitted` straight
to `approved`. A large loan must pass through `under_review` so the
memo is written and the committee sees it before deciding.

### D4 — Self-approval is refused

A user cannot approve an application they themselves submitted.
Same rule as ADR-0025 §D6. The loan officer who prepared the file
cannot be the approver.

Exception: a `tenant_admin` who is the only staff member at a
small SACCO can approve their own submitted applications, but only
if the application is at or below the threshold **and** the
tenant's `TenantConfig.settings.allow_self_approval_small` is
`true` (default: `false`).

This is a narrow exception, off by default, for the single-person
SACCO case.

### D5 — Rejection requires a reason, encoded

The reason is stored on the application as a `VARCHAR(40)` code
plus a `TEXT` free-form note. The code is one of:

- `insufficient_savings`
- `insufficient_guarantors`
- `poor_repayment_history`
- `exceeds_product_limit`
- `member_not_eligible`
- `business_not_viable`
- `other`

The code lets a SACCO report on the reasons it declines loans.
The free-form note lets the loan officer explain.

Both are stored on `loan_applications.rejection_code` and
`loan_applications.rejection_reason`.

### D6 — A rejected application is editable

An application in `rejected` state can be moved back to `draft` by
its submitter. The status change is logged (audit trail), but the
application's fields become editable again. A resubmission is a
new submission event on the same application.

An alternative — a rejected application is terminal and the member
must start a fresh one — is rejected. It creates a paper trail of
near-identical applications and confuses the member.

### D7 — Committee attendance is not modelled

A SACCO's loan committee is a real institution with a real
chairperson and real minutes. Modelling that inside the platform
is out of scope. The platform records **one** approver: the user
who enters the committee's decision. The name of the committee,
its members, and its minutes are captured outside the platform
(the SACCO's own records).

A future ADR can introduce a `loan_committee` table if a real
tenant requires it. Phase 4 does not.

### D8 — Approving a loan does not disburse it

`loans.approve` moves an application to `approved`. Disbursement
is a separate action, gated by `loans.disburse` (ADR-0036 §D2).

The separation matters: a SACCO may approve a loan on Friday and
disburse it on Monday. The two actions are distinct in the
audit log and can be held by different people.

### D9 — The approval threshold is a snapshot at submission

When an application is submitted, the product's current
`approval_threshold` is snapshotted onto the application as
`threshold_at_submission`. The tier decision (small vs large)
uses this snapshot, not the live product value.

A SACCO that lowers its threshold does not retroactively push
pending applications into the large-loan tier. The applicant
submitted under the rules in force at that time.

### D10 — A withdrawn application is terminal but reversible

An application in `withdrawn` state can be moved back to `draft`
by its submitter within 30 days. After 30 days, it is archived.

The 30-day rule exists because a member who withdrew because they
"changed their mind" may change it back. The window is generous
enough to accommodate a normal re-think and short enough that the
list view stays clean.

---

## Consequences

### Positive

- **Small loans are fast.** The common case — a member needs a
  small amount quickly — is a single approval. This matches
  operational reality.
- **Large loans get scrutiny.** A two-person or committee path is
  enforced by the tier, not left to discretion.
- **The threshold is per product.** A SACCO can be strict on
  development loans and loose on emergency loans.
- **Rejection is documented.** The reason codes feed a report
  a SACCO's supervisory committee will want.
- **The maker-checker and loan-approval controls are separate.**
  The two do not interfere; a SACCO can have different people
  hold each.

### Negative

- **Two more permissions to manage.** A SACCO with a small staff
  may end up granting both to the same people, which is fine but
  means the tier distinction is invisible in practice.
- **Committee decisions are entered by one person.** The platform
  has no way to prove the committee met or how it voted. That
  proof lives in the SACCO's minutes.
- **Self-approval exception is off by default.** A single-person
  SACCO has to toggle a config setting. This is intentional but
  will generate a support question.

### Neutral

- **Approval and disbursement are separate actions.** Slightly
  more clicks; better audit trail.
- **Application revisions are allowed.** A rejected application
  becomes editable again. Simpler than requiring a fresh
  application.

---

## Alternatives rejected

### A — Single-tier approval for all loans

Simpler. **Rejected** because the two-tier control is what
Ugandan SACCOs actually operate. A 5,000,000 UGX loan approved by
a loan officer without a second look is a governance failure.

### B — Reuse `transactions.approve`

The maker-checker permission is already in place. **Rejected** for
the reasons in D2: different scope, different roles, different
audit meaning. A SACCO can grant both permissions to the same
users, but the two are not the same control.

### C — Committee as a first-class entity

Model the committee, its members, its meetings, its votes.
**Rejected** as over-engineering. No SACCO has asked for it; the
minutes are the SACCO's responsibility, not the platform's.

### D — Rejection is terminal

Force a new application after rejection. **Rejected** — creates
paper trail noise and confuses the member.

### E — Threshold measured by product, not application

Every application uses the product's *current* threshold.
**Rejected** — a threshold change would retroactively reclassify
pending applications. Snapshot at submission is fairer.

---

## Implementation snapshot (anticipated)

Files to be delivered in Phase 4:

| File | Role |
|---|---|
| `app/tenants/loans/services/application_service.py` | Create, submit, withdraw, revise |
| `app/tenants/loans/services/approval_service.py` | Approve, reject, review, tier logic |
| `app/tenants/loans/permissions.py` | The four permissions |
| `app/tenants/loans/routes.py` | Approval routes |
| `app/tenants/loans/forms.py` | `ApprovalForm`, `RejectionForm` |
| `tests/integration/test_loan_approval.py` | Tier boundaries, self-approval refusal |

---

## Revisit criteria

- A SACCO requires a **three-tier** structure (loan officer,
  manager, committee). Follow-up ADR introduces the middle tier.
- A regulator mandates a specific committee composition. Adjust
  the permission map; the code does not change.
- The self-approval exception proves too permissive in practice.
  Turn it off in the default; tenants that need it re-enable.
- A SACCO wants to model the committee on the platform.
  Follow-up ADR.

---

## References

- `docs/28_phase4_plan.md` section 3, decision 2
- ADR-0025 — maker-checker (the sibling control)
- ADR-0036 — loan status workflow (the state machine)
- `docs/04_functional_spec_sacco.md` — section 15 (Loans)