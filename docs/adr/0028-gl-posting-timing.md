# ADR-0028: General Ledger Posting Timing and Schema Placement

- **Status:** Accepted, implemented in Phase 3 Part 1
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0024 (savings interest accrual) — the algorithm this ADR
    posts to the ledger
  - ADR-0027 (cash session variance) — a money movement this ADR
    posts
  - `docs/26_phase3_plan.md` section 3 decision 5
  - `docs/21_development_phases.md` — Phase 3 exit criterion 3

---

## Context

Every money movement in a SACCO has two sides: the member-facing
effect (a savings balance goes up) and the accounting effect (an
asset and a liability both change). The member sees the first.
The auditor sees the second.

Phase 3 introduces the first money movements in the codebase:
deposits, withdrawals, share purchases, dividends, cash
adjustments. Each must produce a balanced journal entry — debits
equal credits — for the SACCO's books to be truthful. The Phase 3
exit criterion is explicit:

> **Trial balance balances after every test.**

That criterion is not achievable without a general ledger. A
trial balance is a list of every account in the chart of accounts
with its net debit or credit position; it must sum to zero. To
compute it, the platform needs a place to record debits and
credits.

The `gl_accounts` table has existed since Phase 0 (migration
`0004_gl_accounts`), schema-only. It holds the chart of accounts:
code, name, type. What does not exist — and what Phase 3 must
decide whether to add — are the tables that hold the journal
itself:

    journal_entries    — a balanced set of lines
    journal_lines      — one per account affected

The roadmap (`docs/21_development_phases.md`) places these tables
in **Phase 5**. That placement is now in tension with Phase 3's
exit criterion.

### The tension, plainly

- **The exit criterion requires a trial balance.** A trial balance
  requires journal lines. Journal lines require the journal
  tables.
- **The roadmap says the tables arrive in Phase 5.** If that is
  honoured, Phase 3 ships without the tables and the exit
  criterion is unverifiable.

There are three ways to resolve this. The plan document names
them as options A, B, and C. This ADR picks one.

### The two sub-decisions

Beneath the tension are two separate questions that can be
answered independently:

1. **Timing: when is a journal entry written?** Immediately, in
   the same transaction as the member-visible change? Or on a
   nightly batch that reads the day's transactions and posts
   them?

2. **Schema: where does the journal live?** In Phase 3 (so the
   exit criterion is verifiable) or in Phase 5 (so the roadmap
   is honoured)?

The two are related but not the same. Timing is about
consistency. Placement is about sequencing.

---

## Decision

### D1 — Journal entries post immediately, in the same transaction

Every money movement writes its journal entry inside the same
database transaction as the member-visible change. If the journal
insert fails, the member-visible change rolls back. If the
member-visible change fails, no journal entry is written. There
is no window in which one exists without the other.

Concretely, a savings deposit becomes:

    BEGIN;
      INSERT INTO savings_transactions (...) VALUES (...);
      UPDATE savings_accounts SET balance = balance + :amount
        WHERE id = :account_id;
      INSERT INTO journal_entries (...) VALUES (...) RETURNING id;
      INSERT INTO journal_lines (entry_id, account_id, debit, credit)
        VALUES
          (:entry_id, :cash_gl_account, :amount, 0),
          (:entry_id, :savings_liability_account, 0, :amount);
    COMMIT;

Four statements, one transaction. Either all four succeed or none
do.

### D2 — Immediate posting is the *only* valid timing for a
financial system

The alternative — a nightly batch that reads the day's
transactions and posts them — introduces a window in which the
member sees a balance but the ledger does not. During that
window:

- A trial balance is wrong.
- A report run at 23:55 does not match the same report at 00:05.
- A cash reconciliation cannot be trusted.
- A dispute cannot be resolved by inspecting the books alone.

For an MIS that a SACCO will use to prepare UMRA regulatory
returns and to answer member disputes, immediate posting is not
optional. The alternative is used by some legacy banking systems
for performance reasons; it is not appropriate here.

The performance cost is real but small. Two extra INSERT
statements per money movement, on the same indexed tables, in the
same transaction. At Phase 3 volumes (a SACCO doing 200
transactions a day), the overhead is negligible.

### D3 — The journal tables arrive in Phase 3, not Phase 5

The `journal_entries` and `journal_lines` tables are created in
Phase 3, in migration `0017_gl_core`. (The number is one higher
than this ADR originally predicted; a Phase 2 fix claimed the
`0016` slot first. See §"Migration numbering" below.)

