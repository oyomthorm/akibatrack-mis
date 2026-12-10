# ADR-0024: Savings Interest Accrual Algorithm

- **Status:** Accepted, implemented in Phase 3 Part 4
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0028 (GL posting timing and schema placement) — this ADR
    defines the algorithm; ADR-0028 defines when and how the
    resulting interest posts to the general ledger
  - `docs/26_phase3_plan.md` section 3 decision 1
  - `docs/21_development_phases.md` — Phase 3 exit criterion 1

---

## Context

Every SACCO pays interest on member savings. The rate is usually
modest — 3% to 8% per annum in Uganda — but the arithmetic must be
exact. Members check their passbooks; a member who deposits on the
15th and withdraws on the 20th expects to have earned interest on
the days their money was in the account, not on the days it was
not.

Three algorithmic shapes are in common use:

- **Flat rate on closing balance.** At month-end, compute
  `closing_balance × rate / 12`. Simple. Ignores mid-month
  deposits and withdrawals entirely. A member who deposits 10
  million on the 30th earns a full month of interest on it.
  Nobody with a calculator would accept this.

- **Average daily balance.** For each day of the month, record the
  account's balance. Sum over all days. Divide by the number of
  days the account was open. Multiply by the monthly rate. This is
  the standard method for savings accounts worldwide. It handles
  mid-month activity correctly.

- **Tiered.** Different rates apply to different balance bands.
  E.g., 4% on the first 500,000 UGX, 5% on the next 500,000. Rarer
  in small SACCOs, more common in larger institutions.

Phase 3 must pick one. The exit criterion is unambiguous:

> **Interest accrual exact to the cent across month boundaries.**

That criterion rules out the flat method. It is a strong hint
towards average daily balance. But "average daily balance" itself
has five sub-decisions that must be settled:

1. **Day count convention.** Actual days in the month (28, 29, 30,
   31), or a notional 30-day month?
2. **Year basis.** 365 days, 366 in leap years, or a notional 360?
3. **Rate changes.** A SACCO changes its savings rate. Which rate
   applies to which days?
4. **First partial month.** A member opens an account on the 15th.
   Do they earn interest on 17 days, or on 31?
5. **Rounding.** Where and how is the two-decimal precision
   applied?

These five decisions, together, determine the algorithm. Each is
addressed in this ADR.

### What is known about Ugandan SACCO practice

- Interest is credited **monthly**. Some SACCOs post annually and
  show the accrual monthly on the passbook; the underlying accrual
  cadence is still monthly.
- Rate changes happen at the annual general meeting, usually
  effective January 1st. Mid-year changes are rare but not
  unheard of.
- Members expect interest on the days their money was in the
  account. A deposit on the 25th earns a few days of interest,
  not a full month.
- UGX does not have a practical minor unit. Prices are quoted in
  whole shillings. But the schema uses `NUMERIC(18, 2)`, so
  two-decimal precision is used throughout. A member with 100,000
  UGX at 6% earns 500.00 UGX per month; the `.00` matters because
  the ledger carries it.

---

## Decision

### D1 — Average daily balance, actual days

Interest for a month is computed as:

    interest = round(
        sum(balance_on_day_d for d in active_days)
        / days_in_month
        * (rate / 12),
        2,
    )

Where:

- `active_days` is every calendar day of the month on which the
  account existed and was not closed.
- `days_in_month` is the actual number of days in that month
  (28, 29, 30, or 31).
- `balance_on_day_d` is the account's balance at end of day `d`.
- `rate` is the annual rate, as a decimal.
- `rate / 12` is the monthly rate.

The formula is the standard average-daily-balance method. It is
well-understood, easily explainable to a member, and defensible to
an auditor.

### D2 — Actual days, not a notional 30

Days in the month are counted as they actually are. February has
28 days (29 in leap years); April has 30; December has 31.

The alternative — a notional 30-day month — is used in some bond
markets but is wrong for a savings account. A member with a
constant balance should earn the same interest in February as in
December, per unit of annual time. Using actual days achieves
this: the monthly rate is `annual / 12`, and the daily rate
implicitly varies with the month.

