# ADR-0044: Period Close and Fiscal Year Locks

- **Status:** Accepted (2026-11-05). Implemented in Phase 5 Part 4.
- **Date:** Phase 5 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the journal the closing entry posts to
  - ADR-0037 (loan GL posting map) — `KNOWN_SOURCE_KINDS`; the guard that `period.close` extends
  - ADR-0041 (financial statement formats) — `CASH_FLOW_CATEGORY` gains `period.close`; §D7's fiscal-year assumption amended
  - ADR-0043 (manual journal entries) — §D10's lock check is here fulfilled
  - `app/tenants/accounting/services/gl_service.py` — `KNOWN_SOURCE_KINDS`, `post()`, `reverse()`
  - `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`

---

## Context

ADR-0041 §D4 defined the balance sheet's "Retained Earnings (3000) + Current Period Net Income" split, and observed that the split is robust to whether period close has run — the computation works either way. But ADR-0041 deliberately deferred *when* and *how* period close runs to this ADR.

ADR-0043 §D10 allowed back-dated manual adjustments and warned that, when period close ships, adjustments into a locked period must be rejected. That lock check is one of this ADR's deliverables.

ADR-0041 §D7 established the fiscal year as the calendar year (January 1 – December 31), matching Uganda's standard, and noted "a configurable fiscal year is deferred to ADR-0044." This ADR is where that deferral is settled.

### What a SACCO actually needs from "period close"

Two distinct operations, which are often confused:

1. **Lock a month.** After the accountant has reviewed September and reconciled the bank account, September is closed. No entries may be back-dated into September. Corrections that arise later must either be posted to a later period (changing the accounting) or require reopening September (preserving the accounting).