The roadmap's placement of these tables in Phase 5 is amended by
this ADR. Phase 5 keeps:

- The manual journal entry UI.
- The full financial statements (P&L, balance sheet, cash flow).
- Bank reconciliation.
- Fixed asset register and depreciation.
- Monthly partitioning of `journal_lines`.

What moves from Phase 5 to Phase 3:

- The `journal_entries` and `journal_lines` tables.
- The `GLService` posting primitive.
- The `TrialBalanceService` (a read-only report).
- A minimal accounting viewer (Phase 3 needs to display the
  trial balance so the exit criterion can be observed).

This is the smallest change that makes the exit criterion
verifiable. Phase 5 becomes a reports-and-UI phase rather than a
data-model phase, which is closer to what it should have been
anyway: the schema for the ledger is domain core, not reporting.

### D4 — Every journal entry is immutable

Journal entries and lines are **never updated**. They are never
deleted. If a posted entry is wrong:

1. Write a **reversing entry** that swaps debits and credits of
   the original.
2. Write the **correct entry**.
3. The original stays. The reversal stays. The correction stays.

Three entries in the journal, three entries in the audit log. The
history is complete.

The only mutation permitted on a journal entry is setting
`reversed_by_entry_id` on the original once (a nullable FK to the
reversal). This is a one-time marker, not an edit of the
financial content.

The `GLService.reverse(entry_id, reason)` method performs the
reversal. The `reason` is required and is recorded in the audit
log, not in the journal row (the journal row is a financial
artifact, not a memo).

### D5 — Every entry is atomic across accounts

An entry has at least two lines. The sum of debits equals the sum
of credits. The service asserts this before insert; the database
enforces it with a deferred constraint or an after-insert check.

For Phase 3, the assertion is in the service:

    if sum(line.debit for line in lines) != sum(line.credit for line in lines):
        raise GLError("unbalanced_entry")

A balanced check in SQL is possible (a materialised column on
`journal_entries` holding `total_debit`, with `total_debit =
total_credit` enforced by CHECK). This is a Phase 5 hardening
item; the Phase 3 service check is sufficient.

### D6 — Posting is a service call, not a signal, not a hook

Every service that writes a money movement calls
`GLService.post()` explicitly, in the same method, before commit.

No signals. No SQLAlchemy event listeners. No hooks. The
`post()` call is visible in the code where the money movement
happens.

Why not signals: a signal subscriber that fails silently would
leave an unbalanced ledger without alerting the caller. A
direct call that raises propagates up to the transaction
boundary, which rolls back.

Why not event listeners: the audit listener already demonstrates
the pattern, but the audit log is a *record of what happened*,
not a *part of what must happen*. The ledger is the latter. A
missing ledger entry is a correctness bug, not a missing
observation. Explicit is better.

### D7 — Each source service defines its posting rules in one
place

The savings service knows which GL accounts a deposit affects.
The shares service knows its own. The cash service knows its own.
None of them encode the account codes inline; they read them
from a per-tenant configuration.

The GL account codes come from the seeded chart of accounts.
The default chart (from Phase 0) has 19 accounts. The relevant
ones for Phase 3:

| Code | Name | Type |
|---|---|---|
| 1000 | Cash on Hand | Asset |
| 1010 | Bank — Main | Asset |
| 1020 | MoMo Collection | Asset |
| 2000 | Member Savings | Liability |
| 2010 | Member Shares | Liability |
| 3000 | Retained Earnings | Equity |
| 4000 | Interest Income — Loans | Income |
| 4010 | Fees & Charges | Income |
| 4030 | Cash Over | Income |
| 5000 | Interest Expense — Savings | Expense |
| 5050 | Cash Short | Expense |

The mapping from a money movement to a pair (or more) of GL
accounts is tenant-configurable, with sane defaults seeded at
provisioning. A SACCO with a non-standard chart can remap without
a code change.

Phase 3 seeds the defaults and reads them. The remapping UI is
Phase 5.

### D8 — Posting is per money movement, not per batch

The unit of posting is a single money movement. A deposit is one
entry. A withdrawal is one entry. An interest post to 300 accounts
is 300 entries, not one.

The alternative — one "monthly interest" entry with a line per
account — is rejected. It would produce a journal entry with 300
lines, which is awkward to display, awkward to reverse, and
awkward to reconcile against the individual `savings_transactions`
rows.

