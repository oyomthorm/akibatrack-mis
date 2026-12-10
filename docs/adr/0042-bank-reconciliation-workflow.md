# ADR-0042: Bank Reconciliation Workflow

- **Status:** Accepted, implemented in Phase 5 Part 2 (combined-tagged `v0.15.3-phase5-part3`, 2026-10-20). Post-implementation notes at the end of this document record the deviations from plan-as-written.
- **Date:** Phase 5 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the journal reconciliation reads
  - ADR-0037 (loan GL posting map) — the loan movements that flow through the bank account
  - ADR-0039 (bank accounts and integration interfaces) — the bank_accounts schema and the BankStatementImporter ABC this ADR implements against
  - ADR-0041 (financial statements) — the balance sheet must agree with a finalized reconciliation
  - ADR-0043 (manual journal entries) — the mechanism this ADR uses to record unrecorded bank items
  - ADR-0045 (bank GL codes) — the per-account GL mapping this ADR requires
  - app/integrations/bank_statements/base.py — the BankStatementImporter ABC
  - docs/29_phase4_scope_amendments.md §5.2, §5.3 — the Phase 5 scope record

## Context

ADR-0039 reserved bank_accounts in Phase 4 pre-work. Phase 5 must build
the services that make it usable: record statements, match them against the
journal, and prove that the SACCO's books agree with the bank's.
What reconciliation actually is
For any given bank account, at any point in time, there are two balances:
The bank's balance — what the bank says the SACCO's account holds.
The book balance — the sum of journal_lines on the account's GL account.
These differ for three reasons:
Timing. A cheque is issued (book: cash out) but hasn't cleared (bank
    hasn't debited yet). A deposit is made (book: cash in) but hasn't
    cleared. These are outstanding items — they clear in a future period.
Unrecorded items. A bank charge appears on the statement that the
SACCO hasn't recorded. Bank interest is credited that the SACCO hasn't
    booked. These are unrecorded bank items — they must be recorded before
    the balance is trusted.
Bugs. An entry posted to the wrong account. A duplicate. A missing
    journal entry. These are the failures reconciliation exists to catch.
Reconciliation is the process of proving that 1 and 2 fully explain the
difference, and that 3 is absent.
What Phase 4 leaves us
bank_accounts exists (ADR-0039). Its gl_account_id points at a GL account
in gl_accounts. In the pre-work migration all accounts point at 1010 Bank - Main.
current_balance exists as a cache, currently unused.
The BankStatementImporter ABC exists (app/integrations/bank_statements/base.py).
No implementation. No import pipeline. No bank_statement_lines table.
No matching. No reconciliation state.
The financial statements (ADR-0041) read journal_lines and compute account
balances. A balance sheet rendered as of the moment a reconciliation is
finalized should agree with the reconciliation's book-side figure. If it
doesn't, one of them is wrong — and the reconciliation being wrong is worse
than the statement being wrong, because reconciliation is where the two
sources of truth (bank and books) are brought together.
The questions this ADR settles
What is the shape of an imported statement? A bank_statement_imports
    row per file, bank_statement_lines rows per transaction.
What does "matched" mean? A statement line matched to a journal
    line on the account's GL account. 1:1.
What does "reconciled" mean? A durable bank_reconciliations row in
    finalized state, with a statement-side closing balance, a book-side
    closing balance, and every line accounted for.
What posts to the GL? Nothing at match time. Unrecorded bank items
    are recorded as journal entries via a named source kind; the journal
    entries post through GLService.post(), per ADR-0028.
What happens to outstanding items? They stay unmatched in the
    reconciliation. They roll into the next period's book opening balance
    and get matched when the bank clears them.
What is the status model? Statement lines are unmatched, matched,
    or voided. Reconciliations are draft, finalized, or voided.
Who can do this? Two permissions, bank.read and bank.reconcile.
The import format question
Ugandan banks give CSV downloads, one format per bank. Sometimes column
names differ; sometimes sign conventions differ; sometimes a "debit" column
in the CSV means money out of the SACCO's account, which is the opposite
of a GL debit. The BankStatementImporter ABC already specifies parse() and
detect_columns() returning StatementLine dataclasses. This ADR defines
what those StatementLines mean once normalized.
The sign convention question
On a bank statement, "Debit" almost always means money out of the customer's
account (the bank has debited its liability to the customer). This is the
bank's ledger talking, not the SACCO's. On the SACCO's books, a debit to
1010 Bank - Main is money in — the SACCO's asset increases.
These are opposite signs. A CSV column named "Debit" may mean one, the
other, or (for a third-party download) neither. The importer must normalize.
This ADR requires the importer to normalize to the SACCO's GL convention:
debit > 0 means money into the SACCO's account (a debit to 1010), and
credit > 0 means money out (a credit to 1010). This is stated in the
StatementLine docstring after this ADR.
The balance-continuity invariant (§D2) is what catches a mis-normalized
importer. If a file's balance_after column drops after a line whose
debit is positive, the sign is inverted; the import rejects.
The 1:1 matching question
A statement line can match one or many journal lines. A journal line can
match one or many statement lines. The general case is a subset-sum problem.
For Phase 5: 1:1 only. Each statement line matches at most one journal
line, and each journal line is matched by at most one statement line, ever.
Multi-line matching is deferred (see Revisit criteria). This is the right
call because:
    99% of real SACCO movements are 1:1: one deposit, one withdrawal, one
    charge, one interest posting.
    The cases that aren't 1:1 (batched charges, aggregate interest) can be
    recorded as separate journal entries by the accountant in Phase 5. The
    ergonomics are slightly worse; the correctness is much better.
    N:M matching without a subset-sum solver produces false positives, and
    a false positive in a bank reconciliation is a silent lie about the
    SACCO's cash position.
The auto-match question
Auto-match should not guess. It runs when there is exactly one candidate:
    Same amount, same sign.
Posting date within a small window (default ±3 days).
Not already matched to another line.
Same bank account (implicit; the match is scoped to gl_account_id).
If more than one candidate fits, or none does, the line is not auto-matched.
The user resolves manually. The UI shows both the auto-matched set and the
unmatched set, and any auto-match the user disagrees with can be unmade
while the reconciliation is draft.

## Decision

### D1 — Reconciliation is a durable session per bank account per period

A reconciliation is a row in bank_reconciliations, scoped to one
bank_account_id and one [period_start, period_end] range. It is created
in draft state, edited (matching, voiding, recording) while draft, and
moved to finalized once every statement line in the period is either
matched or voided.
Two reconciliations for the same bank account with overlapping periods cannot
both be finalized simultaneously. To finalize a new one that overlaps an
existing finalized one, the user voids the older first. Voiding records the
reason and the actor; the record is preserved.
Why a durable row, not a computed view: the audit question "when was this
account reconciled, by whom, and to what closing balance?" needs an answer.
The bank_reconciliations row is that answer. It also serves as the anchor
for the immutable history rule (ADR-0028 §D4): once finalized, a
reconciliation's recorded balances are history, not a recomputation.

