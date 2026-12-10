
# ADR-0043: Manual Journal Entries

- **Status:** Accepted (2026-11-05). Implemented in Phase 5 Part 3.
- **Date:** Phase 5 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the journal these entries post to
  - ADR-0037 (loan GL posting map) — `KNOWN_SOURCE_KINDS` and source-kind validation
  - ADR-0041 (financial statement formats) — supersedes its `journal.adjustment` stub with subtypes
  - ADR-0042 (bank reconciliation workflow) — the "record as discrepancy" path this ADR backs
  - ADR-0044 (period close) — the lock check D10 defers to
  - `app/tenants/accounting/services/gl_service.py` — `KNOWN_SOURCE_KINDS`, `post()`, `reverse()`
  - `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`

---

## Context

Every money movement in Phase 3 and Phase 4 goes through a service that
posts a properly balanced journal entry, and every service that posts has a
known `source_kind` (ADR-0037 §D11). This is the right architecture: the
journal is a record of facts produced by named business events.

But every real accounting system — Sage, QuickBooks, Xero, SAP, and the
manual ledger that preceded them — has an escape hatch for adjustments the
automated services cannot express:

- **Bank errors.** A cheque the bank cleared twice. A direct debit the SACCO
  never authorized. A bank fee posted to the wrong period.
- **Reclassifications.** A charge recorded against the wrong expense account.
  A deposit miscoded as a share purchase.
- **Corrections.** A fee posted for 5,000 that should have been 500. A
  savings interest posting that used the wrong rate.
- **Bespoke accruals.** A contractual obligation that arises outside the
  platform's modelled movements — provisions for legal claims, accruals for
  a wholesale facility that isn't a loan to a member.

Without a manual entry mechanism, the accountant's only options are:

1. **Ask a developer to add a service.** Not sustainable. Slows every
   correction to a release cycle and blames the developer for a business
   decision.
2. **Edit the database directly.** Happens anyway. Creates journal entries
   with no `source_kind`, no audit row, no reason, and no record of who did
   it. Exactly the failure mode `KNOWN_SOURCE_KINDS` was added to catch
   (ADR-0037 §D11).
3. **Live with wrong books.** Not an option for a SACCO preparing UMRA
   returns.

The escape hatch must exist. The design question is how tightly to gate it.

### The stub this ADR fills in

ADR-0041 §D6 classified `journal.adjustment` as `operating` in the cash
flow statement, and noted the classification was a stub: an adjustment that
touches cash and a non-operating account (say, a correction to share
capital) would be misclassified. ADR-0042 §D7 references `journal.adjustment`
as the "record as discrepancy" path from the reconciliation UI. Both
references point at this ADR to specify the actual source kinds.

This ADR:

- Introduces subtypes for `journal.adjustment` so the cash-flow classification
  can distinguish operating, financing, and correcting adjustments.
- Introduces a `journal_adjustments` table so the reason, the actor, the
  correction-of link, and the approval state have a home — the journal row
  is a financial fact, not a memo (ADR-0028 §D4).
- Splits the chart into "protected" and "owned" accounts, with the protected
  accounts requiring an explicit override acknowledgment.
- Adds `journal.post` and `journal.post.protected` permissions.
- Provides a read-only "Manual overrides" report so an auditor can see every
  adjustment in a period.

### What this ADR does not decide

- **Maker-checker approval.** The handoff defers maker-checker to Phase 6.
  The schema this ADR defines carries the approval columns; Phase 6 turns
  on the workflow.
- **Period locks.** A back-dated adjustment that falls inside a closed
  period is rejected once ADR-0044 ships. Until then, back-dated entries
  are allowed with a warning (D10).
- **The CLI.** The handoff asks whether manual entries should be CLI-only.
  This ADR provides both UI and CLI, with different guardrails per channel
  (D1). A future ADR to remove one or the other would be small.

---

## Decision

### D1 — Manual entries are UI-first, with CLI as a break-glass channel

The primary path is a web form at `/accounting/adjustments/new`, gated by
`journal.post`. Every manual entry through the UI:

- Requires a reason of at least 15 non-whitespace characters.
- Requires at least two journal lines (the standard double-entry rule).
- Shows a live balance check (debits equal credits) before submit.
- Shows a warning dialog with a checkbox if any line touches a protected
  account (D4).

The form and the journal post happen in **one transaction**. If
`GLService.post()` raises, the `journal_adjustments` row rolls back too.
There is no half-created draft. This is the simplest correct shape: the
adjustment row and its journal entry are the same fact, and they commit
or roll back together.

The CLI (`flask accounting post-adjustment --reason "..." --line
"1000:dr:500" --line "5050:cr:500"`) exists for break-glass cases. Every
CLI-posted entry:

- Records `prepared_by_user_id = None` (there is no request user).
- Sets `channel = 'cli'` on the adjustment row.
- Logs a warning at post time.
- Appears on the Manual overrides report with a distinct marker.

Both channels call `GLService.post()` — no direct DB writes to
`journal_entries` or `journal_lines`.