### D3 — Year basis: 365 or 366

The annual rate is divided by 12 to get the monthly rate. The
day count adjusts via the `days_in_month` denominator, which
naturally handles 28, 29, 30, and 31.

This means the leap-year extra day is included: on
2024-02-29, the day counts as one of the 29 days in February,
and interest for February 2024 is computed with a 29-day
denominator. This is the correct behaviour for savings: the
extra day earns interest.

No special handling is needed. The formula is leap-year-safe by
construction.

### D4 — Rate is versioned, not overwritten

The `savings_products.interest_rate` column holds the *current*
rate, but it is not what the accrual engine reads. The engine
reads from a new table:

    savings_product_rates
    ---------------------
    id BIGSERIAL PK
    tenant_id BIGINT FK
    product_id BIGINT FK
    effective_from DATE NOT NULL
    annual_rate NUMERIC(5, 2) NOT NULL
    created_at TIMESTAMPTZ

A unique constraint on `(tenant_id, product_id, effective_from)`
prevents two rate changes on the same day. The engine, for each
day, selects the rate whose `effective_from` is the most recent
one on or before that day.

When a SACCO changes its savings rate:

1. A new row is inserted with the new rate and an effective date.
2. The old row remains. Historical accruals use the historical
   rate.
3. If the change is effective the 1st of a month, the whole month
   uses the new rate.
4. If the change is effective mid-month, the month's interest is
   split: days before the effective date use the old rate, days
   on or after use the new rate. The two halves are computed
   separately and summed.

The `savings_products.interest_rate` column becomes a denormalised
cache of the latest rate, kept up to date by the product service,
for display purposes. The authoritative source is the rates table.

This is more work than overwriting the column, but it makes
historical accrual deterministic. A member who asks "why did I
earn less in March?" can be shown exactly which rate applied to
which days.

### D5 — First partial month: actual active days

An account opened on 2026-10-15 earns interest on the 17 days
from 15 October to 31 October, not on 31 days.

The `days_in_month` denominator stays 31 (October has 31 days).
The numerator sums only the 17 days the account existed. The
account earns 17/31 of the monthly rate.

This is the correct treatment: the member did not have their
money in the account for the other 14 days. It would be unfair to
treat them as if they had.

Zero-balance days count. If a member's balance was 0 on 5 of
those 17 days, the sum includes 0 for those 5 days. The
denominator remains 31. This is correct: the member had an open
account with zero balance, and zero is a real balance.

### D6 — Last partial month: account closes, accrual stops

An account closed on 2026-10-20 has 20 active days in October,
not 31. Its accrual for October is prorated the same way as the
opening partial month.

The remaining 11 days do not count. The member does not earn
interest on days when the account did not exist.

### D7 — Rounding: half-up, at account level

Each account's monthly interest is rounded to two decimal places
at the moment it is posted, using half-up rounding (also known as
commercial rounding):

    2.345 → 2.35
    2.344 → 2.34
    2.34500001 → 2.35

Half-up is what most SACCO staff expect. It is also what Excel
does by default, which matters because a SACCO accountant may
sanity-check the number in a spreadsheet.

The rounding happens once per account per month, at posting time.
Daily accrual values are stored unrounded (`NUMERIC(18, 6)`) and
summed; only the final posted amount is rounded.

This avoids accumulation error. If each day were rounded, a
30-day month could accumulate up to 0.15 UGX of error per
account — small, but wrong, and it would not reconcile.

### D8 — Posting cadence: daily accrual, monthly post

The accrual engine runs **daily**. Each run:

1. For each active savings account, computes the day's accrual as
   one day's share of the monthly amount of §D1:

       daily = balance × (annual_rate / 12) / days_in_month

   The `annual_rate / 12` is the monthly rate; dividing by
   `days_in_month` spreads it evenly across the month's calendar
   days. Summed over the month, the daily values equal the §D1
   formula exactly — no accumulation drift, no leap-year edge
   case.
