# ADR-0035: Loan Loss Provisioning

- **Status:** Accepted (2026-11-05). Implemented in Phase 4 Part 8.
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0034 (arrears and penalties) — the DPD that drives aging
  - ADR-0037 (GL posting map) — the codes provisioning uses
  - `docs/28_phase4_plan.md` section 3, decision 5

---

## Context

Not every loan is repaid. Some members default. A SACCO's
accounts have to reflect that possibility *before* the default
actually happens. The mechanism is *provisioning*: setting aside
a portion of the loan's value as an allowance against the
possibility of loss.

Four questions must be settled:

1. **How are loans grouped?** Aging buckets, or risk ratings, or
   a per-loan judgement?
2. **What rate applies to each bucket?** A regulator might
   specify; if not, what does the SACCO's own experience
   suggest?
3. **When is the provision posted?** Monthly? Quarterly? On
   demand?
4. **What happens when a loan is written off?** The provision is
   used to absorb the loss, or the loss is charged directly to
   expense?

### Ugandan SACCO practice

- **Aging buckets** are the standard. UMRA publishes a
  classification:
  - 1–30 days past due: *Performing*, 1%
  - 31–90 days: *Watch*, 5%
  - 91–180 days: *Substandard*, 25%
  - 181–365 days: *Doubtful*, 50%
  - 365+ days: *Loss*, 100%

  The rates are indicative, not mandatory. SACCOs adjust.

- **Provisions are posted monthly**, alongside the interest
  posting. The provision account (`5030 Loan Loss Provision`) is
  an expense; the allowance account (`1090 Allowance for Loan
  Losses`) is a contra-asset.

- **The allowance is cumulative.** Each month, the SACCO
  recomputes the required allowance and posts the difference
  between the new requirement and the old allowance. If the new
  requirement is lower, the difference is a reversal — a credit
  to expense.

- **Write-off uses the allowance.** When a loan is written off,
  the SACCO removes the loan from `1100 Loans Receivable` and
  reduces the allowance by the same amount:
  `DR 1090 / CR 1100`. The allowance absorbs the loss.

- **Write-off does not stop collection.** A written-off loan is
  off the books but the SACCO may still pursue the member. A
  recovery, if any, is a distinct event.

The Phase 4 exit criterion "trial balance balances after every
loan operation" applies to provisioning too: the entries have to
balance.

---

## Decision

### D1 — Provisions are computed from aging buckets

Each loan is assigned to exactly one bucket based on its
`days_past_due` (ADR-0034 §D1). The bucket determines the
provision rate.

Buckets and default rates:

| Bucket | DPD range | Rate | Name |
|---|---|---|---|
| 1 | 0–30 | 1% | Performing |
| 2 | 31–90 | 5% | Watch |
| 3 | 91–180 | 25% | Substandard |
| 4 | 181–365 | 50% | Doubtful |
| 5 | 365+ | 100% | Loss |

Rates are tenant-configurable. The defaults are UMRA-typical.

### D2 — The provision base is the outstanding principal

For a loan in bucket `b` with outstanding principal `P`:

```
provision = P × rate(b)
```

Interest and penalty are **not** included in the provision base.
A SACCO's expected loss is on principal; interest and penalty are
income that has not been recognized. Including them would
overstate the allowance.

### D3 — Bucket assignment uses the DPD at the end of the period

The provision run operates on a specific date — the last day of
the month by default. A loan's DPD is computed as of that date.
The bucket assignment is from that DPD.

A loan that had DPD 29 on the 30th and DPD 30 on the 31st falls in
bucket 1 if the run date is the 30th, bucket 2 if the 31st. The
run date is explicit.

### D4 — The provision is posted monthly

The `flask loans provision` command runs at month-end, after the
interest and penalty postings.

The command:

1. Computes the required allowance as of the run date.
2. Reads the current allowance balance (`1090`).
3. Posts the difference:
   - If required > current: `DR 5030 Loan Loss Provision / CR 1090
     Allowance for Loan Losses`.
   - If required < current: `DR 1090 / CR 5030` — a reversal.

The provision expense account is only ever debited or credited by
the delta, never by the full amount. This matches the monthly
interest posting pattern.

### D5 — The allowance is cumulative

`1090 Allowance for Loan Losses` accumulates the provision expense
minus reversals. It is a contra-asset account — the "negative
asset" side of the balance sheet.

The loan portfolio's net carrying value is
`1100 Loans Receivable − 1090 Allowance`. This is what a SACCO's
balance sheet reports.

### D6 — Reversals happen when loans cure

When a loan transitions from `in_arrears` to `active` (the member
catches up), its bucket may drop. The next monthly run recomputes
the allowance and posts the appropriate reversal.

A loan that was in bucket 3 (25%) and moves to bucket 2 (5%)
releases 20% of its principal back from the allowance to the
income statement (as a credit to `5030 Loan Loss Provision`, which
is a contra-expense — the net effect is higher net income for the
period).

### D7 — Write-off uses the allowance for principal, expense for interest and penalty

When a loan is written off, the entry has two parts:

1. **Principal** — `DR 1090 Allowance / CR 1100 Loans Receivable`
   for the outstanding principal. The allowance was built for
   exactly this.
2. **Interest and penalty** — `DR 5040 Bad Debt Write-Off / CR
   <receivables>` for the outstanding interest and penalty. These
   were never provisioned for; they are charged directly to
   expense.

The exact receivable accounts are specified in ADR-0037.

The rationale for splitting the two: the allowance was provisioned
on principal only (D2). Using it to cover interest and penalty
would under-provision and produce an allowance that drifts from
what was built. The interest and penalty write-off is a distinct,
smaller event.