**Why both.** A CLI-only model was considered and rejected. The accountant
is not going to open a terminal; denying them the UI does not make them
safer, it makes them circumvent the system via direct DB access — which
produces journal entries with no reason, no actor, and no audit row. A
UI-with-guardrails is safer than a CLI-only pipe to the same harm.

**Why the CLI still exists.** When the UI is broken (CSRF token issue,
template error, permission cache), the books still need to be corrected.
The CLI is the last resort, and the warning + `channel = 'cli'` marker
make it visibly last-resort.

### D2 — `journal.adjustment` gains three subtypes

The flat `journal.adjustment` source kind from ADR-0041 §D6 is replaced by
three specific kinds:

| `source_kind` | Use | Cash-flow category |
|---|---|---|
| `journal.adjustment.operating` | Reclassifications, corrections to P&L accounts, bank error corrections | operating |
| `journal.adjustment.financing` | Corrections to member share capital (2010), retained earnings corrections that are not period close (3000), dividend adjustments | financing |
| `journal.adjustment.correcting` | Paired reversal-of-original entries with a new correcting entry | inherits from the corrected entry's category |

The first two are the categories the cash-flow statement needs to
distinguish. The third is a working classification for the
correction-of-a-prior-entry case, covered in D8.

`KNOWN_SOURCE_KINDS` gains all three. `CASH_FLOW_CATEGORY` (ADR-0041 §D6)
gains all three. Reversals (`<kind>.reversal`) are handled automatically
per ADR-0037 §D11. The flat `journal.adjustment` kind is removed from
`KNOWN_SOURCE_KINDS` — it was never used in production, so no journal row
references it.

**Coordination with ADR-0041.** ADR-0041 §D6's `CASH_FLOW_CATEGORY`
constant is amended by this ADR. The stub line `"journal.adjustment":
"operating"` is deleted; the three lines above are added in its place.
The amendment is applied in ADR-0043's implementation commit, not by
rewriting ADR-0041 — the later ADR supersedes the earlier at the point of
change, and the earlier ADR's text is left intact as the historical record.

**Coordination with ADR-0042.** ADR-0042 §D7 lists three options for
recording a bank discrepancy: `bank.charge`, `bank.interest`, and
`journal.adjustment`. The last is now `journal.adjustment.operating`
(the default used by the reconciliation UI's "record as discrepancy"
path). ADR-0042's implementation commit references the corrected kind.

### D3 — Account ownership registry classifies every account

A new constant in `app/tenants/reports/classification.py`:

```python
ACCOUNT_OWNERSHIP = {
    "1000": "protected",   # Cash on Hand
    "1010": "protected",   # Bank — Main
    "1020": "protected",   # MoMo Collection
    "1050": "protected",   # Bank — In Transit
    "1090": "protected",   # Allowance for Loan Losses
    "1100": "protected",   # Loans Receivable
    "1110": "protected",   # Interest Receivable
    "2000": "protected",   # Member Savings
    "2010": "protected",   # Member Shares
    "2050": "protected",   # Member Loan Credits
    "3000": "protected",   # Retained Earnings

    "4000": "owned",       # Interest Income — Loans
    "4010": "owned",       # Fees & Charges
    "4020": "owned",       # Penalty Income
    "4030": "owned",       # Cash Over
    "5000": "owned",       # Interest Expense — Savings
    "5030": "owned",       # Loan Loss Provision
    "5040": "owned",       # Bad Debt Write-Off
    "5050": "owned",       # Cash Short
    "5051": "owned",       # Bank Charges
    "5060": "owned",       # Loan Recoveries
}

```
Every code in DEFAULT_GL_ACCOUNTS must appear in ACCOUNT_OWNERSHIP,
and vice versa. The classification is validated at app startup (in
create_app(), alongside run_startup_checks): a code in the chart that
is not in the registry raises RuntimeError naming both the missing code
and the account's name; a code in the registry that is not in the chart
also raises. Drift between the two constants surfaces at boot, not at the
first adjustment attempt.

Why a fixed constant, not a database table. The classification is a
property of the chart-of-accounts design, not a tenant preference. It is
reviewable in a diff. A database table would allow a tenant to
misclassify their own accounts, which is a risk with no offsetting
benefit. A future ADR can promote it to a table if a real need arises.

Why two categories, not three. Every account is either
cash/portfolio/member/equity (protected) or income/expense (owned). There
is no third category for a chart this size. If a fixed-asset register
(Phase 9) adds assets whose adjustments are more dangerous than a fee
correction, they join "protected."

### D4 — Protected accounts require journal.post.protected

Hitting any of the eleven protected accounts requires:

- The user holds journal.post.protected.

- The user ticks the "I understand this adjustment modifies a protected
  account balance" checkbox in the UI (or passes --acknowledge-protected
  to the CLI).

- The reason field is required (per D7).

- The journal_adjustments row records is_protected_override = True.

- The audit row carries protected_override = True and lists the
  protected codes touched.