2. Accumulates it into `savings_accounts.interest_accrued_unposted`
   (a column, `NUMERIC(18, 6)`).

Posting runs **monthly**, on the last calendar day of the month
(or the first working day thereafter, if the last day is a
holiday):

1. For each active savings account, rounds
   `interest_accrued_unposted` to two decimals.
2. Credits it to `savings_accounts.balance`.
3. Creates a `savings_transactions` row of type `interest`.
4. Resets `interest_accrued_unposted` to 0.
5. Posts a journal entry (debit Interest Expense, credit Savings
   Deposits) — details in ADR-0028.

The daily accrual step keeps the passbook live: a member viewing
their account mid-month sees accrued-to-date interest even before
it posts. The monthly post is the actual credit.

If the daily Celery Beat misses a run, the next run detects the
gap (by comparing `last_accrual_date` to today) and catches up.
Catch-up is bounded: at most 31 days, to prevent an unbounded
loop if the system is offline for weeks.

### D9 — The daily accrual formula is the monthly formula spread
across the month

The daily accrual on day `d` of a month is:

    daily = balance_on_day_d × (annual_rate / 12) / days_in_month

Where `days_in_month` is the actual number of days in that month
(28, 29, 30, or 31). Summed across every active day of the month,
the values equal §D1 exactly:

    sum_over_month(daily) = sum(balance_on_day)
                            / days_in_month
                            × (annual_rate / 12)

The identity is algebraic, not an approximation: the `days_in_month`
in the denominator of each daily value cancels against the count of
days in the sum. There is no floating-point drift and no leap-year
case: February with 28 days and February with 29 days both produce
a daily value that, summed, gives the correct monthly total.

The daily cadence exists only so that the passbook shows live
accrual between posts. The accounting is identical either way.

An earlier draft of this ADR specified a `/ 365` (or `/ 366`) daily
formula. That form does not reconcile with §D1 — summing
`balance × rate / days_in_year` over a month produces
`balance × rate × days_in_month / days_in_year`, which is a
different number from `balance × rate / 12` unless the month
happens to be exactly one twelfth of the year. The shipped engine
follows §D1.

### D10 — Zero-rate products do not accrue

A `savings_product` with `annual_rate = 0` is valid (e.g., a
non-interest-bearing current account). The engine skips those
accounts entirely. No `savings_transactions` row, no journal
entry. This avoids cluttering the passbook with zero-amount
interest lines.

### D11 — Closing an account does not erase unposted interest

When an account is closed mid-month, any accrued-but-unposted
interest is posted immediately as part of the closing flow. The
member receives their principal plus the accrued interest in a
single closing transaction.

This is a special case in `SavingsAccountService.close()`: it
calls the interest engine for the partial month, posts the
result, and then proceeds with the close.

### D12 — Interest is not paid on non-`active` products

If a product's `active` flag is false, existing accounts on that
product do not accrue. This is used when a SACCO discontinues a
product: the accounts remain, the balances remain, but no new
interest accrues.

The alternative — continuing to accrue on a discontinued product
— would make discontinuing a product impossible without closing
every account.

### D13 — Interest accrues on the *net* balance

If the SACCO offers overdrafts on savings accounts (Phase 3 does
not), the accrual is on the net balance. Negative balances accrue
negative interest — a charge, not a credit.

This is a decision for the future. The Phase 3 formula:

    daily = balance × rate / days_in_year

works correctly for negative balances without change. A negative
balance produces negative daily accrual, which posts as a debit
to the savings account (a charge).

Phase 3 does not allow overdrafts, so all balances are
non-negative. But the formula does not need to be revisited when
Phase 4 or a later phase adds overdrafts.

---

## Consequences

### Positive

- **Correct by construction.** The average daily balance method
  handles mid-month activity, partial months, leap years, and rate
  changes without special cases in the arithmetic.
- **Defensible to an auditor.** The formula is standard. The day
  count is actual. The rounding is a single step. There is no
  magic.
