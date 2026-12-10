# ADR-0034: Arrears and Penalties

- **Status:** Accepted (2026-11-05). Implemented in Phase 4 Part 7.
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0031 (loan interest method) — the accrual parallel
  - ADR-0033 (repayment allocation) — penalty is paid first
  - ADR-0035 (loan loss provisioning) — arrears drives the aging
  - `docs/28_phase4_plan.md` section 3, decision 4

---

## Context

A member is supposed to pay on a schedule. They miss a payment.
The SACCO's response has three parts:

1. **Recognition.** The SACCO notes that the loan is behind. This
   is *arrears* — a state, not a fee.
2. **Charge.** The SACCO charges a fee for the lateness. This is
   *penalty* — a monetary consequence.
3. **Escalation.** If the arrears persist, the SACCO may
   reclassify the loan and eventually write it off. That path is
   ADR-0035.

Four questions must be settled:

1. **What is arrears measured in?** Days past due? Number of missed
   installments? Amount overdue?
2. **Is there a grace period?** Zero days, or a few?
3. **How is the penalty computed?** A flat daily fee? A percentage
   of the overdue amount? Compounded?
4. **How often does the penalty accrue?** Daily? Monthly?

### Ugandan SACCO practice

- **Arrears is measured in days past due.** A loan becomes "in
  arrears" the day after a missed payment. There is rarely a
  formal grace period in the by-laws, though a SACCO may choose
  not to charge a penalty for the first day or two.
- **Penalties are charged monthly on the overdue amount.** A
  typical penalty is 2% of the overdue amount per month, or a
  flat fee per day. Percentage is more common.
- **Penalties do not compound.** A penalty charged on a missed
  installment does not itself accrue a penalty. If it did, a
  member who defaults on a 1,000,000 UGX loan would owe millions
  in penalty within a year, which no SACCO can defend.
- **The penalty has a cap.** Some SACCOs cap the penalty at a
  percentage of the principal (e.g. 20%). Others do not.
- **A member in arrears is not "in default."** Default is the
  legal status that precedes write-off. Arrears is the
  operational state that precedes default. A member can be in
  arrears for a week and pay; they are not in default.

The Phase 4 plan says this ADR must be written before Part 7. It
is also the input to ADR-0035's aging buckets.

---

## Decision

### D1 — Arrears is measured in days past due (DPD)

`loans.days_past_due` is an integer, recomputed daily. It is the
number of days since the **oldest unpaid installment's due date**.

- If the oldest unpaid installment was due today or later:
  `DPD = 0`. The loan is current.
- If the oldest unpaid installment was due 45 days ago:
  `DPD = 45`.

DPD is a derived value; it is not authoritative. It is
recomputed on demand from the schedule. A cached column on
`loans` is updated after any operation that could change the
oldest unpaid installment's date.

### D2 — A loan is in arrears when DPD ≥ 1

`loans.status` transitions to `in_arrears` on the first day an
installment is past its due date. It transitions back to `active`
when no installment is past due.

The transition is automatic — the penalty service makes it as a
side effect of computing the new DPD.

### D3 — No grace period by default; configurable

By default, an installment is overdue on the day after its due
date. DPD = 1 the next day.

The product has a `grace_days` parameter (default `0`). A SACCO
that does not charge penalties for a three-day delay sets
`grace_days = 3`.

Grace applies to **penalty accrual only**. Arrears still begins
on day 1 — a loan with `grace_days = 3` and one day overdue is
in arrears but does not accrue a penalty yet.

### D4 — Penalty accrues daily on the overdue amount

The penalty accrual is:
```
daily_penalty = overdue_amount × penalty_rate_monthly / 30
```


where `penalty_rate_monthly` is stored as a monthly percentage
on the product (e.g. `2.000000` for 2%/month).

`overdue_amount` is the sum of:

- Unpaid principal components of installments past due
- Unpaid interest components of installments past due
- Previously accrued but unpaid penalties

Wait — including accrued penalties in the base would compound.
D5 addresses this. The base is principal and interest only.

### D5 — Penalties do not compound

The penalty base is **principal overdue + interest overdue**. It
does **not** include previously accrued penalties.

A member with 100,000 UGX overdue principal and 5,000 UGX overdue
interest and 3,000 UGX accrued penalty accrues tomorrow's penalty
on 105,000 UGX, not 108,000.

This is the single most important rule in this ADR. Without it, a
defaulting member's penalty balance grows exponentially, and the
SACCO has no defensible position in a dispute.

### D6 — Penalty accrual runs daily, posts monthly

Same mechanism as ADR-0024's savings interest and ADR-0031's loan
interest:

- `loans.penalty_accrued_unposted` is a NUMERIC(18, 6)
  accumulator.
- Each day, the day's share is added to the accumulator.
- At month-end, the accumulator is rounded half-up to the cent
  and posted as a `loan_transactions` row of kind
  `penalty_accrual`.

Running the penalty engine is a separate CLI command from the
interest engine: `flask loans penalise`.

Both can run back-to-back in a nightly cron:
`flask loans accrue && flask loans penalise`.

### D7 — A penalty cap is optional and off by default

The product has an optional `penalty_cap_percent` (default
`NULL`). When set, the total accrued penalty on a loan is capped
at `principal × penalty_cap_percent / 100`.

A cap of `20` means the penalty cannot exceed 20% of the
disbursed principal. When the cap is reached, penalty accrual
stops. The existing penalty balance remains.