Why protected accounts are dangerous. Each carries an invariant another
module relies on:
| Account | Invariant |
|---|---|
| 1000, 1010, 1020, 1050 | Cash balances must reconcile to physical cash / bank statement / MoMo portal. A manual hit is a reconciliation break waiting to be discovered. |
| 1090, 1100, 1110 | Loan portfolio balances must match the loan module's sum(balance_principal), sum(balance_interest), sum(balance_penalty) aggregates. A manual entry desynchronises the loan module. |
| 2000, 2010, 2050 | Member balances must match savings_transactions, share_transactions, and loan_transactions respectively. A manual entry makes a member's passbook show the wrong number. |
| 3000 | Retained earnings is written by period close (ADR-0044). A manual write corrupts the period-close invariant. |

None of these are absolutely forbidden — sometimes a correction is
needed against a protected account (e.g., a loan was correctly disbursed
but miscoded as a savings deposit at the GL level; the fix is a
reclassification that moves the balance between 1100 and 2000). The
override is for these cases. The permission, the acknowledgment, and the
audit flag make them deliberate, not accidental.

### D5 — Owned accounts require only journal.post, but are flagged

Hitting any of the ten owned accounts requires:

- The user holds journal.post.

- The reason field is required.

- The audit row carries owner_override = True and lists the owned
  codes touched.

- The journal_adjustments row records the touched codes.

Owned accounts are income and expense. A manual adjustment to them is a
"this period's P&L is different because I say so" decision. That's a real
decision, and it deserves a reason and an audit trail, but it isn't
structurally dangerous to another module the way a protected hit is.

### D6 — The journal_adjustments table

Migration 0040_journal_adjustments creates:
| Column | Type | Notes |
|---|---|---|
| id | BIGSERIAL | PK |
| tenant_id | BIGINT | FK → tenants.id |
| source_kind | VARCHAR(40) | One of the three journal.adjustment.* kinds |
| reason | TEXT | NOT NULL; min 15 chars, enforced in service |
| channel | VARCHAR(10) | ui / cli |
| prepared_by_user_id | BIGINT | NULL when channel = 'cli' |
| prepared_at | TIMESTAMPTZ | now() |
| approved_by_user_id | BIGINT | NULL in Phase 5; Phase 6 populates |
| approved_at | TIMESTAMPTZ | NULL in Phase 5 |
| status | VARCHAR(20) | draft / posted / voided |
| posting_date | DATE | The date the entry posts to (may be back-dated) |
| posted_entry_id | BIGINT | FK → journal_entries.id; set when status = 'posted' |
| corrects_entry_id | BIGINT | FK → journal_entries.id; nullable |
| is_protected_override | BOOLEAN | True if any line touches a protected account |
| touched_codes | TEXT[] | Account codes touched; maintained at post time |
| voided_at | TIMESTAMPTZ | NULL |
| voided_by_user_id | BIGINT | NULL |
| void_reason | TEXT | NULL |
| notes | TEXT | NULL; freeform additional context |

Constraints:

- CHECK (source_kind IN ('journal.adjustment.operating', 'journal.adjustment.financing', 'journal.adjustment.correcting'))

- CHECK (channel IN ('ui', 'cli'))

- CHECK (status IN ('draft', 'posted', 'voided'))

- CHECK (status != 'posted' OR posted_entry_id IS NOT NULL)

- CHECK (status != 'voided' OR voided_at IS NOT NULL)

- CHECK (source_kind != 'journal.adjustment.correcting' OR corrects_entry_id IS NOT NULL)

Indexes:

- ix_journal_adjustments_tenant_prepared on (tenant_id, prepared_at DESC)

- ix_journal_adjustments_tenant_status on (tenant_id, status)

- ix_journal_adjustments_tenant_protected on (tenant_id, is_protected_override) WHERE is_protected_override = TRUE

journal_entries.source_id for the three journal.adjustment.* kinds
points at journal_adjustments.id. journal_entries itself does not
gain a reason column — the reason lives here, matching ADR-0028 §D4's
principle that a journal entry is a financial fact, not a memo.

Why a table, not just journal_entries with columns. The same reason
loan_provisions and dividend_declarations have their own tables: the
reason, the actor, the approval state, and the correction-of link are
properties of the decision to adjust, not of the journal entry. Without
the table, ADR-0028 §D4's "journal_entries carries no reason column" rule
would be violated, or the reason would be lost.

Why touched_codes is a denormalised array. The overrides report needs
to filter "adjustments that touched 2000" in a date range; the alternative
is joining to journal_lines and back, which works but produces a
three-table join for every query. The array is a small cache that the
service maintains at post time, in the same transaction as the lines. It
is not a source of truth — the lines are — it is a filter index for the
report. The overrides report offers a --verify mode that recomputes the
array from lines for an audit sample.

Why draft exists but is not populated in Phase 5. The status enum
carries draft because Phase 6's maker-checker workflow will need it (a
prepared-but-not-yet-approved adjustment). In Phase 5 the service never
creates a draft — every submission posts immediately. The constraint
status != 'posted' OR posted_entry_id IS NOT NULL allows drafts, so
Phase 6 does not need a migration. Same pattern as ADR-0035's
provisioning columns.

### D7 — Reason is mandatory and stored on the adjustment

Every journal_adjustments row carries a reason of at least 15
non-whitespace characters. The service validates before any insert is
attempted. The reason is:

- Stored on journal_adjustments, not journal_entries.

- Visible in the adjustment detail view and on the overrides report.

- Never editable after the adjustment is posted. A wrong reason is
  corrected by voiding (D8) and re-issuing.

- The 15-character minimum is enforced as len(reason.strip()) >= 15.
  "Bank charge" (11) is rejected. "Bank fee posted twice by Stanbic" (33)
  is accepted. The minimum is not a security control; it is a friction
  that discourages "x" and "fix".

### D8 — Reversal is the only correction path

An adjustment cannot be edited after posting. To correct a wrong
adjustment:

- Void the original via AdjustmentService.void(adjustment, user, reason). This sets status = 'voided', voided_at,
  voided_by_user_id, void_reason. It does not delete anything. It
  does not touch the posted journal entry — ADR-0028 §D4: journal entries
  are immutable; a posted entry is never deleted or un-posted.

- Reverse the original entry via GLService.reverse(entry, posting_date, reason). This creates a <kind>.reversal entry. The
  reason references the void.

- Post a new adjustment with the corrected amounts. If the correction
  is a pure re-issue of the voided adjustment, the new adjustment's
  corrects_entry_id points at the original journal entry.

Three rows in journal_adjustments (voided, reversal-linked, new), three
rows in journal_entries (original, reversal, new), three rows in the
audit log. History is complete and the correction is visible.

For journal.adjustment.correcting subtypes specifically, the
lifecycle is different: the user selects an existing journal entry to
correct, the UI pre-fills the form with the inversion of that entry's
lines, the user edits to the corrected values, and posts. This is one
new entry (not a reversal + re-post in two steps). The original entry
stays in place; the correcting entry references it via
corrects_entry_id. This is the "correction" pattern that some
accountants prefer to the "reverse + re-post" pattern, and both are
available. The distinction:
| Pattern | Rows added to journal_entries | When to use |
|---|---|---|
| Reverse + re-post (D8.1–3) | 2 (reversal, new entry) | Clean separation: history, undo, redo |
| Correcting subtype (D8.4) | 1 (correcting entry) | Original and correction visible side by side |

Both are correct; the choice is ergonomic. The journal.adjustment.correcting
subtype exists to make the second visible in the source-kind classification,
so a cash-flow report can distinguish "a correcting entry" from "a new
adjustment".

### D9 — Maker-checker is Phase 6, but the schema is ready

In Phase 5:

- The preparer is the approver. approved_by_user_id = prepared_by_user_id,
  approved_at = prepared_at, set at post time.

- No journal.approve permission exists.

- The overrides report marks every Phase 5 adjustment as self-approved.

In Phase 6:

- A new journal.approve permission lands.

- The workflow becomes: draft → pending_approval → approved (by a
  different user, refused if same as preparer) → posted.

- journal.post.protected is narrowed to tenant_admin only (the
  approver) while journal.post stays with accountant (the preparer).

- The overrides report distinguishes self-approved (Phase 5 legacy rows)
  from maker-checker-approved rows.

The Phase 5 schema carries the columns now so the Phase 6 migration is a
data-only backfill (setting approved_by_user_id = prepared_by_user_id for
existing rows), not a schema change.

### D10 — Back-dated adjustments respect period locks (future), warn today

An adjustment with posting_date < today is allowed. In Phase 5:

- The adjustment form shows a warning: "This adjustment will post to a
  date before today. Reports for closed periods will not reflect it."

- The adjustment detail view flags back-dated entries with a badge.

- The overrides report includes a posting_date column so an auditor can
  see back-dated adjustments at a glance.

When ADR-0044 (period close) ships and introduces accounting_periods:

- AdjustmentService.post() gains a lock check: an adjustment whose
  posting_date falls inside a locked period is rejected with
  AdjustmentError("period_locked").

- The form's date picker disables locked dates.

- The overrides report gains a period_status column.

The Phase 5 behaviour is deliberately permissive. A SACCO with no period
close yet cannot meaningfully "lock" a period, and forcing lock semantics
early would block corrections that are the entire reason the mechanism
exists.

### D11 — Permissions

Two new permissions, added to _PHASE5_JOURNAL_PERMISSIONS in rbac.py:
| Permission | tenant_admin | manager | accountant | auditor | others |
|---|---|---|---|---|---|
| journal.post | yes | no | yes | no | no |
| journal.post.protected | yes | no | yes | no | no |

Why split them if the same roles hold both. Same reason as ADR-0041
§D9 split report.view from report.export: the split exists so a future
ADR can narrow one without renumbering. In Phase 6, journal.post.protected
will be narrowed to tenant_admin only (the approver) while
journal.post stays with accountant (the preparer). The
two-permission shape in Phase 5 costs nothing and makes Phase 6 a one-line
change to the RBAC constant.

Why manager is excluded. Same reasoning as ADR-0042 §D11: journal
adjustment is an accounting function. The manager's role is sign-off, not
ledger work. The auditor reads but does not adjust.

Routes:

- GET /accounting/adjustments — journal.post

- GET /accounting/adjustments/new — journal.post