- **Explainable to a member.** "Your average balance for October
  was 500,000 UGX. The annual rate is 6%. So you earn 500,000 ×
  6% / 12 = 2,500 UGX." A member can verify this by hand.
- **Rate history is preserved.** A SACCO cannot retroactively
  change a past month's interest by editing a rate. The history
  is in the rates table.
- **The passbook is live.** Mid-month accrual shows on the
  account before the post. Members see their interest growing.
- **Reconciliation is trivial.** The interest posted to all
  accounts in a month equals the sum of the individual accruals.
  It equals the GL entry to the penny.

### Negative

- **More complex than a flat calculation.** Five sub-decisions,
  an extra table, and a daily Celery Beat job. A flat calculation
  would have been one formula in one place.
- **Storage cost.** `savings_product_rates` grows slowly (one row
  per product per rate change) but the column
  `savings_accounts.interest_accrued_unposted` must be kept
  accurate on every transaction. This is a small write penalty on
  every deposit and withdrawal.
- **A daily Celery Beat job must exist.** Phase 3 introduces the
  first Celery Beat task in the codebase. This is a small piece
  of infrastructure that has not been exercised before. If Celery
  Beat is not configured correctly in an environment, accrual
  silently stops and interest is under-paid at month-end.
  Mitigation: a health check that verifies accrual ran today; an
  alert if the gap exceeds two days.
- **Rate changes mid-month create two accrual runs.** The engine
  splits the month at the effective date. Slightly more code, but
  bounded.
- **Catch-up logic.** If the system is offline for a week, the
  next run must process seven days of accrual in order. The
  catch-up loop is bounded (31 days) but is an extra code path.

### Neutral

- **The annual rate is stored as a percentage** (e.g., `6.00` for
  6%), matching how SACCOs quote it. The engine divides by 100
  internally.
- **Interest posts as a new `savings_transactions` row**, not as
  a modification of the account's balance directly. This keeps
  the transaction ledger the authoritative source of the balance
  (see D14 in ADR-0028, or the schema section of the plan).
- **The GL entry is a two-line entry** (debit expense, credit
  liability). Interest is an expense to the SACCO and a liability
  to the member.

---

## Alternatives rejected

### A. Flat rate on closing balance

Rejected. A member who deposits on the 30th earns interest for
the whole month. Unfair, indefensible, and easy for a member to
spot. This method is common in very small informal groups; it is
not appropriate for a UMRA-regulated SACCO.

### B. Notional 30-day months

Rejected. Would require a special case for February (28 or 29
days, not 30). No SACCO's books use this convention. Actual days
is simpler and correct.

### C. Notional 360-day year

Rejected. The 360-day convention is used in some bond markets to
simplify day-count arithmetic. It is not used in retail banking
in East Africa. A member checking their interest in Excel would
compute a different number, which is confusing.

### D. Tiered interest

Deferred, not rejected. The engine design is compatible with
tiering: a tier lookup can be added at the daily accrual step
without changing the day-count or posting logic. But no Phase 3
tenant has asked for tiered interest, and the accounting
complexity (multiple GL lines per accrual) is not justified yet.
Revisit if a customer requires it.

### E. Simple annual posting, no monthly accrual

Rejected. Members expect to see interest accumulating. Posting
once a year would leave the passbook stale for twelve months.

### F. Daily posting instead of monthly

Considered. Would credit interest to the account every day,
creating 365 transactions per account per year instead of 12.
The passbook would be unreadable. The GL would be 30× busier.
And the accounting is mathematically identical: posting daily at
`balance × rate / 365` and posting monthly at
`round(sum_of_daily, 2)` produce the same amount, but the daily
version rounds 365 times instead of 12, accumulating rounding
error.

Rejected. Daily *accrual* is fine; daily *posting* is not.

### G. Snapshot table for daily balances

A `savings_daily_balances` table with one row per account per
day. The accrual engine reads from it rather than computing from
transactions.