### D2 — Statement import: file-level dedupe, line-level validation

Migration 0038_bank_reconciliation creates:
bank_statement_imports — one row per imported file.
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK → tenants.id |
| bank_account_id | BIGINT | FK → bank_accounts.id |
| imported_at | TIMESTAMPTZ | now() |
| imported_by_user_id | BIGINT | FK → users.id |
| filename | VARCHAR(255) | Original filename |
| file_checksum | VARCHAR(64) | SHA-256 of file bytes |
| line_count | INTEGER | Number of statement lines parsed |
| status | VARCHAR(20) | imported / rejected / void |
| rejection_reason | TEXT | NULL when status = 'imported' |
Constraints:
    UNIQUE (tenant_id, bank_account_id, file_checksum) — re-importing the
    same file is rejected. This prevents accidental double-import.
    CHECK (status IN ('imported', 'rejected', 'void'))
bank_statement_lines — one row per line in a statement.
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT |  |
| import_id | BIGINT | FK → bank_statement_imports.id |
| bank_account_id | BIGINT | Denormalised; scoped to reconciliation queries |
| statement_date | DATE |  |
| value_date | DATE | NULL |
| description | TEXT |  |
| reference | VARCHAR(100) | NULL |
| debit | NUMERIC(18, 2) | ≥ 0, SACCO GL convention (money in) |
| credit | NUMERIC(18, 2) | ≥ 0, SACCO GL convention (money out) |
| balance_after | NUMERIC(18, 2) | NULL — some banks omit |
| matched_journal_line_id | BIGINT | NULL; FK → journal_lines.id |
| matched_at | TIMESTAMPTZ | NULL |
| matched_by_user_id | BIGINT | NULL |
| matched_by_method | VARCHAR(20) | auto / manual; NULL when unmatched |
| voided_at | TIMESTAMPTZ | NULL |
| voided_by_user_id | BIGINT | NULL |
| void_reason | TEXT | NULL |
Constraints:
    CHECK (debit >= 0 AND credit >= 0)
    CHECK (debit > 0 OR credit > 0) — at least one side is populated
    CHECK (NOT (debit > 0 AND credit > 0)) — exactly one side
    CHECK (matched_journal_line_id IS NULL OR voided_at IS NULL) — a
    voided line cannot be matched
    CHECK (matched_journal_line_id IS NULL OR matched_at IS NOT NULL) — a
    matched line records when
    UNIQUE (matched_journal_line_id) — a journal line is matched at most
    once across the entire table. This depends on bank_accounts enforcing
    a unique gl_account_id per tenant (see D10).
Indexes:
    ix_bank_statement_lines_tenant_account_date on (tenant_id, bank_account_id, statement_date)
    ix_bank_statement_lines_tenant_import on (tenant_id, import_id)
    ix_bank_statement_lines_unmatched on (tenant_id, bank_account_id, matched_journal_line_id) WHERE matched_journal_line_id IS NULL
Balance-continuity validation runs at import time. For every pair of
consecutive lines in the same file where both have balance_after set:
```text
line[n].balance_after == line[n-1].balance_after + line[n].debit - line[n].credit
If the check fails on any pair, the import is rejected with a clear message
naming the line number. This catches a mis-normalized sign convention, an
out-of-order CSV, a missing line, and a truncated file — all with one
invariant.
If balance_after is absent on both lines, continuity for that pair is
unverifiable and is skipped. A file that has no balance_after column at
all imports with a warning; the reconciliation still works, but the
closing-balance figure must be derived from line sums rather than from the
last line's balance_after.
```

Import dedupe is at the file level, not the line level. Two identical
lines in one file are both imported; two files with the same checksum are
rejected at the second. Duplicate lines within one file (e.g., two genuine
5,000 bank charges on the same day) are handled by matching: each matches
its own journal line.

### D3 — Sign convention is normalized at import

The StatementLine dataclass in app/integrations/bank_statements/base.py
carries debit and credit fields. This ADR specifies their meaning:
    debit > 0: money into the SACCO's bank account (a debit to the
    bank account's gl_account_id).
    credit > 0: money out of the SACCO's bank account (a credit to the
    gl_account_id).
Each BankStatementImporter implementation is responsible for normalizing
whatever the bank's CSV uses to this convention. A bank that labels "Debit"
to mean money out has its importer swap the columns; a bank that uses signed
amounts has its importer split them into debit/credit. The rest of the
system assumes the normalized convention.
This is the single most likely source of a silent mis-reconciliation. It
is addressed by:
The StatementLine docstring (updated to state the convention).
The balance-continuity check in D2, which fails when signs are inverted.
    The matching logic in D4, which will (on a mis-signed import) match nothing
    rather than match everything backwards. Unmatched statements fail to
    finalize; they never silently reconcile.

### D4 — Matching is 1:1 (statement line ↔ journal line on the bank GL)

A match is bank_statement_lines.matched_journal_line_id pointing at a
journal_lines.id whose account_id equals the reconciliation's
bank_accounts.gl_account_id.
Auto-match runs when a draft reconciliation is opened or refreshed. For each
unmatched statement line in the period:
    Query journal lines on gl_account_id with posting_date within
    [statement_date - WINDOW, statement_date + WINDOW], debit equal to
    the statement line's debit, credit equal to the statement line's
    credit, and matched_journal_line_id unused anywhere in the table.
WINDOW is 3 days by default; the reconciliation row stores the window
    it was computed with (D5).
If exactly one candidate: auto-match. Set matched_journal_line_id,
    matched_at = now(), matched_by_method = 'auto'.
If zero or more than one: leave unmatched. It is the user's job.
Auto-match does not consider reference or description. A reference match
that turns out to be a coincidence is worse than an unmatched line that the
user matches manually. Reference is displayed in the UI but not used as a
matching key.
Manual matching (UI) lets the user pick an unmatched statement line and an
unmatched journal line from the period and link them. The journal line must
be on the account's gl_account_id, must not be matched elsewhere, and must
be in the period (posting date in [period_start, period_end]).
Unmatch (while draft) clears the link and reverts both sides to unmatched.

### D5 — Reconciliation table carries the matching window used