2. **Close a fiscal year.** After December (or the tenant's chosen fiscal year-end), the year's net income must be transferred to Retained Earnings (3000) and the income and expense accounts reset to zero. This is what makes a fiscal year "closed" in accounting terms — the year's result is no longer a live P&L balance; it is a fixed component of equity.

These have very different mechanics:

| Operation | Journal entry? | Scope | Frequency |
|---|---|---|---|
| Month lock | None | One month | Monthly |
| Fiscal year close | Yes — DR income, CR expense, net to 3000 | One fiscal year | Annually |

Conflating them produces either (a) monthly closing entries that zero P&L twelve times a year (not standard, confusing to read), or (b) year-level locks that offer no month-level discipline (a September fix requires reopening the whole year).

Both must exist. This ADR specifies both.

### The events that can go wrong

- **Year-end, no lock.** Nothing stops a user from posting to December 2025 in July 2026, silently changing a "closed" year's reports. That is what this ADR prevents.
- **Lock, no close.** December 2025 is locked but the year's P&L still sits in 4000 and 5000 accounts. The balance sheet shows "Current Period Net Income" for 2025 forever, and 3000 never reflects the year's result. That is not how accounting works.
- **Close, no reopen path.** A year is closed, an error is discovered in April, and there is no way to reopen it. The only alternatives are: post a correction to the current year (changing the accounting for a prior period — audit-trail weak), or edit the database (audit-trail empty).

The design must handle all three. Lock without close is half-done. Close without reopen is brittle. Reopen without audit is worse than no reopen.

### The fiscal year question

Uganda's SACCO standard is the calendar year. ADR-0041 §D7 codifies this. But some SACCOs run a different fiscal year (July–June is used by some educational and agricultural institutions, whose operating cycle aligns with the school year or harvest). A SACCO that wants July–June needs the platform to handle it.

This ADR adds the schema for a configurable fiscal year start, defaulting to January and *not user-changeable in Phase 5* (set at provisioning, never changed after). Phase 6 turns on the UI to change it, along with the data handling for mid-history changes. Phase 5 keeps the default calendar-year assumption that ADR-0041 §D7 made, while reserving the column so Phase 6 is a data and UI change, not a schema change.

### What this ADR does not decide

- **Maker-checker for close.** Phase 6, per the handoff. Phase 5 self-approves.
- **Fiscal year config UI.** Phase 6. The column exists in Phase 5; the value is set at provisioning only.
- **Changing fiscal year start mid-history.** Phase 6. Requires careful data handling (overlapping years, retroactive reclassification of retained earnings) that is not Phase 5 work.
- **Reporting on a "closed period as it was at close time."** A "snapshot" view is a Phase 6+ concern; Phase 5's balance sheet reads the current journal.
- **Quarterly closes.** Quarters are reports, not lock events. No `accounting_periods` row for a quarter; a quarterly report is a range query.

---

## Decision

### D1 — Terminology: locked, closed, open

Three states a date can be in:

- **Open**: no `accounting_periods` row covers this date with `status='closed'`. Entries can be posted normally.
- **Locked**: some `accounting_periods` row with `status='closed'` covers this date. Entries cannot be posted unless the row is reopened first.
- **Closed**: a `status='closed'` row exists. For a monthly row, this is equivalent to "locked." For a yearly row, "closed" additionally implies a closing entry has been posted (or was skipped because the year had no IS activity).

The terminology is important: "closed" is the state of the period row; "locked" is the property of the underlying dates. A date is locked iff it is inside a closed row (of either type). Reopening any covering row unlocks the date.

### D2 — `accounting_periods` schema

Migration `0042_period_close` creates:

| Column | Type | Notes |
|---|---|---|
| `id` | BIGSERIAL | PK |
| `tenant_id` | BIGINT | FK → `tenants.id` |
| `period_type` | VARCHAR(10) | `month` / `year` |
| `start_date` | DATE | Inclusive |
| `end_date` | DATE | Inclusive |
| `label` | VARCHAR(30) | "Sep 2025", "FY2025", "FY2024-25" — for UI display |
| `status` | VARCHAR(10) | `open` / `closed` |
| `closing_entry_id` | BIGINT | FK → `journal_entries.id`; NULL for months and for years with no IS activity |
| `closed_at` | TIMESTAMPTZ | NULL |
| `closed_by_user_id` | BIGINT | NULL |
| `reopened_at` | TIMESTAMPTZ | NULL; present only while `status='open'` after a prior close |
| `reopened_by_user_id` | BIGINT | NULL |
| `reopen_reason` | TEXT | NULL |
| `notes` | TEXT | NULL; freeform |

Constraints:

- `CHECK (period_type IN ('month', 'year'))`
- `CHECK (status IN ('open', 'closed'))`
- `CHECK (start_date <= end_date)`
- `CHECK (period_type != 'month' OR closing_entry_id IS NULL)` — months never carry a closing entry
- `CHECK (status != 'closed' OR closed_at IS NOT NULL)`
- `UNIQUE (tenant_id, period_type, start_date)` — no two rows for the same period

Indexes:

- `ix_accounting_periods_tenant_type` on `(tenant_id, period_type, start_date DESC)`
- `ix_accounting_periods_tenant_open` on `(tenant_id, status)` WHERE `status = 'open'`
- `ix_accounting_periods_covering` on `(tenant_id, start_date, end_date)` — for the lock check (which does a range query; see D8)

**No row is created at provisioning.** Periods are created lazily the first time a user closes one. "No row" means "no one has explicitly managed this period," which is semantically "open, no lock" — a date with no covering row is open.

This avoids the awkward question of "what periods should exist for a tenant provisioned in 2026 who started operating in 2024?" — the answer is "the ones someone has explicitly closed."

### D3 — `tenants.fiscal_year_start_month` reserved

Migration `0042_period_close` also adds:

```sql
ALTER TABLE tenants
  ADD COLUMN fiscal_year_start_month INTEGER NOT NULL DEFAULT 1
  CHECK (fiscal_year_start_month BETWEEN 1 AND 12);
```

**Phase 5 semantics:** the column exists but its value is 1 for all Phase 5 tenants. The provisioning path accepts a `fiscal_year_start_month` parameter (default 1), so a tenant provisioned with a different value would have it, but no UI exists to change it after provisioning. In practice, all Phase 5 tenants have 1 (calendar year).

**Enforcement:** `TenantService.update()` refuses to change `fiscal_year_start_month` in Phase 5. A future ADR lifts this when the Phase 6 UI and the data handling for mid-history fiscal year changes ship.

**Why reserve the column now:** the column is used by `PeriodCloseService` to derive fiscal year boundaries (D5) and by `ReportPeriod` (ADR-0041 §D7) to compute prior fiscal year-end. Adding it in Phase 5 means Phase 6 does not need a migration for it. It follows the same "reserve the schema for a future phase" discipline as ADR-0038 (tenant hierarchy) and ADR-0039 (bank accounts).

**Amendment to ADR-0041 §D7.** ADR-0041 §D7 stated "prior fiscal year-end (December 31 of the year preceding the as-of date)". That literal is correct only for `fiscal_year_start_month = 1`. The correct implementation reads `fiscal_year_start_month` and computes:

```python
def prior_fiscal_year_end(as_of: date, fiscal_year_start_month: int) -> date:
    """Return the last day of the fiscal year preceding as_of's fiscal year."""
    if as_of.month >= fiscal_year_start_month:
        this_fy_start = as_of.replace(month=fiscal_year_start_month, day=1)
    else:
        this_fy_start = as_of.replace(year=as_of.year - 1,
                                       month=fiscal_year_start_month, day=1)
    prior_fy_end = this_fy_start - timedelta(days=1)
    return prior_fy_end
```

For `fiscal_year_start_month = 1`, this returns December 31 of the prior year. For `fiscal_year_start_month = 7`, it returns June 30 of the prior year. Both correct.

ADR-0041's implementation commit (which lands before or alongside this ADR) uses this function rather than the hardcoded "December 31" — but as of Phase 5 all tenants have `fiscal_year_start_month = 1`, so the rendered output is identical.

### D4 — Month close: lock only

`PeriodCloseService.close_month(tenant_id, year: int, month: int, user)`:

1. Compute the month's `[start_date, end_date]`.
2. Query `accounting_periods` for an existing row with `period_type='month'` and matching `(tenant_id, start_date)`.
3. If exists and `status='closed'`: raise `PeriodError("already_closed")`.
4. If not exists: create it (`status='open'` initially, then close).
5. Set `status='closed'`, `closed_at=now()`, `closed_by_user_id=user.id`.
6. `label` = `f"Sep 2025"` (or the tenant's locale; Phase 5 uses English month abbreviations).
7. Commit.

**No journal entry.** A month close is purely a lock. The P&L rollup is not affected — monthly views of the income statement still work (they are range queries). Only the fiscal year close touches the IS accounts.

**Why monthly lock matters even with no entry:** it is the granularity of the "no more back-dated entries" guarantee. A SACCO that closes each month gets month-level rigor; a SACCO that only closes the year gets year-level rigor (D9). Neither is wrong; they are different disciplines.

### D5 — Fiscal year close: closing entry + lock

`PeriodCloseService.close_year(tenant_id, fiscal_year_start_year: int, user)`:

1. Compute the fiscal year's `[start_date, end_date]` from `fiscal_year_start_month` (D3's `prior_fiscal_year_end` logic, generalized to "this fiscal year's end").
2. Query `accounting_periods` for an existing row with `period_type='year'` and matching `(tenant_id, start_date)`.
3. If exists and `status='closed'`: raise `PeriodError("already_closed")`.
4. If not exists: create it (`status='open'`).
5. Compute the closing entry lines (D6) from the IS accounts in `[start_date, end_date]`.
6. If any line has a non-zero amount: call `GLService.post(source_kind='period.close', source_id=period.id, posting_date=end_date, lines=lines, tenant_id=tenant_id)`. Set `period.closing_entry_id = entry.id`.
7. If all IS accounts are zero (no activity in the year): do not post an entry; leave `closing_entry_id = NULL`. The year is still marked closed — the close is a lock event even if there is nothing to transfer.
8. Set `status='closed'`, `closed_at=now()`, `closed_by_user_id=user.id`.
9. `label` = `f"FY{fiscal_year_start_year}"` for calendar year, or `f"FY{fiscal_year_start_year}-{(fiscal_year_start_year + 1) % 100:02d}"` for a non-calendar fiscal year.
10. Commit.

**The posting date of the closing entry is `end_date`** (the last day of the fiscal year). This is where accountants expect the closing entry to appear. It is inside the fiscal year, and it is posted before the year is marked closed, so the lock check (D8) does not block it.

**The closing entry does not appear in the cash flow statement** — no lines touch a cash account. `CASH_FLOW_CATEGORY` classifies it (D10), but the cash flow query filters it out naturally since it does not touch accounts 1000, 1010, 1020, 1050.

### D6 — Closing entry shape

The closing entry is a single compound journal entry with one DR line for each income account with a non-zero balance, one CR line for each expense account with a non-zero balance, and one net line to 3000 (Retained Earnings) — or none if net is zero.

**Computation.** For each IS account, compute `balance = sum(debit) - sum(credit)` over `[start_date, end_date]`:

- `balance < 0` (income account, normal credit balance): DR the account for `-balance`.
- `balance > 0` (expense account, normal debit balance): CR the account for `balance`.
- `balance == 0`: skip the account.

After all accounts, `net = total_dr - total_cr`:

- `net > 0` (profit): CR 3000 for `net`. Equity increases.
- `net < 0` (loss): DR 3000 for `-net`. Equity decreases.
- `net == 0` (break-even): no 3000 line. Balanced.

**Example.** A year with:

- 4000 Interest Income — Loans: CR 150,000 (activity: sum DR=0, CR=150,000)
- 4010 Fees & Charges: CR 5,000
- 4020 Penalty Income: CR 3,000
- 5000 Interest Expense — Savings: DR 30,000
- 5030 Loan Loss Provision: DR 20,000
- 5051 Bank Charges: DR 1,000

Closing entry:

```text
DR 4000 Interest Income — Loans         150,000
DR 4010 Fees & Charges                    5,000
DR 4020 Penalty Income                    3,000
CR 5000 Interest Expense — Savings       30,000
CR 5030 Loan Loss Provision              20,000
CR 5051 Bank Charges                      1,000
CR 3000 Retained Earnings               107,000
```

Total DR = 158,000; Total CR = 158,000. Balanced.

**Sign convention for contra accounts.** The `balance = sum(debit) - sum(credit)` formula handles contra accounts automatically. An income account with a debit balance (a contra-income such as "sales returns") would have `balance > 0` and would be credited by the closing entry. The service does not need to know which accounts are contra; the sign of the balance determines the posting direction.

**What if every IS account is zero?** No lines. `GLService.post()` rejects `empty_entry` (ADR-0028 §D5). The service skips posting in this case (D5 step 7). `closing_entry_id` stays NULL. This is the correct behaviour: a year with no income or expense activity needs no closing entry — it is "already closed" in P&L terms.

### D7 — Reopen semantics

`PeriodCloseService.reopen(period, user, reason)`:

1. If `period.status = 'open'`: raise `PeriodError("not_closed")`.
2. If `period.period_type = 'year'` and `period.closing_entry_id IS NOT NULL`:
   a. Load the closing entry.
   b. If already reversed (`reversed_by_entry_id IS NOT NULL`): raise `PeriodError("already_reversed")`. This should not happen; a closed period's closing entry is not otherwise reversible.
   c. Call `GLService.reverse(entry, posting_date=entry.posting_date, reason=reason)`. The reversal is `period.close.reversal`.
3. Clear `closing_entry_id`, `closed_at`, `closed_by_user_id`.
4. Set `status='open'`, `reopened_at=now()`, `reopened_by_user_id=user.id`, `reopen_reason=reason`.
5. Commit.

**Reopening a fiscal year reverses the closing entry.** After reopen, the IS accounts are back at their pre-close balances, and 3000 is reduced by the net income the closing entry had moved to it. This is the mechanical inverse of the close.

**Reopening a month has no journal entry** — months have no closing entry (D4). Reopen just unlocks the month's dates.

**The reversal's `posting_date` is the original closing entry's `posting_date`** — that is, the last day of the fiscal year. This means the reversal appears in the same `[start_date, end_date]` range as the original, and the net effect (original + reversal) is zero for any report that sums the year. This is correct: reopening means "the year is open again, and its P&L activity is un-transferred."

**The reversal bypasses the lock check.** `GLService.reverse()` does not check locks (per ADR-0043 §D10's model, locks are a service-level concern, not a `GLService` primitive concern). The reopen operation is atomic — the reversal and the status change are in one transaction. If the reversal fails, the reopen rolls back; if the reopen fails, the reversal rolls back. The year is never left in a state where the reversal exists but the year is still closed.

**Re-closing after reopen posts a new closing entry.** The original closing entry is reversed and stays in the journal as a historical record. The new closing entry is a fresh `period.close` entry with `source_id = period.id` (same period, different entry). Both entries have `source_kind = 'period.close'`. The user finds both by filtering the journal on `(source_kind, source_id)`. The `period.closing_entry_id` points at the new entry; the audit log records both.

### D8 — Lock check: a date is locked iff inside any closed period

The lock check is:

```python
def is_locked(tenant_id: int, posting_date: date) -> bool:
    """True if posting_date falls inside any closed accounting period."""
    month_row = AccountingPeriod.query.filter(
        AccountingPeriod.tenant_id == tenant_id,
        AccountingPeriod.period_type == "month",
        AccountingPeriod.status == "closed",
        AccountingPeriod.start_date <= posting_date,
        AccountingPeriod.end_date >= posting_date,
    ).first()
    if month_row is not None:
        return True

    year_row = AccountingPeriod.query.filter(
        AccountingPeriod.tenant_id == tenant_id,
        AccountingPeriod.period_type == "year",
        AccountingPeriod.status == "closed",
        AccountingPeriod.start_date <= posting_date,
        AccountingPeriod.end_date >= posting_date,
    ).first()
    return year_row is not None
```

**Called from `AdjustmentService.post()`** (ADR-0043 §D10). Before creating the adjustment row, the service checks `is_locked(tenant_id, posting_date)`. If locked, it raises `AdjustmentError("period_locked", f"Posting date {posting_date} is inside closed period {label}.")`.

**Called from any future service that posts a journal entry with a user-supplied posting date.** The list in Phase 5 is: `AdjustmentService.post()` only. Closing entry posts via `PeriodCloseService` (which is the service that creates the lock, so it runs before the lock exists). Reversal posts via `GLService.reverse()`, which is a primitive and does not check locks.

**Lock is a service-layer concern, not a `GLService` concern.** `GLService.post()` is a primitive that writes a balanced entry. It has no notion of "which dates are open." A caller that respects locks (like `AdjustmentService`) does the check. A caller that should bypass locks (like `PeriodCloseService` posting the closing entry, or `GLService.reverse()` reversing an entry that was legally posted) does not. This matches ADR-0028 §D6's principle that `GLService.post()` is a primitive whose caller owns the business rules.

**Amendments to ADR-0043 §D10.** ADR-0043 §D10 said "when ADR-0044 ships and introduces `accounting_periods`, `AdjustmentService.post()` gains a lock check." That is this amendment. The text of ADR-0043 §D10 is not rewritten; the check it referenced lands here, and the implementation is described in this section.

### D9 — Year close does not require all months to be closed

A SACCO that closes the fiscal year without ever closing a month is doing the right thing if that is their workflow. Their annual review closes the year; monthly reviews are not part of their process. The platform supports this.

A SACCO that closes each month as they go is doing the right thing if that is their workflow. Their year close happens after twelve month closes. The platform supports this too.

**What the year close actually locks:** the year close marks the fiscal year row as `status='closed'` (D5). The lock check (D8) then locks every date in that fiscal year — not because any month rows are closed, but because the year row is closed. The month rows, if they exist, are independent; their `status='open'` does not override the year lock.

**What a month close actually locks:** the month close marks the month row as `status='closed'` (D4). The lock check locks every date in that month. A month-close inside a closed year adds no additional locking (the year already covers it), but the month row's `status='closed'` is recorded for audit purposes: it says "this month was explicitly closed, not just implicitly covered by the year close."

**Why the year close does not require month closes:** requiring them would force every SACCO into a monthly workflow. Some SACCOs (especially small ones with 200 members and 3 staff) do not run monthly. Forcing monthly close discipline on them is bureaucratic theatre: they would click "close September" without reviewing September, defeating the purpose. The lock is real because it is honored by the system; the discipline is real because the accountant means it. Neither comes from a checkbox.

**Why the year close does not touch month rows:** touching them would violate the "closed year covers the whole year" invariant on reopen. If reopening the year also reopened months, then re-closing the year would need to re-close months. That is a cascade. Reopening should not cascade: the user reopens exactly what they need to fix, at exactly the granularity they chose.

### D10 — `period.close` source kind

`KNOWN_SOURCE_KINDS` (ADR-0037 §D11) gains one kind:

```python
"period.close",  # Closing entry transferring IS balances to Retained Earnings
```

`CASH_FLOW_CATEGORY` (ADR-0041 §D6) gains:

```python
"period.close": "operating",
```

**Why "operating":** the classification is irrelevant in practice. The closing entry touches only IS accounts and 3000 — no cash account. It cannot appear in the cash flow statement. The category exists only because ADR-0041 §D6 requires every `KNOWN_SOURCE_KINDS` entry to have a classification to avoid the guard raising at report time. "operating" is the arbitrary (but defensible) answer; "financing" or "investing" would work equally well since the classification never matters for this kind. "operating" was chosen because the closing entry represents the period's operating result.

**Reversals (`period.close.reversal`) are handled automatically** per ADR-0037 §D11 (suffix `.reversal`) and ADR-0041 §D6 (inherits base kind's classification). No additional constant entries needed.

**No `period.reopen` or `period.month.close` source kind.** A month close has no journal entry. A period reopen only reverses the closing entry (`period.close.reversal`); it does not post a new forward entry. There is nothing for `period.reopen` to be the source kind of.

### D11 — Permissions

Two new permissions, added to `_PHASE5_PERIOD_PERMISSIONS` in `rbac.py`:

| Permission | `tenant_admin` | `manager` | `accountant` | `auditor` | others |
|---|---|---|---|---|---|
| `period.close` | yes | no | yes | no | no |
| `period.reopen` | yes | no | no | no | no |

**Why `period.close` is held by accountant and tenant_admin:** closing a period is a routine accounting function. The accountant does it; the tenant_admin can also do it as a supervisory override. The manager is not an accountant (same reasoning as ADR-0042 §D11 and ADR-0043 §D11).

**Why `period.reopen` is held by tenant_admin only:** reopening a closed period breaks the "no more entries here" guarantee. It is the highest-trust operation in the accounting module. Only the tenant's owner or most senior admin should have it. An accountant who believes a period needs reopening asks the admin; the admin's action is audited with the admin as the actor and the accountant's reason as `reopen_reason`.

This is deliberately asymmetric: `period.close` is routine, `period.reopen` is exceptional. A future ADR may narrow `period.close` to the accountant only (removing tenant_admin) if the SACCO's governance prefers sign-off to be separate from bookkeeping.

**Phase 6 note.** When maker-checker lands (Phase 6), `period.close` for fiscal years may require a second-user approval (`period.close.approve`). The schema carries `closed_by_user_id`; a Phase 6 migration adds `approved_by_user_id` for the fiscal year close specifically. Monthly close remains single-actor.

Routes:

- `GET /accounting/periods` — `period.close`; list of periods, current status
- `POST /accounting/periods/close` — `period.close`
- `POST /accounting/periods/<id>/reopen` — `period.reopen`
- `GET /accounting/periods/<id>` — `period.close`; detail with closing entry link (if year)

The list page is gated on `period.close`, not `period.reopen`. An accountant who cannot reopen can still see the list of closed periods. Only the reopen button is gated on `period.reopen`.

### D12 — RLS: strict

`accounting_periods` is tenant-scoped and carries strict RLS:

```sql
ALTER TABLE accounting_periods ENABLE ROW LEVEL SECURITY;
ALTER TABLE accounting_periods FORCE ROW LEVEL SECURITY;

CREATE POLICY accounting_periods_tenant_isolation
  ON accounting_periods
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(
      current_setting('app.current_tenant', true), ''
    )::bigint
  )
  WITH CHECK ( <same as USING> );
```

Registered in `TENANT_TABLES` and `_WIPE_ORDER` in `app/conftest.py`. A `test_*_rls_policy` test inspects `pg_policy` directly (Phase 4 §17.7 discipline).

### D13 — Exit criterion: close transfers; reopen reverses; lock blocks

Phase 5's exit criterion for period close:

> **A fiscal year close posts a balanced closing entry that zeroes the income and expense accounts and moves the net to Retained Earnings; reopening the year reverses the entry and restores the balances; a back-dated adjustment into a closed period is rejected.**

Verified by three named tests in `tests/integration/test_period_close.py`:

**`test_fiscal_year_close_transfers_to_retained_earnings`:**
1. Posts income 100,000, expense 30,000 to accounts 4000 and 5000 in FY 2025.
2. Asserts pre-close: 4000 balance = -100,000, 5000 balance = 30,000, 3000 balance = X.
3. Closes FY 2025.
4. Asserts post-close: 4000 balance = 0, 5000 balance = 0, 3000 balance = X + 70,000.
5. Asserts the closing entry is balanced (DR total = CR total = 100,000).
6. Asserts trial balance still balances.
7. Asserts `accounting_periods.status = 'closed'` and `closing_entry_id IS NOT NULL`.

**`test_reopen_fiscal_year_reverses_closing_entry`:**
1. Setup: FY 2025 closed (state as in the previous test).
2. Reopens FY 2025.
3. Asserts post-reopen: 4000 balance = -100,000, 5000 balance = 30,000, 3000 balance = X.
4. Asserts the reversal entry exists with `source_kind = 'period.close.reversal'`.
5. Asserts trial balance still balances.
6. Asserts a back-dated adjustment into FY 2025 now succeeds (where it failed while closed).

**`test_backdated_adjustment_into_closed_month_rejected`:**
1. Closes Sept 2025 (monthly).
2. Attempts `AdjustmentService.post()` with `posting_date = 2025-09-15`.
3. Asserts `AdjustmentError` with code `"period_locked"`.
4. Reopens Sept 2025.
5. Attempts the same adjustment again; succeeds.
6. Asserts the adjustment is posted with `posting_date = 2025-09-15`.

### D14 — The service, in outline

```python
class PeriodError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class PeriodCloseService:

    @classmethod
    def close_month(cls, *, year: int, month: int, user: User) -> AccountingPeriod:
        tenant_id = get_tenant_id()
        start = date(year, month, 1)
        end = _last_day_of_month(start)
        period = cls._get_or_create(
            tenant_id, "month", start, end,
            label=start.strftime("%b %Y"),
        )
        if period.status == "closed":
            raise PeriodError("already_closed")
        period.status = "closed"
        period.closed_at = utcnow()
        period.closed_by_user_id = user.id
        db.session.flush()
        return period

    @classmethod
    def close_year(cls, *, fiscal_year_start: date, user: User) -> AccountingPeriod:
        tenant_id = get_tenant_id()
        end = _add_year_minus_day(fiscal_year_start)   # fiscal year end
        period = cls._get_or_create(
            tenant_id, "year", fiscal_year_start, end,
            label=_fiscal_year_label(fiscal_year_start, end),
        )
        if period.status == "closed":
            raise PeriodError("already_closed")

        lines = _build_closing_entry_lines(tenant_id, fiscal_year_start, end)
        if lines:
            entry = GLService.post(
                source_kind="period.close",
                source_id=period.id,
                posting_date=end,
                lines=lines,
                tenant_id=tenant_id,
            )
            period.closing_entry_id = entry.id
        else:
            period.closing_entry_id = None   # no IS activity

        period.status = "closed"
        period.closed_at = utcnow()
        period.closed_by_user_id = user.id
        db.session.flush()
        return period

    @classmethod
    def reopen(cls, *, period: AccountingPeriod, user: User, reason: str) -> None:
        if period.status == "open":
            raise PeriodError("not_closed")
        if not reason or len(reason.strip()) < 15:
            raise PeriodError("reason_too_short")

        if period.period_type == "year" and period.closing_entry_id is not None:
            entry = JournalEntry.query.get(period.closing_entry_id)
            if entry.reversed_by_entry_id is not None:
                raise PeriodError("already_reversed")
            GLService.reverse(
                entry=entry,
                posting_date=entry.posting_date,
                reason=f"Period reopen: {reason.strip()}",
            )

        period.closing_entry_id = None
        period.closed_at = None
        period.closed_by_user_id = None
        period.status = "open"
        period.reopened_at = utcnow()
        period.reopened_by_user_id = user.id
        period.reopen_reason = reason.strip()
        db.session.flush()
```

`_build_closing_entry_lines()` implements D6's computation: for each IS account with a non-zero balance in `[start, end]`, emit a DR line (income, negative balance) or CR line (expense, positive balance); then net to 3000 as DR (loss) or CR (profit).

The `is_locked()` helper lives in `PeriodCloseService` and is called from `AdjustmentService.post()` before creating the adjustment row.

---

## Consequences

### Positive

- **Closing is real.** A fiscal year close actually zeroes the P&L and updates Retained Earnings. The balance sheet shows 3000 growing year over year, and the "Current Period Net Income" line resets to zero after each year-end.
- **Locking is granular.** A SACCO that closes monthly has month-level rigor; one that closes annually has year-level rigor. Neither is forced onto the other.
- **Reopening is auditable.** A reopen requires a reason, an actor, and a reversal entry. The audit log captures every close and reopen. The overrides report surfaces reopens alongside other manual activity.
- **The lock check is a service-layer concern.** `GLService.post()` stays a primitive. Callers that should respect locks do; callers that should bypass do. The architecture is preserved.
- **`fiscal_year_start_month` is reserved.** Phase 6 gets fiscal-year configurability without a migration. Phase 5 stays calendar-year (matching Uganda).
- **No seed data at provisioning.** Periods are created lazily; no ambiguity about what periods should exist for a tenant that started operating before they bought the platform.

### Negative

- **Reopening a year is a heavier operation than reopening a month.** A year reopen reverses the closing entry (a journal entry with many lines), then unlocks. A month reopen is just a status change. This is inherent to what each operation does — the year close did work that the reopen must undo — but it means the UX for "fix an error six months back" is: reopen the year, reopen the specific month, fix, re-close the month, re-close the year. Five steps. Not onerous, but more than "edit the row."
- **The lock check exists only in `AdjustmentService.post()` in Phase 5.** Any future service that posts a user-dated entry must add the check. This is a pattern, not a framework constraint. A new developer adding a posting service might forget. Mitigation: the discipline is documented in ADR-0043 §D10 (the amendment) and here; a Phase 6 item is to promote the lock check into a shared helper that any posting service calls.
- **Fiscal year changes are Phase 6.** A tenant that provisions with calendar year and later needs July–June must wait for Phase 6 (or be re-provisioned). The column is reserved, but the data handling for mid-history changes is not built. This is the right scope call: getting mid-history fiscal year changes right requires reclassifying retained earnings and potentially reversing/restating prior closes. Not Phase 5 work.
- **The compound closing entry can be long.** A tenant with 60 IS accounts (typical for a mid-sized SACCO with a customised chart) has a closing entry with 61 lines (60 DR/CR plus one for 3000). The `journal_lines` table stores 61 rows per year-end. Not a performance concern (once a year), but the general-ledger view for this entry is a long page.
- **Reopening does not cascade.** Reopening FY 2025 does not reopen Sept 2025 if Sept 2025 was closed. The user must reopen both if they need to. This is deliberate (D9), but it means the natural UX flow ("reopen everything, fix, close everything") is not a single button. Mitigation: the UI can offer a "reopen year and all its months" action that issues the multiple reopens with one confirmation and one reason; the backend does multiple individual reopens, each with its own audit trail.

### Neutral

- **Monthly close is optional.** A SACCO that closes years only gets the same protection at year granularity. The choice is theirs.
- **The closing entry posts on the fiscal year-end date.** This is standard accounting practice; the closing entry "belongs" to the last day of the year.
- **`period.close` is a `KNOWN_SOURCE_KINDS` entry.** Like all other source kinds, it is validated at `GLService.post()` time. A typo raises rather than creating an orphan entry.
- **The audit log captures close and reopen events.** No separate history table is needed; the audit listener already handles `accounting_periods` INSERT/UPDATE. A "period close history" view can be built later from the audit log if a real tenant needs it.
- **No undo for `close_month`.** Reopening a month is the undo, and it requires a reason and `period.reopen` permission. There is no "unclose without permission" path.
- **No auto-close on fiscal year-end.** The system does not close December on January 1st automatically. The accountant closes it explicitly. This is deliberate: an auto-close would ship an entry the accountant may not be ready to have in the journal. The `flask accounting close-year` CLI exists as a scriptable alternative for accountants who want to run it on a schedule.

---

## Alternatives rejected

### A — No period close; only a "lock through date" setting

A single `tenants.locked_through_date` field. No `accounting_periods` table. Entries with `posting_date <= locked_through_date` are rejected. Fiscal year closes are manual adjustments via `journal.adjustment.*`.

**Rejected.** This conflates two operations (lock, close) into one field, which implements neither well. A "locked through March 2026" setting cannot express "September was closed and reopened for a fix." A fiscal year close done via a manual adjustment has no `period.close` source kind, no way to reverse it cleanly (the manual reversal is `journal.adjustment.operating.reversal` — not obviously the reversal of a close), and no `closing_entry_id` linking the period to its entry. The `accounting_periods` table is small (one row per period, most tenants have ~24 rows) and worth its weight.

### B — Only fiscal year close; no monthly lock

Close the year, and that's it. No monthly locking.

**Rejected.** A SACCO that wants to lock September (because it was reconciled and audited) but keep October open (still being reviewed) cannot express this with only year-level locks. Monthly granularity is what real accountants use. Even if the modal tenant closes years only, the modal tenant is also the tenant most likely to grow into monthly close discipline.

### C — Auto-close months on the first of the next month

On Feb 1, close January automatically. The accountant can reopen if needed.

**Rejected.** Auto-closing means the first of every month has a "you must reopen last month to fix it" moment, which is worse than the current "you must close last month to lock it." Closing is a deliberate act of review; automating it undermines the review.

### D — Auto-close fiscal year on the 1st of the new fiscal year

Same as C, at year granularity.

**Rejected.** Same reasoning. The fiscal year close posts a journal entry (the closing entry). Auto-posting journal entries is exactly the pattern ADR-0028 §D6 rejected for money movements. Posting on a schedule is fine via cron (`flask accounting close-year`); posting because "it's now January" is not.

### E — No reopen; only forward corrections

Once a period is closed, it is closed forever. Corrections to closed periods must post to the current period as adjusting entries.

**Rejected.** This changes the accounting. A September error corrected in October makes September's books wrong forever. For a SACCO preparing UMRA returns that quote prior periods, this is not acceptable. Reopen-with-audit is standard practice (Sage 50, Xero, QuickBooks all have it). The alternative is that corrections happen via direct DB access with no audit trail, which is worse than the reopen-with-audit pattern.

### F — Reopen reverses the closing entry AND automatically reopens all months in the year

Reopening FY 2025 reopens Sept 2025 too. No need to reopen each month.

**Rejected.** Forces a cascade on re-close: after fixing, the user must re-close all 12 months plus the year. Worse than the explicit two-step. The user's workflow — "reopen only what I need to fix" — is preserved by not cascading.

### G — Month close posts a monthly closing entry

Each month's close zeros the IS accounts and posts to 3000, so that monthly balance sheets show 3000 including the month's result.

**Rejected.** This is not how accounting works. P&L accounts are annual; monthly closings would produce a balance sheet where 3000 grows every month and the income statement shows zero. The income statement's purpose is to show period activity; zeroing it monthly makes monthly income statements useless. The current design (monthly lock without closing entry, annual close with closing entry) is standard.

### H — `fiscal_year_start_month` changes mid-history

A tenant can change their fiscal year start at any time; the system reclassifies prior closes.

**Rejected for Phase 5.** Reclassifying prior closes is a substantial data operation: the old year-end's closing entry must be reversed, a new closing entry posted with the new boundaries, retained earnings adjusted, and prior reported periods invalidated. This is Phase 6 work. Phase 5 reserves the column but keeps it at 1 for all tenants. A tenant that provisions with a different value has it correct from day one; a tenant that changes mid-history waits for Phase 6.

---

## Migration numbering

`0042_period_close`. It creates:

- `accounting_periods` (strict RLS)
- `tenants.fiscal_year_start_month` column (default 1)

The forecast assumed ADR-0042 → `0038`, ADR-0043 → `0039`, ADR-0044 →
`0040`, ADR-0045 → `0041`. Migration `0038_fix_gl_account_types`
(Phase 4 seed-bug fix, landed after this forecast) claimed the `0038`
slot, pushing each subsequent ADR by one. Actual: ADR-0042 →
`0039_bank_reconciliation`, ADR-0043 → `0040_journal_adjustments` +
`0041_journal_adjustment_lines`, ADR-0044 → `0042_period_close`,
ADR-0045 → `0043_bank_gl_codes`. The renumbering followed ADR-0028's
landing-order precedent, as the forecast anticipated.

The `period.close` addition to `KNOWN_SOURCE_KINDS` and `CASH_FLOW_CATEGORY` is a code constant, not a migration.

---

## Implementation snapshot

| File | Role |
|---|---|
| `app/tenants/accounting/models.py` | `AccountingPeriod` model added alongside `GLAccount`, `JournalEntry`, `JournalLine`, `JournalAdjustment` |
| `app/tenants/accounting/services/period_close_service.py` | `close_month()`, `close_year()`, `reopen()`, `is_locked()`, `_build_closing_entry_lines()`; `PeriodError` |
| `app/tenants/accounting/services/adjustment_service.py` | Calls `PeriodCloseService.is_locked()` at the top of `post()`; raises `period_locked` |
| `app/tenants/accounting/forms.py` | `CloseMonthForm` (year, month), `CloseYearForm` (fiscal year), `ReopenForm` (reason) |
| `app/tenants/accounting/routes.py` | `/accounting/periods/...` routes |
| `app/tenants/accounting/templates/accounting/periods_list.html` | List with status badges, close/reopen buttons |
| `app/tenants/accounting/templates/accounting/period_detail.html` | Detail with close-entry link (for years), audit trail |
| `app/tenants/accounting/templates/accounting/period_close.html` | Close form |
| `app/tenants/accounting/templates/accounting/period_reopen.html` | Reopen form with reason |
| `app/tenants/accounting/services/gl_service.py` | `KNOWN_SOURCE_KINDS` gains `period.close` |
| `app/tenants/reports/classification.py` | `CASH_FLOW_CATEGORY` gains `period.close` |
| `app/tenants/reports/services/period.py` | `prior_fiscal_year_end()` now reads `fiscal_year_start_month`; hardcoded Dec 31 removed |
| `app/core/security/rbac.py` | `_PHASE5_PERIOD_PERMISSIONS` constant |
| `app/core/templates/layouts/base.html` | "Periods" sidebar section (under Accounting), gated on `period.close` |
| `app/core/tenancy/provisioning.py` | `provision_tenant(..., fiscal_year_start_month: int = 1)` accepts the parameter |
| `app/tenants/tenants/services/tenant_service.py` | `update()` refuses to change `fiscal_year_start_month` in Phase 5 |
| `app/cli.py` | `flask accounting close-month YYYY-MM`, `flask accounting close-year YYYY`, `flask accounting reopen-period ID --reason "..."` |
| `migrations/versions/0042_period_close.py` | `accounting_periods` + `tenants.fiscal_year_start_month`; strict RLS |
| `tests/unit/test_period_close_service.py` | `close_month`, `close_year`, `reopen`, `is_locked`, `_build_closing_entry_lines` in isolation |
| `tests/unit/test_fiscal_year_bounds.py` | `_fiscal_year_bounds`, `prior_fiscal_year_end` across FY start months and leap years |
| `tests/integration/test_period_close.py` | Exit criteria; lock check; reopen reversal; audit |
| `tests/integration/test_period_close_rls.py` | `pg_policy` inspection; cross-tenant isolation |

### The closing-entry builder, in outline

```python
def _build_closing_entry_lines(
    tenant_id: int, start: date, end: date,
) -> list[dict]:
    """Return DR/CR lines to zero all IS accounts in [start, end]."""
    rows = db.session.execute(
        text("""
            SELECT ga.code,
                   SUM(jl.debit) - SUM(jl.credit) AS balance
            FROM journal_lines jl
            JOIN journal_entries je ON je.id = jl.entry_id
            JOIN gl_accounts ga ON ga.id = jl.account_id
            WHERE je.tenant_id = :tid
              AND je.posting_date BETWEEN :start AND :end
              AND ga.type IN ('income', 'expense')
            GROUP BY ga.code
            HAVING SUM(jl.debit) - SUM(jl.credit) <> 0
        """),
        {"tid": tenant_id, "start": start, "end": end},
    ).fetchall()

    lines: list[dict] = []
    total_dr = Decimal("0")
    total_cr = Decimal("0")
    for row in rows:
        balance = row.balance
        if balance < 0:              # income; DR to zero
            lines.append({"code": row.code, "debit": -balance})
            total_dr += -balance
        else:                        # expense; CR to zero
            lines.append({"code": row.code, "credit": balance})
            total_cr += balance

    net = total_dr - total_cr
    if net > 0:
        lines.append({"code": "3000", "credit": net})
    elif net < 0:
        lines.append({"code": "3000", "debit": -net})
    # else: no 3000 line; entry is balanced as-is

    return lines
```

The `ga.type IN ('income', 'expense')` filter excludes 1090 (type `asset (contra)`) automatically; no explicit code exclusion is needed.

### The lock check, in outline

```python
# In PeriodCloseService

@classmethod
def is_locked(cls, tenant_id: int, posting_date: date) -> bool:
    """Return True if posting_date falls inside any closed period."""
    for period_type in ("month", "year"):
        row = AccountingPeriod.query.filter(
            AccountingPeriod.tenant_id == tenant_id,
            AccountingPeriod.period_type == period_type,
            AccountingPeriod.status == "closed",
            AccountingPeriod.start_date <= posting_date,
            AccountingPeriod.end_date >= posting_date,
        ).first()
        if row is not None:
            return True
    return False
```

### Integration with AdjustmentService

```python
# In AdjustmentService.post(), at the top of the method

if PeriodCloseService.is_locked(get_tenant_id(), posting_date):
    raise AdjustmentError(
        "period_locked",
        f"Posting date {posting_date} is inside a closed period.",
    )
```

---

## Amendments to adjacent ADRs

**ADR-0041 §D7** stated "prior fiscal year-end (December 31 of the year preceding the as-of date)". This is now amended to read the tenant's `fiscal_year_start_month` via `prior_fiscal_year_end()` (D3). For all Phase 5 tenants (who have `fiscal_year_start_month = 1`), the rendered output is identical to the literal. A future Phase 6 tenant with a non-January fiscal year start gets the correct computed prior year-end automatically.

The amendment is applied in ADR-0041's implementation (the reports module commit), not by rewriting ADR-0041's text.

**ADR-0041 §D6** classified `journal.adjustment` as `operating`. This ADR adds `period.close` to the same constant. The `journal.adjustment` line remains (until ADR-0043 replaces it with three subtypes). The `period.close` line is added.

**ADR-0043 §D10** stated "when ADR-0044 ships and introduces `accounting_periods`, `AdjustmentService.post()` gains a lock check." That lock check lands here (D8). The implementation is a one-line call to `PeriodCloseService.is_locked()` at the top of `AdjustmentService.post()`.

**ADR-0041 §D4** stated that the "Current Period Net Income" line on the balance sheet is "the same computed value the income statement reports for the period from the first day of the current fiscal year through the as-of date." After year close, the IS accounts are zero (post-closing-entry), so this line is zero. The line's semantics do not change; the computation continues to read live IS balances, which are zero after close. The line naturally shows zero for a closed year and the year-to-date value for an open year. This matches ADR-0041 §D4's description and needs no amendment.

---

## Revisit criteria

This decision should be revisited if:

- **A real tenant needs mid-history fiscal year changes.** ADR-0044 defers this to Phase 6. When Phase 6 ships, the migration adds the UI and the data handling (reclassification of retained earnings, reversal of affected closes).
- **A real tenant needs quarterly closes** (a lock event for Q1, Q2, Q3, Q4 in addition to years and months). Quarterly close is currently not a lock event; a quarterly report is a range query. If a tenant wants quarterly lock, the `period_type` enum gains `quarter` and the logic generalizes trivially.
- **The lock check is forgotten by a new posting service.** If a future service adds a user-dated posting path and omits the `is_locked()` call, we have a bug. A shared helper (`assert_not_locked(tenant_id, posting_date)`) called from a base class or a decorator would make this impossible. Not needed at Phase 5 volumes (only `AdjustmentService` needs it in Phase 5); consider it if the list grows to three or more services.
- **A tenant wants a snapshot view of a closed period "as it was."** Phase 5 does not offer this — the balance sheet reads the current journal. A snapshot view is a Phase 6+ concern.
- **The compound closing entry's line count becomes a performance concern.** At hundreds of accounts, the closing entry is hundreds of lines. Not a problem once a year. If a tenant's chart grows to thousands of IS accounts (pathological), the entry is long but manageable. No action needed.
- **A regulator mandates a specific format for the closing entry.** UMRA has not published one. If it does, the entry's shape may need adjustment. This is a Phase 9 concern (UMRA returns).

None of these is on the Phase 5 roadmap except potentially the second item (quarterly lock), which is a trivial extension.

---

## References

- ADR-0028 — GL posting timing and schema placement (§D4: journal entries are immutable; the reversal is the only correction path; the closing entry follows this rule)
- ADR-0037 — Loan GL posting map (`KNOWN_SOURCE_KINDS`, `_validate_source_kind`, automatic `.reversal` handling)
- ADR-0041 — Financial statement formats (§D4 balance sheet split; §D6 `CASH_FLOW_CATEGORY`; §D7 comparative periods)
- ADR-0043 — Manual journal entries (§D10 lock check amendment; `AdjustmentService.post()` is the caller of the lock check)
- `app/tenants/accounting/services/gl_service.py` — `KNOWN_SOURCE_KINDS`, `post()`, `reverse()`
- `app/tenants/reports/classification.py` — `CASH_FLOW_CATEGORY`
- `app/tenants/reports/services/period.py` — `ReportPeriod`, `prior_fiscal_year_end()`
- `app/core/security/rbac.py` — `_PHASE5_PERIOD_PERMISSIONS`
- `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`, `provision_tenant()`
- `docs/18_blueprint_conventions.md` §27 — source-kind validation is a boundary
- `docs/phase4_complete.md` §17 — the RLS-policy test discipline

---

## Revision R1 — 2026-10-21 (pre-implementation)

Added before implementation, after a pre-flight drift check against
shipped code. Same discipline as ADR-0043's R2: catch drift before the
tag, not after.

**D3 correction.** The `fiscal_year_start_month` column already exists
on `tenant_configs` (`INTEGER NOT NULL DEFAULT 1`, CHECK 1..12), added
by migration `0001_initial` in Phase 0. It is *not* on `tenants`, and no
Phase 5 migration adds it. Read D3 with that substitution: the column
lives on `tenant_configs`, and `PeriodCloseService` reads it from there.
The "Phase 5 semantics" paragraph in D3 still applies (default 1, no UI
to change after provisioning, `TenantService.update()` refusal).

**D3 amendment to ADR-0041 — already landed.** The `prior_fiscal_year_end`
function described in D3's "Amendment to ADR-0041 §D7" shipped in Phase 5
Part 1 at `app/tenants/reports/services/period.py:97`. D3's phrasing
("the implementation commit ... lands before or alongside this ADR") is
historical; the function is already parameter-driven and correct.

**Migration number.** Renamed `0040_period_close` → `0042_period_close`
throughout, matching landing order: `0039_bank_reconciliation`,
`0040_journal_adjustments`, `0041_journal_adjustment_lines` (Phase 5
Parts 2-3), then `0042_period_close` (Part 4). The "Migration numbering"
section's analysis of "if ADR-0043 lands before this ADR" is historical;
the landing order is settled.

**Implementation-snapshot path drifts** (corrected at implementation time):

- `app/tenants/accounting/services/adjustment_service.py` is actually at
  `app/tenants/journal_adjustments/services/adjustment_service.py` —
  journal_adjustments is a sibling of accounting, not a sub-package
  (per ADR-0043 R2).
- `app/tenants/tenants/services/tenant_service.py` is actually at
  `app/platform/tenants/services/tenant_service.py` (a platform module,
  not a tenant sub-package).

**D3 — the `TenantService.update()` refusal is not implemented (R1
follow-up).** D3 states "`TenantService.update()` refuses to change
`fiscal_year_start_month` in Phase 5." `TenantService` at
`app/platform/tenants/services/tenant_service.py` has no `update()`
method — it exposes `suspend()`, `activate()`, `set_plan()`, and no
general field-editing path. The refusal is therefore vacuous rather
than unimplemented: there is no code path that can change
`fiscal_year_start_month` after provisioning. When a future ADR adds a
tenant-settings UI (and therefore a method that writes tenant fields),
that method must carry the guard. Recorded here so the absence is not
mistaken for a gap.

**What R1 does *not* claim exists.** The following are Part 4 deliverables
planned by this ADR, not shipped state: `accounting_periods` table,
`period_close_service.py`, `CloseMonthForm`/`CloseYearForm`/`ReopenForm`,
`/accounting/periods/...` routes, period templates, `period.close` source
kind, `period.close` cash-flow category, `_PHASE5_PERIOD_PERMISSIONS`,
"Periods" sidebar section, `provision_tenant(fiscal_year_start_month=...)`
parameter, `flask accounting close-month/close-year/reopen-period` CLI
commands. R1 only corrects the pre-existing state that D3 and the
implementation snapshot previously described incorrectly.

D1, D2, D4-D14 unchanged. The design decisions still hold; only the
implementation facts around them were stale.