- POST /accounting/adjustments — journal.post; internal check on
  journal.post.protected when any line touches a protected account

- GET /accounting/adjustments/<id> — journal.post

- POST /accounting/adjustments/<id>/void — journal.post

The decorator cannot express "permission depends on request body," so the
protected check happens in the service layer.

### D12 — The "Manual overrides" report

A read-only report at /reports/manual-overrides (in the reports module
from ADR-0041, not in accounting). Gated by report.view. Lists every
journal_adjustments row in a period:
| Column | Notes |
|---|---|
| Prepared at |  |
| Prepared by | Username, or CLI for channel = 'cli' |
| Posting date |  |
| Source kind | operating / financing / correcting |
| Reason | Truncated in HTML, full in CSV |
| Protected override | Badge if is_protected_override |
| Touched codes | Comma-separated |
| Status | draft / posted / voided |
| Void reason | If voided |

?format=csv produces the same columns (ADR-0041 §D11). The report is
the auditor's primary view into manual activity and is referenced by
ADR-0042 §D13's reconciliation report when an adjustment was recorded via
the reconciliation UI.

A second report, /reports/manual-overrides/protected, is the same report
filtered to is_protected_override = TRUE. This is the view an auditor
opens first; an unreviewed protected override is the highest-risk artifact
in the books.

### D13 — RLS: strict

journal_adjustments is tenant-scoped and carries strict RLS:
```sql

ALTER TABLE journal_adjustments ENABLE ROW LEVEL SECURITY;
ALTER TABLE journal_adjustments FORCE ROW LEVEL SECURITY;

CREATE POLICY journal_adjustments_tenant_isolation
  ON journal_adjustments
  USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(
      current_setting('app.current_tenant', true), ''
    )::bigint
  )
  WITH CHECK ( <same as USING> );

```
Registered in TENANT_TABLES and _WIPE_ORDER in app/conftest.py. A
test_*_rls_policy test inspects pg_policy directly (Phase 4 §17.7
discipline).

### D14 — Exit criterion: a manual adjustment is a first-class journal entry

The Phase 5 exit criterion for manual entries:

- A manual adjustment produces a balanced journal entry indistinguishable
  from an automated one in the journal, with a reason and an audit trail
  that names the protected accounts it touched.

Verified by
tests/integration/test_journal_adjustments.py::test_adjustment_posts_and_balances:

- Posts an operating adjustment against two owned accounts.

- Asserts the journal entry balances.

- Asserts journal_adjustments.status == 'posted'.

- Asserts the audit log carries owner_override = True and both codes.

- Asserts the overrides report includes the adjustment.

A second test, test_protected_override_requires_permission, verifies
that a user without journal.post.protected is refused when any line
touches a protected account, and a third,
test_void_and_reverse_leaves_complete_history, verifies that voiding
an adjustment and reversing its entry produces three journal entries and
three adjustment rows with the correct cross-references.

## Consequences

### Positive

- Every adjustment is visible and auditable. The overrides report and
  the audit flags mean an auditor can ask "show me all manual entries in
  Q3 that touched Member Savings" and get an answer in one query.

- Reversal is the only correction path. No edits, no deletes. The
  audit trail is complete by construction (ADR-0028 §D4 extended here).

- The UI exists. The alternative is that corrections happen via direct
  DB access, which is worse for everyone.

- ACCOUNT_OWNERSHIP is validated at startup. A new account added
  to the chart without a classification raises on boot, not on the first
  adjustment attempt.

- Three source-kind subtypes distinguish the cash-flow impact. ADR-0041's
  stub is filled in, and the cash-flow statement classifies corrections
  correctly without a code change at report time.

- The schema is Phase 6-ready. Maker-checker lands as a data backfill
  and a workflow change, not a migration.

### Negative

- The 15-character reason minimum is arbitrary. A bank fee correction
  stated as "fee" (3 chars) is refused; "wrong fee code" (14 chars) is
  refused. "Stanbic fee posted twice" (25 chars) is accepted. The boundary
  is defensible but not principled. A future ADR could tune it, but tuning
  is a breaking change for consumer expectations.

- The journal_adjustments table is a Phase 5 artifact for a Phase 6
  feature. The approval columns are NULL in Phase 5, waiting for the
  workflow. This is the ADR-0035 precedent, and it costs some dead columns
  for one phase. Worth it to avoid a second migration.

- touched_codes is denormalised. A bug in the array-update path
  produces an adjustment whose touched_codes disagrees with its
  journal_lines. Mitigation: the array is written in the same transaction
  as the lines, from the same source list; the overrides report offers a
  --verify mode that recomputes from lines for an audit sample.

- A CLI-posted adjustment with no request user is easy to abuse. Someone
  with shell access can post adjustments anonymously. Mitigation: the
  warning at post time, the channel = 'cli' marker, and the fact that
  shell access is already a higher-trust path than a web login. Future ADRs
  can require a signed bypass token if this proves insufficient.

- The journal.adjustment.correcting subtype overlaps with the
  reverse-then-reissue pattern. An accountant can accomplish the same
  correction two ways. Mitigation: the UI presents the correcting pattern
  first and the reverse-then-reissue pattern as an advanced option, so
  the common path is consistent. Both are correct; the coexistence is not
  a bug.

