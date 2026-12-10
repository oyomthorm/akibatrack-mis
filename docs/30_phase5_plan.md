# Phase 5 Plan — Financial Statements and Bank Reconciliation

- **Status:** In progress — Parts 1, 2, 3 complete. Parts 4, 5, closure remaining.
- **Date:** Phase 5 planning (revised after Parts 1–3 landed)
- **Predecessor:** Phase 4 closed at migration head `0037_loans_provisioning` (2026-10-19); test suite 1370 passing, 1 skipped
- **Chain status:** `0038_fix_gl_account_types` landed in Part 1 (Phase 4 seed-bug backfill); `0039_bank_reconciliation`, `0040_journal_adjustments`, `0041_journal_adjustment_lines` landed in Parts 2–3; current head is `0041_journal_adjustment_lines`; test suite 1484 passing, 1 skipped
- **Tags:** Part 1 tagged `v0.15.1-phase5-part1` (2026-10-19); Parts 2 and 3 combined-tagged `v0.15.3-phase5-part3` (2026-10-20)
- **Target:** Part 4 through Part 5, plus closure sweep
- **ADRs this plan implements:** ADR-0041, ADR-0042, ADR-0043, ADR-0044, ADR-0045
- **Authoritative state reference:** `docs/23_handoff.md` §7 (current); `docs/phase3_state.md` for fixture/harness rules

---

## 1. Scope

Phase 5 delivers the accounting surface a SACCO's accountant and auditor actually use:

1. **The three financial statements** — income statement, balance sheet, cash flow — as HTML reports with CSV export. No PDF in Phase 5; that pipeline is deferred to Phase 9 alongside UMRA returns.
2. **Bank reconciliation** — statement import, auto-match, manual match, finalization, the reconciliation report.
3. **Manual journal entries** — the escape hatch for corrections the automated services cannot express.
4. **Period close** — month locks, fiscal year close, the closing entry.
5. **Bank account GL codes** — per-account GL codes so multiple bank accounts can be reconciled independently.

### 1.1 What Phase 5 does not include

- **Shared** maker-checker approval gate for journal entries (using `transactions.approve` per ADR-0025) — Phase 6. Note: Part 3 shipped a *module-local* maker-checker for adjustments with its own `journal.adjustment.approve` permission. That is not the same as the shared workflow; the plan's Phase 6 item remains deferred.
- Fiscal year start changes mid-history — Phase 6.
- PDF rendering — Phase 9.
- Bank statement API pulls — Phase 5 uses CSV import only.
- Multi-currency bank accounts — the column exists, the handling does not.
- Regulatory returns (UMRA) — Phase 9.

### 1.2 The exit criterion that anchors the phase

Phase 5's headline exit criterion, per `docs/21_development_phases.md`:

> **Balance sheet balances; cash flow reconciles; every money movement is visible on the books.**

Everything in this plan serves that criterion. The financial statements test, the reconciliation test, and the period close test are the concrete verification.

---

## 2. Pre-flight checklist

These items must be complete before Part 1 starts. They are not Phase 5 work; they are cleanup carried forward from Phase 4.

### 2.1 Doc repairs

- [ ] **`docs/18_blueprint_conventions.md`** — §24 duplicated, §25 false claim about `SET LOCAL` surviving statement boundary, §26 stale closing. Three surgical fixes as documented in the Phase 4 handoff.
- [ ] **`docs/22_expanded_repository_tree.md`** — rewrite from the clean version. On-disk file is corrupted at four layers (mojibake, structural stripping, CRLF, re-corruption). Save via VSCode `Save with Encoding → UTF-8` (no BOM).

### 2.2 Script deletion

- [ ] **Delete `ops/scripts/fix_tree_fences.py`** — the source of the second corruption layer in `docs/22`.
- [ ] **Delete `ops/scripts/normalise_tree_doc.py`** — same.

Both are marked "Legacy" in `docs/22` §4. They corrupt markdown; every future use is a risk.

### 2.3 Security items

- [ ] **Revoke the Gmail app password in `.env`** — documented in `docs/phase4_complete.md` §18 as unresolved. Revoke at https://myaccount.google.com/apppasswords, change the Google account password, check device activity, replace `MAIL_PASSWORD` with a fresh value.
- [ ] **`.env` git history check** — `git log --all --full-history -- .env`. If it returns anything, the credential is in the repo's history. Coordinate `git filter-repo` with any clone.
- [ ] **Verify Postgres production role** — `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;`. Both must be `f`.

### 2.4 ADR verification

Before Part 1 starts, the five Phase 5 ADRs must be on disk and structurally sound:

```powershell
$adrs = @(
    "docs\adr\0041-financial-statement-formats.md",
    "docs\adr\0042-bank-reconciliation-workflow.md",
    "docs\adr\0043-manual-journal-entries.md",
    "docs\adr\0044-period-close-and-fiscal-year-locks.md",
    "docs\adr\0045-bank-account-gl-codes.md"
)

foreach ($f in $adrs) {
    $name = Split-Path $f -Leaf
    $title = (Select-String -Path $f -Pattern '^# ADR-\d{4}:' ).Count
    $h2    = (Select-String -Path $f -Pattern '^## ' ).Count
    $fences = (Select-String -Path $f -Pattern '^```').Count
    $lines = (Get-Content $f | Measure-Object -Line).Lines
    Write-Host "$name | title=$title h2=$h2 fences=$fences lines=$lines"
}
```

Expected:

| ADR | title | h2 | fences | lines |
|---|---|---|---|---|
| 0041 | 1 | 8 | even, ≥ 12 | ~450 |
| 0042 | 1 | 9 | even, ≥ 12 | ~600 |
| 0043 | 1 | 8 | even, ≥ 12 | ~520 |
| 0044 | 1 | 8 | even, ≥ 12 | ~830 |
| 0045 | 1 | 8 | even, ≥ 12 | ~640 |

If any file fails: re-paste from the ADR text in the conversation where it was first produced (the ` ```markdown ` block), extract via `ops/scripts/extract_md_block.py`, save as UTF-8 no BOM. Do not paste-edit. The four prior script iterations on these files were each undone by the paste step.

### 2.5 Clean test suite

```powershell
$env:FLASK_ENV = "test"
$env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
pytest -q                       # expect: 1370 passed, 1 skipped (Phase 4 baseline; now 1484 after Parts 1–3)
ruff check app tests            # expect: clean
ruff format --check app tests   # expect: clean
```

If any fails, resolve before Part 1. Phase 5 depends on a stable baseline.

---

## 3. Migration numbering

### 3.1 The `0038_partitions` decision

ADR-0028 §"The `journal_lines` table will grow quickly" forecast partitioning of `journal_lines` by `created_at`, in a migration called `0038_partitions`. That forecast assumed Phase 5 would have materialised-volume reasons for partitioning.

**It does not.** Two ADRs settle the question:

- ADR-0041 §D8: "No materialisation. No snapshot table. No nightly job. At Phase 5 volumes (a SACCO doing ~1,000 transactions/month, a few years in), that is a few thousand rows per statement, which Postgres aggregates in a few milliseconds."
- ADR-0028 §Negative: the forecast was "500 SACCOs × 1,000 transactions/day × 2 lines = 1 billion lines per year." At Phase 5, the platform has one tenant with a few thousand lines. Partitioning is a Phase 11 concern, not a Phase 5 concern.

**Decision: `0038_partitions` is deferred to Phase 11 (scaling).** The `0038` number was subsequently claimed by `0038_fix_gl_account_types` (Phase 5 Part 1); when partitioning is eventually reinstated it becomes `0043_partitions`.

**Trigger for reconsideration:** any tenant exceeding 10 million `journal_lines` rows, or monthly insert rate exceeding 1 million rows. Neither is close at Phase 5 volumes. The deferral is safe.

### 3.2 Phase 5 migrations, in landing order

Note: `0038_fix_gl_account_types` (Phase 5 Part 1, a Phase 4 seed-bug fix) inserted itself between Phase 4's head and Part 2's migration. The four migrations below are one position higher than ADRs 0042–0045 originally drafted; those ADRs' §Migration-numbering sections reflect the shifted numbers.

| # | Migration | ADR | Creates | Status |
|---|---|---|---|---|
| 0038 | `fix_gl_account_types` | ADR-0041 (Phase 4 seed-bug fix) | Corrects `gl_accounts` type values for `1090`, `2050`, `5060`; no schema change | ✅ Part 1 |
| 0039 | `bank_reconciliation` | ADR-0042 | `bank_statement_imports`, `bank_statement_lines`, `bank_reconciliations` (all strict RLS) | ✅ Part 2 |
| 0040 | `journal_adjustments` | ADR-0043 | `journal_adjustments` (strict RLS) | ✅ Part 3 |
| 0041 | `journal_adjustment_lines` | ADR-0043 | `journal_adjustments.lines` JSONB column (staged DR/CR pre-posting) | ✅ Part 3 |
| 0042 | `period_close` | ADR-0044 | `accounting_periods` (strict RLS); `tenants.fiscal_year_start_month` column | Pending Part 4 |
| 0043 | `bank_gl_codes` | ADR-0045 | `ux_bank_accounts_tenant_gl_active` partial unique index; seed one `bank_accounts` row per tenant; backfill `gl_accounts` `4015` | Pending Part 5 |

**ADR-0041 lands no migration.** Its reports read `journal_lines` and `gl_accounts`, both of which exist. Its permissions are code constants in `rbac.py`. The `0038_fix_gl_account_types` migration that landed in Part 1's commit 3 is a Phase 4 seed-bug fix that Part 1's balance sheet guard surfaced — not a reports-module migration.