Per-transaction entries make the reconciliation trivial: for
every `savings_transactions` row, there is exactly one
`journal_entries` row.

### D9 — A trial balance is available from day one

`TrialBalanceService.compute(as_of_date)` returns every GL
account with its net position as of the given date:

    [
      {"code": "1010", "name": "Cash on Hand",
       "debit": "150000.00", "credit": "0.00"},
      {"code": "2010", "name": "Member Savings",
       "debit": "0.00", "credit": "150000.00"},
      ...
    ]

The list sums to zero on the debit side and zero on the credit
side. The exit-criterion test asserts this after every money
movement.

A minimal read-only viewer at `/accounting/trial-balance` displays
it. Phase 5 replaces this with a full accounting UI.

### D10 — The GL is tenant-scoped

`journal_entries` and `journal_lines` are tenant-scoped, strict
RLS, like every other tenant business table. Each SACCO has its
own books. Cross-tenant visibility is granted only to platform
admins, under the same rules as every other tenant table.

The GL is not a shared platform-wide ledger. This is the only
reasonable shape for a multi-tenant SACCO MIS: a SACCO's books
belong to that SACCO.

---

## Consequences

### Positive

- **The exit criterion is verifiable.** Trial balance balances
  because the journal exists and is balanced.
- **Immediate posting means no reconciliation window.** Every
  money movement is fully reflected in the books at commit time.
- **Reversals preserve history.** An auditor can see what was
  posted, what was reversed, and what was corrected.
- **The GL is auditable through the existing mechanism.** The
  audit listener picks up journal inserts automatically (they are
  in `AUDITED_TABLES`).
- **Phase 5 becomes lighter.** Phase 5 was going to be a large
  phase: introduce the journal schema, backfill from Phase 3
  data, build the reports. With the schema front-loaded into
  Phase 3, Phase 5 focuses on the reports and the manual-entry
  UI.
- **The GL service is small.** `GLService.post()` is
  approximately 40 lines. It validates balance, writes the entry
  and lines, and returns. Everything else (which accounts, which
  amounts) is the calling service's concern.

### Negative

- **Phase 3 is larger.** Introducing the journal tables and
  service is real work. Estimated: 2–3 days added to the phase.
  Offset by Phase 5 being 2–3 days smaller.
- **Every Phase 3 service author must know the GL.** A savings
  transaction is not just an account update; it is an account
  update plus a journal entry. The distinction must be explicit
  in code review.
- **A missing `GLService.post()` call is a silent correctness
  bug.** The transaction commits successfully; the member's
  balance is right; the ledger is wrong. Mitigation:
  - Every money-movement test asserts a balanced journal exists
    for the movement.
  - A "journal coverage" test iterates every
    `savings_transactions`, `share_transactions`, and
    `cash_movements` row and asserts a matching
    `journal_entries` row exists.
  - A code-review checklist item: any service that writes a
    money table must call `GLService.post()` in the same
    transaction.
- **The `journal_lines` table will grow quickly.** At 500 SACCOs
  × 1,000 transactions/day × 2 lines = 1 billion lines per year.
  This is why the roadmap called for partitioning in Phase 5.
  The partitioning plan is unchanged: monthly partitioning of
  `journal_lines` by `created_at`, in migration `0022_partitions`.
  Phase 3 creates the table unpartitioned; the volume at Phase 3
  is trivial (a single tenant, a few hundred rows a day).

### Neutral

- **The `gl_accounts.balance` column is not used.** The Phase 0
  schema has a `balance` column on `gl_accounts`. With a real
  journal, the balance is computed by summing `journal_lines`.
  The column can be:
  - Dropped in a Phase 3 migration (cleaner).
  - Kept and maintained as a cache (faster reads, more code to
    keep consistent).

  Phase 3 **drops the column**. It has never been populated; the
  accounts are schema-only. Its presence would be a temptation to
  denormalise, and the denormalisation is not needed at Phase 3
  volumes. A Phase 5 materialised view can provide a cached
  balance if read performance requires it.

- **The chart of accounts is seeded at provisioning.** The 19
  default accounts from Phase 0 provisioning become the initial
  GL account set. A SACCO that wants to customise the chart will
  need a UI; that UI is Phase 5.

---

## Alternatives rejected

### A — Full journal schema in Phase 3 (chosen)

Stated above. This is the decision.

### B — Running total on `gl_accounts`, journal in Phase 5