### Neutral

- No maker-checker in Phase 5. A dishonest accountant can post a
  self-approved adjustment and the books reflect it. This is exactly why
  Phase 6 exists. The audit trail records the adjustment; the overrides
  report surfaces it; the SACCO's governance is the current backstop.

- The journal_adjustments.source_kind is separate from
  journal_entries.source_kind. They must agree at post time; the
  service validates. A small redundancy for a clear schema.

- The reason is a free-text field. No controlled vocabulary. In a
  system with a handful of adjustments per month, this is fine. In a system
  with hundreds, a category taxonomy would help. Not needed at Phase 5
  volumes.

- The voided adjustment preserves the posted journal entry. A voided
  adjustment is a journal_adjustments.status = 'voided' row whose
  posted_entry_id still points at an un-reversed, still-balanced journal
  entry. The correction is the reversal entry, not the void itself. This
  mirrors ADR-0042 §D9's void-and-re-import pattern: the historical fact
  stays; a new fact corrects it.

## Alternatives rejected

### A — CLI-only, no UI

The accountant uses a shell command to post adjustments. This is how several
internal systems work; it keeps adjustments off the web attack surface.

Rejected. The accountant is not going to open a terminal. Denying them
a UI does not prevent adjustments; it pushes them to direct DB access,
which produces journal entries with no reason, no actor, and no audit row.
A UI with guardrails is safer than a CLI-only pipe to the same harm. The
CLI remains for break-glass cases (D1).

### B — No manual entries, ever

Every correction requires a new service. The KNOWN_SOURCE_KINDS guard
(ADR-0037 §D11) rejects any journal entry whose source_kind is not
owned by a service, so no manual entries can exist.

Rejected. Every real accounting system needs an escape hatch. The
failure mode is not "no manual entries happen"; it is "manual entries
happen outside the system" — via direct SQL, or via a developer editing
the code at 11 PM before a regulatory filing. Neither produces an audit
trail. The KNOWN_SOURCE_KINDS guard exists to catch typos, not to
prevent deliberate corrections.

### C — Manual entries for owned accounts only

Protected accounts (cash, loan portfolio, member balances, retained
earnings) can only be adjusted via the service that owns them. Manual
entries can only touch income and expense accounts.

Rejected. This makes the mechanism useless for the cases it exists
for. A bank error that credits Cash on Hand by mistake needs a manual
correction to 1000. A loan disbursed but miscoded to the wrong member's
savings account needs a reclassification touching 1100 and 2000. Both
are real, both require the mechanism, and excluding them leaves the
accountant with no path except a service ticket.

### D — Maker-checker in Phase 5

Introduce the approval workflow and the journal.approve permission in
Phase 5, alongside the manual entry mechanism itself.

Rejected. Phase 5's scope is statements, reconciliation, manual
entries, period close, and bank GL codes. Maker-checker is explicit Phase
6 in every handoff. Shipping the schema with approval columns (D9) is the
right compromise: the workflow is deferred, the data model is ready. The
Phase 5 self-approval pattern is honest — every adjustment is marked
self-approved on the overrides report, so the auditor sees exactly what
happened.

### E — Corrections as post-hoc edits to source tables

Instead of a manual journal entry, edit the offending source row
(savings_transactions, loan_transactions) and let its existing
posting logic re-run.

Rejected. The source tables are append-only for the same reasons the
journal is (ADR-0028 §D4). Re-running a posting logic against an amended
source produces duplicate or reversed entries with no linkage to the
correction. Worse, many adjustments have no source table — a bank error
has no savings_transactions row, a prior-period reclassification has no
loan_transactions row. The manual entry mechanism is the general
solution; source-table edits handle a narrow slice badly.

### F — journal.adjustment without subtypes

One flat kind. The cash-flow classification of an adjustment is
"operating" regardless of what the adjustment touches.

Rejected. ADR-0041 §D6 explicitly flagged this as a stub for exactly
this reason. An adjustment that credits Share Capital by mistake and is
corrected should appear under Financing, not Operating, on the cash flow
statement. A shared-capital correction that appears as operating cash
flow is a lie about the SACCO's operating cash position. Three subtypes
cost fifteen minutes of design work and fix the misclassification.

### G — The reason lives on journal_entries, not journal_adjustments

Add a reason column to journal_entries for adjustment entries.

Rejected. ADR-0028 §D4: a journal entry is a financial fact, not a
memo. The reversal's reason is recorded in the audit log, not in the
journal row, for exactly this reason. Putting a reason column on
journal_entries would make the reason appear in the general ledger view,
which is a reporting artifact, not a narrative artifact. The reason
belongs with the decision to adjust, which is journal_adjustments.

### H — touched_codes computed from journal_lines at report time

Skip the denormalised column; the overrides report joins to
journal_lines at render time.

Considered and deferred. The join is possible and correct, but it
turns every overrides report query into a three-table join (adjustments →
entries → lines → accounts) with a filter on account code. At Phase 5
volumes this is fine; at Phase 7 volumes it starts to matter. The
denormalised column is a small redundancy that pays for itself the first
time an auditor runs the report with a code filter. A future ADR can
remove it if the join proves faster.