The cap does not expire when the member pays the penalty down.
It is a lifetime cap on penalty accrual.

### D8 — DPD is updated by every service that changes the schedule

Every service that modifies a loan's schedule — repayment, accrual,
penalty accrual, write-off — recomputes `days_past_due` and
updates the loan's status if the DPD crossed zero in either
direction.

The computation is cheap: one query to find the oldest unpaid
installment, one subtraction.

### D9 — The penalty is written off with the loan, not forgiven

When a loan is written off (ADR-0035 §D7), the accrued penalty
is included in the write-off. The penalty is not "forgiven" as a
distinct operation — the entire outstanding balance including
penalty is removed from `1100 Loans Receivable`.

The distinction matters for reporting: a SACCO that "forgives
penalties" on a performing loan is different from one that
writes off a loan with penalties attached. The former is a
concession to the member; the latter is a balance-sheet event.

A follow-up ADR can introduce "penalty forgiveness" as a
distinct operation if a real tenant requires it.

### D10 — The penalty is calculated once per day

If the penalty engine runs twice on the same day, the second run
is a no-op. `loans.last_penalty_date` tracks the last day the
engine ran. The engine skips a day already covered.

This matches the accrual pattern from ADR-0024 and ADR-0031.

### D11 — DPD is displayed on the loan detail and the arrears report

A SACCO manager needs to know at a glance:

- Which loans are in arrears today.
- How far past due each is (DPD).
- The total overdue amount, by aging bucket.

The loan detail page shows DPD as a badge. The arrears report
lists every loan with `DPD > 0`, sorted by DPD descending, with
columns for DPD, overdue principal, overdue interest, accrued
penalty, and last payment date.

### D12 — An aging summary feeds ADR-0035

The same computation that produces DPD produces the loan's
bucket assignment for provisioning (ADR-0035 §D3). The penalty
service exports a function `aging_bucket(dp_d)` that the
provisioning service uses.

---

## Consequences

### Positive

- **The penalty is bounded.** No compounding means the member's
  obligation cannot grow exponentially. This is defensible to a
  regulator and to the member.
- **Daily accrual, monthly posting** matches the two other
  accrual engines in the codebase. One pattern, three uses.
- **The aging bucket is a shared computation.** Both the penalty
  engine and the provisioning engine use it.
- **DPD is a first-class value.** It is displayed, reported, and
  used as the input to the status transition.

### Negative

- **A penalty engine to write.** It is not free — the daily
  computation, the accumulator, the cap, and the CLI command all
  have to be built.
- **The grace period is per product.** A SACCO that wants a
  global grace period sets it on every product. Minor
  inconvenience.
- **Penalty forgiveness is not supported.** A SACCO that wants
  to forgive penalties must do so outside the platform (via a
  journal entry and a loan adjustment). Follow-up ADR if it
  becomes a real need.

### Neutral

- **No compounding is not negotiable.** This is the rule that
  protects the SACCO in any dispute. Even if a by-law says
  otherwise, the platform will not compound.

---

## Alternatives rejected

### A — Compound penalties

Standard in predatory lending. **Rejected** on ethical and
regulatory grounds. It is a symptom of a business model the
platform does not want to support.

### B — Flat fee per day

Simpler to compute. **Rejected** — a flat fee penalizes a small
loan disproportionately and a large loan negligibly. Percentage
is fairer.

### C — Penalty charged once per missed installment

A single penalty when the installment is missed, not a daily
accrual. **Rejected** — it under-charges a member who is late
for six months and over-charges one who is late for three days.

### D — No penalty at all

Let the SACCO absorb the cost of lateness. **Rejected** — the
penalty is a real feature of the market and a real control. A
SACCO that wants no penalty sets `penalty_rate_monthly = 0` and
gets the same effect.

### E — Grace period enforced by the by-laws, not the platform

**Rejected** — a configurable grace period is a one-line change
and matches how SACCOs actually operate.

### F — Penalty forgiveness as a distinct operation

**Rejected** for Phase 4. A follow-up ADR introduces it if a real
tenant requires.

---

## Implementation snapshot (anticipated)

| File | Role |
|---|---|
| `app/tenants/loans/services/penalty_service.py` | Daily accrual, monthly posting, cap |
| `app/tenants/loans/services/aging.py` | `compute_dpd`, `aging_bucket` |
| `app/tenants/loans/services/loan_service.py` | Status updates on DPD change |
| CLI `flask loans penalise` | Runs the penalty engine for all tenants |
| `tests/unit/test_aging.py` | DPD and bucket assignment |
| `tests/integration/test_loan_penalty.py` | Accrual, cap, non-compounding |

---

## Revisit criteria

- A regulator mandates a specific penalty cap. Adjust the default
  `penalty_cap_percent`.
- A SACCO requires **penalty forgiveness** on a performing loan.
  Follow-up ADR.
- A SACCO requires a **global grace period**. Add a
  `TenantConfig.settings.loan_grace_days` and let the product
  override. One commit.
- The DPD recomputation proves expensive at scale. Cache more
  aggressively; the recomputation is currently on-demand.

---

## References

- `docs/28_phase4_plan.md` section 3, decision 4
- ADR-0024 — savings accrual (the template for the accumulator)
- ADR-0031 — loan interest accrual (the sibling engine)
- ADR-0033 — repayment allocation (penalty is paid first)
- ADR-0035 — provisioning (uses the aging bucket)
- `docs/04_functional_spec_sacco.md` — section 15 (Loans)