`gl_accounts.balance` is updated directly on every money movement:
debit increases an asset, credit increases a liability. The
trial balance sums the balances. Phase 5 introduces the journal
and reconstructs it from the transaction tables.

**Rejected** for four reasons:

1. **The running total is a cache, not a record.** Once it is
   wrong (a bug, a crash, a concurrent update), the only way to
   fix it is to reconstruct from transactions. The journal *is*
   the reconstruction, done correctly, from day one.

2. **There is no audit trail for the balance.** "Why is this
   account 150,000?" is answered by "someone incremented it." A
   journal row answers the same question with a posting date, a
   counterparty account, and a source transaction.

3. **Reversals are awkward.** Reversing a running total means
   applying an inverse increment. What if the original was
   wrong in a subtle way? The journal approach captures the
   original entry, the reversal, and the correction as three
   discrete facts.

4. **Concurrent updates to `gl_accounts` contend.** Every
   deposit to every member hits the same Cash on Hand row. The
   journal approach appends; it does not update a hot row.

### C — Defer GL entirely; the trial-balance exit criterion is
reinterpreted

Phase 3 does not introduce a ledger. The "trial balance
balances" exit criterion is met by a simpler invariant: every
`savings_transactions` row has a matching reverse, or every
money movement is documented as balanced by the service that
writes it.

**Rejected** as a category error. A trial balance is a specific
artifact defined by accounting. It cannot be satisfied by a
different artifact that happens to be balanced in a different
sense. If the criterion cannot be met, it should be revised
explicitly, not reinterpreted silently.

Option C also fails an auditor's question: "Show me the trial
balance." There would be no such thing.

### D — Journal in Phase 5 as originally planned; the exit
criterion is removed from Phase 3

Adjust Phase 3's exit criteria to remove "trial balance
balances." Move the criterion to Phase 5.

**Rejected** because it weakens Phase 3 without cause. Phase 3's
money movements need a ledger to be correct. The criterion is a
symptom of that need, not an arbitrary rule. Moving the criterion
would move the ledger's introduction to Phase 5 but not remove
the need — the need would surface in Phase 3 as an unaddressable
correctness gap.

### E — Journal entries posted by a signal subscriber

A `savings.deposited` signal fires; a subscriber in the accounting
module posts the journal entry.

**Rejected** because signal failures are silent by design (see
D6). A financial correctness invariant cannot depend on a
mechanism that prefers to swallow errors.

### F — Journal entries posted by a SQLAlchemy
`before_flush` listener on the money tables

An event listener observes inserts to `savings_transactions`,
`share_transactions`, and `cash_movements` and adds journal
entries to the same session.

**Rejected** for three reasons:

1. **The listener must know the posting rule.** Which GL accounts
   a deposit affects depends on tenant configuration and on the
   transaction subtype (deposit vs. withdrawal vs. interest vs.
   fee). The listener would have to duplicate the routing logic
   that belongs in the service.

2. **Debugging is harder.** An entry that "appears" without a
   corresponding line in the service code is harder to trace.

3. **Tests become magical.** A test that inserts a
   `savings_transactions` row and expects a journal entry to
   follow is testing an implicit contract. An explicit
   `GLService.post()` call is a testable contract.

The event-listener pattern is right for the audit log (which is
observational) and wrong for the ledger (which is fundamental).

### G — One journal entry per month, with one line per member

Month-end interest is posted as a single entry with 300 lines.
A share dividend similarly.

**Rejected** because it violates D8 (per-transaction posting) and
creates entries that cannot be reversed cleanly. If one member's
interest was wrong, the reversal would have to reverse the whole
month's entry.

### H — Journal entries store the source directly, no lines

A table `journal` with columns `debit_account`, `credit_account`,
`amount`, `source_id`. Simpler than entries + lines.

**Rejected.** Real accounting has multi-line entries (a loan
disbursement might be: debit Loans Receivable, credit Cash,
credit Fee Income; three lines, two accounts, one entry). A
two-column design cannot represent that. The
entries-plus-lines model is the standard for a reason.

---

## Migration numbering

Phase 3 produced the following migrations. The numbering shifted
from the plan when a Phase 2 fix claimed the `0016` slot before
the GL migration was authored.