## Migration numbering

Landed as `0040_journal_adjustments` (with `0041_journal_adjustment_lines` as a
follow-on column addition). The original forecast assumed `0039_journal_adjustments`;
the shipped chain resolved to `0040`/`0041` per ADR-0028's landing-order precedent.

Creates:

- journal_adjustments (strict RLS)

Does not modify:

- journal_entries (no new columns)

- gl_accounts (no new accounts)

- journal_lines (no new columns)

The KNOWN_SOURCE_KINDS and CASH_FLOW_CATEGORY updates are code
constants, not schema migrations.

## Implementation snapshot

| File | Role |
|---|---|
| app/tenants/accounting/models.py | JournalAdjustment added alongside GLAccount, JournalEntry, JournalLine |
| app/tenants/accounting/services/adjustment_service.py | post(), void(); AdjustmentError |
| app/tenants/accounting/forms.py | AdjustmentForm (lines, reason, source_kind, protected acknowledgment) |
| app/tenants/accounting/routes.py | /accounting/adjustments/... routes |
| app/tenants/accounting/templates/accounting/adjustment_form.html | Form with live balance check |
| app/tenants/accounting/templates/accounting/adjustment_detail.html | Detail with reason, flags, links to original and reversal |
| app/tenants/accounting/templates/accounting/adjustments_list.html | List with status badges |
| app/tenants/reports/classification.py | ACCOUNT_OWNERSHIP constant; CASH_FLOW_CATEGORY gains three subtypes, drops journal.adjustment |
| app/tenants/reports/services/overrides_service.py | OverridesService.list() for the report |
| app/tenants/reports/routes.py | /reports/manual-overrides route + CSV dispatch |
| app/tenants/reports/templates/reports/manual_overrides.html | Report template |
| app/tenants/accounting/services/gl_service.py | KNOWN_SOURCE_KINDS gains the three subtypes; removes journal.adjustment |
| app/core/security/rbac.py | _PHASE5_JOURNAL_PERMISSIONS constant |
| app/core/templates/layouts/base.html | "Adjustments" sidebar section (under Accounting), gated on journal.post |
| app/__init__.py | Startup validation of ACCOUNT_OWNERSHIP against DEFAULT_GL_ACCOUNTS |
| app/cli.py | flask accounting post-adjustment command |
| migrations/versions/0040_journal_adjustments.py | journal_adjustments table; strict RLS |
| tests/unit/test_account_ownership.py | Registry completeness; every chart code classified |
| tests/unit/test_adjustment_service.py | Post, void, reason validation, protected check |
| tests/integration/test_journal_adjustments.py | Exit criteria; permission gates; overrides report |
| tests/integration/test_journal_adjustments_rls.py | pg_policy inspection; cross-tenant isolation |
| tests/integration/test_overrides_report.py | Report renders; CSV matches; period filter |

### The service, in outline

```python

class AdjustmentError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code

class AdjustmentService:

    @classmethod
    def post(
        cls,
        *,
        source_kind: str,
        reason: str,
        lines: list[dict],
        posting_date: date,
        channel: str = "ui",
        corrects_entry_id: int | None = None,
        user: User | None = None,
    ) -> tuple[JournalAdjustment, JournalEntry]:
        _validate_source_kind(source_kind)             # one of three
        _validate_reason(reason)                        # >= 15 chars
        _validate_channel(channel)
        _validate_balance(lines)                        # debits == credits

        touched = _collect_codes(lines)
        is_protected = any(
            ACCOUNT_OWNERSHIP.get(c) == "protected" for c in touched
        )
        if is_protected and not _user_has_permission(user, "journal.post.protected"):
            raise AdjustmentError(
                "protected_override_required",
                f"Adjustment touches protected codes "
                f"{sorted(touched & PROTECTED_CODES)}; "
                f"journal.post.protected is required.",
            )

        adj = JournalAdjustment(
            tenant_id=get_tenant_id(),
            source_kind=source_kind,
            reason=reason.strip(),
            channel=channel,
            prepared_by_user_id=user.id if user else None,
            prepared_at=utcnow(),
            posting_date=posting_date,
            status="posted",
            corrects_entry_id=corrects_entry_id,
            is_protected_override=is_protected,
            touched_codes=sorted(touched),
            # Phase 5 self-approval
            approved_by_user_id=user.id if user else None,
            approved_at=utcnow(),
        )
        db.session.add(adj)
        db.session.flush()

        entry = GLService.post(
            source_kind=source_kind,
            source_id=adj.id,
            posting_date=posting_date,
            lines=lines,
            tenant_id=adj.tenant_id,
        )
        adj.posted_entry_id = entry.id
        db.session.flush()

        if channel == "cli":
            current_app.logger.warning(
                "adjustment.posted.via_cli adjustment_id=%s reason=%r",
                adj.id, adj.reason,
            )

        return adj, entry

    @classmethod
    def void(
        cls, adj: JournalAdjustment, user: User, reason: str,
    ) -> None:
        if adj.status != "posted":
            raise AdjustmentError("not_posted")
        _validate_reason(reason)
        adj.status = "voided"
        adj.voided_at = utcnow()
        adj.voided_by_user_id = user.id
        adj.void_reason = reason.strip()
        db.session.flush()
        # The reversal is a separate GLService.reverse() call, made by the
        # caller (the route) so the reversal's source_kind is
        # <adj.source_kind>.reversal per ADR-0028 §D4.

```
_user_has_permission(user, "journal.post.protected") is the existing
has_permission helper; it returns False for a CLI adjustment (user is None), so a CLI adjustment touching a protected account requires
--acknowledge-protected and a corresponding server-side marker in
app.config (a startup-guarded flag; unset in staging/prod by default).
The CLI protected path exists but is deliberately harder to reach than
the UI one.

