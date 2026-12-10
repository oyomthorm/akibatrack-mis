# ADR-0045: Bank Account GL Codes

- **Status:** Accepted (2026-11-05). Implemented in Phase 5 Part 5.
- **Date:** Phase 5 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Accountant
- **Related:**
  - ADR-0028 (GL posting timing and schema placement) — the journal these GL codes carry
  - ADR-0037 (loan GL posting map) — `KNOWN_SOURCE_KINDS`; the guard this ADR extends
  - ADR-0039 (bank accounts and integration interfaces) — the `bank_accounts` schema this ADR completes
  - ADR-0041 (financial statement formats) — the balance sheet that must show each bank account distinctly
  - ADR-0042 (bank reconciliation workflow) — §D10 requires the uniqueness constraint this ADR adds; §D7 references the `4015` account this ADR creates
  - ADR-0043 (manual journal entries) — the protected-account reclassification path for tenants with multiple bank accounts before this ADR
  - `app/integrations/bank_statements/base.py` — the `BankStatementImporter` ABC
  - `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`

---

## Context

ADR-0039 reserved `bank_accounts` in Phase 4 pre-work, with a `gl_account_id` column pointing at a `gl_accounts` row. In practice, every account in the seeded chart points at `1010 Bank - Main` — the only bank account in `DEFAULT_GL_ACCOUNTS`. No `bank_accounts` rows were created at provisioning. The table exists, empty, waiting for Phase 5.

ADR-0042 defined reconciliation and requires that each `bank_accounts` row have a `gl_account_id` **unique among the tenant's active bank accounts** (§D10). Without that uniqueness:

- Two bank accounts share `1010`. The reconciliation's match query (`journal_lines.account_id = bank_account.gl_account_id`) sees the same journal lines for both accounts. Every statement line would match against the wrong account or double-match, and the `UNIQUE (matched_journal_line_id)` constraint on `bank_statement_lines` would prevent the second match — with a cryptic error.
- The balance sheet's `Cash at Bank` line is `1010`'s balance, not any individual bank account's. A SACCO that holds 400,000 UGX across three accounts sees one 400,000 line and cannot tell which account holds what.
- `bank_accounts.current_balance` (ADR-0039 §D2's cache) is meaningless. It is described as "the bank's reported balance at the last reconciliation's close," but with two accounts pointing at the same GL code, both reconciliations read the same journal and cache the same value.

ADR-0042 §D7 further requires `4015 Bank Interest Income` — the account that the `bank.interest` source kind credits. It does not exist in `DEFAULT_GL_ACCOUNTS`. The `bank.charge` source kind can credit the account's `gl_account_id` directly (the bank account's own code, as a credit to 1010-type accounts is meaningful); `bank.interest` needs an income-side account, which `4015` provides.

### What a tenant sees after Phase 5 ships without this ADR

