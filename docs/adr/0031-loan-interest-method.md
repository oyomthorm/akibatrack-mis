# ADR-0031: Loan Interest Method

- **Status:** Accepted, to be implemented in Phase 4 Parts 4–6
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0024 (savings interest accrual) — the template
  - ADR-0029 (dividend allocation) — the largest-remainder pattern
  - ADR-0033 (repayment allocation) — depends on the schedule shape
  - ADR-0036 (loan status workflow) — uses interest accrual
  - `docs/28_phase4_plan.md` section 3, decision 1

---

## Context

A loan has two components: principal (the amount disbursed) and
interest (the SACCO's charge for lending). The interest method
determines how interest is calculated over the term and how it
appears in the repayment schedule.

Four questions must be settled:

1. **Flat or declining balance?** Flat charges interest on the
   original principal for every installment. Declining balance
   charges interest on the outstanding balance, which falls as
   repayments land.
2. **What rest period?** Monthly is the norm. Weekly and daily exist
   but are rare in a SACCO context.
3. **How is the rate stated?** Monthly or annually? Ugandan SACCOs
   almost always quote monthly ("2% per month").
4. **How is rounding handled?** The schedule must close to zero
   exactly, or the loan will never fully amortize.

### Ugandan SACCO practice

- **Flat interest is still common** in smaller SACCOs, because it
  is easier to explain. A member taking 1,000,000 UGX for 12
  months at "2% per month flat" knows exactly what they owe:
  principal 1,000,000 + interest 240,000 = 1,240,000, paid in
  twelve installments of 103,333.33.
- **Declining balance is the modern norm** in regulated SACCOs and
  in products that compete with bank loans. It is cheaper for the
  member and reflects the actual cost of capital.
- **Rates are quoted monthly.** "2% per month" = 24% APR nominal.
  A member who hears "24% per year" typically assumes simple
  annual interest, which is not the same thing.
- **The rate is a product parameter.** Different products have
  different rates: emergency loans at 5%/month, development loans
  at 1.5%/month, education loans at 1%/month.
- **The rate is a live value** on the product. Changing the product
  rate does not affect existing loans, which snapshot the rate at
  disbursement.

The exit criterion for Phase 4 names this concern directly:

> **Amortization schedule closes to zero across the full term.**

The sum of principal components over all installments must equal
the disbursed amount exactly, and the final installment's closing
balance must be exactly zero.

---

## Decision

### D1 — Two methods supported: flat and declining balance

The product's `interest_method` column is one of:

- `flat` — interest is `principal × rate × term_months`, split
  evenly across the term.
- `declining_balance` — interest for each period is
  `outstanding_balance × rate`, with the installment amount
  computed by the standard amortization formula (below).

The default for a new product is `declining_balance`. A SACCO
that wants flat interest selects it deliberately.

### D2 — Rates are monthly, stored as a percentage

`loan_products.interest_rate` holds a monthly rate as a percentage:
`2.000000` means 2% per month.

Display converts to the SACCO's customary language ("2% per
month"). Reports may also show the nominal annual rate
(`monthly_rate × 12`), labelled as such. The stored value is always
monthly.

Storage precision is `NUMERIC(18, 6)` — six decimal places.
A rate of 1.75% is stored as `1.750000`; a rate of 1.3333% is
stored as `1.333300`.

### D3 — Rest period is monthly

> **Amended 2026-10-18 (Phase 4 Part 3 close).** This section says
> "monthly only", but the schema (migration `0029_loan_products`
> `schedule_frequency IN ('daily','weekly','monthly','bullet')`),
> the seed data (`AGRI` product uses `bullet`), and
> `docs/28_phase4_plan.md` §7.4 (both-editions note) all mandate
> four frequencies. See `docs/23_handoff.md` §8 for the follow-up.
> Pending amendment of this section to match the schema; until then
> `schedule_service.generate()` must honour all four.

### D4 — The declining-balance installment formula

For a loan with:

- principal `P`
- monthly rate `r` (as a fraction, e.g. `0.02` for 2%)
- term in months `n`

the fixed monthly installment `A` is:
```
A = P × r × (1 + r)^n / ((1 + r)^n − 1)
```

When `r = 0` (a zero-rate loan, rare but legal for emergency
loans):

Each period's interest is `outstanding × r`. The principal
component is `A − interest`. The outstanding balance for the next
period is `outstanding − principal_component`.

The last period's principal component is adjusted so the closing
balance is exactly zero (see D5).

### D5 — Rounding uses the largest-remainder method

The exact installment `A` is a Decimal computed to full precision.
When converted to whole cents, the sum of the twelve rounded
principal components does not necessarily equal `P`. It is usually
off by one or two cents.

The rule:

1. Compute each period's exact interest and principal components.
2. Round each to whole cents, flooring for principal.
3. Compute the residual: `P − Σ(floored principal)`.
4. Distribute the residual cents by the fractional remainder of
   each principal component (largest-remainder, same as ADR-0029
   §D4).
5. The last period's principal is adjusted so the closing balance
   is exactly zero.

By construction, the sum of the principal components equals `P`
exactly. The sum of interest components is the total interest,
also exact to the cent.

This is the same method ADR-0029 established for the dividend
allocation. The invariant is the same: a fractional cent must land
somewhere deterministic, never vanish into a suspense account.

### D6 — The loan snapshots its rate and method at disbursement

At disbursement, `loans.interest_rate` is copied from the product
and `loans.interest_method` is copied from the product. Subsequent
edits to the product do not affect existing loans.

The snapshot exists for the same reason `share_products.par_value`
is immutable (ADR-0026 module docstring): a member's contract is
what they agreed to, not what the product catalogue says today.

The schedule is generated from the snapshot. The snapshot is
written once and never edited. A correction is a reversal and a
new loan.

### D7 — Interest accrues daily, posts monthly

Interest accrues on the outstanding principal using the average
daily balance method from ADR-0024. The mechanism is identical:

- `loans.interest_accrued_unposted` is a NUMERIC(18, 6)
  accumulator.
- Each day, the day's share of the month's interest is added to
  the accumulator.
- At month-end, the accumulator is rounded half-up to the cent
  and posted as a `loan_transactions` row of kind
  `interest_accrual`.

For a declining-balance loan, the balance used for daily accrual
is the principal outstanding. For a flat loan, it is the original
principal until maturity.

The accrual engine runs whether or not a scheduled repayment has
landed. If the member is ahead on payments, interest still accrues
on the outstanding balance, which is smaller — the member benefits
from prepayment.

### D8 — Scheduled interest and accrued interest are reconciled at repayment

The schedule declares what interest is *due* each month. The
accrual engine declares what interest has *actually accrued*. In
normal operation, they match to the cent — the schedule was
generated with the same rate and formula.

They can diverge if:

- The member prepays (paying down principal early means less
  interest accrues than the schedule anticipated).
- A repayment is late (the outstanding balance stays higher
  longer, so more interest accrues).

At repayment time, the allocation uses the **accrued** interest
(ADR-0033 §D3), not the scheduled interest. The scheduled interest
is a reference, not a constraint. Any difference between scheduled
and accrued is captured in the transaction's allocated amounts.

### D9 — A rate of zero is legal

A product with `interest_rate = 0` generates an interest-free
schedule. The monthly installment is `P / n`; the interest
component of every row is zero.

Zero-rate loans are rare but real: emergency staff advances,
pilot loans, and (in some SACCOs) a member's first loan.

### D10 — Rate changes do not apply to existing loans

A product's rate is edited by `product_service.update_rate()`. The
change takes effect on the next loan disbursed from that product.
Existing loans are unaffected — their snapshot governs.

This is the same policy as ADR-0024 §D4 for savings rates.

---

## Consequences

### Positive

- **Two methods cover the SACCO market.** A SACCO that quotes
  flat interest can offer flat loans; one that competes on cost
  can offer declining balance.
- **Closing to zero is guaranteed.** The largest-remainder rule
  makes the schedule invariant a mathematical fact, not a hope.
- **Prepayment is fair.** Declining balance means a member who
  pays early owes less. Flat interest would punish them, so
  declining is the default.
- **The rate snapshot is immutable.** A rate change cannot
  retroactively alter a member's contract.
- **The accrual engine is borrowed from Phase 3.** Same shape as
  ADR-0024, same tests, same micro-cent accumulator pattern.

### Negative

- **Two methods are twice the test surface.** Every schedule test
  runs twice. Worth it for coverage of the actual market.
- **Flat interest is more expensive for the member** and looks
  worse in side-by-side comparisons. A SACCO that offers both will
  find that members prefer declining, which reduces the SACCO's
  interest income. That is the SACCO's problem to manage, not the
  platform's.
- **Daily accrual on a flat loan uses the original principal**,
  which means a member who prepays does not benefit from it. A
  member who reads the loan agreement carefully may push back.
  Mitigation: flat loans should be short-term (six months or
  less) where prepayment is less impactful.

### Neutral

- **Prepayment is not penalized.** A member who repays early
  simply owes less interest. There is no prepayment fee.
- **Rest period is monthly.** A SACCO that wants weekly does not
  exist yet, and the ADR leaves the door open via a follow-up.

---

## Alternatives rejected

### A — Flat interest only

Simpler and matches small-SACCO practice. **Rejected** because
declining balance is what regulated SACCOs and bank-adjacent
products use, and a platform that offers only flat interest is a
platform that cannot host the more sophisticated members. Two
methods, one default.

### B — Declining balance only

Cleaner, but flat is still how many SACCOs talk to their members.
A SACCO that has been quoting "2% per month flat" for ten years
cannot migrate overnight. Supporting flat lets them come aboard
without a wholesale change to their product line.

**Rejected** as the sole method. It remains the default.

### C — Daily rest period

More accurate, more confusing to explain, and slower to compute.
No SACCO in the target market uses daily rest. **Rejected.**

### D — Store the annual rate, display the monthly

Storing the annual rate (`24.000000` for 2%/month) is more common
in banking software. Ugandan SACCOs do not think in annual rates.

**Rejected.** Store monthly, display monthly, allow annual in
reports with an explicit label.

### E — Round each installment half-up, post the residual to an
interest adjustment account

Considered and rejected. It creates an account that belongs
neither to the member nor to the SACCO, and the account balance
drifts. The largest-remainder method from ADR-0029 solves the
problem without a suspense account.

### F — Disallow zero-rate loans

A rate of zero is degenerate in some loan engines. **Rejected.**
Zero-rate loans exist and should be supported without a
workaround.

---

## Implementation snapshot (anticipated)

Files to be delivered in Phase 4:

| File | Role |
|---|---|
| `app/tenants/loans/services/schedule_service.py` | Schedule generation, both methods |
| `app/tenants/loans/services/interest_service.py` | Daily accrual, monthly posting |
| `app/tenants/loans/models.py` | `Loan`, `LoanSchedule`, `LoanTransaction` |
| `tests/unit/test_schedule_service.py` | Both methods, hand-computed |
| `tests/integration/test_loan_accrual.py` | Accrual, posting, reconciliation with scheduled |

---

## Revisit criteria

- A SACCO requires **weekly or bi-weekly rest**. Follow-up ADR.
- A regulator mandates a specific amortization method. Adjust the
  default; both remain available.
- The flat-vs-declining default proves contentious in user testing.
  Switch the default; no code change needed beyond the seed.
- A SACCO requires **interest-only periods** at the start of a
  loan (a "moratorium"). Follow-up ADR — this is a real feature
  but not one Phase 4 needs.

---

## References

- `docs/28_phase4_plan.md` section 3, decision 1
- ADR-0024 — savings interest accrual (the template)
- ADR-0029 §D4 — the largest-remainder method
- ADR-0033 — repayment allocation (depends on this)
- `docs/06_data_model.md` — `loan_products`, `loan_schedule`
- `docs/04_functional_spec_sacco.md` — section 15 (Loans)