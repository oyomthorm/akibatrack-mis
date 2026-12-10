# ADR-0037: Loan GL Posting Map

- **Status:** Accepted, implemented across Phase 4 Parts 4–8
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the rule
  - ADR-0031 through ADR-0036 — the movements this ADR posts
  - `docs/28_phase4_plan.md` section 3, decision 7

---

## Context

Every money movement posts a balanced journal entry. The
governing rule is ADR-0028: the posting happens inline, in the
same transaction as the member-visible change. If the journal
write fails, the movement rolls back.

This ADR names the codes for every loan movement. It is the
companion to `docs/24_phase3_closure.md` §4, which specifies the
codes for savings, shares, cash, and dividends.

The chart gains three accounts in Phase 4 (all added in Part 1
by migration `0030_backfill_loan_gl`):

| Code | Name | Type | Purpose |
|---|---|---|---|
| `1090` | Allowance for Loan Losses | asset (contra) | Provisioning allowance |
| `2050` | Member Loan Credits | liability | Overpayment credit balance (ADR-0033 §D5) |
| `5060` | Loan Recoveries | income | Recovery on a written-off loan |

And two more that Phase 3's chart already includes but that Phase
4 uses in a new way:

| Code | Name | Type | Loan use |
|---|---|---|---|
| `1100` | Loans Receivable | asset | Principal outstanding |
| `1110` | Interest Receivable | asset | Accrued but unpaid interest and penalty |

One question must be settled: **does the platform post accruals
(interest earned but not yet paid) to the GL, or only cash
movements?**

### Ugandan SACCO practice

- **Accrual accounting.** A SACCO's accounts show interest income
  when it is earned, not when it is received. This is required by
  the regulator for SACCOs above a size threshold and is the
  recommended practice for all.
- **Cash-basis accounting** is common in very small SACCOs.
  Interest is recognized when received.
- **The platform supports accrual.** Same choice as ADR-0024 for
  savings interest: interest accrues daily, posts monthly. A loan
  that is accruing interest has a growing `1110 Interest
  Receivable` balance and a growing `4000 Interest Income` balance
  even before the member pays.

The Phase 4 plan does not require the platform to support
cash-basis accounting. Accrual is the answer.

---

## Decision

### D1 — Every loan movement posts a journal entry inline

Same rule as ADR-0028 §D3. The service that creates the movement
calls `GLService.post()` in the same transaction. No nightly
batch, no eventual consistency, no drift window.

### D2 — Disbursement

A loan is disbursed to the member. Cash leaves the SACCO.

DR 1100 Loans Receivable (principal)
CR 1000 Cash on Hand (principal)
text


`source_kind = "loans.disbursement"`
`source_id = loan_transactions.id`
`posting_date = loan.disbursed_at.date()`

### D3 — Interest accrual (monthly posting)

Interest accrues daily on the outstanding principal. At month
end, the accumulated interest is posted.

DR 1110 Interest Receivable (interest accrued)
CR 4000 Interest Income — Loans (interest accrued)
text


`source_kind = "loans.interest"`
`source_id = loan_transactions.id` (the `interest_accrual` row)
`posting_date = the posting date`

The `1110 Interest Receivable` account grows as interest accrues
and shrinks as it is paid.

### D4 — Penalty accrual (monthly posting)

Penalty accrues daily on the overdue amount. At month end, the
accumulated penalty is posted.

DR 1110 Interest Receivable (penalty accrued)
CR 4020 Penalty Income (penalty accrued)
text


`source_kind = "loans.penalty"`
`source_id = loan_transactions.id`
`posting_date = the posting date`

**Note on the shared account.** `1110 Interest Receivable` holds
both accrued interest and accrued penalty. This is a deliberate
choice: both are amounts the member owes that are not yet paid,
and they are both receivable from the same member. If a SACCO
wants to distinguish them on the balance sheet, a follow-up ADR
introduces `1120 Penalty Receivable`.

### D5 — Repayment

A repayment is allocated (ADR-0033) across penalty, interest, and
principal. The posting has one entry with up to four lines.

DR 1000 Cash on Hand (amount received)
CR 1110 Interest Receivable (allocated to penalty + interest)
CR 1100 Loans Receivable (allocated to principal)
CR 2050 Member Loan Credits (only if the repayment overpays)
text


The allocation determines which CR lines are non-zero:

- `allocated_to_penalty + allocated_to_interest` → CR to `1110`.
- `allocated_to_principal` → CR to `1100`.
- Any excess → CR to `2050`.

`source_kind = "loans.repayment"`
`source_id = loan_transactions.id`
`posting_date = the posting date`

### D6 — Loan credit withdrawal