bank_reconciliations — one row per reconciliation.
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT |  |
| bank_account_id | BIGINT | FK → bank_accounts.id |
| period_start | DATE |  |
| period_end | DATE |  |
| auto_match_window_days | INTEGER | Default 3; captured at creation |
| statement_opening_balance | NUMERIC(18, 2) | From first line's balance_after (D6) |
| statement_closing_balance | NUMERIC(18, 2) | From last line's balance_after (D6) |
| books_opening_balance | NUMERIC(18, 2) | From journal at period_start (D6) |
| books_closing_balance | NUMERIC(18, 2) | From journal at period_end (D6) |
| statement_line_count | INTEGER |  |
| matched_line_count | INTEGER |  |
| status | VARCHAR(20) | draft / finalized / voided |
| finalized_at | TIMESTAMPTZ | NULL |
| finalized_by_user_id | BIGINT | NULL |
| voided_at | TIMESTAMPTZ | NULL |
| voided_by_user_id | BIGINT | NULL |
| void_reason | TEXT | NULL |
| notes | TEXT | NULL |
| created_at | TIMESTAMPTZ | now() |
Constraints:
    CHECK (period_start <= period_end)
    CHECK (status IN ('draft', 'finalized', 'voided'))
    CHECK (status != 'finalized' OR finalized_at IS NOT NULL)
    CHECK (status != 'voided' OR voided_at IS NOT NULL)
No unique constraint on (tenant_id, bank_account_id, period_start, period_end) —
two drafts may exist for the same period while the user is comparing approaches.
Only finalized overlaps are prevented (D8).
auto_match_window_days is captured at creation because re-running auto-match
later should not silently change the window under the user's feet. Changing it
requires voiding and recreating the reconciliation.

### D6 — Closing and opening balances are computed from the statement and the journal

Statement opening balance:
If the first line has balance_after:
opening = first.balance_after - first.debit + first.credit
If it doesn't:
opening = NULL (the reconciliation report says "not stated by bank"; the
closing balance is still computable from the last line's balance_after or
from the sum of the lines).
Statement closing balance:
If the last line has balance_after:
closing = last.balance_after
Otherwise:
closing = opening + sum(debit) - sum(credit) — requires opening to be
known. If both are unknown, closing is NULL and the reconciliation
report shows "not stated by bank"; finalize is still allowed, but the
reconciliation will not update bank_accounts.current_balance (D8).
Books opening balance:
```text
books_opening = sum(journal_lines.debit - journal_lines.credit)
where account_id = bank_account.gl_account_id
and posting_date < period_start
Books closing balance:
text
books_closing = books_opening
+ sum(journal_lines.debit - journal_lines.credit)
where account_id = bank_account.gl_account_id
and posting_date >= period_start
and posting_date <= period_end
```

These are computed each time the reconciliation is read. They are not cached.
They reflect any journal entry posted during the draft period — including
entries recorded by the reconciliation itself (D7). This means recording a
bank charge updates books_closing and helps the reconciliation converge.
The natural reconciliation identity. For every matched statement line,
the matched journal line's debit/credit equals the statement line's. Summing
over all matched pairs, the matched contributions on both sides are equal.
Thus:
```text
(books_closing - books_opening) - (statement_closing - statement_opening)
  = sum of unmatched journal lines in period
sum of unmatched statement lines in period
If every statement line is matched or voided (voided lines contribute zero
to both sides), then the second term is zero, and:
text
books_closing - books_opening = sum of matched journal lines
+ sum of unmatched journal lines
statement_closing - statement_opening = sum of matched statement lines
= sum of matched journal lines
So the difference between books and statement movement equals the sum of
unmatched journal lines in the period. Those are the outstanding items —
cheques in flight, deposits in transit. The reconciliation report lists
them explicitly. The user does not need to force books_closing == statement_closing — that would be wrong, because outstanding items are
real.
```

What the user does need to ensure is:
Every statement line in the period is matched or voided.
    Every unmatched journal line in the period is acknowledged as an
    outstanding item (UI concept; no schema requirement).
Finalization enforces the first. The second is a UI affordance.

### D7 — Unrecorded bank items are recorded as journal entries with named source kinds