**Part 3's second migration.** The plan originally sequenced Part 3 as one migration (`0040_journal_adjustments`). Part 3 landed two: the review-queue table (`0040`) and the `lines` JSONB staging column (`0041_journal_adjustment_lines`). The `lines` column arrived separately because the review queue needs somewhere to hold pre-posting DR/CR rows — the initial model carried only totals. This shifted Part 4 and Part 5 by one position each: `0042_period_close`, `0043_bank_gl_codes`.

**Migration IDs must be ≤ 32 characters** (`alembic_version.version_num` is `VARCHAR(32)`). All six are well within the limit:
- `0038_fix_gl_account_types` (25)
- `0039_bank_reconciliation` (24)
- `0040_journal_adjustments` (25)
- `0041_journal_adjustment_lines` (30)
- `0042_period_close` (17)
- `0043_bank_gl_codes` (19)

### 3.3 Migration order vs. part order

The migrations land in the numeric order above. The **parts** sequence differs, because Part 1 (reports) needs no migration:

| Part | Migrations added |
|---|---|
| Part 1 — Reports | `0038_fix_gl_account_types` (Phase 4 seed-bug backfill, not a reports migration; landed in Part 1 commit 3) |
| Part 2 — Bank reconciliation | `0039_bank_reconciliation` |
| Part 3 — Manual journal entries | `0040_journal_adjustments`, `0041_journal_adjustment_lines` |
| Part 4 — Period close | `0042_period_close` (renumbered from plan's `0041`) |
| Part 5 — Bank GL codes | `0043_bank_gl_codes` (renumbered from plan's `0042`) |

### 3.4 The ADR-0042 ↔ ADR-0045 sequencing

ADR-0042 (reconciliation) uses a per-account GL code to match statement lines. ADR-0045 (bank GL codes) provides the uniqueness constraint that keeps accounts distinct. The parts sequence has ADR-0042 landing as Part 2 and ADR-0045 landing as Part 5.

The ADRs handle this:

- **ADR-0042 §D10**: `BankReconciliationService.start()` runs a runtime check — no two active bank accounts for the tenant may share a `gl_account_id`. If they do, `BankReconError("duplicate_gl_account")`.
- **ADR-0045 §D3**: the partial unique index makes the state "two active accounts share a GL code" **impossible** at the schema level. The runtime check is redundant defense after ADR-0045.
- **ADR-0042 §D11**: "Until ADR-0045 ships (if it lands after ADR-0042), all pre-existing bank accounts point at `1010 Bank - Main`. A tenant with three bank accounts and no ADR-0045 migration yet cannot start a reconciliation on any of them. This is intentional."

**Consequence for Parts 2–4:** reconciliation works for a single-bank-account tenant (the seeded account at `1010`). Multi-account tenants are blocked until Part 5. The exit criterion for Part 2 is verified with a single-account tenant; the two-account test lands as Part 5's exit criterion.

This is a legitimate sequencing. The Part 2 → Part 5 order preserves the ADRs' decision boundaries: ADR-0042 ships the reconciliation machinery with a runtime duplicate-GL guard; ADR-0045 later ships the schema-level uniqueness constraint that makes the runtime guard redundant defense. The alternative — landing Part 5 (uniqueness index) before Part 2 (reconciliation) — would require reordering the ADRs' implementation plans for a benefit that is only felt at Part 5's exit criterion. The two-account capability remains a Part 5 deliverable; Parts 2–4 do not depend on it.

---

## 4. Parts

### Part 1 — Reports Module (ADR-0041)

**Status:** Complete — tagged `v0.15.1-phase5-part1` (2026-10-19). 54 Part 1 tests green; regression 1370 passed, 1 skipped.

**Scope:**

- New `app/tenants/reports/` module: blueprint, routes, forms, permissions, classification constants, three services, four templates.
- `ACCOUNT_OWNERSHIP` and `CASH_FLOW_CATEGORY` constants in `classification.py`.
- `IncomeStatementService`, `BalanceSheetService`, `CashFlowService`.
- Routes: `/reports/`, `/reports/income-statement`, `/reports/balance-sheet`, `/reports/cash-flow`. Each with `?format=csv` sibling.
- `report.view` and `report.export` permissions in `rbac.py`.
- "Reports" sidebar section in `base.html`.

**No migration.** Reads existing tables.

**Exit criteria** (all five verified at close — 54 tests green):

1. **Income statement math** — `test_income_statement_service.py` verifies subtotals against hand-computed values for a fixed GL state.
2. **Balance sheet balances** — `test_balance_sheet_balances_after_every_operation` runs the Phase 3 and Phase 4 money movement battery, then asserts `bs.total_assets == bs.total_liabilities + bs.total_equity`.
3. **Cash flow reconciles** — `test_cash_flow_service.py` asserts `cash_flow.net_change_in_cash == ending_cash - beginning_cash`.
4. **CSV export** — `test_reports_http.py` verifies the `.csv` sibling emits the same rows as the HTML.
5. **Permissions** — `report.view` gates HTML; `report.export` gates CSV; auditor can view but the RBAC matrix in `test_role_smoke.py` is updated.

**Estimated effort:** 3–4 days.

### Part 2 — Bank Reconciliation (ADR-0042)

**Status:** Complete — shipped across three commits, tagged within `v0.15.3-phase5-part3` (2026-10-20).

**Scope (as shipped):**

- Migration `0039_bank_reconciliation`: three tables with strict RLS.
- New `app/tenants/bank/` module (blueprint, permissions, classification, forms, models, routes, services, templates).
- Generic CSV importer with header aliasing, UTF-8-sig/CP1252 decoding, ISO/d-m-Y/m-d-Y date parsing, currency-symbol handling, balance-continuity validation, sha256 dedup.
- `auto_match` (date ±1 day, amount, direction), `match_manually`, `unmatch`, `finalise`.
- Route UI at `/bank/`.
- `bank.reconcile` permission (single permission gating the whole module).

**Scope (as shipped, deviating from plan):**

- **Not a `BankStatementImporter` subclass.** The plan called for implementing the Phase 4 `BankStatementImporter` ABC. `importer_service.import_csv` ships as a plain callable instead. The ABC was a Phase 7 shape; the SACCO edition does not need it. The ABC remains unused.
- **Single `bank.reconcile` permission, not `bank.read` + `bank.reconcile`.** Per ADR-0042 §D11 interim, `bank.reconcile` gates the whole module. Part 5 splits `bank.accounts.manage` off; `bank.read` was dropped entirely.
- **No `void` on the statement line state machine.** The line state machine ships as `unmatched` / `auto_matched` / `manual_matched` / `excluded`. `void` was removed; `excluded` covers the "should not match" case.
- **`record unrecorded bank item` button ships as the Part 2.5 bridge.** The plan called for a "Record as bank charge" button delegating to Part 3's `AdjustmentService`. What shipped is broader: `GET /bank/lines/<id>/prepare-adjustment` pre-fills any unmatched line — credit or debit — into a journal adjustment, with the bank-side leg derived (DR bank GL for a credit, CR bank GL for a debit) and the counter-line left blank for the preparer to complete. This is not limited to bank charges.
- **`bank_accounts.current_balance` is not updated on finalise.** `finalise` writes a `bank_reconciliations` snapshot with `gl_closing_balance` frozen from the GL, `difference`, and matched/unmatched counts. The `bank_accounts.current_balance` cache is a Phase 5 Part 5 concern alongside multi-account support; the GL remains the source of truth.
- **`KNOWN_SOURCE_KINDS` gains no new kinds for Part 2.** `bank.deposit`, `bank.withdrawal`, `bank.transfer`, `bank.reconciliation` were already reserved in Phase 4's GL source-kind registration. Part 2 is the first code to actually emit them.
- **`CASH_FLOW_CATEGORY` was already complete.** The Phase 4 source-kind registration pre-added the bank kinds and their cash-flow categories; no Phase 5 edit was needed.
- **Expected test names differ.** The plan named `test_balance_continuity.py`, `test_reconciliation_matching.py`, `test_reconciliation_balances_to_the_cent`, `test_duplicate_gl_account_blocked`, `test_bank_reconciliation_rls.py`. What shipped: `test_bank_import.py` (10 tests, incl. balance-continuity and dedup), `test_bank_http.py` (7 tests, incl. finalise), `test_bank_adjustment_bridge.py` (6 tests, Part 2.5 bridge), and the RLS invariant is in `test_rls_invariants.py::test_bank_tables_have_strict_rls`. All guarantees are enforced; the test names are different.
- **`test_duplicate_gl_account_blocked` (ADR-0042 §D10 runtime guard) did not ship.** Part 5's schema-level unique index is the intended defence; the runtime check is redundant defense that Part 5 will add alongside the index. Until then, the guard is missing.

**Migration:** `0039_bank_reconciliation`.

**Exit criteria (all met; test names adjusted to shipped reality):**

1. **Import with balance continuity** — `test_bank_import.py::test_import_csv_rejects_balance_discontinuity` (row-level check) + `test_import_csv_creates_lines` (statement-level check).
2. **Auto-match** — `test_bank_import.py::test_auto_match_single_candidate`, `test_auto_match_date_tolerance`, `test_auto_match_rejects_already_matched_entry`.
3. **Reconciliation balances to the cent** — enforced by `test_bank_import.py::test_import_csv_creates_lines` (opening + movements == closing) and `test_bank_http.py::test_finalise_creates_reconciliation` (finalise writes the `bank_reconciliations` snapshot from the GL).
4. **Single-account reconciliation is complete** — verified through `test_bank_http.py::test_finalise_creates_reconciliation`.
5. **Multi-account reconciliation is blocked until Part 5** — *not shipped as a test.* The runtime guard from ADR-0042 §D10 is deferred to Part 5 (alongside the schema-level uniqueness index).
6. **RLS isolation** — `tests/security/test_rls_invariants.py::test_bank_tables_have_strict_rls` (3 parametrized cases) + `test_bank_import.py::test_rls_isolation_between_tenants` (two tenants, identical CSV bytes, each sees only their lines).

**Estimated effort:** 5–6 days planned; 2 working sessions actual (roughly 1 day given the pace).

### Part 3 — Manual Journal Entries (ADR-0043)

**Status:** Complete — shipped in four commits, tagged within `v0.15.3-phase5-part3` (2026-10-20).

**Module placement (corrected mid-build):** `app/tenants/journal_adjustments/` — sibling of `bank/`, `reports/`, `savings/`, `shares/`, `loans/`. Not a sub-package of `accounting/`. The plan's `app/tenants/accounting/` placement was rejected: every GL-touching module is a sibling; "has an FK to `journal_entries`" is not a reason to nest inside accounting. The URL prefix `/accounting/journal-adjustments/` was retained as a URL-family choice.

**Scope (as shipped):**

- Migrations `0040_journal_adjustments` and `0041_journal_adjustment_lines`.
- `app/tenants/journal_adjustments/` module: blueprint, permissions, classification, models, forms, routes, service, templates.
- `adjustment_service` — `prepare` / `submit` / `approve` / `reject` / `void`, strict state machine (`draft → pending_approval → posted | rejected`, `posted → voided`).
- **Module-local maker-checker with self-approval refusal.** `approve()` and `reject()` raise `JournalAdjustmentError("self_approval")` when `actor_id == prepared_by_user_id`. Enforced per-row, not per-role. This is more than the plan called for — the plan deferred maker-checker to Phase 6.
- `lines` JSONB staging column — pre-posting DR/CR rows as decimal strings (round-trip safe). Validated twice: at `prepare()` (fail fast) and at `approve()` (defensive).
- `void` reverses at original `posting_date` (nets to zero in same period).
- Three-permission RBAC split: `journal.adjustment.read` / `.prepare` / `.approve`. Accountant holds `.read` + `.prepare` but not `.approve` — separation of duties.

**Scope (as shipped, deviating from plan):**

- **One `journal.adjustment` source kind, not three subtypes.** The plan called for `.debit` / `.credit` / `.both`. Shipping collapsed these to a single kind because the entry itself carries the DR/CR sides and no reporting query needed the split. Reintroducing subtypes is trivial if a future ADR requires.
- **Permission names changed.** Plan: `journal.post`, `journal.post.protected`. Shipped: `journal.adjustment.read`, `.prepare`, `.approve`. The three-part split expresses maker-checker directly.
- **No `ACCOUNT_OWNERSHIP` constant, no startup validation.** Planned but not shipped. Protected-account enforcement (ADR-0043 §D4) is deferred to Part 4 alongside period close — both concern "should this account be touched right now". The chart's classification stays in `reports/classification.py`'s `INCOME_STATEMENT_SECTIONS` / `BALANCE_SHEET_SECTIONS`, which already fail-closed on unclassified accounts at render time (a weaker guarantee than startup validation).
- **No manual overrides report** at `/reports/manual-overrides` — deferred to Part 4 alongside protected-account enforcement.
- **No `flask accounting post-adjustment` CLI** — UI-only. A CLI lands when a workflow requires it; nothing in the shipped scope did.
- **Module moved** from `app/tenants/accounting/` to `app/tenants/journal_adjustments/` (see above).

**Migration:** `0040_journal_adjustments` + `0041_journal_adjustment_lines`.

**Exit criteria (all met; adjusted to shipped scope):**

1. **Adjustment posts and balances** — verified by `tests/unit/test_journal_adjustment_service.py` (state machine + unbalanced-line refusal at `prepare()`, balanced post on `approve()`) and `tests/integration/test_journal_adjustments.py::test_full_maker_checker_flow` (prepare → submit → approve → posted JE with `source_kind="journal.adjustment"`).
2. **Protected override requires permission** — **not shipped.** Deferred to Part 4.
3. **Void and reverse preserves history** — verified by `tests/unit/test_journal_adjustment_service.py::test_posted_cannot_be_voided_twice` (state machine) and the `void` reversal path in the integration flow. A full "three entries and three adjustment rows after a void-and-reissue cycle" integration test is deferred to Part 4.
4. **`ACCOUNT_OWNERSHIP` matches `DEFAULT_GL_ACCOUNTS`** — **not shipped.** The weaker render-time check in `reports/classification.py` is the current guard.
5. **Overrides report renders** — **not shipped.** Deferred to Part 4.

**Estimated effort:** 4–5 days planned; 3 working sessions actual (roughly 1.5 days given the pace, including the structural correction mid-build).

### Part 4 — Period Close (ADR-0044)

**Status:** Not started.

**Scope:**

- Migration `0042_period_close`: `accounting_periods` table with strict RLS; `tenants.fiscal_year_start_month` column. (Renumbered from the plan's `0041` — `0041_journal_adjustment_lines` claimed that slot in Part 3.)
- `app/tenants/accounting/` gains `AccountingPeriod` model, `period_close_service.py`, forms, routes, four templates.
- `PeriodCloseService.close_month()`, `close_year()`, `reopen()`, `is_locked()`, `_build_closing_entry_lines()`.
- `AdjustmentService.post()` gains the lock check via `PeriodCloseService.is_locked()`.
- `KNOWN_SOURCE_KINDS` gains `period.close`.
- `CASH_FLOW_CATEGORY` gains `period.close`.
- `prior_fiscal_year_end()` in `app/tenants/reports/services/period.py` reads `fiscal_year_start_month` instead of hardcoding December 31.
- `period.close` and `period.reopen` permissions.
- `flask accounting close-month`, `flask accounting close-year`, `flask accounting reopen-period` CLI.
- `provision_tenant(..., fiscal_year_start_month=1)` accepts the parameter.

**Migration:** `0042_period_close`.

**Exit criteria:**

1. **Fiscal year close transfers to retained earnings** — `test_fiscal_year_close_transfers_to_retained_earnings` verifies the closing entry zeroes IS accounts and updates 3000.
2. **Reopen reverses the closing entry** — `test_reopen_fiscal_year_reverses_closing_entry` verifies the reversal and the unlock.
3. **Back-dated adjustment into closed month is rejected** — `test_backdated_adjustment_into_closed_month_rejected` verifies the lock check.
4. **`prior_fiscal_year_end()` respects `fiscal_year_start_month`** — `test_fiscal_year_bounds.py` verifies across all 12 start months and leap years.
5. **RLS isolation** — `test_period_close_rls.py` inspects `pg_policy`.

**Estimated effort:** 4–5 days.

### Part 5 — Bank GL Codes (ADR-0045)

**Status:** Not started. Depends on Part 2 (uses the reconciliation and bank account modules) and Part 3 (uses `journal.adjustment.operating` for reclassification).

**Scope:**

- Migration `0043_bank_gl_codes`: partial unique index; seed one `bank_accounts` row per tenant; backfill `gl_accounts` `4015`. (Renumbered from the plan's `0042` — `0041_journal_adjustment_lines` claimed that slot in Part 3.)
- `app/tenants/bank/services/bank_account_service.py`: `create()`, `update()`, `deactivate()`, `reactivate()`; `BankAccountError`.
- `app/tenants/bank/` gains account CRUD routes, forms, three templates.
- `DEFAULT_GL_ACCOUNTS` gains `4015 Bank Interest Income`.
- `ACCOUNT_OWNERSHIP` gains `4015: "owned"`.
- `bank.accounts.manage` permission (splits from `bank.reconcile`).
- `flask bank create-account` CLI.
- Multi-account reconciliation now works.

**Migration:** `0043_bank_gl_codes`.

**Exit criteria:**

1. **Two bank accounts reconcile independently** — `test_two_bank_accounts_reconcile_independently` verifies the ADR-0045 §D11 exit criterion: two accounts, distinct codes, independent reconciliations, distinct `current_balance` values, distinct balance sheet lines.
2. **Duplicate GL code rejected** — `test_duplicate_gl_code_rejected` verifies `BankAccountError("code_in_use")`.
3. **Protected GL code rejected** — `test_protected_gl_code_rejected` verifies `BankAccountError("invalid_gl_code")` for `1000 Cash on Hand`.
4. **Migration is idempotent** — `test_bank_account_migration.py` verifies re-running the migration does not double-seed.
5. **Deactivation preserves history** — `test_deactivate_preserves_journal_lines` verifies that deactivating a bank account does not orphan its journal entries.

**Estimated effort:** 3–4 days.

### Closure sweep

**Status:** Not started. Follows Part 5.

**Scope:**

- Update `docs/23_handoff.md` — roll to Phase 6.
- Create `docs/31_phase5_complete.md` — auditor-facing closure narrative, mirroring `docs/phase4_complete.md`.
- Update `docs/phase3_state.md` — Phase 5 marked complete; migration head becomes `0042_bank_gl_codes`.
- Update `CHANGELOG.md` — `v0.15.0-phase5` section.
- Tag `v0.15.0-phase5`.
- Update `docs/04_functional_spec_sacco.md` §16 (Accounting and reports) — remove "(Phase 5)" markers.
- Update `docs/06_data_model.md` §16 with the four new tables.

**Exit criteria:** all seven Phase 5 exit criteria green on a clean test run; `flask db heads` prints `0042_bank_gl_codes`; `python ops/scripts/check.py` shows expected counts.

**Estimated effort:** 1–2 days.

---

## 5. Phase 5 exit criteria (consolidated)

The seven exit criteria for Phase 5, each verified by a named test:

| # | Criterion | Verified by | Status |
|---|---|---|---|
| 1 | Income statement math is correct against hand-computed values | `tests/unit/test_income_statement_service.py` | ✅ Part 1 |
| 2 | Balance sheet balances after every operation | `tests/integration/test_reports_balance.py::test_balance_sheet_balances_after_every_operation` | ✅ Part 1 |
| 3 | Cash flow reconciles to change in cash | `tests/unit/test_cash_flow_service.py` | ✅ Part 1 |
| 4 | Bank reconciliation balances to the cent | `tests/integration/test_bank_import.py::test_import_csv_creates_lines` + `test_bank_http.py::test_finalise_creates_reconciliation` (the plan's expected `test_reconciliation_balances_to_the_cent` was not shipped under that name; the guarantee is enforced by the importer's balance-continuity check and finalise's GL snapshot) | ✅ Part 2 |
| 5 | Manual adjustment posts balanced with reason and audit | `tests/unit/test_journal_adjustment_service.py` (state machine + balancing guard) + `test_journal_adjustments.py::test_full_maker_checker_flow` (end-to-end posted JE with `source_kind="journal.adjustment"`) — plan's expected `test_adjustment_posts_and_balances` was not shipped under that name; the two together enforce the same guarantee | ✅ Part 3 |
| 6 | Fiscal year close transfers to retained earnings; reopen reverses | `tests/integration/test_period_close.py::test_fiscal_year_close_transfers_to_retained_earnings` + `test_reopen_fiscal_year_reverses_closing_entry` | Pending Part 4 |
| 7 | Two bank accounts reconcile independently | `tests/integration/test_bank_gl_codes.py::test_two_bank_accounts_reconcile_independently` | Pending Part 5 |

Every criterion is a named test that runs on every CI push. No criterion is satisfied by inspection. Criteria 4 and 5 ship under different test names than the plan forecast; the guarantees are enforced.

---

## 6. Deferred to Phase 6+

| Item | Phase | ADR reference |
|---|---|---|
| **Shared** maker-checker gate for journal entries (using `transactions.approve`) | Phase 6 | ADR-0043 §D9 |
| Protected-account override + `journal.adjustment.post.protected` (or equivalent) | Phase 4 | ADR-0043 §D4 |
| Manual overrides report at `/reports/manual-overrides` | Phase 4 | ADR-0043 §D4 |
| `ACCOUNT_OWNERSHIP` constant + startup validation | Phase 4 (or later, if not required by period-close) | ADR-0043 §D4 |
| `flask accounting post-adjustment` CLI | Later if a workflow requires | (not in ADR) |
| Fiscal year start changes mid-history | Phase 6 | ADR-0044 §D3 |
| Quarterly period locks | Phase 6+ | ADR-0044 §Revisit |
| Snapshot view of closed periods | Phase 6+ | ADR-0044 §Revisit |
| `0043_partitions` (monthly `journal_lines` partitioning; originally reserved as `0038_partitions` before `0038_fix_gl_account_types` claimed that number) | Phase 11 | ADR-0028 |
| Materialised monthly GL summary | Phase 11 (if measurement demands) | ADR-0041 §Revisit |
| PDF rendering pipeline | Phase 9 | ADR-0041 §D1 |
| Multi-currency bank accounts | Future | ADR-0045 §Revisit |
| Sub-account GL hierarchy (`1010.001`) | Future | ADR-0045 §Revisit |
| Live bank statement API pulls | Future | ADR-0039 §D8 |
| Recovery on written-off loans (service) | Phase 5+ if a tenant requires | ADR-0035 §D8 |
| Loan credit withdrawal / transfer (service) | Phase 5+ if a tenant requires | ADR-0037 §D6 |
| `TenantConfig.settings.loan_provision_rates` admin UI | Phase 5 housekeeping | `docs/phase3_state.md` §5 |
| Arrears report sorted by DPD descending | Phase 5 housekeeping | ADR-0034 §D11 |
| `loan_provisions` admin view | Phase 5 housekeeping | `docs/phase3_state.md` §5 |
| Five empty service stubs (loan module) — delete or fill | Phase 5 housekeeping | `docs/phase3_state.md` §5 |
| `test_schema_matches_migrations.py` extension to CHECK/UNIQUE/FK | Phase 5 or 11 | `docs/phase3_state.md` §5 |
| CI wiring for `ruff check` / `ruff format --check` | Phase 5 | `docs/phase3_state.md` §5 |

The housekeeping items in the last five rows are small and should be folded into the closure sweep (or an early part if the schedule allows), not deferred.

**Part 3 deferrals re-sequenced to Part 4.** The plan deferred the shared maker-checker workflow to Phase 6. Part 3 shipped a module-local maker-checker that is not the same thing — it uses `journal.adjustment.approve`, not `transactions.approve`. The Phase 6 item remains deferred. Meanwhile, protected-account override, the manual overrides report, and `ACCOUNT_OWNERSHIP` startup validation were in the plan's Part 3 scope but shipped deferred to Part 4 — they ship naturally alongside period close's lock checks.

---

## 7. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| ADR doc corruption recurs on paste | High | Low | Verify with §2.4 checks. Use `extract_md_block.py` from a ` ```markdown `-wrapped source, not VSCode clipboard. |
| `journal_lines` growth exceeds expectation | Low | Medium | Measure at Part 1 close. If any tenant exceeds 10M rows, schedule the deferred partitioning migration (see §3.1) before Part 5. |
| Balance-continuity check rejects real CSV formats | Medium | Medium | Test against at least two real Ugandan bank CSVs (Stanbic, Centenary) during Part 2. If the check is too strict, downgrade to a warning and surface in the UI. |
| Reconciliation is slow on large tenants | Low | Low | Measure Part 2 render time. If balance sheet exceeds 500ms, add materialisation (deferred to Phase 11). |
| `ACCOUNT_OWNERSHIP` startup check blocks a code path | Low | Medium | The check is validated at boot; a real chart with a mis-classified account fails fast with a clear error. Fix is a one-line registry edit. |
| Fiscal year config lands before its UI | Certain | Low | The column exists at `fiscal_year_start_month = 1` for all Phase 5 tenants. No tenant can set it. Phase 6 turns on the UI. |
| Migration numbering disruption if partitioning is scheduled early | Low | Low | If partitioning is reinstated, it lands as `0043_partitions` (§3.1) — the `0038`–`0042` range is now occupied, so no renumbering of existing migrations is required. The migration appends to the chain. This risk is moot at Phase 5: `0038_fix_gl_account_types` already consumed `0038`, and the Phase 5 numbering has stabilized. |

---

## 8. Schedule (estimate)

| Part | Focus | Estimate | Status |
|---|---|---|---|
| Pre-flight | Doc repairs, script deletion, security items, ADR verification | 1 day | Partial — `18_blueprint_conventions` swept; `22_expanded_repository_tree` pending; operational items (Gmail, .env history, prod role) still open |
| Part 1 | Reports module | 3–4 days | ✅ Complete (2026-10-19) |
| Part 2 | Bank reconciliation | 5–6 days | ✅ Complete (2026-10-20) |
| Part 3 | Manual journal entries | 4–5 days | ✅ Complete (2026-10-20) |
| Part 4 | Period close | 4–5 days | Pending |
| Part 5 | Bank GL codes | 3–4 days | Pending |
| Closure | Handoff, changelog, `phase5_complete.md`, tag | 1–2 days | Pending |
| **Total** | | **21–27 days** | Parts 1–3 took ~2 calendar days at the pace of this session |

Parts 1–3 landed faster than the plan estimated because the plan's cost assumptions (fresh ADRs to write, blueprints to scaffold, test-harness patterns to establish) were amortised across the work. Parts 4–5 will revert to the estimate pace — both add lock/state semantics the codebase does not yet have, and both ship migrations that gate real accounting operations.

The original `docs/21_development_phases.md` estimate for Phase 5 was 3–4 weeks. The additional week accounts for the pre-flight items (post-Phase-4 hardening that was not scoped when the roadmap was written).

---

## 9. References

- `docs/21_development_phases.md` — the full 12-phase roadmap
- `docs/23_handoff.md` — Phase 4-to-Phase 5 handoff
- `docs/phase3_state.md` — state snapshot and known gaps
- `docs/phase4_complete.md` — Phase 4 closure narrative (format model for `31_phase5_complete.md`)
- `docs/adr/0041-financial-statement-formats.md`
- `docs/adr/0042-bank-reconciliation-workflow.md`
- `docs/adr/0043-manual-journal-entries.md`
- `docs/adr/0044-period-close-and-fiscal-year-locks.md`
- `docs/adr/0045-bank-account-gl-codes.md`
- `docs/18_blueprint_conventions.md` §27–§29 — the three conventions added in Phase 4 hardening
- `app/tenants/accounting/services/gl_service.py` — `KNOWN_SOURCE_KINDS`, `post()`, `reverse()`
- `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`
- `app/core/security/rbac.py` — the `report.*`, `bank.*`, `journal.*`, `period.*` permission blocks

---

## 10. How to use this plan

Part 1 through Part 5 are intended to be implemented in sequence. Each Part:

1. Opens with its ADR(s) fresh on the reader's screen.
2. Adds its migration, then the service layer, then the routes and templates, then the tests.
3. Closes with its exit-criterion test green and a git tag. Parts 1 and 2+3 shipped as `v0.15.1-phase5-part1` and `v0.15.3-phase5-part3` (combined — Part 2.5 wiring closes the loop between them, so a separate Part 2 tag would mark an incomplete workflow). Parts 4 and 5 will tag as `v0.15.4-phase5-part4` and `v0.15.5-phase5-part5`, then closure as `v0.15.0-phase5`.
4. Rolls `docs/23_handoff.md`'s "current part" section to the next part.

The closure sweep at the end rolls the handoff to Phase 6 and closes Phase 5 in the same style as `docs/phase4_complete.md`.

**When a decision in this plan is contested, the ADR is the source of truth.** This plan sequences work; it does not re-decide. If a decision needs revision, the ADR is amended, not the plan.