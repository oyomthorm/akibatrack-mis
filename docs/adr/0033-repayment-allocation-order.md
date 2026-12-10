# ADR-0033: Repayment Allocation Order

- **Status:** Accepted, implemented in Phase 4 Part 5 (2026-10-19)
  (amended 2026-10-18: §D5 interest GL code changed from
  `4000 Interest Income` to `1110 Interest Receivable` to align
  with Part 4's accrual-basis write-off — see the note in §D5)
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0031 (loan interest method) — the accrual that allocation pays against
  - ADR-0034 (arrears and penalties) — the penalty that allocation pays first
  - ADR-0037 §D8 (loan GL posting map) — the write-off that fixed the accrual basis for interest
  - `docs/28_phase4_plan.md` section 3, decision 3

---

## Context

A member makes a repayment. The amount might be less than what is
due, exactly what is due, or more. It might be due on time or late.
It might be intended for a specific month's installment or just paid
against the loan.

The repayment is not a single event — it is a bundle that has to be
split across three buckets:

- **Penalty** — fees the SACCO charges for late payment.
- **Interest** — the SACCO's charge for lending.
- **Principal** — the member's own money that has to be repaid.

The order in which these are paid is a control. It determines:

- Whether a member who pays late pays the penalty first, or the
  SACCO absorbs the penalty while waiting for principal.
- Whether the SACCO's income (interest) is protected.
- Whether a member who overpays sees the excess applied to
  principal or held as a credit.

Three questions must be settled:

1. **What is the priority order?**
2. **What happens at boundaries** (a repayment that exactly clears
   one tier but not the next)?
3. **What happens with an overpayment** — more than the total
   outstanding?

### Ugandan SACCO practice

- **Penalty first.** A member who pays late has already broken the
  agreement. The SACCO's penalty is not subordinate to the
  member's preference to pay down principal.
- **Interest second.** The SACCO's income comes before the
  member's capital. This is normal banking practice and matches
  what a SACCO's by-laws usually say.
- **Principal third.** After penalty and interest, the rest goes
  to principal.
- **Overpayment is credited to principal** and reduces the
  remaining term. Some SACCOs hold the excess as a prepayment
  that the member can draw back; others treat it as an immediate
  principal payment. The former is more common but the latter is
  simpler.

The Phase 4 exit criterion names this concern:

> **Repayment allocation is deterministic (penalty → interest →
> principal).**

The order is the decision. Determinism at boundaries is the
implementation.

---

## Decision

### D1 — The priority order is penalty → interest → principal

Every repayment is allocated in that order:

1. **Penalty.** If `balance_penalty > 0`, allocate up to
   `balance_penalty`.
2. **Interest.** If any amount remains and `balance_interest > 0`,
   allocate up to `balance_interest`.
3. **Principal.** The remainder goes to principal.

Each bucket is reduced by the allocated amount; the loan's
balances reflect the new state.

The rationale is (a) it matches what SACCO by-laws specify, (b) it
protects the SACCO's income and the member's outstanding obligation
in a well-defined order, and (c) it produces a deterministic
answer at every boundary.

### D2 — A partial tier payment reduces that tier and stops

If the repayment is `100` and the penalty balance is `150`, the
penalty becomes `50`, and interest and principal are untouched.
That is the entire allocation.

The alternative — spreading the partial payment across all three
tiers proportionally — is rejected. It makes each tier's status
ambiguous ("was the penalty partially paid this month or not?")
and complicates the audit trail.

### D3 — The interest bucket is the accrued interest, not the scheduled interest

The schedule declares what interest is due by each installment.
The accrual engine (ADR-0031 §D7) declares what interest has
actually accrued against the outstanding balance.

Allocation uses the accrued interest. The scheduled interest is a
planning number, not a constraint.

Rationale: a member who prepays has less principal outstanding,
so less interest accrues than the schedule assumed. Charging the
scheduled interest would overstate what the SACCO is owed.
Charging accrued interest matches the SACCO's actual cost of
capital.

If the member is late, the outstanding balance stays higher
longer, so more interest accrues. Charging accrued interest
reflects this too.

The two match to the cent when the member pays exactly on
schedule. They diverge when the member pays early or late, and in
both cases the accrual is the truth.

### D4 — The penalty bucket is the accrued penalties, not scheduled

Same logic as D3. `loans.balance_penalty` is what has been
accrued but not yet paid. The repayment pays against this balance,
not against a schedule of penalty amounts.

The penalty balance accrues daily (ADR-0034 §D4), so it is always
current.

### D5 — Overpayment is credited to principal, and excess beyond that is a credit balance

A repayment can exceed what is owed. Three cases:

- **Repayment ≤ penalty + interest + principal outstanding:**
  normal allocation, per D1.
- **Repayment > penalty + interest + principal outstanding:**
  penalty and interest are cleared, principal is cleared, and the
  loan is closed. Any excess is held as `loans.balance_credit` —
  a positive amount the member can draw back, or that the SACCO
  can apply to a future loan.
- **A credit balance is a liability of the SACCO to the member.**
  It is not part of any loan. It is not allocated to penalty or
  interest (there is nothing left). It sits on the loan row until
  the SACCO acts on it.

The `balance_credit` column is on `loans`, `NUMERIC(18, 2)`,
default `0.00`.

**GL posting for a repayment.** A repayment posts a single
balanced journal entry:

```text
DR 1000 Cash on Hand                (the cash received)
CR 1100 Loans Receivable            (principal portion)
CR 1110 Interest Receivable         (interest portion)
CR 4020 Penalty Income              (penalty portion)
CR 2050 Member Loan Credits         (the overpayment)
```

Zero-amount lines are omitted so the entry stays clean.

**Note on the interest account — accrual basis.** Interest is
booked when accrued, not when collected. Throughout a loan's life,
balance_interest represents interest that has accrued but is
unpaid — an asset of the SACCO recorded against
1110 Interest Receivable by the accrual engine (ADR-0031 §D7,
Part 6). The repayment relieves that receivable:
DR 1000 / CR 1110. When a loan is written off with unpaid
interest, ADR-0037 §D8 clears the receivable against the loss
provision (DR 5040 / CR 1110), which is the same asset the
accrual engine recognised. Booking income at repayment
(CR 4000) would double-count against the accrual and leave
1110 as a growing asset with no mechanism to clear it except
write-off.

This is an amendment to the original draft, which named
CR 4000 Interest Income. The draft was written before Part 4
shipped the accrual-consistent write-off (DR 5040 / CR 1110).
The two are mutually exclusive; accrual was chosen for the
reasons above.

Note on the penalty account — cash basis for now. The penalty
bucket is treated as cash-basis in this ADR: CR 4020 Penalty Income when collected. loans.balance_penalty accrues daily per
ADR-0034 §D4, but that accrual engine ships in Part 7; until it
does, the balance is always 0.00 and the penalty line never
fires. When Part 7 lands, it will add a 1120 Penalty Receivable
account and this ADR's penalty line becomes CR 1120, symmetrically
with interest. Until then, 4020 is the correct account — no
1120 exists in the chart, so naming it now would fail
GLService.post().

2050 Member Loan Credits was added to DEFAULT_GL_ACCOUNTS in
Phase 4 Part 1 (migration 0030_backfill_loan_gl), so no GL change
is needed for this ADR.

### D6 — A repayment cannot be negative or zero

A repayment amount must be strictly positive. A zero repayment is
a no-op; a negative repayment is a reversal (which is a distinct
operation, handled by the reversal route, not by posting a
negative repayment).

### D7 — The allocation is frozen at posting time

The loan_transactions row records the three allocated amounts:

- `allocated_to_penalty NUMERIC(18, 2)`
- `allocated_to_interest NUMERIC(18, 2)`
- `allocated_to_principal NUMERIC(18, 2)`

These are written once and never edited. A correction is a
reversal (a new row with the signs flipped) and a corrected
repayment.

### D8 — The allocation algorithm is a pure function

The allocation logic is a pure function:
```python
def allocate(
    *,
    amount: Decimal,
    balance_penalty: Decimal,
    balance_interest: Decimal,
    balance_principal: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Returns (penalty_paid, interest_paid, principal_paid, credit)."""
```

No database, no tenancy, no context. It is unit-tested directly
with hand-computed fixtures covering:

- Exact clearing of penalty, then interest, then principal.
- Partial clearing of each tier.
- A repayment that clears everything and leaves a credit.
- A repayment in a loan with zero penalty.
- A repayment in a loan with zero interest (a zero-rate loan).

The service that calls it is thin: it reads the loan, calls
allocate, updates the loan and the schedule, and posts the GL
entry.

### D9 — The allocation is deterministic under concurrency

Two repayments posted in parallel against the same loan must not
over-allocate. The service obtains a row lock on the loans row
via SELECT ... FOR UPDATE before computing the allocation. The
same pattern as savings.transaction_service.withdraw
(ADR-0025 §D4).

Without the lock, two concurrent repayments could each read the
same balance and each allocate against it, over-crediting the
SACCO's income account. The lock serializes them.

### D10 — The allocation updates the schedule

After allocation, the schedule's installments are updated:

- Each installment's principal_paid, interest_paid, and
  penalty_paid are incremented by the amount allocated.
- An installment whose three paid amounts equal its three due
  amounts is marked paid.
- An installment that is partially paid is marked partial.
- An installment past its due date with any amount unpaid is
  marked overdue.

The schedule is a projection of reality, not a constraint. Its
rows reflect what has happened, not what should happen. A member
who pays ahead of schedule sees future installments marked paid
before their due dates; a member who pays behind sees past
installments marked overdue.

## Consequences

### Positive

- **Determinism.** Every repayment has one correct allocation. No
  discretion, no ambiguity, no two staff members entering the
  same payment differently.
- **The SACCO's income is protected.** Interest is paid before
  principal.
- **The SACCO's penalty authority is enforced.** A member cannot
  pay down principal while ignoring a late fee.
- **Overpayment is a well-defined state.** It is a credit
  liability, not a distortion of the loan.
- **The pure function is unit-testable.** The hardest part of the
  system is tested without a database.

### Negative

- **A member may disagree with the order.** A member who owes
  penalty and interest and wants to pay down principal will find
  that the SACCO applies the payment elsewhere. The refusal is
  the correct one, but it requires an explanation.
- **The credit balance is a new concept.** It needs its own page
  or its own treatment in the loan statement, or it will be
  invisible to the member.
- **The schedule becomes a projection.** A member looking at the
  schedule sees the past as history and the future as
  consequence. It is not the plan. This is correct but requires
  the UI to explain it.

### Neutral

- **No "snowball" or "avalanche" prioritization.** A SACCO with
  one member holding two loans does not choose which to prepay.
  The member does, and the SACCO applies each repayment to the
  loan the member indicates.

## Alternatives rejected

### A — Principal → interest → penalty

Protects the member's capital first. **Rejected** — the SACCO's
income and its penalty authority would be subordinate to the
member's preference, which is backwards for a lending
institution.

### B — Interest → principal → penalty

A common alternative where penalty is treated as subordinate.
**Rejected** — the SACCO's penalty is a consequence of the
member's behavior, and the SACCO has standing to collect it
first.

### C — Proportional allocation across all three

Split the payment proportionally to what is owed in each tier.
**Rejected** — makes every tier ambiguous ("half-paid
penalty?"), complicates the audit trail, and produces a different
answer for every reading of the balances.

### D — Member chooses the allocation

The member says "apply this to principal" and the SACCO complies.
**Rejected** — a lending institution does not let a borrower
direct how a payment is applied. The order is contractual.

### E — Overpayment is a separate account

Hold overpayments in a member_prepayments table, separate from
the loan. Rejected for Phase 4 — the credit is small and
rare, and one column on loans is proportionate. A future ADR
can split it out if a real tenant needs it.

### F — Negative repayments as reversals

Allow a repayment with a negative amount to reverse a prior one.
**Rejected** — reversals are a distinct operation with their own
audit meaning. Posting a negative repayment muddies the ledger.

## Implementation snapshot

| File | Role |
| --- | --- |
| `app/tenants/loans/services/repayment_service.py` | Post, allocate, update schedule, journal |
| `app/tenants/loans/services/allocation.py` | The pure function allocate |
| `tests/unit/test_loan_allocation.py` | Hand-computed fixtures |
| `tests/integration/test_loan_repayments.py` | Full flow through HTTP and DB |


2050 Member Loan Credits was added to DEFAULT_GL_ACCOUNTS in
Phase 4 Part 1 (migration 0030_backfill_loan_gl), so the GL
chart does not need a further change for this ADR.
1110 Interest Receivable has been in the chart since Phase 3.

## Revisit criteria

- A SACCO requires a different priority order. Follow-up ADR or a
  per-tenant setting. The latter is risky — inconsistent
  accounting across tenants invites comparison and complaint.
- The credit balance proves to be a common case. Split it into
  its own table with its own audit trail.
- A SACCO requires partial-prepayment refusal (the SACCO declines
  prepayments). Out of scope for Phase 4; a follow-up ADR would
  introduce a flag on the product.
- Part 7 adds a 1120 Penalty Receivable account. The penalty GL
  line moves from CR 4020 to CR 1120 in that ADR's update to
  this one.

## References

- `docs/28_phase4_plan.md` section 3, decision 3
- ADR-0025 §D4 — the row lock pattern
- ADR-0029 — the largest-remainder pattern (a sibling in spirit)
- ADR-0031 — the interest accrual that allocation pays against
- ADR-0034 — the penalty accrual that allocation pays first
- ADR-0037 §D8 — the write-off that fixed the accrual basis for interest
- `docs/06_data_model.md` — loan_transactions