| Revision | Contents |
|---|---|
| `0016_branch_columns` | `branches.address`, `branches.phone` — a Phase 2 fix that landed during Phase 3 |
| `0017_gl_core` | `journal_entries`, `journal_lines`; strict RLS |
| `0018_savings` | `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions`; strict RLS |
| `0019_shares` | `share_products`, `share_accounts`, `share_transactions`; strict RLS |
| `0020_cash` | `cash_sessions`, `cash_movements`; strict RLS |
| `0021_cash_gl_accounts` | Seeds `4030 Cash Over`, `5050 Cash Short` for pre-existing tenants |
| `0022_cash_variance_check` | Relaxes the variance-reason CHECK on `cash_sessions` |

The GL migration is the first of the money-schema migrations. It
creates `journal_entries` and `journal_lines` with strict RLS. It
does **not** drop `gl_accounts.balance`. That column has been
present since Phase 0 (`0004_gl_accounts`) and has never been
read or written — every balance is computed from `journal_lines`.
Dropping an unused column is a Phase 5 cleanup item, not a
Phase 3 concern; leaving it in place is inert.

The money movement tables (`savings_transactions`,
`share_transactions`, `cash_movements`) carry `source_kind` and
`source_id` columns that record a journal entry's provenance.
They do **not** declare a foreign key to `journal_entries`. The
link is by convention, not by constraint. This is deliberate: a
money movement and its journal entry are written in the same
transaction, but the FK would force a write ordering that
complicates reversals (the reversal's `source_id` points at the
original transaction, not at a new one).

Provisioning (`provision_tenant`) seeds the chart of accounts;
the migration does not. A tenant provisioned before Phase 3 gets
the two cash variance accounts from `0021_cash_gl_accounts`
instead of from the provisioning path.

---

## Implementation snapshot

Files that will exist after Phase 3 Part 1:

| File | Role |
|---|---|
| `app/tenants/accounting/models.py` | `JournalEntry`, `JournalLine` added alongside the existing `GLAccount` |
| `app/tenants/accounting/services/gl_service.py` | `post()`, `reverse()`, and the pure helpers `to_amount()`, `validate_lines()`, `invert_lines()` |
| `app/tenants/accounting/services/trial_balance_service.py` | `compute(as_of, include_zero)` |
| `app/tenants/accounting/permissions.py` | `accounting.read`, `accounting.post` |
| `app/tenants/accounting/routes.py` | Trial-balance viewer at `/accounting/trial-balance` |
| `app/tenants/accounting/templates/accounting/trial_balance.html` | Read-only view |
| `migrations/versions/0017_gl_core.py` | `journal_entries`, `journal_lines` + RLS |
| `tests/unit/test_gl_posting.py` | 35 cases: line validation, arithmetic, reversal inversion |
| `tests/integration/test_gl_entries.py` | 14 cases: posting, reversal, audit, RLS isolation |
| `tests/integration/test_trial_balance.py` | 11 cases including `test_balanced_after_every_operation` |

### `GLService.post()`, in outline

```python
class GLError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class GLService:

    @classmethod
    def post(
        cls,
        source_kind: str,          # "savings.deposit", "shares.purchase", ...
        source_id: int,
        posting_date: date,
        lines: list[dict],          # [{"code": "1010", "debit": ...}, ...]
        tenant_id: int,
    ) -> JournalEntry:
        """Write a balanced journal entry. Raises GLError if unbalanced.

        Caller is responsible for the transaction boundary; this
        method uses flush, not commit.
        """
        debit_total = sum(
            (Decimal(str(l.get("debit", 0))) for l in lines),
            start=Decimal("0"),
        )
        credit_total = sum(
            (Decimal(str(l.get("credit", 0))) for l in lines),
            start=Decimal("0"),
        )
        if debit_total != credit_total:
            raise GLError(
                "unbalanced_entry",
                f"debits {debit_total} != credits {credit_total}",
            )
        if debit_total == 0:
            raise GLError("empty_entry")

        # Resolve account codes to ids (cached per request).
        codes = {l["code"] for l in lines}
        accounts = cls._accounts_by_code(tenant_id, codes)

        entry = JournalEntry(
            tenant_id=tenant_id,
            posting_date=posting_date,
            source_kind=source_kind,
            source_id=source_id,
            total_debit=debit_total,
            total_credit=credit_total,
        )
        db.session.add(entry)
        db.session.flush()

        for l in lines:
            line = JournalLine(
                tenant_id=tenant_id,
                entry_id=entry.id,
                account_id=accounts[l["code"]].id,
                debit=Decimal(str(l.get("debit", 0))),
                credit=Decimal(str(l.get("credit", 0))),
            )
            db.session.add(line)

        db.session.flush()
        return entry

    @classmethod
    def reverse(
        cls,
        *,
        entry: JournalEntry,
        posting_date: date,
        reason: str,
    ) -> JournalEntry:
        """Post a reversal of ``entry``.

        ``reason`` is required and is recorded in the audit log.
        The journal row itself does not carry a reason column; a
        journal entry is a financial fact, not a memo.
        """
        if entry.reversed_by_entry_id is not None:
            raise GLError("already_reversed")
        if not reason or not reason.strip():
            raise GLError("reason_required")

        reversal = cls.post(
            source_kind=f"{entry.source_kind}.reversal",
            source_id=entry.source_id,
            posting_date=posting_date,
            lines=[
                {
                    "code": line.account.code,
                    "debit": line.credit,
                    "credit": line.debit,
                }
                for line in entry.lines
            ],
            tenant_id=entry.tenant_id,
        )
        entry.reversed_by_entry_id = reversal.id
        db.session.flush()
        return reversal
```