The loan's status becomes `written_off`. It is not deleted — a
written-off loan remains on the books for reporting, but its
outstanding balances are zero.

### D8 — A recovery on a written-off loan is a distinct event

If a member pays on a written-off loan (rare but possible), the
payment is a *recovery*, not a repayment. It is recorded as a
distinct transaction:

```
DR 1000 Cash on Hand
CR 5050 Loan Recoveries (a new income account)
```

The recovery does not reopen the loan. It is income in the period
it is received.

A `loan_recoveries` table is not introduced for Phase 4 — the
recovery posts a GL entry and a note on the written-off loan. If
recoveries become common, a follow-up ADR introduces the table.

### D9 — The provision run is a CLI command, not a per-request operation

`flask loans provision --as-of YYYY-MM-DD` runs the provision for
all tenants (or a specific tenant with `--tenant`).

Not a route. Provisioning is a scheduled batch job, like interest
posting and penalty accrual. A SACCO's accountant does not click a
button to provision; the job runs on the last day of the month.

### D10 — The aging report is a route

The *report* is a route: `/loans/reports/aging` shows the current
aging distribution and the required allowance as of today.

The report does not post anything. It is read-only. A manager can
look at it any time without affecting the books.

### D11 — The provision rate is a tenant setting

`TenantConfig.settings.loan_provision_rates` is a dict:

```python
{
    "1": "0.01",   # bucket 1 → 1%
    "2": "0.05",
    "3": "0.25",
    "4": "0.50",
    "5": "1.00",
}
```

When absent, the defaults from D1 apply.

A SACCO that publishes its own rates (per its by-laws) overrides
the default. A regulator that mandates different rates updates the
default in code.

### D12 — The provisioning run is idempotent within a period

Running `flask loans provision --as-of 2026-10-31` twice produces
the same result. The second run computes the same required
allowance, sees the same current balance, and posts a zero-delta
entry (which the service does not create).

A distinct `loan_provisions` row is created only when the delta
is non-zero. The table records the run date, the required
allowance, the previous allowance, and the delta.
---

## Consequences

### Positive

- The books reflect expected loss. A SACCO's balance sheet shows the net carrying value of its loan portfolio, not the gross.

- The rates are configurable. A regulator's change or a SACCO's own experience is a tenant setting, not a code change.

- The write-off uses the allowance. Accounting is clean: the allowance that was built up over the loan's life is the allowance that absorbs the loss.

- The aging report is a route. Managers see the portfolio's risk profile without waiting for a month-end.

- The run is idempotent. A failed run can be retried without double-posting.

### Negative

- A month-end job to maintain. One more scheduled task. Same pattern as the other two accrual engines, so operational cost is marginal.

- The 100% bucket is aggressive. A loan at DPD 400 is fully provisioned. If it later cures, the reversal is a large credit to income in one period. This is normal but can surprise a manager looking at monthly income.

- Recoveries are income, not reductions. A recovery does not reduce the allowance; it credits a separate income account. This is correct accounting but may confuse a manager comparing the allowance to "what we got back."

### Neutral

- The provision rate for each bucket is a policy choice. The platform defaults to UMRA-typical; a SACCO changes them.

---

## Alternatives rejected

### A — Per-loan judgement

An accountant judges each loan's provision. Rejected — not
scalable, not auditable, and not what SACCOs do.

### B — Flat provision rate on all loans

One rate for everything. Rejected — ignores the entire concept
of aging. A performing loan and a 400-DPD loan are not the same
risk.

### C — No provisioning

Let the write-off be the first recognition of loss. Rejected
for regulatory reasons. UMRA expects provisioning.

### D — Provision quarterly

Less frequently. Rejected — monthly is the norm and the
pattern the codebase already uses for interest.

### E — Use the allowance to write off interest and penalty

Simpler. Rejected because the allowance was provisioned on
principal only. Using it for interest and penalty would
under-provision and produce an allowance that drifts from what
was built.

### F — Recoveries reduce the allowance

A recovery credits 1090 instead of a separate income account.
Rejected — a recovery is income, not a reduction of a prior
provision. The two are distinct events.

### G — Provision as a route

A manager clicks "run provision." Rejected — it is a batch
job. A route invites both double-runs and skips.

---

## Implementation snapshot (anticipated)

| File | Role |
|---|---|
| app/tenants/loans/services/provision_service.py | Compute and post the allowance delta |
| app/tenants/loans/services/aging.py | bucket_for(dpd), rate lookup |
| app/tenants/loans/models.py | LoanProvision table |
| CLI flask loans provision | Run the provisioning |
| Route /loans/reports/aging | Read-only aging report |
| Migration 0030_backfill_loan_gl.py | Adds 1090 Allowance for Loan Losses |
| tests/unit/test_provision_math.py | Bucket × rate |
| tests/integration/test_loan_provision.py | Month-end run, reversal, write-off |

---

## Revisit criteria

- UMRA publishes mandatory rates. Update the defaults in code.

- A SACCO requires per-product rates (e.g. a secured product provisioned at lower rates than unsecured). Follow-up ADR.

- Recoveries become common. Introduce a loan_recoveries table.

- The monthly run proves too infrequent or too often. Adjust the CLI or add a scheduled task.

---

## References

- docs/28_phase4_plan.md section 3, decision 5

- ADR-0034 — the DPD that drives bucket assignment

- ADR-0037 — the GL posting map (this ADR defers codes to it)

- docs/04_functional_spec_sacco.md — section 15 (Loans)

- UMRA classification guidance (external)