- Reconciliation exists but cannot be started — every bank account shares `1010`, and `BankReconciliationService.start()` (per ADR-0042 §D10's runtime check) refuses.
- Bank interest cannot be recorded from a reconciliation — `4015` does not exist.
- The chart has exactly one bank account. A SACCO with three real bank accounts has one `bank_accounts` slot and nowhere to put the other two.

This ADR completes the bank account story: every bank account gets its own GL code, every tenant gets a first bank account pre-seeded, new ones can be added with per-account codes, and the reconciliation ADR-0042 designed actually works.

### The chart-of-accounts question

The seeded chart has one bank-adjacent code: `1010 Bank - Main`. It also has:

- `1000 Cash on Hand` (physical cash, not a bank)
- `1020 MoMo Collection` (MoMo wallet aggregation, technically a bank account type per ADR-0039 §D3)
- `1050 Bank - In Transit` (cheques in flight; a reconciling account, not a bank)

A new bank account needs a code. Three shapes:

1. **Fixed set** — reserve `1010`–`1099` and assign sequentially.
2. **Tenant-chosen codes** — the user supplies `1011` or `1030` or `1055` when creating a bank account; the service validates.
3. **Auto-incremented codes** — `1010`, `1011`, `1012` in creation order.

Option 1 wastes codes if a SACCO has five accounts (it uses `1010`–`1014`, leaving 76 unused). Option 2 is flexible but requires the user to know the convention. Option 3 is easiest for the user but obscures intent (a code that used to mean "Stanbic Current" might get reassigned after a deactivation if the same slot is reused).

The design in this ADR: **tenant-chosen codes, with a service-level validation that the code is an asset-type account not otherwise in use.** Most users will pick `1011`, `1012`, `1013` in sequence; the service does not enforce sequence but does enforce type and uniqueness. This is the same freedom a tenant has when customising any other chart account (ADR-0028 §D7 note on chart remapping), applied to bank accounts specifically.

### The migration-of-existing-tenants question

Every tenant that has been operating before Phase 5 has journal activity on `1000`, not on `1010`. The posting rules from Phase 3 and Phase 4 route savings, shares, loans, and cash movements through `1000 Cash on Hand`. `1010` is present in the chart but has zero journal activity — it is a placeholder for the future bank integration that Phase 3 and Phase 4 did not need.

So the migration question is simpler than expected: for a pre-Phase-5 tenant, `1010` exists but has zero journal lines. Seeding a `bank_accounts` row pointing at it is clean.

But: a SACCO that has been using the platform for a year may *want* its `1010` to have meaning. If they never had a bank account recorded, and now they create one, the "seeded" record is a placeholder they need to fill in. The seed reflects that: `bank_name = 'Bank - Main'`, `account_number = 'TBD'`, and a `notes` field explaining the placeholder status.

If a tenant later adds a second bank account at `1011`, they do so through the Phase 5 UI, and the second account carries its own GL code. The first tenant to need a second bank account is the first tenant to exercise the new-account flow.

### What this ADR does not decide

- **Fiscal year changes.** ADR-0044's concern.
- **Multi-currency per bank account.** `bank_accounts.currency` exists (ADR-0039 §D1), default `'UGX'`. Multi-currency handling is out of scope.
- **Sub-ledger accounts.** A single GL code per bank account; no parent/child hierarchy. If a SACCO wants "1010 Bank (parent) with sub-accounts 1010.001, 1010.002," that is a chart redesign, not a bank account feature.
- **Reclassification of pre-existing journal activity to a new bank account code.** A tenant with journal lines on `1010` who adds a second bank account at `1011` and wants to move some `1010` lines to `1011` must post a `journal.adjustment.operating` (ADR-0043) — journal lines are immutable (ADR-0028 §D4), so the correction is a reclassification entry, not an edit. This is a data operation, not a bank-account feature.

---

## Decision

### D1 — Each bank account has its own `gl_account_id`

Every `bank_accounts` row points at exactly one `gl_accounts` row, and no two active bank accounts for the same tenant share a `gl_account_id`. This is enforced by a partial unique index (D3) and validated by the service (D8).

The GL account must be:

- **An asset-type account** (`gl_accounts.type = 'asset'`). Not contra-asset, not income, expense, liability, or equity.
- **Not in the exclusion list** `{1000, 1050, 1090, 1100, 1110}`. These are asset-type accounts that exist for non-bank purposes: physical cash, cheques in flight, loan loss allowance, loans receivable, interest receivable. A bank account pointed at any of them would confuse the modules that rely on them.
- **Not already the `gl_account_id` of another active bank account** for the same tenant (enforced by D3's unique index).

The remaining asset codes — `1010`, `1020`, and any new `10XX` created for this purpose — are eligible.

**Why a fixed exclusion list, not a fixed whitelist.** A whitelist (`1010`, `1011`, ..., `1099`) forces a SACCO with a non-standard chart to rename its accounts. An exclusion list lets a SACCO add new asset accounts and use them for bank accounts immediately, as long as they are not one of the five reserved purposes. The trade-off is that a user could point a bank account at `1015` (whatever `1015` means) — the service would accept it, and if `1015` is a legitimate new asset account for a bank, that is correct; if it is not, the user has made a mistake that the audit trail will record.

**Amendment to ADR-0039 §D1.** ADR-0039 §D1 said `gl_account_id` was "FK → `gl_accounts.id`". This ADR adds the type and exclusion-list constraints. The text of ADR-0039's schema (columns, nullable, defaults) is not rewritten.

### D2 — The migration seeds one bank account per tenant

Migration `0043_bank_gl_codes` creates one `bank_accounts` row per existing tenant, pointing at the tenant's `1010` `gl_accounts` row:

```sql

INSERT INTO bank_accounts (
    tenant_id, bank_name, account_number, account_type, currency,
    gl_account_id, opening_balance, current_balance, active, notes,
    created_at, updated_at
)
SELECT
    t.id,
    'Bank - Main',
    'TBD',
    'current',
    'UGX',
    ga.id,
    0,
    0,
    TRUE,
    'Created automatically during the Phase 5 upgrade. '
    'Please update bank_name and account_number to match your actual bank account.',
    now(),
    now()
FROM tenants t
JOIN gl_accounts ga ON ga.tenant_id = t.id AND ga.code = '1010'
WHERE NOT EXISTS (
    SELECT 1 FROM bank_accounts b
    WHERE b.tenant_id = t.id AND b.gl_account_id = ga.id
);

```

The migration runs with RLS disabled and re-enabled, following the `0021_cash_gl_accounts` pattern (see ADR-0039 §D5 and `docs/phase3_state.md` §4.2).

**Why seed at all.** A tenant that has never recorded a bank account needs a starting point. Without a seed, the reconciliation flow refuses to start (ADR-0042 §D10's runtime check would fire with no bank accounts to reconcile), and the accountant has to learn the new UI before doing anything else. Seeding one row gives them a working starting point: click, edit the placeholder details, reconcile.

**Why placeholders, not blank.** `bank_name` is `NOT NULL` (ADR-0039 §D1), and `account_number` is `NOT NULL`. The seed has to supply values. `'Bank - Main'` mirrors the GL code's name (the user immediately recognises it); `'TBD'` marks the placeholder status. The `notes` field instructs the user to update both fields before using the account for real reconciliation — but the seed is functional if they don't: they can reconcile against `1010` with placeholder metadata.

**Why skip if a `bank_accounts` row already exists at this `gl_account_id`.** Idempotent. Running the migration twice does not double-seed. Also handles the (rare, but possible) case where a tenant's `1010` is already in use as a bank account — for example if a Phase 4 tenant somehow created one manually via SQL. The migration respects that.

**What if a tenant has no `1010` `gl_accounts` row.** The JOIN produces no row for that tenant, so no seed is created. This should never happen (the `0004` migration seeded `1010` at provisioning) but the migration handles it gracefully: the tenant simply has no auto-created bank account and can create one through the UI.

**Log a warning for skipped tenants.** At migration time, `logger.warning` for any tenant with zero resulting `bank_accounts` row. Rare, but surfaced rather than silent.

### D3 — Partial unique index on `(tenant_id, gl_account_id) WHERE active`

Migration `0043_bank_gl_codes` creates:

```sql

CREATE UNIQUE INDEX ux_bank_accounts_tenant_gl_active
    ON bank_accounts (tenant_id, gl_account_id)
    WHERE active = TRUE;

```

**Why partial, not full.** A deactivated bank account still points at its `gl_accounts` row (journal entries on that code cannot be deleted — ADR-0028 §D4). If the index were full, a tenant that deactivated a bank account could never create another at the same code. The partial index allows:

- Deactivating an old bank account at `1010`.
- Creating a new one at `1010` (e.g., after re-linking to the correct bank details).

While still preventing:

- Two active accounts at the same code (the reconciliation ambiguity ADR-0042 §D10 protects against).

**Why `WHERE active = TRUE`, not `WHERE NOT active`.** The index covers active rows. Two active rows at the same code violate it; two inactive rows do not (which is fine — deactivated accounts are historical records).

**Reactivation interaction.** `BankAccountService.reactivate()` (D6) pre-checks that no other active bank account shares the code; if one does, it raises `BankAccountError("code_in_use")`. The unique index is the backstop — a race between two concurrent activations would be caught by the constraint, raising a raw `IntegrityError`. The service wraps the insert in a try/except and converts the error to `code_in_use` — the pre-check is for the common case and the constraint is for the race.

### D4 — Creating a new bank account

`BankAccountService.create()` runs in one transaction:

1. **Validate the requested GL code.** If the user supplied a code (e.g., `1011`), look up the existing `gl_accounts` row by `(tenant_id, code)`. If found, validate it is asset-type and not in the exclusion list (D1). If not found, create a new `gl_accounts` row with the requested code, name (default: `Bank - <bank_name>`), type `'asset'`.
2. **Validate `bank_name` and `account_number`.** Not empty, `bank_name` not `'Bank - Main'` (that's the placeholder), `account_number` not `'TBD'`. A real bank account should have real metadata. If the user is genuinely creating a second bank account with placeholder data, they can pass `--force-placeholder` to the CLI or check a box in the UI.
3. **Check the unique constraint (D3)**: no other active bank account for this tenant has this `gl_account_id`. Raise `BankAccountError("code_in_use")` if so.
4. **Create the `bank_accounts` row** with `active = TRUE`, `opening_balance = 0`, `current_balance = 0`.
5. **Commit.**

If any step fails, the whole transaction rolls back — no orphan `gl_accounts` row, no partial `bank_accounts` row.

**Why create the `gl_accounts` row here, not as a separate action.** A SACCO creating a second bank account should not need to navigate to the chart-of-accounts editor, add an account, then come back. The bank account UI is the only place most users will ever create an asset-type GL code. Wrapping both operations in one service call is the right ergonomic. The chart-of-accounts editor exists (Phase 0 seeded accounts; ADR-0028 §D7's note mentions per-tenant remapping as a Phase 5 UI concern) but is not the natural entry point for adding a bank account.

**Requested codes are user-supplied.** The UI presents a free-text "GL code" field pre-populated with the next available `10XX` code (e.g., if `1010` and `1020` are taken, offer `1011`). The user can override. The service validates.

**No `--force-placeholder` in the UI.** The UI form requires real values. The CLI has a `--force-placeholder` flag for the emergency case ("I need to bootstrap a bank account before I have the account number"). This mirrors ADR-0043 §D1's UI-first, CLI-break-glass pattern.

### D5 — `4015 Bank Interest Income` added to the chart

Migration `0043_bank_gl_codes` adds the `4015 Bank Interest Income` account:

1. **`DEFAULT_GL_ACCOUNTS` gains an entry:** `("4015", "Bank Interest Income", "income")`.
2. **Backfill for existing tenants:** following the `0021_cash_gl_accounts` pattern (RLS-disabled, insert-if-not-exists, RLS-reenabled):

```sql

INSERT INTO gl_accounts (tenant_id, code, name, type)
SELECT t.id, '4015', 'Bank Interest Income', 'income'
FROM tenants t
WHERE NOT EXISTS (
    SELECT 1 FROM gl_accounts g
    WHERE g.tenant_id = t.id AND g.code = '4015'
);

```

Chart count moves from 26 to 27. `ACCOUNT_OWNERSHIP` (ADR-0043 §D3) gains:

```python

"4015": "owned",   # Bank Interest Income

```

`CASH_FLOW_CATEGORY` (ADR-0041 §D6) does not need a per-account entry — the classification is by `source_kind` (`bank.interest`, which ADR-0042 §D7 classifies as `operating`). The account itself is just the ledger line the `bank.interest` entry touches.

**Why `4015`, not `4001` or `4010`.** `4010 Fees & Charges` is already taken. `4000 Interest Income — Loans` is the loan interest account. `4015` slots between `4010` and `4020 Penalty Income`, matching the convention that `40XX` is income. `4011`–`4014` are available for future income accounts if needed; `4015` is the first available after `4010`.

**Amendment to ADR-0042 §D7.** ADR-0042 §D7's `bank.interest` table row references `4015 Bank Interest Income`. That account now exists. The source kind `bank.interest` in `KNOWN_SOURCE_KINDS` (ADR-0042 §D7) is live.

### D6 — Deactivation and reactivation

**Deactivation** (`BankAccountService.deactivate(account, user)`):

1. If `active = FALSE`: raise `BankAccountError("already_inactive")`.
2. Check for active draft reconciliations on this account. If any exist: raise `BankAccountError("open_draft_reconciliations")`. The user must void or finalize them first. A finalized reconciliation does not block deactivation.
3. Set `active = FALSE`, `updated_at = now()`.
4. The GL code (`gl_accounts` row) is **not** deleted. Journal entries still reference it (immutable, ADR-0028 §D4). New entries can still post to it — the account's `gl_account_id` is not a lock on the GL, only on the `bank_accounts` row's status.
5. Historical `bank_statement_lines` and `bank_reconciliations` keep their FK to the deactivated account. They remain viewable.

**Reactivation** (`BankAccountService.reactivate(account, user)`):

1. If `active = TRUE`: raise `BankAccountError("already_active")`.
2. Pre-check D3's unique constraint: no other active bank account for this tenant shares this `gl_account_id`. If one does, raise `BankAccountError("code_in_use", "Another active bank account is using GL code {code}.")`.
3. Set `active = TRUE`, `updated_at = now()`.
4. Wrap in try/except `IntegrityError`; if it fires (race with another activation), raise `BankAccountError("code_in_use")`. The pre-check is for the common case; the constraint is for the race.

**Why deactivation does not lock the GL code.** The GL code is used by journal entries — historical and (potentially) future. Deactivating the `bank_accounts` row is a "this record is not currently in use" statement; it does not disable posting to the underlying GL. If a tenant wanted to prevent further postings to `1010`, they would need a different mechanism (a chart-of-accounts lock, out of scope for Phase 5).

### D7 — Permission: `bank.accounts.manage`

One new permission, added to `_PHASE5_BANK_PERMISSIONS` in `rbac.py`:

| Permission | `tenant_admin` | `manager` | `accountant` | `auditor` | others |
|---|---|---|---|---|---|
| `bank.accounts.manage` | yes | no | yes | no | no |

**Why `accountant` and not `manager`.** Same reasoning as ADR-0042 §D11 and ADR-0043 §D11: setting up bank accounts is an accounting function. The accountant knows the SACCO's banks; the manager signs off on reconciliation results. Splitting the roles preserves the separation.

**Amendment to ADR-0042 §D11.** ADR-0042 §D11 stated: "Bank account CRUD (create/edit/deactivate a `bank_accounts` row) is ADR-0045's territory. In the interim, `bank.reconcile` gates it — a user who can reconcile can create the account they reconcile against. ADR-0045 may split this into a `bank.accounts.manage` permission." This ADR delivers the split. From Phase 5 Part 5 onward, `bank.accounts.manage` gates bank-account CRUD; `bank.reconcile` (ADR-0042 §D11) gates reconciliation.

Routes:

- `GET /bank/accounts` — `bank.read` (list with last-reconciled column)
- `GET /bank/accounts/new` — `bank.accounts.manage`
- `POST /bank/accounts` — `bank.accounts.manage`
- `GET /bank/accounts/<id>` — `bank.read`
- `GET /bank/accounts/<id>/edit` — `bank.accounts.manage`
- `POST /bank/accounts/<id>/edit` — `bank.accounts.manage`
- `POST /bank/accounts/<id>/deactivate` — `bank.accounts.manage`
- `POST /bank/accounts/<id>/reactivate` — `bank.accounts.manage`

The list and detail views use `bank.read` (from ADR-0042 §D11), so any user who can see reconciliations can see bank accounts. Only management operations require `bank.accounts.manage`.

### D8 — Service-level validation

`BankAccountService._validate_gl_account(gl_account)`:

```python

DISALLOWED_GL_CODES = frozenset({"1000", "1050", "1090", "1100", "1110"})

def _validate_gl_account(gl: GLAccount) -> None:
    if gl.type != "asset":
        raise BankAccountError(
            "invalid_gl_type",
            f"Bank account GL must be an asset; {gl.code} is {gl.type}.",
        )
    if gl.code in DISALLOWED_GL_CODES:
        raise BankAccountError(
            "invalid_gl_code",
            f"GL code {gl.code} ({gl.name}) is reserved for another purpose.",
        )

```

Called at create (D4 step 1) and at reactivate (D6 — a reactivation implies the GL code might have been reclassified; defense in depth).

**Why service, not database constraint.** The database cannot express "`gl_accounts.type = 'asset' AND code NOT IN (...)`" as a foreign-key constraint — that is a cross-table check, not expressible in SQL without a trigger. A trigger would fire on every `bank_accounts` insert and update, which is heavy for a low-volume table but not insurmountable. The service-level check is simpler, reviewable in a diff, and fails with a clear error message.

**Why not just "asset type" without the exclusion list.** `1000 Cash on Hand` is asset-type. A user pointing a bank account at it would produce a bank account whose balance is all the physical cash in the SACCO's drawer, reconciled against a bank statement that shows a different number. The exclusion list prevents the most confusing mistake. The service could theoretically just warn rather than reject, but reject-with-a-clear-message is safer and matches the source-kind guard's philosophy (ADR-0037 §D11: catch typos and mistakes at the boundary).

### D9 — Editing a bank account does not change its GL code

`BankAccountService.update(account, user, **fields)` allows editing:

- `bank_name`
- `branch_name`
- `account_name`
- `account_number`
- `account_type`
- `currency`
- `notes`
- `opening_balance` (with a warning; only meaningful before any journal activity on the GL code)
- `opening_balance_date`

`gl_account_id` is **not** editable. If a bank account was created with the wrong GL code:

1. Deactivate it (`BankAccountService.deactivate`).
2. Create a new bank account with the correct code.
3. If the deactivated account had journal activity that should now be on the new code, post a `journal.adjustment.operating` (ADR-0043) to reclassify. The journal lines are immutable (ADR-0028 §D4); the reclassification is a new entry.

**Why no edit of `gl_account_id`.** Changing it would re-point every historical journal line on the old code to the "wrong" bank account and leave the old account's journal lines orphaned (with no `bank_accounts` row pointing at them). The audit trail would become confusing: "this journal entry was posted to 1010, which was later reassigned to a different bank account." Deactivate-and-recreate keeps the historical facts intact: the old bank account stays as a record with its journal lines, the new bank account starts fresh.

**`opening_balance` edits** are allowed with a warning. The opening balance is only semantically meaningful for the reconciliation's opening-balance computation (ADR-0042 §D6) and only if no journal activity exists on the code yet. Once journal activity exists, `opening_balance` is a historical statement that changing it corrupts. The service warns but allows (a small number of tenants will need to correct a mistyped opening balance before doing any reconciliation; the warning is enough friction).

### D10 — RLS unchanged

`bank_accounts` already has strict RLS from migration `0026_bank_accounts` (ADR-0039 §"The RLS policy, in full"). This ADR does not change it. The `ux_bank_accounts_tenant_gl_active` unique index is RLS-independent — Postgres applies unique constraints across all rows visible to the constraint's owner, which for a partial unique index on `(tenant_id, gl_account_id)` is the tenant whose rows are being inserted.

**No cross-tenant risk.** The uniqueness constraint is scoped to `(tenant_id, gl_account_id)`, so a tenant A bank account at code `1010` and a tenant B bank account at code `1010` do not conflict (each has a distinct `tenant_id`). The index is correct with or without RLS.

### D11 — Exit criterion: two bank accounts, two distinct GL codes

Phase 5's exit criterion for bank GL codes:

> **A tenant with two bank accounts can post independent journal entries to each, reconcile each independently, and see each as a distinct line on the balance sheet.**

Verified by `tests/integration/test_bank_gl_codes.py::test_two_bank_accounts_reconcile_independently`:

1. Provision a tenant. Migration seeded one bank account at `1010` (`Bank - Main`).
2. Create a second bank account at `1011` via `BankAccountService.create()`.
3. Post a deposit of 100,000 to `1010` (via `journal.adjustment.operating` with a reason; this is test setup, not a real movement).
4. Post a deposit of 50,000 to `1011`.
5. Assert the balance sheet shows `1010` = 100,000, `1011` = 50,000, and `Cash at Bank` (if grouped) = 150,000.
6. Import a statement for `1010` showing the 100,000 deposit; reconcile; finalize.
7. Import a statement for `1011` showing the 50,000 deposit; reconcile; finalize.
8. Assert each reconciliation's `books_closing` matches its own account's journal activity (100,000 and 50,000), not the sum.
9. Assert `bank_accounts.current_balance` is 100,000 for account 1 and 50,000 for account 2 (from each reconciliation's finalize step, ADR-0042 §D8).

A second test, `test_duplicate_gl_code_rejected`, verifies that creating a bank account at `1010` when one already exists raises `BankAccountError("code_in_use")`, and a third, `test_protected_gl_code_rejected`, verifies that creating a bank account at `1000 Cash on Hand` raises `BankAccountError("invalid_gl_code")`.

### D12 — Reclassifying an existing tenant's activity (operational note)

A tenant that has been operating since before Phase 5 has zero journal lines on `1010` (per the analysis in Context: all current posting rules route through `1000`). After the migration seeds a bank account at `1010`, that bank account has zero balance. If the tenant has real bank accounts in real life, they need to:

1. Edit the seeded bank account's `bank_name` and `account_number` to their first real bank account (e.g., "Stanbic Current Account 003...1234").
2. Create additional bank accounts for the others.
3. Post opening-balance reclassifications via `journal.adjustment.operating` to move the appropriate amounts from `1000` (or wherever the actual cash sits) to `1010`, `1011`, etc.

The last step is a data operation the tenant performs (with their accountant's help); the platform provides the mechanism (ADR-0043) but does not perform the reclassification automatically. This is documented in the migration's user-facing release notes and in `docs/30_phase5_plan.md`.

---

## Consequences

### Positive

- **Reconciliation works as designed.** Two bank accounts have distinct codes, distinct journal lines, distinct reconciliations, distinct balances. ADR-0042 §D10's runtime check is no longer blocking.
- **The balance sheet is more informative.** `Cash at Bank` becomes a group with per-account sublines, not one flat total. An auditor sees where the SACCO's cash actually is.
- **`bank.interest` works.** `4015 Bank Interest Income` exists, so ADR-0042 §D7's source kind can post interest from a reconciliation.
- **The migration is idempotent.** Running it twice does not double-seed, and running it on a tenant that already has a bank account at `1010` is a no-op.
- **Deactivating and recreating is safe.** Historical journal entries keep their GL code; the deactivated bank account stays as a record; the new bank account starts fresh. The partial unique index allows the reactivation case if needed.
- **The excluded codes are documented.** A developer adding a new asset-type code sees the exclusion list and knows whether they can use it for a bank account.

### Negative

- **`bank_name = 'Bank - Main'` and `account_number = 'TBD'` are placeholders.** A tenant that never edits them has a bank account record with useless metadata. The reconciliation still works (the account number is not used by reconciliation logic), but the record is semantically wrong. Mitigation: the `notes` field reminds the user; the list view shows `TBD` accounts with a warning badge ("Placeholder — please update"); a future ADR can require real values after first reconciliation.
- **The migration mutates tenant data.** It inserts one row per tenant into `bank_accounts`. Down-migration would delete these rows, which is safe (they are seeds, not user data) but is a data deletion. The down-migration is implemented to only delete rows where `notes` matches the placeholder text — if a user has edited the bank account, its `notes` field would typically change. The migration's docstring notes this; the down-migration is manual-review-only and the docstring says "review before downgrading."
- **Tenants with multiple real bank accounts must do data work.** The migration seeds one account; the tenant that has three real accounts must create two more and reclassify their cash. This is inherent to introducing the concept after the fact and is documented (D12).
- **`opening_balance` is editable with only a warning.** A tenant that sets it after journal activity corrupts the reconciliation's opening-balance computation. Mitigation: the service warns; the reconciliation's D6 formula uses `sum(journal_lines)` at `period_start`, not `opening_balance`, so a wrong `opening_balance` only affects the display, not the reconciliation math.
- **The exclusion list is not enforced at the schema level.** A user bypassing the service (direct SQL) could point a bank account at `1100`. Mitigation: the service is the only write path; direct SQL is already an unmonitored escalation that requires shell access.

### Neutral

- **Bank account codes are user-supplied.** A user who picks a code outside the `10XX` range (e.g., `1200` for a bank) is allowed if it is asset-type and not excluded. The code will look odd on the balance sheet. The service could warn on out-of-range codes; Phase 5 does not.
- **No sub-account hierarchy.** A single GL code per bank account. A SACCO that needs `1010 Bank` with `1010.001 Stanbic` and `1010.002 Centenary` must model this as `1010 Stanbic` and `1011 Centenary` (or whatever codes they pick), not as a parent/child relationship. This is a chart design choice, not a bank account feature.
- **The `bank.interest` source kind is unused until a reconciliation records it.** It is in `KNOWN_SOURCE_KINDS` from ADR-0042 §D7; the account `4015` exists from this ADR. The first use is when an accountant sees bank interest on a statement and clicks "record as bank interest" in the reconciliation UI.
- **Deactivation preserves historical data.** All bank statement lines and reconciliations stay as records. The `bank_accounts` row itself stays (with `active = FALSE`). Nothing is deleted.
- **The migration's warning-per-tenant is verbose in large environments.** At three tenants, three lines. At 500 tenants, 500 lines. Logging is per-tenant because the intent is "diagnose why a specific tenant has no bank account." In bulk operations, a summary line at the end could be added; Phase 5 does not.

---

## Alternatives rejected

### A — Seed no bank account; require manual creation

The migration creates `4015` and the index but does not insert any `bank_accounts` row. Every tenant creates their first bank account through the UI.

**Rejected.** A tenant that never touches the bank-account UI has no bank account, and the reconciliation flow (ADR-0042) cannot start. This is fine for a tenant that does not reconcile — but the accountant at such a tenant will discover the gap when they try. Seeding one row removes the discovery cost.

### B — Fixed whitelist of bank account codes

Allow only `1010`–`1099`; reject any other code.

**Rejected.** A SACCO with a non-standard chart uses different code conventions. Reserving 90 codes for bank accounts is more than any single-tenant SACCO will use; the whitelist adds no safety the exclusion list (D1) doesn't already provide.

### C — Auto-increment codes; no user choice

The service computes the next available `10XX` code and assigns it. The user does not see the code field.

**Rejected.** Auto-increment obscures which code is which — a user who later deactivates `1011` and creates a new bank account might get `1011` reused (if the index is partial and the old account was deactivated). Then `1011` has two meaningful bank accounts historically (the deactivated one and the new one). User-chosen codes make the historical link explicit: "1011 was always Centenary Current; if I need a new account, I pick 1013."

### D — A separate `bank_account_gl_codes` mapping table

Store the `(bank_account_id, gl_account_id)` pair in a join table rather than as a column on `bank_accounts`. Allows historical reassignments ("this bank account was at `1010` from 2024-01 to 2024-06, then at `1011`").

**Rejected for Phase 5.** A bank account's GL code is a stable identity — it does not change. If a tenant wants to reassign historical journal lines, that is a reclassification (ADR-0043), not a re-mapping of the bank account. The join table adds a level of indirection for a case that does not occur. If it ever does (Phase 7? Phase 9?), it is an ADR of its own.

### E — Point all bank accounts at `1010`, differentiate by `bank_name` in journal lines

Skip per-account GL codes entirely. Post all bank activity to `1010`, use `bank_accounts.id` in a new column on `journal_entries` to differentiate.

**Rejected.** This breaks the "the journal is the source of truth" principle (ADR-0028). If two bank accounts' activity is commingled on one GL code, and the tie to `bank_accounts.id` is only on journal entries, then:

- A balance-sheet query for "how much is in Stanbic" must join `journal_entries` filtered by `source_id` on the bank account — a heavy join.
- A reconciliation for "Stanbic" must filter journal lines by their parent entry's `source_id` — expensive and fragile.
- Any tenant-level cash total is one query (`sum(journal_lines on 1010)`), but any per-account total is a multi-join.

Per-account GL codes make per-account queries trivial (`sum(journal_lines on 1011)`) and match how accounting systems have worked for five hundred years.

### F — Auto-seed with `bank_name` matching the tenant's actual bank

Look up the tenant's bank info (from an onboarding field) and seed accordingly.

**Rejected.** Onboarding does not collect bank details. Adding a required field to onboarding is scope creep. The placeholder (`Bank - Main` / `TBD`) is honest: "we don't know your bank yet, tell us." A tenant that cares fills it in; a tenant that does not has a functional placeholder.

### G — Do not allow tenant-chosen codes; the migration's seed is the only one

Every tenant gets exactly one bank account at `1010`. If a tenant needs more, they file a support ticket.

**Rejected.** This makes the entire ADR pointless. Bank accounts are a per-tenant configuration; the SACCO should self-serve. The service-level validation (D1, D8) is the safety net, not a support-ticket workflow.

### H — Schema-level CHECK constraint on `bank_accounts`

Add a CHECK to `bank_accounts` that references `gl_accounts` — impossible in Postgres (cross-table CHECK), so a trigger would be the mechanism.

**Rejected for Phase 5.** Triggers fire on every insert and update; they are harder to debug than service-level checks; they must be reviewed in the same commit as the migration (Phase 4 §17.7 discipline). The service-level check is sufficient at Phase 5 volumes (a handful of bank accounts per tenant). If a tenant has hundreds of bank accounts and the check-on-every-create becomes a performance concern, a trigger is a small addition.

---

## Migration numbering

`0043_bank_gl_codes`. The forecast shifted by one because Part 3 landed
**two** migrations (`0040_journal_adjustments` +
`0041_journal_adjustment_lines`), consuming Part 4's forecast `0041` — so
Part 4 becomes `0042_period_close` and Part 5 becomes
`0043_bank_gl_codes`. If the reserved `0038_partitions` migration lands before any of the Phase 5 ADR migrations, this becomes `0042_bank_gl_codes` (and ADR-0042 through ADR-0044 shift by one). Numbering is determined by landing order, not ADR sequence, per the ADR-0028 precedent.

The migration:

- **Creates:** `ux_bank_accounts_tenant_gl_active` partial unique index on `bank_accounts`
- **Backfills:** one `bank_accounts` row per existing tenant (D2); one `gl_accounts` row (`4015`) per existing tenant (D5)
- **Modifies code:** `DEFAULT_GL_ACCOUNTS` gains `4015`; `ACCOUNT_OWNERSHIP` gains `4015: "owned"`
- **Does not modify:** `bank_accounts` columns (no schema change to the table); `gl_accounts` columns; any other table

Down-migration: drops the index, deletes `bank_accounts` rows where `notes LIKE 'Created automatically during the Phase 5 upgrade%'` (placeholder rows only — a user-edited row keeps its `notes` and is preserved), deletes `gl_accounts` rows where `code = '4015'` and no `journal_lines` reference them. The down-migration's docstring explicitly warns "review before downgrading."

**`0038_partitions` note.** ADR-0041 §Migration numbering reserved `0038_partitions` for monthly partitioning of `journal_lines`. That reservation is still a Phase 5 consideration. If partitioning is deferred (per ADR-0041 §D8's "no materialisation until needed" logic), `0038` is available for ADR-0042 (`0038_bank_reconciliation`). If partitioning is in scope, the Phase 5 migrations become `0038_partitions`, `0039_bank_reconciliation`, `0040_journal_adjustments`, `0041_period_close`, `0042_bank_gl_codes`.

**This ADR does not decide the partition question.** That is a separate Phase 5 scoping decision, documented in `docs/30_phase5_plan.md`.

---

## Planning notes

Two facts from the shipped chain that affect this plan:

1. **Migration number shifted by one.** Original forecast
   `0041_bank_gl_codes` assumed four Phase 5 migrations. The actual chain
   is `0038_fix_gl_account_types` → `0039_bank_reconciliation` →
   `0040_journal_adjustments` → `0041_journal_adjustment_lines` →
   `0042_period_close` → `0043_bank_gl_codes`. Part 3 shipped two
   migrations (`0040` + `0041_journal_adjustment_lines`), not one, which
   consumed Part 4's forecast slot. **Part 5 will land as
   `0043_bank_gl_codes`.**

2. **`4015 Bank Interest Income` is still pending.** ADR-0042 §D7
   references it; this ADR D5 adds it. Part 2 shipped without it. Until
   Part 5 lands, a reconciliation that tries to record `bank.interest`
   would fail at `GLService.post()` with `unknown_source_kind` — the
   source kind is registered but its credit-side account does not exist.
   Correct deferral (Part 5 owns both the index and the account), but
   worth stating so the gap is not a surprise.

## Implementation snapshot

| File | Role |
|---|---|
| `app/tenants/bank/models.py` | `BankAccount` model gains `_validate_gl_account` class method for service use |
| `app/tenants/bank/services/bank_account_service.py` | `create()`, `update()`, `deactivate()`, `reactivate()`; `BankAccountError` |
| `app/tenants/bank/forms.py` | `BankAccountForm` (bank_name, account_number, gl_code, account_type, currency, opening_balance, notes) |
| `app/tenants/bank/routes.py` | `/bank/accounts/...` CRUD routes |
| `app/tenants/bank/templates/bank/accounts_list.html` | List with `active` / `inactive` badges, `TBD` warnings |
| `app/tenants/bank/templates/bank/accounts_form.html` | Create/edit form; gl_code field free-text |
| `app/tenants/bank/templates/bank/accounts_detail.html` | Detail with current balance, last reconciliation |
| `app/core/tenancy/provisioning.py` | `DEFAULT_GL_ACCOUNTS` gains `("4015", "Bank Interest Income", "income")` |
| `app/tenants/reports/classification.py` | `ACCOUNT_OWNERSHIP` gains `"4015": "owned"` |
| `app/core/security/rbac.py` | `_PHASE5_BANK_PERMISSIONS` gains `bank.accounts.manage` |
| `app/core/templates/layouts/base.html` | "Bank Accounts" sidebar section (under Bank), gated on `bank.read`; new/edit links gated on `bank.accounts.manage` |
| `app/cli.py` | `flask bank create-account --bank-name ... --account-number ... --gl-code ...` (with `--force-placeholder` flag for bootstrap) |
| `migrations/versions/0043_bank_gl_codes.py` | Partial unique index; seed `bank_accounts` row per tenant; backfill `4015` |
| `tests/unit/test_bank_account_service.py` | Create, update, deactivate, reactivate; validation errors |
| `tests/integration/test_bank_gl_codes.py` | Exit criterion; duplicate code rejection; protected code rejection; two accounts reconcile independently |
| `tests/integration/test_bank_account_migration.py` | Migration seeds one row per tenant; idempotent; skip case |

### The service, in outline

```python

class BankAccountError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code

DISALLOWED_GL_CODES = frozenset({"1000", "1050", "1090", "1100", "1110"})

class BankAccountService:

    @classmethod
    def create(
        cls,
        *,
        bank_name: str,
        account_number: str,
        gl_code: str,
        account_type: str = "current",
        currency: str = "UGX",
        opening_balance: Decimal = Decimal("0"),
        notes: str | None = None,
        force_placeholder: bool = False,
        user: User | None = None,
    ) -> BankAccount:
        _validate_bank_name(bank_name, force_placeholder)
        _validate_account_number(account_number, force_placeholder)
        _validate_account_type(account_type)     # one of current/savings/fixed_deposit/loan/momo

        tenant_id = get_tenant_id()

        # Resolve or create the GL account
        gl = GLAccount.query.filter_by(
            tenant_id=tenant_id, code=gl_code,
        ).first()
        if gl is None:
            gl = GLAccount(
                tenant_id=tenant_id,
                code=gl_code,
                name=f"Bank - {bank_name}",
                type="asset",
            )
            db.session.add(gl)
            db.session.flush()

        _validate_gl_account(gl)

        existing = BankAccount.query.filter(
            BankAccount.tenant_id == tenant_id,
            BankAccount.gl_account_id == gl.id,
            BankAccount.active.is_(True),
        ).first()
        if existing is not None:
            raise BankAccountError(
                "code_in_use",
                f"GL code {gl_code} is already used by bank account "
                f"'{existing.bank_name}'.",
            )

        account = BankAccount(
            tenant_id=tenant_id,
            bank_name=bank_name,
            account_number=account_number,
            account_type=account_type,
            currency=currency,
            gl_account_id=gl.id,
            opening_balance=opening_balance,
            opening_balance_date=utcnow().date() if opening_balance else None,
            current_balance=opening_balance,
            current_balance_date=utcnow().date() if opening_balance else None,
            active=True,
            notes=notes,
        )
        db.session.add(account)
        db.session.flush()
        return account

def _validate_gl_account(gl: GLAccount) -> None:
    if gl.type != "asset":
        raise BankAccountError(
            "invalid_gl_type",
            f"Bank account GL must be asset-type; {gl.code} is {gl.type}.",
        )
    if gl.code in DISALLOWED_GL_CODES:
        raise BankAccountError(
            "invalid_gl_code",
            f"GL code {gl.code} ({gl.name}) is reserved for another purpose "
            f"and cannot be used for a bank account.",
        )

```

The service is about 40 lines plus the validators. It is the only write path to `bank_accounts` and `gl_accounts` for bank purposes.

---

## Phase 5 closure

After ADR-0041, ADR-0042, ADR-0043, ADR-0044, and ADR-0045 are accepted, Phase 5's six open decisions are settled:

| Decision | ADR |
|---|---|
| Financial statement formats | ADR-0041 |
| Bank reconciliation workflow | ADR-0042 |
| Manual journal entries | ADR-0043 |
| Period close and fiscal year locks | ADR-0044 |
| Bank account GL codes | ADR-0045 |
| Report access (`report.*` activation) | ADR-0041 §D9 |

The migrations the ADRs produced (actual landing order):

| # | Migration | ADR | Status |
|---|---|---|---|
| 0038 | `fix_gl_account_types` | ADR-0041 (Phase 4 seed-bug fix) | ✅ landed (Part 1) |
| 0039 | `bank_reconciliation` | ADR-0042 | ✅ landed (Part 2) |
| 0040 | `journal_adjustments` | ADR-0043 | ✅ landed (Part 3) |
| 0041 | `journal_adjustment_lines` | ADR-0043 | ✅ landed (Part 3) |
| 0042 | `period_close` | ADR-0044 | Pending (Part 4) |
| 0043 | `bank_gl_codes` | ADR-0045 | Pending (Part 5) |

The `0038_partitions` migration (ADR-0028) is deferred — Phase 5's
volumes do not justify monthly partitioning of `journal_lines`. When
reinstated it lands as `0044_partitions` or later.

**Phase 5 is in progress.** Parts 1, 2, and 3 have shipped. Parts 4
(period close) and 5 (bank GL codes) are the remaining work. See
`docs/30_phase5_plan.md` for the live status.

---

## Revisit criteria

This decision should be revisited if:

- **A real tenant needs sub-account hierarchy** (`1010` parent, `1010.001` child). That is a chart-of-accounts redesign, not a bank-account change. A future ADR introduces hierarchical GL codes and migrates existing `1010`-style codes.
- **A real tenant needs multi-currency bank accounts.** `bank_accounts.currency` exists; multi-currency handling across the chart does not. A future ADR addresses foreign-currency translation.
- **The exclusion list is contested.** A tenant wants a bank account at `1100` (Loans Receivable, for a loan-facility bank account). The exclusion list blocks it. If the case arises, either a new asset account is created for the facility (the current design supports this — pick `1012`, name it "Loan Facility - Stanbic") or the exclusion list is revisited. The latter is an ADR, not a code change.
- **The partial unique index causes operational pain.** Deactivate-recreate cycles where the user accidentally tries to reactivate the old account while a new one exists. The `code_in_use` error is already clear; if it happens often, the UI can present a more guided flow ("this code is now used by account X; create a new account at a different code?").
- **`4015 Bank Interest Income` is not the right name.** Some SACCOs prefer "Interest Received" or "Bank Interest Received." Account names are editable per tenant (ADR-0028 §D7); the code `4015` is the identifier. A future ADR can rename the default, but existing tenants keep their customized name.
- **A regulator mandates per-account reporting** in a format that does not align with `bank_accounts` grouping. This is a Phase 9 concern (UMRA returns); the data model is flexible enough (each bank account has its own GL code, balance, and reconciliation history) to support most reporting shapes.

None of these is on the Phase 5 roadmap.

---

## References

- ADR-0028 — GL posting timing and schema placement (immutability; per-tenant chart remapping note in §D7; migration numbering convention)
- ADR-0037 — Loan GL posting map (`KNOWN_SOURCE_KINDS`, source-kind validation)
- ADR-0039 — Bank accounts and integration interfaces (the `bank_accounts` schema this ADR completes; the RLS pattern; the `0021`-style backfill pattern)
- ADR-0041 — Financial statement formats (the balance sheet that must show per-account cash; `report.*` activation)
- ADR-0042 — Bank reconciliation workflow (§D10's uniqueness requirement; §D7's `bank.interest` source kind referencing `4015`; §D11's interim permission note)
- ADR-0043 — Manual journal entries (`ACCOUNT_OWNERSHIP` registry gains `4015`; the reclassification path for tenants with pre-Phase-5 cash at `1000`)
- ADR-0044 — Period close (`period.close` and the migration sequence)
- `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`, `provision_tenant()`
- `app/tenants/reports/classification.py` — `ACCOUNT_OWNERSHIP`, `CASH_FLOW_CATEGORY`
- `app/core/security/rbac.py` — `_PHASE5_BANK_PERMISSIONS`
- `docs/18_blueprint_conventions.md` §27 — source-kind validation is a boundary
- `docs/phase4_complete.md` §17 — the RLS-policy test discipline
- `docs/phase3_state.md` §4.2 — the RLS-disable-for-migration pattern

## Revision R1 — Pre-flight drift check against shipped chain

Eleven corrections against the shipped chain
(`0026_bank_accounts`, `0027_backfill_bank_gl`,
`0039_bank_reconciliation`, `0042_period_close`, `rbac.py`,
`provisioning.py`, `reports/classification.py`,
`bank/classification.py`, `bank/permissions.py`,
`accounting/models.py`). Migration lands as
`0043_bank_gl_codes`.

### R1.1 — Migration number is `0043_bank_gl_codes`

§D2, §D3, §D5 preambles and the implementation snapshot table say
`0041_bank_gl_codes`. The ADR's own "Migration numbering" and
"Planning notes" sections state `0043_bank_gl_codes`, as does
`docs/30_phase5_plan.md` (§line 140/319/328). Part 3's
`0041_journal_adjustment_lines` consumed Part 4's forecast slot;
`0042_period_close` consumed Part 5's. All body references are
corrected to `0043_bank_gl_codes`; the snapshot table row for the
migration file is corrected to
`migrations/versions/0043_bank_gl_codes.py`.

### R1.2 — `account_name` is required on `bank_accounts`

`migrations/versions/0026_bank_accounts.py` line 44:
`sa.Column("account_name", sa.String(200), nullable=False)`, no
server default. §D2's seed INSERT omits it; §D4's
`BankAccount(...)` construction omits it. Both would raise NOT NULL
at runtime.

- §D2 seed: add `account_name` to the column list, value
  `'Bank - Main'` (mirrors `bank_name`).
- §D4 `create()`: gains `account_name: str | None = None`
  parameter; when `None`, defaults to `bank_name`. The
  placeholder-validation guard in step 2 also rejects
  `account_name == 'Bank - Main'` unless `force_placeholder`.

### R1.3 — `bank.read` permission does not exist; use `bank.reconcile`

§D7 gates list/detail on `bank.read` "(from ADR-0042 §D11)".
Part 2 shipped `bank.reconcile` as the sole bank permission; the
phase-5 plan records "`bank.read` was dropped entirely"
(`docs/30_phase5_plan.md` §line 225). `app/core/security/rbac.py`
confirms: `_PHASE5_BANK_PERMISSIONS` grants only `bank.reconcile`
to `{tenant_admin, manager, accountant}`. `bank.read` appears
nowhere in the file. `app/tenants/bank/permissions.py` exports
only `BANK_RECONCILE`.

§D7 route table is corrected: `GET /bank/accounts` and
`GET /bank/accounts/<id>` gate on `bank.reconcile`. The only new
permission this ADR introduces is `bank.accounts.manage`.

### R1.4 — Service validation order

§D4's outline creates the `gl_accounts` row before
`_validate_gl_account` runs. For an excluded code that does not
yet exist for the tenant (e.g. `'1090'`), the create branch adds
and flushes the row, then the validator raises — leaving a
pending row in the session if the caller catches the error and
continues (form re-render).

R1 reorders `create()`:

1. Reject `gl_code in DISALLOWED_GL_CODES` before the
   `if gl is None:` create branch.
2. Resolve or create `gl_accounts` row.
3. Run `_validate_gl_account(gl)` (defence in depth; catches
   non-asset types and any drift between step 1 and resolved
   row).

### R1.5 — "draft reconciliation" is `in_progress`

§D6 step 2 references "active draft reconciliations".
`migrations/versions/0039_bank_reconciliation.py` (via
`BankReconciliation.__table_args__`
`ck_bank_reconciliations_status`) defines the allowed set as
`('in_progress','completed','voided')`. The service's check is:

    BankReconciliation.query.filter(
        BankReconciliation.tenant_id == tenant_id,
        BankReconciliation.bank_account_id == account.id,
        BankReconciliation.status == "in_progress",
    ).first()

Error code `open_draft_reconciliations` is retained (existing
name in the plan and prose); the docstring clarifies that "draft"
means `in_progress`.

### R1.6 — `ACCOUNT_OWNERSHIP` does not exist; deferred again

§D5 and the implementation snapshot table say
`ACCOUNT_OWNERSHIP` gains `"4015": "owned"`. The constant does
not exist in `app/tenants/reports/classification.py` — Part 3's
planned addition was deferred (`docs/30_phase5_plan.md` §line
267), Part 4 did not pick it up. `classification.py`'s own
docstring records the absence.

R1 defers again. Part 5's exit criterion (§D11) does not touch
account ownership; adding it here would couple two unrelated
deferrals. The `ACCOUNT_OWNERSHIP` row is deleted from §D5's
forward-reference and from the implementation snapshot table.
The constant remains a Phase 6+ concern.

### R1.7 — `CASH_FLOW_CATEGORY` must gain `bank.interest`

§D5: "`CASH_FLOW_CATEGORY` does not need a per-account entry —
the classification is by `source_kind` (`bank.interest`, which
ADR-0042 §D7 classifies as `operating`)". Shipped
`app/tenants/reports/classification.py` contradicts this:
`CASH_FLOW_CATEGORY` has `bank.deposit`, `bank.withdrawal`,
`bank.transfer`, `bank.reconciliation` — not `bank.interest`.

`bank.interest` is in `KNOWN_SOURCE_KINDS` (ADR-0042 §D7,
confirmed by ADR-0045's own planning notes). The
`unclassified_source_kind` guard in `CashFlowService` never
fires today only because no `bank.interest` entry can be posted
(no `4015`). Adding `4015` without adding the category entry
makes the next cash flow statement raise
`ReportError("unclassified_source_kind")`.

Part 5 must add `"bank.interest": "operating"` to
`CASH_FLOW_CATEGORY` in `app/tenants/reports/classification.py`.
This is additional scope beyond the ADR text — one line in
`classification.py` plus one line in the Part 5 test that
exercises §D11's cash-flow leg.

### R1.8 — `BankAccount` lives in `accounting/models.py`, not `bank/models.py`

The implementation snapshot table names
`app/tenants/bank/models.py` as home of `BankAccount`. Shipped
`app/tenants/bank/models.py` contains `BankStatementImport`,
`BankStatementLine`, and `BankReconciliation` only.
`BankAccount` is defined at `app/tenants/accounting/models.py:258`,
inheriting `db.Model, TimestampMixin, TenantMixin`.

Snapshot table row is corrected to
`app/tenants/accounting/models.py`. No file move is proposed:
`BankAccount`'s location shipped in Phase 4 pre-work and the
codebase depends on it. The asymmetry (bank-account model in
`accounting/`, bank services in `bank/services/`) is noted but
accepted — `BankAccountService` still lives at
`app/tenants/bank/services/bank_account_service.py` per §D4 and
the snapshot table, matching the `reconciliation_service.py`
sibling.

`_validate_gl_account` is service-level, not model-level. The
snapshot table row ("`BankAccount` model gains
`_validate_gl_account` class method for service use")
contradicts §D8's own outline, which shows `_validate_gl_account`
as a module-level helper in the service file. R1.8 resolves in
favour of §D8: helper stays in the service, not on the model.
The snapshot row is corrected to remove the "model gains class
method" phrasing.

### R1.9 — `BankAccountError` subclasses `BankError`, not `Exception`

§D8's outline shows `class BankAccountError(Exception):` with
its own `__init__`. `app/tenants/bank/classification.py` already
defines `BankError` as the bank-module base:

    class BankError(Exception):
        def __init__(self, code: str, message: str = "") -> None:
            self.code = code
            super().__init__(f"{code}: {message}" if message else code)

`BankImportError` and `ReconciliationError` (in
`importer_service.py` and `reconciliation_service.py`) already
subclass it, so a route can catch `BankError` and handle every
failure mode uniformly. `BankAccountError` is added to the same
hierarchy:

    class BankAccountError(BankError):
        """Raised by BankAccountService on validation or state conflicts."""

No `__init__` override — the base's constructor and `__str__`
behaviour ("code: message" or "code") are inherited. §D8's
outline is corrected accordingly.

### R1.10 — `bank.accounts.manage` lands in `bank/permissions.py` first

`app/tenants/bank/permissions.py` is the module-level constant
file for bank permissions; it currently exports only
`BANK_RECONCILE = "bank.reconcile"`. The ADR §D7 places the new
permission in `_PHASE5_BANK_PERMISSIONS` (in `rbac.py`) without
mentioning the module constant.

Following the shipped pattern (`bank/permissions.py` defines the
string, `rbac.py` grants it), Part 5 adds:

- `app/tenants/bank/permissions.py`:
  `BANK_ACCOUNTS_MANAGE = "bank.accounts.manage"`.
- `app/core/security/rbac.py`: extends
  `_PHASE5_BANK_PERMISSIONS` so `{tenant_admin, accountant}` gain
  `bank.accounts.manage`. `manager` does not gain it, per §D7.

### R1.11 — `bank.charge` is not posted anywhere

§D5's Context: "`bank.charge` source kind can credit the
account's `gl_account_id` directly". Grep of
`app\tenants\**\*.py` for `"bank.charge"` returns exactly one
hit — the dead label at
`app\tenants\reports\classification.py:248`. No service or route
posts a `bank.charge` source kind. Part 2.5's "record unrecorded
bank item" button uses `journal.adjustment` as its source kind
(`docs/30_phase5_plan.md` §line 227), not `bank.charge`.

This is not a Part 5 blocker — nothing needs to change for
Part 5 to ship. R1.11 records the gap so a future reader of
§D5's Context knows the sentence describes design intent, not
shipped behaviour. `CASH_FLOW_CATEGORY` does not gain a
`bank.charge` entry in Part 5; the label remains dead until a
future feature starts posting it. Pruning the dead label is out
of scope.


### R1.12 — `BankAccount` model gains the partial unique index declaration

R1.8 corrected the snapshot table row for `BankAccount` to
"unchanged; helper stays in the service, not on the model". That
inference was correct about `_validate_gl_account` but incomplete:
it treated the model as a static file.

A follow-up check of `tests/architecture/test_schema_matches_migrations.py`
line 3:

    The test DB is built from ``db.create_all()`` (models).

The schema test — and by extension the entire test suite — builds
its DB from models, not migrations. Any constraint, unique index,
or partial index that exists only in a migration does **not** exist
in the test DB. Without a model-side declaration,
`test_duplicate_gl_code_rejected` (§D11) would pass by luck or
fail with an IntegrityError — not with the `BankAccountError
("code_in_use")` the service raises from its pre-check.

The convention is confirmed by `AccountingPeriod.__table_args__`
(`app/tenants/accounting/models.py` line 365, with the partial
index declared at line 402 using
`postgresql_where=db.text("status = 'open'")`). Part 4 declared its
partial index on the model *and* in migration `0042`, for exactly
this reason.

Part 5 follows. `app/tenants/accounting/models.py`,
`BankAccount.__table_args__` gains:

    db.Index(
        "ux_bank_accounts_tenant_gl_active",
        "tenant_id",
        "gl_account_id",
        unique=True,
        postgresql_where=db.text("active = TRUE"),
    ),

`migrations/versions/0043_bank_gl_codes.py` creates the matching
index. The two declarations must agree on name, columns, uniqueness,
and the partial predicate — a drift between them is not caught by
the current schema test (which checks column existence only), but is
behaviorally load-bearing: the exit-criterion test depends on the
constraint firing at commit time.

R1.8's "model unchanged" summary is superseded by R1.12. The
corrected snapshot-table row for `app/tenants/accounting/models.py`
reads: "`BankAccount.__table_args__` gains the
`ux_bank_accounts_tenant_gl_active` partial unique index".


### R1.13 — Pre-existing duplicate active bank accounts; migration pre-checks and fails fast

R1.12's check of `test_schema_matches_migrations.py` surfaced a
second problem the ADR's Context overlooked. The first attempt to
run migration `0043_bank_gl_codes` on the dev DB failed:

    psycopg.errors.UniqueViolation: could not create unique index
    "ux_bank_accounts_tenant_gl_active"
    DETAIL: Duplicate keys exist.

The dev DB has two `bank_accounts` rows for `tenant_id=1`, both
pointing at `gl_account_id=2` (`1010 Bank - Main`), both
`active=TRUE`:

    id=1  bank_name='Stanbic Bank'    account_number='0100001234567'  active=True
    id=2  bank_name='Centenary Bank'  account_number='3100009876543'  active=True

Created 4 ms apart on 2026-10-20 19:45:49.998 / .002 — single
seed run. See R1.14 for the demo-seed bug that produced them.

The ADR Context claims "no `bank_accounts` rows were created at
provisioning. The table exists, empty, waiting for Phase 5." That
was true of `provision_tenant()` (Phase 4 pre-work, migration
`0026_bank_accounts`) but false of the demo seed
(`flask seed-demo-sacco` / `flask demo-reset`), which has been
creating rows since it gained a bank-accounts section.

**Migration policy — fail fast, do not auto-remediate.**

`upgrade()` in `0043_bank_gl_codes.py` runs a pre-check before
`CREATE INDEX`:

    DO $$
    DECLARE
        dup_count int;
        offending text;
    BEGIN
        SELECT COUNT(*), string_agg(DISTINCT tenant_id::text, ', ')
        INTO dup_count, offending
        FROM (
            SELECT tenant_id, gl_account_id
            FROM bank_accounts
            WHERE active = TRUE
            GROUP BY tenant_id, gl_account_id
            HAVING COUNT(*) > 1
        ) d;

        IF dup_count > 0 THEN
            RAISE EXCEPTION
                'Migration 0043 cannot proceed: % tenant(s) have '
                'duplicate active bank accounts at the same GL code. '
                'Offending tenant IDs: %. '
                'Remediation: identify the duplicate pair(s) via '
                'SELECT id, bank_name, account_number FROM bank_accounts '
                'WHERE active = TRUE ORDER BY tenant_id, gl_account_id; '
                'then deactivate one row per duplicate group '
                '(UPDATE bank_accounts SET active = FALSE WHERE id = ?). '
                'See ADR-0045 R1.13 for context.',
                dup_count, offending;
        END IF;
    END $$;

**Why fail fast, not auto-deactivate.** Three rejected alternatives:

- *Auto-deactivate the older duplicate.* Silently destroys one of
  two real bank accounts. Violates §D6's `deactivate(account, user)`
  signature (needs a user identity) and §D9's principle that
  deactivation preserves the historical record for user choice.
- *Auto-create new GL codes for the duplicates.* Silently rewrites
  a chart-of-accounts decision. ADR-0045 §"The chart-of-accounts
  question" specifically chose **tenant-chosen codes** over
  auto-assignment.
- *Auto-deactivate plus an audit_log row.* Same product issue,
  just dressed up.

Fail-fast is one-time pain with a five-line remediation query, and
it satisfies the "the audit trail records what happened"
philosophy (§D9, §D6) without putting the migration in the role of
picking which of a user's two banks is "real".

**Post-condition.** After remediation (or on a fresh DB), the
migration proceeds normally: partial unique index created, seed row
inserted for tenants at `1010`, `4015` backfilled. On a tenant with
no `bank_accounts` rows, the seed runs; on a tenant whose seed row
would collide (impossible post-pre-check, but preserved for
idempotency), the `NOT EXISTS` guards skip it.

**Scope of the problem.** The `n_tup_ins=14` / `n_tup_del=18` /
`n_live_tup=2` counters from `pg_stat_user_tables` show the dev DB
accumulated more than the two visible rows through repeated
`demo-reset` cycles; only the two survivors matter, but the churn
confirms demo-reset is the origin, not manual user action.

R1.13 does not change the migration's other operations. It adds
the pre-check, unchanged from a working `upgrade()` otherwise.


### R1.14 — Demo seed produced two active bank accounts at one GL code

R1.13 records the symptom (migration fails when duplicate active
accounts share one GL code). R1.14 records the root cause.

`_seed_bank_accounts` in `app/cli.py` (used by
`flask seed-demo-sacco` and `flask demo-reset`) assigns both
demo banks to `gl_code: "1010"`:

    specs = [
        {"bank_name": "Stanbic Bank",   ..., "gl_code": "1010"},
        {"bank_name": "Centenary Bank", ..., "gl_code": "1010"},  # BUG
    ]

Every `demo-reset` on a fresh tenant reproduces the duplicate
state R1.13's pre-check catches. This is a latent
post-Phase-5 bug: once migration `0043` lands (partial unique
index enforced), `demo-reset` fails with an `IntegrityError` on
commit.

Two-part fix in `app/cli.py`, one commit:

**Part 1 — distinct codes.**

    "Stanbic Bank":   gl_code "1010"   (unchanged)
    "Centenary Bank": gl_code "1011"   (corrected)

Stanbic stays at 1010 so the demo tenant exercises the same code
that a real tenant's migration-seeded placeholder would carry.
Centenary moves to 1011 — the next free `10XX` asset code. The
ADR §"The chart-of-accounts question" rejects a fixed whitelist;
`1011` is the natural next slot, not a reserved one.

**Part 2 — on-demand GL creation.**

The seed's current guard silently skips when the GL account is
absent:

    gl = gl_by_code.get(spec["gl_code"])
    if gl is None:
        click.echo("skipped: GL code not present")
        continue

`1011` is not in `DEFAULT_GL_ACCOUNTS`, so a naive `gl_code`
change would skip Centenary with no error. ADR-0045 §D4 already
solves this in the service layer:

> If not found, create a new `gl_accounts` row with the
> requested code, name (default: `Bank - <bank_name>`),
> type `'asset'`.

The demo seed follows the same pattern (R1.4's validate-first
ordering applies too — check for excluded codes before creating):

    gl = gl_by_code.get(spec["gl_code"])
    if gl is None:
        gl = GLAccount(
            tenant_id=tenant_id,
            code=spec["gl_code"],
            name=f"Bank - {spec['bank_name']}",
            type="asset",
        )
        db.session.add(gl)
        db.session.flush()
        gl_by_code[spec["gl_code"]] = gl

The `gl_by_code[code] = gl` line keeps the local dict current for
subsequent iterations. The flush assigns `gl.id` before the
`BankAccount` insert needs it.

**Placeholder interaction — deferred to Phase 6.**

On a tenant provisioned *after* Phase 5 (migration `0043` seeds
a placeholder row at `1010` with `bank_name='Bank - Main'` /
`account_number='TBD'`), running `demo-reset` could hit a unique
index collision: the placeholder is still active at 1010, and the
seed tries to insert Stanbic at 1010. Whether this happens
depends on whether `demo-reset` wipes `bank_accounts` before
seeding — a caller-ordering question R1.14 does not resolve.

If `demo-reset` does not wipe, the fix is to update the
placeholder in place (match on `bank_name = 'Bank - Main' AND
account_number = 'TBD' AND gl_account_id = <gl>`, then set
`bank_name = spec['bank_name']` etc.) rather than insert. Not
required for Phase 5 Part 5's exit criterion; recorded here so
the scenario is not forgotten.

**Verification.** After the fix, on a fresh demo tenant:

    flask demo-reset
    flask shell
    SELECT id, bank_name, account_number, gl_account_id, active
    FROM bank_accounts
    WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'demo')
    ORDER BY id;

Expected: Stanbic at the 1010 `gl_account_id`, Centenary at the
1011 `gl_account_id`, both `active=TRUE`, no duplicate groups.

R1.14 has no ADR-text change other than this revision. §D2, §D3,
§D4 are unaffected; the bug was in the demo seed's data spec, not
in ADR-0045's decision space.


### R1.15 — Exit criterion: current_balance wiring and balance-sheet limits

§D11's exit test asserts nine things. Two cannot pass on the
shipped chain.

**Gap 1 — `bank_accounts.current_balance` is not updated by `finalise()`.**

ADR-0042 §D8's `finalise()` snapshots `gl_closing_balance` into a
`BankReconciliation` row. It does **not** update the fast-path
cache `bank_accounts.current_balance`. `docs/30_phase5_plan.md`
line 228 records this explicitly:

> `bank_accounts.current_balance` is not updated on finalise. The
> `bank_accounts.current_balance` cache is a Phase 5 Part 5 concern
> alongside multi-account support; the GL remains the source of truth.

Part 5 is now. The cache is wired in this part, at the end of
`reconciliation_service.finalise()`, after the `BankReconciliation`
row is constructed and added to the session:

    # end of reconciliation_service.finalise, before return
    account = db.session.get(BankAccount, imp.bank_account_id)
    if account is not None:
        account.current_balance = gl_closing
        account.current_balance_date = imp.statement_period_end

`gl_closing` is the already-computed net debit on the bank's GL
account through `statement_period_end`. The GL remains authoritative;
the cache is a denormalised fast-path read for the accounts list.

**Gap 2 — the balance sheet hardcodes bank-account lines.**

§D11 step 5:

> Assert the balance sheet shows `1010` = 100,000, `1011` = 50,000,
> and `Cash at Bank` (if grouped) = 150,000.

But `app/tenants/reports/classification.py::BALANCE_SHEET_SECTIONS`
lists bank lines explicitly:

    {"code": "1010", "label": "Bank — Main"},
    {"code": "1050", "label": "Bank — In Transit"},

`1011` does not appear unless a developer edits the constant.
Dynamic discovery — "for each active `bank_accounts.gl_account_id`,
add a line to the current-assets section" — is a `reports/`
feature, not a bank-accounts feature, and it touches the
ADR-0041 §D4 section structure, which is stable and reviewed.

The exit criterion is **weakened** rather than expanded:

- **Verified** (per-account, service-level): each account reconciles
  to its own `gl_closing_balance`, and its `current_balance` cache
  reflects that closing figure. `test_two_bank_accounts_reconcile_
  independently` asserts these.
- **Deferred** (balance-sheet render): "each as a distinct line on
  the balance sheet" is a Part 6+ reports feature. Recorded here so
  a future reader of §D11 knows the ADR intended it and the exit
  test does not exercise it.
- **Explicitly out of scope**: dynamic-balance-sheet rendering. A
  Phase 6 ADR (reports) can take it.

**Consequences for the exit test.**

`tests/integration/test_bank_gl_codes.py::test_two_bank_accounts_
reconcile_independently` asserts:

- Per-account `reconciliation.gl_closing_balance` = 100k / 50k.
- Per-account `account.current_balance` = 100k / 50k (post-Gap-1
  wiring).
- Balance sheet: **not asserted**. The test's docstring links here.

`test_duplicate_gl_code_rejected` and `test_protected_gl_code_
rejected` are unchanged.


### R1.16 — `bank.interest` was not registered in `KNOWN_SOURCE_KINDS`

R1.7 added `"bank.interest": "operating"` to `CASH_FLOW_CATEGORY`
to satisfy §D5's "the classification is by `source_kind`"
requirement. That addition broke
`tests/unit/test_reports_classification.py::test_cash_flow_category_covers_no_unknown_kinds`,
which asserts `CASH_FLOW_CATEGORY ⊆ KNOWN_SOURCE_KINDS`:

    AssertionError: CASH_FLOW_CATEGORY has entries not in
    KNOWN_SOURCE_KINDS: ['bank.interest']

ADR-0045's own planning notes claimed:

> the source kind is registered but its credit-side account does
> not exist

The registration had not actually happened in
`app/tenants/accounting/services/gl_service.py::KNOWN_SOURCE_KINDS`.
Part 2 shipped `bank.deposit`, `bank.withdrawal`, `bank.transfer`,
`bank.reconciliation` — but not `bank.interest`. ADR-0042 §D7's
`bank.interest` row was decision space, not shipped code. Same class
of drift R1.8 caught (BankAccount's assumed location).

**Fix:** add `"bank.interest"` to `KNOWN_SOURCE_KINDS`, immediately
after `"bank.reconciliation"`. This satisfies the test, aligns the
two sets, and makes `bank.interest` postable end-to-end (which §D5
assumed when it said "4015 exists, so bank.interest works").

`bank.charge` remains unregistered and unclassed — R1.11 already
records that it is a dead label in `CASH_FLOW_LABELS`, not posted
by any service. That stays unchanged.