The `reason` argument to `reverse` is passed through to the audit
system via a small helper; the journal entry itself does not carry
a reason (it is a financial fact, not a memo).

### Posting rules per source, in outline

| Source | Debit | Credit |
|---|---|---|
| `savings.deposit` | 1000 Cash on Hand | 2000 Member Savings |
| `savings.withdrawal` | 2000 Member Savings | 1000 Cash on Hand |
| `savings.interest` | 5000 Interest Expense — Savings | 2000 Member Savings |
| `shares.purchase` | 1000 Cash on Hand | 2010 Member Shares |
| `shares.redemption` | 2010 Member Shares | 1000 Cash on Hand |
| `shares.dividend` | 3000 Retained Earnings | 2010 Member Shares |
| `cash.session.close.variance.short` | 5050 Cash Short | 1000 Cash on Hand |
| `cash.session.close.variance.over` | 1000 Cash on Hand | 4030 Cash Over |

**Not posted: opening a cash session.** The session opens without a
journal entry. The drawer's starting cash is captured by
`cash_sessions.opening_amount` as a recorded count, not as a
movement — no money enters or leaves the SACCO when a teller
counts the drawer at the start of the day. Funding a drawer from
a bank transfer is a distinct operation and would post its own
entry (`1000` / `1010`) if a later phase introduces it.

Codes match `DEFAULT_GL_ACCOUNTS` in
`app/core/tenancy/provisioning.py`. Any service that posts to the
ledger reads the code from that constant, not from this table.
This table documents which codes map to which movement; the
constant is the source of truth.
The exact mappings for cash sessions depend on ADR-0027 (cash
session variance); this table is illustrative.

---

## Revisit criteria

This decision should be revisited if:

- **Posting overhead becomes measurable.** Two extra inserts per
  money movement, at Phase 3 volumes, is negligible. At 10,000
  transactions per second across the platform, it would matter.
  That is not a realistic Phase 3 or even Phase 10 concern.
- **A regulator requires a different journal shape.** UMRA has
  not published one. If it does, the schema change is a
  migration and a service change.
- **The `journal_lines` table's growth exceeds the partitioning
  plan.** Phase 5 partitions by month. If Phase 3 or 4 produces
  a single tenant with millions of lines a month, partitioning
  moves earlier.
- **A tenant wants to run their own books elsewhere.** A future
  feature might allow exporting journal entries to a third-party
  accounting system. That is a data-extraction concern, not a
  posting-timing concern.
- **Materialised trial balances become necessary for performance.**
  A `journal_lines` summary table refreshed by Celery. Phase 5
  concern.

None of these is on the roadmap.

---

## References

- `docs/26_phase3_plan.md` section 3, decision 5
- `docs/21_development_phases.md` — Phase 3 exit criterion 3;
  the original placement of the journal schema in Phase 5
- `docs/04_functional_spec_sacco.md` — Phase 3 will extend this
  with section 13 (Savings); Phase 5 with section 16 (Accounting
  and reports)
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — GL account, journal entry,
  trial balance definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0024 — savings interest accrual (the algorithm this ADR
  posts to the ledger)
- ADR-0027 — cash session variance (a money movement this ADR
  posts)
- `app/tenants/accounting/models.py` — the existing `GLAccount`
  model this ADR extends
- `migrations/versions/0004_gl_accounts.py` — the Phase 0
  migration that created the chart