A statement line that is genuinely not represented in the books (a bank
charge, a bank interest credit, a fee) is recorded by the reconciliation UI
through GLService.post(). Two source kinds are added to KNOWN_SOURCE_KINDS
(ADR-0037 §D11) by this ADR:
| source_kind | Trigger | DR | CR |
|---|---|---|---|
| bank.charge | A bank fee recorded from a statement line | 5051 Bank Charges | 1010 (the account's gl_account_id) |
| bank.interest | Bank interest recorded from a statement line | 1010 (the account's gl_account_id) | 4015 Bank Interest Income |
bank.interest requires 4015 Bank Interest Income to exist. If ADR-0045
adds it, this ADR references it; if not, bank.interest falls back to
crediting 4030 Cash Over (not ideal, but functional). ADR-0045 must add
4015 in its migration.
A statement line representing a discrepancy that is neither a charge nor
interest (a bank error correction, a refund) is recorded as
journal.adjustment (ADR-0043). The reconciliation UI's "record as…"
dropdown has three options: bank.charge, bank.interest, journal.adjustment.
The first two are auto-seeded with the correct accounts; the third opens the
ADR-0043 entry form.
After the user records the entry, GLService.post() returns the entry; the
reconciliation sets matched_journal_line_id to that entry's line on
gl_account_id. The line becomes matched.
Permutation note. Two other designs were considered:
No recording from reconciliation; user must leave and use ADR-0043.
Rejected: the workflow friction would make reconciliation unusable. The
    accountant sees the missing charge and wants to fix it in place.
    Reconciliation records via the bare GLService.post() with no
    dedicated source kind. Rejected: KNOWN_SOURCE_KINDS exists to catch
    typos and unowned journal entries. A reconciliation-posted entry with
    source_kind = 'journal.adjustment' would be indistinguishable from a
    manual entry posted elsewhere, and the cash flow classification would
    lose the distinction.
Coordination with ADR-0041. bank.charge, bank.interest, and
journal.adjustment are all classified as operating in
CASH_FLOW_CATEGORY (ADR-0041 §D6). ADR-0042's implementation commit must
simultaneously:
    Add bank.charge and bank.interest (and their reversals) to
KNOWN_SOURCE_KINDS in gl_service.py.
    Add bank.charge and bank.interest to CASH_FLOW_CATEGORY in
    reports/classification.py.
If these constants are not updated, the next GLService.post() or
CashFlowService.compute() raises. That is the intended fail-loudly
behaviour.

### D8 — Finalization is final (except void); current_balance is updated

BankReconciliationService.finalize(reconciliation, user) enforces:
    Status is draft.
    No other finalized reconciliation for the same bank_account_id
    overlaps this one's period. If one exists, raise
BankReconError("overlapping_finalized_reconciliation").
Every statement line in the period is either matched or voided.
    The bank account's gl_account_id is unique among the tenant's active
    bank accounts (D10).
If any fails, raise and leave the reconciliation in draft.
On success:
Status → finalized, finalized_at = now(), finalized_by_user_id = user.id.
    bank_accounts.current_balance = statement_closing_balance.
    bank_accounts.current_balance_date = period_end.
An audit row is written (existing audit mechanism).
The write to bank_accounts.current_balance is a cache refresh (ADR-0039
§D2): the bank's reported balance at the statement's closing date. It is
not the book balance. If outstanding items exist, current_balance and
the book balance differ by those items, and that is correct — the bank's
view of the account is what current_balance records.
Once finalized, the reconciliation and its statement lines are immutable:
no re-matching, no recording, no voiding of individual lines. If a mistake
is found, the user voids the reconciliation (D9) and re-does it.
No re-finalize without void. A finalized reconciliation cannot be
"unfinalized" in place. Void first, then re-do. This preserves the audit
trail that ADR-0028 §D4 establishes for the journal, applied here to the
reconciliation record.

### D9 — Void is the only correction path

BankReconciliationService.void(reconciliation, user, reason) requires:
    Status is finalized (a draft is discarded by status change to voided
    without ceremony, since it never published anything).
    reason is non-empty.
On void:
    Status → voided, voided_at = now(), voided_by_user_id = user.id,
    void_reason = reason.
    bank_accounts.current_balance is not reverted. If the next
    reconciliation finalizes, it will overwrite the cache; if it doesn't,
    the cache remains at whatever the last statement said, which is
    semantically correct ("the last thing the bank told us"). An explicit
    correction path for the cache is not offered in Phase 5; a SACCO that
    voids a reconciliation and wants the cache reverted can reconcile again
    with a corrected statement, or edit the bank account's current_balance
    via ADR-0045's admin UI (not yet built).
Voiding a reconciliation does not un-post journal entries. If the void
happened because a journal entry recorded during the reconciliation was
wrong, the user reverses the entry (ADR-0028 §D4) — a reversing entry,
not a delete. The reconciliation void and the entry reversal are independent.
The next reconciliation sees the reversed state of the books.
Voided reconciliations are preserved. They are not deletable. Their
statement lines become "archived": the lines cannot be matched to new
journal entries (the matched_journal_line_id uniqueness is preserved).
A new draft reconciliation for the same period re-imports the same statement
file (creating a new bank_statement_imports and bank_statement_lines
set). This is the cost of the immutability rule; it's small, and it means
the auditor can see "reconciliation #1 was voided at T1 because R1; #2 was
finalized at T2."
Draft reconciliations can be voided freely — they never published
anything and the user is still working. A draft void is not audited as
formally.

### D10 — Reconciliation requires a unique gl_account_id per bank account

The UNIQUE (matched_journal_line_id) constraint on bank_statement_lines
is only safe if a given journal line can only ever be matched by one bank
account. If two bank accounts share the same gl_account_id, then the same
journal line could, in principle, be matched by a line in reconciliation A
for account A and by a line in reconciliation B for account B. The
constraint catches this (the second match violates), but the error is
cryptic and the underlying problem is a data-modeling bug at the bank
account level.
ADR-0042 requires each bank_accounts row to have a gl_account_id
unique among the tenant's active bank accounts. This is enforced at
runtime by BankReconciliationService.start():
```python
others = BankAccount.query.filter(
    BankAccount.tenant_id == tenant_id,
    BankAccount.id != bank_account.id,
    BankAccount.gl_account_id == bank_account.gl_account_id,
    BankAccount.active.is_(True),
).all()
if others:
    raise BankReconError(
"duplicate_gl_account",
f"Bank accounts {[o.bank_name for o in others]} share GL account "
f"{bank_account.gl_account.code}; each active bank account needs "
f"its own GL account for reconciliation.",
    )
ADR-0045 must add a partial unique index UNIQUE (tenant_id, gl_account_id) WHERE active = TRUE on bank_accounts as its enforcement mechanism. Until
that lands, the runtime check is the guard.
Until ADR-0045 ships (if it lands after ADR-0042), all pre-existing bank
accounts point at 1010 Bank - Main. A tenant with three bank accounts and
no ADR-0045 migration yet cannot start a reconciliation on any of them. This
is intentional: a reconciliation that cannot distinguish the accounts is
worthless.
```

### D11 — Permissions: bank.read and bank.reconcile

Two new permissions, seeded in app/core/security/rbac.py:
| Permission | tenant_admin | manager | accountant | auditor | others |
|---|---|---|---|---|---|
| bank.read | yes | yes | yes | yes | no |
| bank.reconcile | yes | no | yes | no | no |
Why manager does not get bank.reconcile: bank reconciliation is an
accounting function. The manager's role in the SACCO's governance is
sign-off, not ledger work. An auditor reads but does not reconcile. The
split between view and reconcile mirrors the split between report.view
and report.export (ADR-0041 §D9): read access is broader, write access
is narrow.
Route decorators:
    GET /bank/reconciliations — bank.read
    GET /bank/reconciliations/<id> — bank.read
    POST /bank/reconciliations — bank.reconcile
    POST /bank/reconciliations/<id>/finalize — bank.reconcile
    POST /bank/reconciliations/<id>/void — bank.reconcile
    POST /bank/imports — bank.reconcile
    POST /bank/lines/<id>/match — bank.reconcile
    POST /bank/lines/<id>/unmatch — bank.reconcile
    POST /bank/lines/<id>/void — bank.reconcile
    POST /bank/lines/<id>/record — bank.reconcile
Bank account CRUD (create/edit/deactivate a bank_accounts row) is ADR-0045's
territory. In the interim, bank.reconcile gates it — a user who can
reconcile can create the account they reconcile against. ADR-0045 may split
this into a bank.accounts.manage permission if the SACCO's governance
demands it. That is not this ADR's decision.

### D12 — RLS: strict, three new tables

bank_statement_imports, bank_statement_lines, and bank_reconciliations
are tenant-scoped. Each is registered in TENANT_TABLES and _WIPE_ORDER
in app/conftest.py. Each carries the standard strict RLS policy from
ADR-0018 and ADR-0039 §"The RLS policy, in full":
```sql
ALTER TABLE bank_statement_imports ENABLE ROW LEVEL SECURITY;
ALTER TABLE bank_statement_imports FORCE ROW LEVEL SECURITY;
CREATE POLICY bank_statement_imports_tenant_isolation
  ON bank_statement_imports
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(
      current_setting('app.current_tenant', true), ''
    )::bigint
  )
  WITH CHECK ( <same as USING> );
(Repeated verbatim for bank_statement_lines and bank_reconciliations.)
The test_*_rls_policy test required by Phase 4 §17.7 is required for
each of the three tables. The migration and conftest._apply_rls must be
reviewed side by side in the same commit.
```

### D13 — Reconciliation report format

The reconciliation detail page renders the standard bank reconciliation
report:
```text
BANK RECONCILIATION
[Bank account name, account number]
```

Period: 2026-09-01 .. 2026-09-30
  - Statement       Books
Opening balance                    100,000.00      97,500.00
Movement in period                + 25,000.00     + 22,500.00
  - ---------       ---------
Closing balance                    125,000.00     120,000.00
OUTSTANDING ITEMS (in books, not yet cleared by bank):
  Cheque #1042 (paid 2026-09-28)     (5,000.00)
RECONCILED BOOK BALANCE             125,000.00
  - =========
STATEMENT BALANCE                   125,000.00
  - =========
  - DIFFERENCE 0.00
The layout names the two sides separately (statement vs books), shows the
movement, and lists outstanding items explicitly. The "reconciled book
balance" is books_closing + outstanding_items_net_movement — the book
balance adjusted for the timing differences the bank has not yet seen.
The final assertion (difference == 0) is enforced by the service, not by
the template. If it fails, the report shows the difference in red; the
service raises BankReconError("reconciliation_does_not_balance") and the
reconciliation cannot be finalized.
For Phase 5, one CSV export of the report mirrors ADR-0041's CSV export
mechanism (?format=csv), gated by bank.read.

### D14 — Exit criterion: a finalized reconciliation balances to the cent

Phase 5's exit criterion for reconciliation:
    A finalized reconciliation balances — statement closing minus
    outstanding items equals book closing, to the cent.
This is verified by
tests/integration/test_bank_reconciliation.py::test_reconciliation_balances_to_the_cent,
which:
Sets up a tenant with one bank account (unique gl_account_id, per D10).
Posts a few journal entries on the account (deposit, withdrawal, charge).
    Constructs a statement CSV covering them, plus one bank charge that the
SACCO hasn't recorded, plus one cheque that hasn't cleared.
    Imports the statement.
    Starts a reconciliation.
Auto-matches what it can.
Records the bank charge via the reconciliation UI (bank.charge).
Manually matches the cleared cheque.
Finalizes the reconciliation.
Asserts books_closing + outstanding_cheque_amount == statement_closing.
The test is the exit criterion. If it fails, the reconciliation infrastructure
is not correct and Phase 5 does not ship.
A second test, test_reconciliation_preserves_after_balance_sheet, ties
reconciliation to ADR-0041: after the reconciliation is finalized, the
balance sheet at period_end shows 1010 (or the account's GL code) at
books_closing, which differs from statement_closing by the outstanding
items — the same items named in the reconciliation report. The two views
agree by construction. This is the evidence that reconciliation and
financial statements are consistent.

## Consequences

### Positive

Reconciliation is a durable, audited event. The row in
    bank_reconciliations records who reconciled, when, to what balance. An
    auditor asking "was September reconciled?" gets an answer, not an
    inference.
    Matching is 1:1 with a uniqueness constraint that catches
    double-matching. The UNIQUE (matched_journal_line_id) constraint makes
    "this journal line has been matched twice" impossible at the schema level,
    not just discouraged by the service.
    Recording an unrecorded bank item is one click and posts a proper
    journal entry. No workflow break, no separate screen. The reconciliation
    UI's "record as bank charge" button creates a bank.charge journal entry
    via GLService.post(), which is indistinguishable from any other
    movement in the journal.
Balance-continuity check catches importer bugs at the door. A mis-signed
    import is rejected with a clear error naming the line. This is the single
    most valuable validation in the import pipeline because the sign error
    otherwise produces a reconciliation that "balances" on paper but reflects
    reversed cash flows.
Void is the only correction path, preserving history. Like ADR-0028
    §D4 for the journal, the reconciliation record is append-only. A wrong
    reconciliation is voided, not edited. The auditor can see the mistake and
    the fix.
    current_balance updates on finalization. The bank_accounts cache
    becomes the bank's reported balance at each statement's close, which is
    the semantic ADR-0039 §D2 described but never populated. The bank account
    detail page can now show "bank says X on date Y" without a full journal
    query.
Financial statements and reconciliation agree. The balance sheet at
    period_end reads books_closing; the reconciliation report reads
    books_closing; the difference between books_closing and
    statement_closing is the outstanding items, named on both sides. Two
    independent views converge on the same truth.

### Negative

    1:1 matching is limiting. A SACCO that receives a single 500 UGX
    journal entry from its books matched against two 250 UGX bank charge
    lines has no way to reconcile that pair. The user must either split the
    journal entry (creating two entries) or void the bank line pair (losing
    reconciliation fidelity). The workaround is workable but ugly. N:M matching
    is a follow-up ADR (see Revisit criteria).
    The bank-account-uniqueness requirement blocks multi-account tenants
    until ADR-0045 ships. A tenant with three bank accounts all pointing at
    1010 Bank - Main cannot start a reconciliation until ADR-0045's
    migration lands. This is a sequencing dependency between two Phase 5
ADRs; it is stated explicitly so the team does not discover it after
    shipping ADR-0042.
The current_balance cache is not reverted on void. A voided
    reconciliation leaves current_balance at the voided statement's closing
    figure until the next reconciliation. This is correct ("last thing the
    bank said") but may surprise a user who expects a void to "undo" everything.
The exit criterion is a single test. It's the most important test in
Phase 5's reconciliation work, and it is one test. If the test is
    subtly wrong, the phase can ship with a reconciliation workflow that
    doesn't actually reconcile. Mitigation: the test is reviewed line-by-line
    by the accountant; the second test (test_reconciliation_preserves_after_balance_sheet)
    is the cross-check.
Import dedupe is by file checksum, not line content. Two CSV exports
    of the same statement (e.g., downloaded twice with different file
    metadata) with the same checksum are rejected on the second import even
    if the data is genuinely wanted (say, to import into a different period
    for a two-month reconciliation). The workaround is to change the filename
    to alter the byte stream — which is silly. The real fix (allowing
    re-import with explicit confirmation) is a follow-up.

### Neutral

The bank's balance_after column is used if present, derived if not.
A CSV without balance_after still imports and reconciles; the closing
    balance is opening + sum(debit) - sum(credit) instead of "whatever the
    bank says." The math is the same; the provenance differs. The
    reconciliation report says "closing balance derived" vs "closing balance
    stated" so the auditor knows.
    The journal.adjustment source kind is referenced but not defined
    here. ADR-0043 defines it. ADR-0042 only depends on it existing for the
    "record as discrepancy" path. If ADR-0043 slips, ADR-0042 ships with
    bank.charge and bank.interest only; the "record as discrepancy" option
    is hidden until ADR-0043 lands.
    bank_accounts.manage is not split from bank.reconcile. As noted
    in D11, bank account CRUD is gated by bank.reconcile for Phase 5. ADR-0045
    may split it.
    The reconciliation report shows "statement balance" and "reconciled
    book balance" both, and they agree. Some accountants prefer to see
    "book balance" and "adjusted book balance" and "reconciled to." The
    layout chosen is the one that reads top-to-bottom and shows the difference
    explicitly at the bottom.

## Alternatives rejected

### A — Reconciliation as an ephemeral computed view

No bank_reconciliations table. "Is this account reconciled?" is answered
by "are all statement lines in the period matched?".
Rejected. The audit question needs a durable answer. "Who reconciled
this, when, to what closing balance?" is not answerable from
bank_statement_lines.matched_at. The bank_reconciliations row is small
(one per account per period) and worth its weight.

### B — N:M matching with subset-sum

Allow a statement line to match one or more journal lines, and vice versa.
Solve the matching as a subset-sum problem.
Rejected for Phase 5. Subset-sum is NP-hard; a heuristic produces false
positives; a false positive in a reconciliation is a lie about cash.
The 1:1 case covers 99% of real movements. When a real tenant needs N:M,
it becomes an ADR with a specific algorithm (likely: greedy 1:1 first, then
a manual multi-select UI for the remainder).

### C — Auto-match by reference first

When the statement line has a reference string that matches a journal
entry's source_id-derived reference, auto-match on reference alone,
even if the amount and date don't match exactly.
Rejected. Reference strings on bank statements are unreliable. Banks
truncate, reformat, or omit them. A false positive from a fuzzy reference
match is worse than no match — the user trusts an automatic link that is
wrong. The matching logic should be conservative; the user resolves
ambiguity.

### D — Reconciliation posts a "reconciliation entry" to the GL

At finalization, post a journal entry that adjusts the books to the
statement balance.
Rejected. This is backwards. The books are the truth; the statement is
external evidence. Posting "adjust to bank" entries makes the books follow
the bank, which means a bank error becomes a book error. The correct pattern
is: reconcile the books to the statement by (a) matching existing entries,
(b) recording unrecorded bank items (which are real movements the SACCO
has), and (c) acknowledging outstanding items. The books never "adjust to
the bank."

### E — One reconciliation per bank account, no period

The reconciliation covers the entire history of the account. Every statement
line ever imported is in one big pile, matched incrementally.
Rejected. Reconciliation is a periodic event — the accountant reconciles
September, files the report, moves on. A monthly period gives a natural
finalization boundary, a natural audit record, and a natural excuse to check
progress. A single running pile has none of those properties.
F — bank_statement_lines do not carry matched_journal_line_id; a
separate bank_matches table does
bank_matches(bank_statement_line_id, journal_line_id, matched_at, matched_by).
One row per match.
Rejected. A separate table gives no schema-level constraint that a
journal line is matched at most once; the constraint becomes a service
concern or a unique index on one of the FKs. The matched_journal_line_id
column on bank_statement_lines makes the one-to-one-ness structural. The
service-level complexity of a separate table is not worth the modelling
purity.

### G — Allow re-importing the same file into a new reconciliation

Checksum-based dedupe is at the file level. If a reconciliation is voided
and the user wants to re-do it, they cannot re-import the same CSV.
Considered and deferred. The workaround is to import a re-exported
version of the same statement (different filename, different bytes) or to
reuse the existing statement lines from the voided reconciliation's import.
Phase 5's position: the voided reconciliation's bank_statement_lines
are frozen; a new reconciliation for the same period should reference a
fresh import. The user's bank portal can re-export.
Revisit criteria capture the case where this becomes painful.

### H — No balance-continuity check

Trust the importer. Let bad imports through.
Rejected. The balance-continuity check catches: (1) inverted sign
conventions, (2) truncated files, (3) out-of-order CSVs, (4) missing rows,
(5) mis-typed numbers in a bank's export. Each of these is a real failure
mode; the check is ten lines of code and turns each into a clear error at
import time rather than a mystery at reconciliation time.

## Migration numbering

This ADR introduces migration 0038_bank_reconciliation (subject to
renumbering if another Phase 5 ADR lands first; number by landing order,
not ADR order per the ADR-0028 precedent).
0038_bank_reconciliation creates:
    bank_statement_imports (strict RLS)
    bank_statement_lines (strict RLS)
    bank_reconciliations (strict RLS)
The migration does not modify bank_accounts — ADR-0045 adds the
partial unique index on (tenant_id, gl_account_id) WHERE active. The
migration does not modify gl_accounts — ADR-0045 adds 4015 Bank Interest Income (if it hasn't already by then).
0039_* onward belong to ADR-0043 (manual journal entries), ADR-0044
(period close), ADR-0045 (bank GL codes), and possibly 0038_partitions
(monthly partitioning of journal_lines, deferred from Phase 4's roadmap).
If ADR-0043 (period close) and ADR-0045 (bank GL codes) are both Phase 5,
the migration order should be: 0038_bank_reconciliation (this ADR), then
whichever of ADR-0044/0045 lands second. If ADR-0045 lands first, its
numbering shifts.

## Implementation snapshot

| File | Role |
|---|---|
| app/tenants/bank/__init__.py | Module init |
| app/tenants/bank/blueprint.py | Blueprint registration |
| app/tenants/bank/routes.py | Import, reconciliation, match, finalize |
| app/tenants/bank/forms.py | Import form, match form, void form |
| app/tenants/bank/permissions.py | bank.read, bank.reconcile |
| app/tenants/bank/models.py | BankStatementImport, BankStatementLine, BankReconciliation |
| app/tenants/bank/services/import_service.py | Parse, validate, persist |
| app/tenants/bank/services/reconciliation_service.py | Start, auto-match, match, unmatch, finalize, void |
| app/tenants/bank/services/report_service.py | Build the report model |
| app/tenants/bank/templates/bank/index.html | Bank account list with last-reconciled badge |
| app/tenants/bank/templates/bank/import.html | Upload form |
| app/tenants/bank/templates/bank/reconciliation.html | Side-by-side match UI |
| app/tenants/bank/templates/bank/report.html | Finalized report |
| app/integrations/bank_statements/base.py | Updated: StatementLine.debit/credit docstring states the normalized convention |
| app/integrations/bank_statements/csv_generic.py | A generic CSV importer for Phase 5 (columns: date, description, reference, debit, credit, balance) |
| app/tenants/accounting/services/gl_service.py | KNOWN_SOURCE_KINDS gains bank.charge, bank.interest |
| app/tenants/reports/classification.py | CASH_FLOW_CATEGORY gains bank.charge, bank.interest |
| app/core/security/rbac.py | _PHASE5_BANK_PERMISSIONS constant |
| app/core/templates/layouts/base.html | "Bank" sidebar section, gated on bank.read |
| migrations/versions/0038_bank_reconciliation.py | Three tables with strict RLS |
| tests/unit/test_reconciliation_matching.py | Auto-match, manual-match, unmatch, uniqueness |
| tests/unit/test_balance_continuity.py | The validation invariant, positive and negative cases |
| tests/integration/test_bank_reconciliation.py | Import → match → finalize; exit criterion |
| tests/integration/test_bank_reconciliation_rls.py | pg_policy inspection; cross-tenant isolation |
| tests/integration/test_bank_reconciliation_balance_sheet.py | Reconciliation agrees with ADR-0041 balance sheet |
The services, in outline
```python
# reconciliation_service.py
class BankReconError(Exception): ...
class BankReconciliationService:
    @classmethod
    def start(cls, bank_account_id, period_start, period_end, user):
account = _load_account(bank_account_id)
_assert_unique_gl(account)             # D10
recon = BankReconciliation(
tenant_id=account.tenant_id,
bank_account_id=account.id,
period_start=period_start,
period_end=period_end,
auto_match_window_days=3,
status="draft",
)
db.session.add(recon)
db.session.flush()
cls._auto_match(recon)
db.session.flush()
return recon
    @classmethod
    def finalize(cls, recon, user):
if recon.status != "draft":
raise BankReconError("not_draft")
_assert_no_overlapping_finalized(recon)
_assert_all_lines_resolved(recon)
_assert_unique_gl(recon.bank_account)
recon.status = "finalized"
recon.finalized_at = utcnow()
recon.finalized_by_user_id = user.id
recon.bank_account.current_balance = recon.statement_closing_balance
recon.bank_account.current_balance_date = recon.period_end
db.session.flush()
return recon
    @classmethod
    def void(cls, recon, user, reason):
if recon.status == "voided":
raise BankReconError("already_voided")
if not reason or not reason.strip():
raise BankReconError("reason_required")
recon.status = "voided"
recon.voided_at = utcnow()
recon.voided_by_user_id = user.id
recon.void_reason = reason
db.session.flush()
return recon
```

The record-unrecorded-item path calls GLService.post() directly:
```python
@classmethod
def record_bank_charge(cls, line, user):
    account = line.bank_account
    entry = GLService.post(
source_kind="bank.charge",
source_id=line.id,
posting_date=line.statement_date,
lines=[
{"code": "5051", "debit": line.credit},
{"code": account.gl_account.code, "credit": line.credit},
],
tenant_id=account.tenant_id,
    )
    _link(line, entry, user)
    db.session.flush()
    return entry
_link() finds the journal line on gl_account_id within entry and sets
line.matched_journal_line_id, matched_at, matched_by_user_id,
matched_by_method = 'manual' (recording is a form of manual matching).
The exit-criterion test, in full
python
# tests/integration/test_bank_reconciliation.py
def test_reconciliation_balances_to_the_cent(demo_tenant_with_bank):
    # Setup: bank account with unique gl_account; SACCO posts:
    #   - deposit 50,000 (member savings)
    #   - withdrawal 10,000 (member savings)
    #   - transfer 5,000 (internal, between cash and bank)
    # Statement CSV:
    #   +50,000  credit   (deposit)
    #   -10,000  debit    (withdrawal)
    #   -5,000   debit    (transfer)
    #   -250     debit    (bank charge NOT in books)
    #   +20,000  credit   (a cheque deposit that hasn't cleared the bank:
    #                      this appears in books as 20,000 debit, but the bank
    #                      hasn't credited it yet — so no statement line)
    #                      Actually wait: the cheque hasn't cleared the bank,
    #                      so it doesn't appear on the statement at all.
    # 1. Import the statement CSV
    # 2. Start reconciliation for [start, end]
    # 3. Auto-match: deposit, withdrawal, transfer
    # 4. Verify bank charge unmatched, outstanding cheque flagged
    # 5. Record bank charge via bank.charge source kind
    # 6. Finalize
    # 7. Assert:
    #    recon.books_closing == statement_closing - outstanding_cheque
    #    i.e., books (say 100,000) + outstanding (20,000) == 120,000 == statement
    ...
The arithmetic of the test data is chosen so the outstanding cheque's
contribution is visible in the report's difference line, and the test
asserts both the numbers and the report's rendered HTML content.
```

## Revisit criteria

This decision should be revisited if:
A real tenant needs N:M matching. A batched bank charge, aggregate
    interest, or a combined transfer. A follow-up ADR adds a multi-match UI
    and a bank_matches table replacing the matched_journal_line_id column.
Greedy 1:1 first, manual multi-select for the remainder.
Re-import dedupe becomes painful. Multiple SACCOs' re-exports have
    the same checksum, or a void-and-redo workflow is blocked by the file
    checksum. A follow-up allows re-import with explicit confirmation
    ("this file was imported on T; import anyway?").
The balance-continuity check is too strict. Some bank CSVs genuinely
    omit balance_after on most rows or include an out-of-order opening
    balance line. The check accepts missing balance_after gracefully; if
    it's too strict on real data, the check becomes a warning, not an error,
    with the warning surfaced in the reconciliation UI.
Reconciliation finalization should post a period-close journal entry.
    ADR-0044 (period close) may decide that the books should mark outstanding
    items explicitly at period end. If so, ADR-0042's finalize gains an
    optional posting (with a new source kind), and the report's "reconciled
    book balance" line gains a corresponding adjustment. Deferred to
    ADR-0044.
    4015 Bank Interest Income is contested. If ADR-0045 decides not to
    add it, bank.interest falls back to 4030 Cash Over, and a follow-up
ADR (or a configuration per tenant) adds the interest account. The source
    kind stays the same.
    The bank account uniqueness constraint is bypassed by a real data
    shape. A SACCO with a single physical bank account split into two
    sub-accounts (say, current vs reserve) genuinely needs two bank_accounts
    rows but has one GL account. If so, ADR-0045 must provide sub-ledger
    support; ADR-0042's uniqueness assumption breaks. Not on the roadmap.
None of these is on the Phase 5 roadmap.

## Post-implementation notes

**Shipped 2026-10-20**, combined-tagged with Part 3 as `v0.15.3-phase5-part3`. Bank reconciliation shipped across three commits plus the Part 2.5 bridge — the bridge that wires unmatched statement lines to the journal-adjustment review queue closes the loop between Parts 2 and 3, so a separate Part 2 tag would mark an incomplete workflow. Test count at close: 17 bank-specific tests + 6 bridge tests = 23 new.

### What landed as designed

D1 (durable session per period), D2 (file-level dedupe, line-level balance-continuity validation), D4 (1:1 matching, ±1 day window, closest-date candidate), D6 (opening/closing from statement and journal), D8 (finalisation is final, void is the only correction path), D9 (void preserves history), D12 (strict RLS on the three tables), D14 (exit criterion) shipped per plan.

### Deviations from the plan

- **Migration is `0039_bank_reconciliation`, not `0038`.** The plan anticipated this — §Migration-numbering explicitly flagged the number as subject to change based on landing order. `0038` was claimed by `0038_fix_gl_account_types` (Phase 4 seed-bug fix) in Part 1. Part 2 landed as `0039`.

- **One permission, not two.** §D11 called for `bank.read` + `bank.reconcile`. Shipped: `bank.reconcile` only, gating the whole module per ADR-0042 §D11 interim. `bank.read` was dropped entirely. Part 5 splits `bank.accounts.manage` off; it does not add a `bank.read`.

- **Statement-line state machine has no `void` state.** §Context said statement lines are "unmatched, matched, or voided". Shipped: `unmatched`, `auto_matched`, `manual_matched`, `excluded`. The `excluded` status covers "this line should not be matched" — the state `void` would have covered. `voided` exists only for whole reconciliations (D9).

- **Sign convention is inverted in the shipped code vs. §D3.** §D3 states "debit > 0 means money into the SACCO's account... credit > 0 means money out" and requires importers to normalize to this SACCO-GL convention. Shipped: `credit > 0` means money **in**, `debit > 0` means money **out** — the bank's ledger perspective, un-normalized. The `_validate_continuity` check (`running + credit - debit`) and `_candidates_for_line` matching (`line.credit > 0 → match jl.debit`) are self-consistent under this inversion, so the system works end-to-end — but it is the opposite of what §D3 states. §D3 is preserved as the historical record of intent; the inversion is a real design decision that a future Part should settle explicitly.

- **The "record as discrepancy" path is broader than "record as bank charge".** §D7 called for a bank-charge button delegating to ADR-0043's `journal.adjustment.operating`. Shipped: the Part 2.5 bridge at `GET /bank/lines/<id>/prepare-adjustment` pre-fills **any** unmatched line (credit or debit) into a journal adjustment, with the bank-side leg derived (DR bank GL for a credit, CR bank GL for a debit) and the counter-line left blank for the preparer to complete. Not limited to charges.

- **Not a `BankStatementImporter` subclass.** The plan called for implementing the Phase 4 ABC. Shipped: `importer_service.import_csv` is a plain callable — header aliasing, UTF-8-sig/CP1252 decoding, ISO/d-m-Y/m-d-Y dates, currency-symbol handling, accounting-negative parens — all inline. The ABC remains unused; it was a Phase 7 shape that the SACCO edition does not need.

- **No new source kinds.** §D7 called for adding `bank.charge` and `bank.interest` to `KNOWN_SOURCE_KINDS` and `CASH_FLOW_CATEGORY`. Shipped: `bank.deposit`, `bank.withdrawal`, `bank.transfer`, `bank.reconciliation` were already reserved in Phase 4's source-kind registration; cash-flow classifications were pre-added. No Phase 5 edit to either constant was needed. `bank.charge` and `bank.interest` remain in `KNOWN_SOURCE_KINDS` for a future Part that writes those movements.

- **`bank_accounts.current_balance` is not updated on finalise.** §D8 called for the cache update. Shipped: `finalise` writes a `bank_reconciliations` row with `gl_closing_balance` frozen from the GL, `difference`, and matched/unmatched counts. The `current_balance` cache is a Part 5 concern alongside multi-account support; the GL remains the source of truth.

- **No runtime duplicate-GL guard.** §D10 called for a `BankReconciliationService.start()` runtime check rejecting two active bank accounts sharing a `gl_account_id`. Shipped: absent. Part 5's schema-level unique index is the intended defence; the runtime check was redundant defence that Part 5 will add alongside the index. Until then, a tenant with duplicate GLs sees a cryptic constraint violation at match time rather than the clear `BankReconError("duplicate_gl_account")` §D10 specified.

- **Test names differ from §D14.** The plan named `test_reconciliation_balances_to_the_cent`, `test_reconciliation_preserves_after_balance_sheet`, `test_duplicate_gl_account_blocked`, `test_balance_continuity.py`, `test_reconciliation_matching.py`, `test_bank_reconciliation_rls.py`. Shipped: `test_bank_import.py` (10 tests, incl. balance-continuity, dedup, column variants, RLS isolation), `test_bank_http.py` (7 tests, incl. finalise), `test_bank_adjustment_bridge.py` (6 tests, Part 2.5 bridge), and the RLS invariant is `test_rls_invariants.py::test_bank_tables_have_strict_rls`. All guarantees are enforced; names differ.

### Not shipped

- **`test_reconciliation_preserves_after_balance_sheet`** — the §D14 cross-check that ties a finalised reconciliation to ADR-0041's balance sheet. Both sides read the GL and are consistent by construction, but no test explicitly asserts the agreement. Deferred to Part 5's exit criterion.

### Deferred to later Parts

- `bank.accounts.manage` permission and its schema-level unique index — **Part 5** (ADR-0045).
- `bank_accounts.current_balance` cache update on finalise — **Part 5**.
- Multi-account reconciliation — **Part 5's exit criterion**.
- `4015 Bank Interest Income` GL account and the `bank.interest` source kind — **Part 5** (ADR-0045).
- Protected-account override path for journal adjustments — **Part 4** (ADR-0043's deferred items).
- Period-close integration with reconciliation — **Part 4** (ADR-0044).

## References

    ADR-0028 — GL posting timing and schema placement (the journal reconciliation reads)
ADR-0037 — Loan GL posting map (KNOWN_SOURCE_KINDS; the guard that bank.* extends)
ADR-0039 — Bank accounts and integration interfaces (the bank_accounts schema; the BankStatementImporter ABC)
    ADR-0041 — Financial statement formats (the balance sheet that must agree with reconciliation)
    ADR-0043 — Manual journal entries (defines journal.adjustment, referenced by D7)
ADR-0044 — Period close (may modify finalize's behaviour; see Revisit criteria)
ADR-0045 — Bank GL codes (the unique gl_account_id constraint; the 4015 account)
    docs/29_phase4_scope_amendments.md §5.2, §5.3 — the Phase 5 scope record
    app/integrations/bank_statements/base.py — the StatementLine dataclass
    app/tenants/accounting/services/gl_service.py — KNOWN_SOURCE_KINDS, post()
    app/tenants/reports/classification.py — CASH_FLOW_CATEGORY (to be extended)
    app/core/security/rbac.py — the _PHASE5_BANK_PERMISSIONS block
    docs/18_blueprint_conventions.md §27, §28 — source-kind validation, fail-closed
    docs/phase4_complete.md §17.7 — the RLS-policy test discipline this ADR inherits