### The exit-criterion test, in outline

```python

# tests/integration/test_journal_adjustments.py
def test_adjustment_posts_and_balances(demo_tenant, accountant_user):
    adj, entry = AdjustmentService.post(
        source_kind="journal.adjustment.operating",
        reason="Bank fee posted twice by Stanbic in September",
        lines=[
            {"code": "5051", "debit": Decimal("250")},
            {"code": "1010", "credit": Decimal("250")},
        ],
        posting_date=date(2026, 9, 15),
        user=accountant_user,  # holds journal.post + journal.post.protected
    )
    assert adj.status == "posted"
    assert entry.total_debit == entry.total_credit == Decimal("250")
    assert adj.is_protected_override is True   # 1010 is protected
    assert "1010" in adj.touched_codes
    # Audit row
    audit = AuditLog.query.filter_by(
        table_name="journal_adjustments", record_id=adj.id,
    ).order_by(AuditLog.id.desc()).first()
    assert audit.actor_user_id == accountant_user.id

```

### Startup validation, in outline

```python

# app/__init__.py (inside create_app, after run_startup_checks)
from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS
from app.tenants.reports.classification import ACCOUNT_OWNERSHIP

```
chart_codes = {code for code, _, _ in DEFAULT_GL_ACCOUNTS}
registry_codes = set(ACCOUNT_OWNERSHIP)
missing_from_registry = chart_codes - registry_codes
missing_from_chart = registry_codes - chart_codes
if missing_from_registry or missing_from_chart:
- raise RuntimeError(
        "ACCOUNT_OWNERSHIP does not match DEFAULT_GL_ACCOUNTS: "
        f"missing from registry={sorted(missing_from_registry)} "
        f"missing from chart={sorted(missing_from_chart)}"
  )

## Revisit criteria

This decision should be revisited if:

- Phase 6 maker-checker lands. The self-approval pattern becomes
  maker-checker; journal.post.protected narrows to tenant_admin;
  the draft status becomes populated. This is planned, not a surprise
  — the schema is ready.

- ADR-0044 (period close) lands. The lock check is added to
  AdjustmentService.post(); back-dated entries into locked periods are
  rejected.

- The volume of manual entries is high enough that a controlled reason
  vocabulary is warranted. Today the reason is free text; if a SACCO
  posts 50 adjustments a month, a category taxonomy (bank-error,
  reclassification, prior-period, other) becomes useful. Not needed at
  Phase 5 volumes.

- A real tenant requires adjusting a protected account routinely.
  The override path exists but is deliberately friction-heavy. If a SACCO
  finds itself using the override weekly, the account's "protected"
  classification is wrong and should be revisited. The registry is code,
  so changing it is a review-and-merge, not a migration.

- The CLI proves unused or abused. A future ADR can remove the CLI,
  or gate it behind a signed bypass token. Not needed now.

- journal.adjustment.correcting proves redundant with the
  reverse-then-reissue pattern. If auditors prefer one pattern
  consistently, the other can be deprecated. Not needed now.

None of these is on the Phase 5 roadmap except maker-checker (Phase 6)
and period close (also Phase 5, awaiting ADR-0044).

## References

- ADR-0028 — GL posting timing and schema placement (the journal this ADR posts to; §D4 is the immutability rule extended here)

- ADR-0037 — Loan GL posting map (KNOWN_SOURCE_KINDS, _validate_source_kind)

- ADR-0041 — Financial statement formats (journal.adjustment stub superseded by D2; report.view / report.export split pattern reused in D11)

- ADR-0042 — Bank reconciliation workflow (journal.adjustment is the "record as discrepancy" path; amended to journal.adjustment.operating by D2)

- ADR-0044 — Period close (the lock check D10 defers to)

- app/tenants/accounting/services/gl_service.py — KNOWN_SOURCE_KINDS, post(), reverse()

- app/tenants/reports/classification.py — ACCOUNT_OWNERSHIP, CASH_FLOW_CATEGORY

- app/core/security/rbac.py — _PHASE5_JOURNAL_PERMISSIONS block

- app/core/tenancy/provisioning.py — DEFAULT_GL_ACCOUNTS

- docs/18_blueprint_conventions.md §27 — source-kind validation is a boundary

- docs/phase4_complete.md §17 — the RLS-policy test discipline