A member with a credit balance (`loans.balance_credit > 0`) can
withdraw it, or apply it to a savings account. The credit is a
liability of the SACCO.

**Withdrawal to cash:**

DR 2050 Member Loan Credits (amount withdrawn)
CR 1000 Cash on Hand (amount withdrawn)
text


`source_kind = "loans.credit_withdrawal"`

**Transfer to savings:**

DR 2050 Member Loan Credits (amount transferred)
CR 2000 Member Savings (amount transferred)
text


`source_kind = "loans.credit_transfer"`

Both operations are reserved for a follow-up part if the SACCO's
operations warrant it. Phase 4 posts the credit; withdrawal is
optional.

### D7 — Provisioning (monthly run)

The provision run posts the delta between the required allowance
and the current balance.

**Increase:**

DR 5030 Loan Loss Provision (delta)
CR 1090 Allowance for Loan Losses (delta)
text


**Decrease (reversal):**

DR 1090 Allowance for Loan Losses (delta)
CR 5030 Loan Loss Provision (delta)
text


`source_kind = "loans.provision"`
`source_id = loan_provisions.id`
`posting_date = the run date`

No entry is posted when the delta is zero.

### D8 — Write-off

The write-off has two entries, per ADR-0035 §D7, posted in the
same transaction.

**Principal portion:**

DR 1090 Allowance for Loan Losses (principal outstanding)
CR 1100 Loans Receivable (principal outstanding)
text


**Interest and penalty portion:**

DR 5040 Bad Debt Write-Off (interest + penalty outstanding)
CR 1110 Interest Receivable (interest + penalty outstanding)
text


Both entries carry the same write-off `source_kind`:

`source_kind = "loans.writeoff"`
`source_id = loan_transactions.id` (the `writeoff` row)
`posting_date = the write-off date`

### D9 — Recovery on a written-off loan

A recovery is income, not a repayment. It posts to a distinct
account.

DR 1000 Cash on Hand (amount received)
CR 5060 Loan Recoveries (amount received)
text


`5060 Loan Recoveries` is an income account. It joins the
existing income accounts (`4000 Interest Income`, `4010 Fees &
Charges`, `4020 Penalty Income`, `4030 Cash Over`).

`source_kind = "loans.recovery"`
`source_id = loan_transactions.id` (the original write-off that
is being partly recovered) — or a distinct id if recoveries get
their own table.

**Note:** the recovery account is added to `DEFAULT_GL_ACCOUNTS`
in `app/core/tenancy/provisioning.py`, and migration
`0030_backfill_loan_gl` backfills it for pre-Phase-4 tenants. Both
landed in Phase 4 Part 1.

### D10 — Account summary

After this ADR, the loan-related GL chart includes:

| Code | Name | Type |
|---|---|---|
| `1090` | Allowance for Loan Losses | asset (contra) |
| `1100` | Loans Receivable | asset |
| `1110` | Interest Receivable | asset |
| `2050` | Member Loan Credits | liability |
| `4000` | Interest Income — Loans | income |
| `4010` | Fees & Charges | income |
| `4020` | Penalty Income | income |
| `5030` | Loan Loss Provision | expense |
| `5040` | Bad Debt Write-Off | expense |
| `5060` | Loan Recoveries | income |

Three new accounts (`1090`, `2050`, `5060`) are added to
`DEFAULT_GL_ACCOUNTS` in Phase 4 Part 1 by migration
`0030_backfill_loan_gl`. The `1090` is the provisioning allowance;
`2050` is the overpayment credit liability; `5060` is the recovery
income account.

The chart count moves from 23 (Phase 3 close, after Phase 4
pre-work added `1050` and `5051`) to 26.

### D11 — Source kind values

Every loan journal entry has a `source_kind` and `source_id`. The
complete set:

| `source_kind` | `source_id` | Trigger |
|---|---|---|
| `loans.disbursement` | `loan_transactions.id` | Disbursement |
| `loans.interest` | `loan_transactions.id` | Monthly interest posting |
| `loans.penalty` | `loan_transactions.id` | Monthly penalty posting |
| `loans.repayment` | `loan_transactions.id` | A repayment |
| `loans.credit_withdrawal` | `loan_transactions.id` | Credit withdrawn to cash |
| `loans.credit_transfer` | `loan_transactions.id` | Credit transferred to savings |
| `loans.provision` | `loan_provisions.id` | Monthly provision run |
| `loans.writeoff` | `loan_transactions.id` | Write-off |
| `loans.recovery` | `loan_transactions.id` | Recovery on a written-off loan |

`GLService.post()` validates the `source_kind` is known. A typo
raises, rather than creating an orphan entry.

### D12 — The trial balance still balances

Every entry above is balanced by construction:

| Entry | DR total | CR total |
|---|---|---|
| Disbursement | principal | principal |
| Interest accrual | interest | interest |
| Penalty accrual | penalty | penalty |
| Repayment | amount received | penalty + interest + principal + credit |
| Credit withdrawal | credit | credit |
| Provision increase | delta | delta |
| Provision decrease | delta | delta |
| Write-off | principal + (interest + penalty) | same |
| Recovery | amount received | amount received |

The exit criterion "trial balance balances after every loan
operation" is verified by
`test_balanced_after_every_loan_operation` in
`tests/integration/test_loan_lifecycle.py`, the loan analogue of
Phase 3's `test_balanced_after_every_operation`.

---

## Consequences

### Positive

- **One ADR names every code.** A developer implementing Part 6
  does not have to guess what account to use.
- **The mapping is verifiable.** Every entry is a two- or
  four-line block; the totals are visibly equal.
- **Three new accounts, three new concepts.** `1090` (allowance),
  `2050` (credit liability), and `5060` (recovery income) are the
  only novel accounts the loan module introduces. Everything else
  reuses Phase 3 accounts.
- **Source kinds are validated.** A typo in `GLService.post()`
  is caught immediately.

### Negative

- **`1110 Interest Receivable` holds two concepts.** Interest and
  penalty share the account. A SACCO that wants them separate on
  the balance sheet needs the follow-up ADR.
- **The recovery `source_id` is ambiguous.** Pointing at the
  write-off's transaction id is workable but a dedicated table is
  cleaner if recoveries become common.

### Neutral

- **Accrual accounting is assumed.** A SACCO that wants cash-basis
  is not supported.

---

## Alternatives rejected

### A — Cash-basis accounting

Recognize interest and penalty only when received. **Rejected** —
UMRA expects accrual for most SACCOs, and the platform's savings
module already uses accrual.

### B — Separate accounts for interest and penalty receivable

Introduce `1120 Penalty Receivable`. **Considered.** A follow-up
ADR can split them if a real tenant requires. For Phase 4, one
account is simpler.

### C — No credit balance account

Overpayments are returned immediately (posted as cash out and
cash in). **Rejected** — an immediate refund is not what a
SACCO's operations do. The credit sits on the loan until the
member draws it.

### D — Write-off charged to expense

Skip the allowance, charge the loss directly to `5030` or
`5040`. **Rejected** — the whole point of provisioning is to
have an allowance that absorbs the loss.

### E — Recovery credits the allowance

A recovery reduces the accumulated allowance instead of being
income. **Rejected** — the allowance is a contra-asset built by
the provision run. A recovery is a distinct income event.

### F — Provision posted to a distinct journal per loan

Each loan's provision is its own entry. **Rejected** — the
provision run posts a single delta entry for the entire portfolio,
not one entry per loan. The per-loan computation is captured in
`loan_provisions`; the GL entry is aggregate. This matches how
the dividend declaration is one aggregate entry
(ADR-0029 §D6).

---

## Implementation snapshot

| File | Role | Status |
|---|---|---|
| `app/core/tenancy/provisioning.py` | `DEFAULT_GL_ACCOUNTS` gains `1090`, `2050`, `5060` | Part 1 |
| Migration `0029_loan_products` | The three tables the loan module owns | Part 1 |
| Migration `0030_backfill_loan_gl` | Backfills the three accounts for pre-Phase-4 tenants | Part 1 |
| Each loan service | Calls `GLService.post()` with the mapped codes | Parts 4–8 |
| `tests/integration/test_loan_lifecycle.py` | Disbursement and repayment post balanced journals | Part 4 |
| `tests/integration/test_loan_lifecycle.py::test_balanced_after_every_loan_operation` | The exit criterion: balance after every money movement | Part 4 |

---

## Revisit criteria

- A SACCO requires **cash-basis accounting**. Follow-up ADR — the
  change is deep (accrual engines stop posting).
- A SACCO requires **separate interest and penalty receivables**.
  One-line migration; the service calls change.
- Recoveries become common. Introduce a `loan_recoveries` table
  with its own `source_id`.
- A regulator mandates a specific chart of accounts. The mapping
  is code; changing it is a search-and-replace.

---

## References

- `docs/28_phase4_plan.md` section 3, decision 7
- ADR-0028 — GL posting timing and schema placement (the rule)
- ADR-0031 — interest accrual
- ADR-0033 — repayment allocation
- ADR-0034 — penalty accrual
- ADR-0035 — provisioning and write-off
- ADR-0036 — status transitions
- `docs/24_phase3_closure.md` §4 — the savings/shares/cash/dividend map
- `docs/06_data_model.md` — `journal_entries`, `journal_lines`