Rejected for Phase 3. The table would hold 365,000 rows per year
per 1,000-member SACCO. At 500 SACCOs that is 182 million rows a
year — a table that quickly dwarfs everything else. The daily
balance can be reconstructed from the transactions table with a
single indexed query per account per accrual run. For Phase 3
volumes, reconstruction is cheap.

The snapshot approach can be revisited in Phase 5 if monthly
accrual runs exceed a target duration (say, 10 minutes for a
tenant with 10,000 accounts). Not a Phase 3 concern.

### H. Rate on the product, not versioned

Storing only the current rate on the product and applying it to
all months, past and future.

Rejected. When a SACCO changes its rate, historical accruals
would be retroactively recomputed if ever re-run. An auditor
comparing a March passbook to a March accrual run would see a
different number if the rate changed in April. The versioned
rates table prevents this.

### I. Round each day's accrual

Rejected. Accumulates error. A 30-day month with daily rounding
could drift up to 0.15 UGX per account. Over a year, 1.80 UGX.
Small, but wrong, and it does not reconcile against a
hand-computed value.

### J. Store interest accrued to full precision, post with
round-half-even (banker's rounding)

Considered. Banker's rounding is often preferred in financial
systems because it avoids a systematic upward bias. But it is
unfamiliar to SACCO staff, produces results that disagree with
Excel, and would require a comment in every explanation of the
interest calculation.

Rejected. Half-up is the convention the SACCO's own accountant
will use if they check the number by hand.

---

## Implementation snapshot

Files that exist as of Phase 3 Part 4 close:

| File | Role |
|---|---|
| `app/tenants/savings/models.py` | `SavingsProduct`, `SavingsProductRate`, `SavingsAccount`, `SavingsTransaction` |
| `app/tenants/savings/services/interest_service.py` | `accrue_account()`, `post_account()`, `accrue_all_active()`, `post_all()`, and the pure helpers `compute_range()`, `daily_amount()` |
| `app/tenants/savings/services/account_service.py` | `settle_and_close()` — the close-with-interest flow from §D11 |
| `migrations/versions/0018_savings.py` | All four savings tables, `savings_product_rates` included |
| `app/cli.py` | `flask savings accrue` and `flask savings post` — manual runners for the accrual and posting jobs |
| `tests/unit/test_interest_service.py` | 22 hand-computed expected values: day counts, leap years, partial months, mid-month rate changes |
| `tests/integration/test_interest_posting.py` | 13 tests including the exit criterion `test_interest_accrual_exact_to_the_cent` |

**Celery Beat deferred.** The daily and monthly runs are exposed as
CLI commands (`flask savings accrue`, `flask savings post`) and are
callable from anywhere. Wiring them to a Celery Beat schedule is
Phase 7 work, alongside the other Celery tasks the plan §12 lists
under Phase 7 (document deletion, bulk import). The service layer
is idempotent through `last_accrual_date`, so a missed run catches
up on the next invocation.

### The algorithm, in code

```python
def daily_amount(*, balance, annual_rate_percent, day):
    """One day's share of the monthly interest.

    ``annual_rate_percent`` is the stored form: 6.00 for 6%.
    The monthly rate is ``annual_rate_percent / 12 / 100``;
    the daily share divides that by the month's actual day count.
    """
    if balance == 0 or annual_rate_percent == 0:
        return Decimal("0")
    return (
        Decimal(balance)
        * Decimal(annual_rate_percent)
        / Decimal("12")
        / Decimal(days_in_month(day))
        / Decimal("100")
    )


def compute_range(*, start, end, opened_on, closed_on,
                  balance_on, rate_on):
    """Sum of daily accruals over ``[start, end]``, unrounded.

    Skips days before ``opened_on``, days after ``closed_on``,
    and days whose rate is ``None`` or zero. Pure: the two
    callables supply the balance and rate histories.
    """
    total = Decimal("0")
    for day in date_range(start, end):
        if day < opened_on:
            continue
        if closed_on is not None and day > closed_on:
            continue
        rate = rate_on(day)
        if rate is None or rate == 0:
            continue
        total += daily_amount(
            balance=balance_on(day),
            annual_rate_percent=rate,
            day=day,
        )
    return total
```

The function is pure given the account's balance history and rate
history. Those two histories are looked up from the database,
but the arithmetic itself is testable in isolation.

### The test cases delivered

Every case below has a corresponding test in
`tests/unit/test_interest_service.py` with a hand-computed
expected value in the test body. If the engine disagrees with the
hand computation, one of them is wrong and the discrepancy is
investigated, not papered over.

| Case | What is asserted | Test |
|---|---|---|
| Constant balance, 31-day October | `1,000,000 × 6% / 12 = 5,000.00` | `test_compute_range_constant_balance_october` |
| Constant balance, 28-day February | Same identity, same expected total | `test_compute_range_constant_balance_february_non_leap` |
| Constant balance, 29-day leap February | The leap day is included; sum equals the same monthly total | `test_compute_range_constant_balance_february_leap` |
| Account opened mid-October | 17 of 31 days; 17/31 of the monthly rate | `test_compute_range_opened_mid_october` |
| Account closed mid-October | 20 of 31 days | `test_compute_range_closed_mid_october` |
| Both partial | 6 of 31 days | `test_compute_range_both_partial` |
| Rate change on the 15th | Two accruals, split at the change day | `test_compute_range_rate_change_mid_october` |
| Zero-rate product | No accrual; no transaction; no GL entry | `test_compute_range_zero_rate_gives_zero` |
| No rate in force | Zero accrual | `test_compute_range_no_rate_in_force_gives_zero` |
| Mid-month deposit | Higher balance for the remainder of the month | `test_compute_range_mid_month_deposit` |
| Empty range | Zero | `test_compute_range_start_after_end_returns_zero` |
| All days before open | Zero | `test_compute_range_all_days_before_open_returns_zero` |

The exit-criterion test
`test_interest_accrual_exact_to_the_cent` (in
`tests/integration/test_interest_posting.py`) runs the full
October 2026 cycle — 31 daily accruals against a constant
balance — and asserts the posted transaction is exactly
`Decimal("5000.00")`.

Overdrafts (§D13) are not exercised: Phase 3 does not allow
overdrafts on savings accounts. The formula handles a negative
balance without change; the test will be added if a later phase
introduces them.

---

## Revisit criteria

This decision should be revisited if:

- **A tenant requires tiered interest.** The engine extends with a
  tier lookup; the accounting becomes N journal lines per accrual
  instead of one. A new ADR if a real tenant requires it.
- **A regulator mandates a different day-count convention.** UMRA
  has not published one. If it does, the change is a single
  constant in `daily_amount` and a backdated recomputation
  migration.
- **Celery Beat is wired in Phase 7.** The daily and monthly runs
  are exposed as CLI commands today (`flask savings accrue`,
  `flask savings post`). Moving them to a Celery Beat schedule is
  a deployment concern, not a change to this decision; the service
  layer is unchanged.
- **The daily accrual run becomes the bottleneck at month-end.**
  Switch to reading from a snapshot table (alternative G). This is
  a performance change, not a correctness change.
- **A member disputes an interest calculation and the SACCO wants
  to display a per-day breakdown.** The engine already computes
  per-day accruals; storing them would make the display trivial.
  A small schema addition if the need arises.
- **A SACCO wants to pay interest quarterly or annually.** The
  accrual engine is unchanged; the posting cadence changes. A
  per-tenant configuration item.

None of these is on the roadmap.

---

## References

- `docs/26_phase3_plan.md` section 3, decision 1
- `docs/21_development_phases.md` — Phase 3 exit criterion 1
- `docs/04_functional_spec_sacco.md` — Phase 3 will extend this
  with section 13 (Savings)
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — savings, interest definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0020 — member numbering (the pattern this ADR follows for
  versioned data)
- ADR-0028 — GL posting timing and schema placement (companion
  to this ADR)
- `docs/adr/` — other Phase 3 ADRs (0025, 0026, 0027)