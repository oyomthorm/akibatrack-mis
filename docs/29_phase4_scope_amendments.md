# Phase 4 Scope Amendments and Forward Plan

Working document. Amends `docs/28_phase4_plan.md` and
`docs/21_development_phases.md` to absorb three scope additions
identified after Phase 3 close, plus the pre-Phase-4 schema
changes that make the amendments possible.

**Status:** Accepted.
**Date:** Phase 4 planning.
**Amends:** `docs/28_phase4_plan.md`,
`docs/21_development_phases.md`.
**Related:**
- `docs/28_phase4_plan.md` — the Phase 4 plan this amends
- `docs/21_development_phases.md` — the roadmap this amends
- `docs/27_lender_edition_note.md` — the lender analysis that
  motivates the fees decision
- `docs/phase3_state.md` — the state Phase 4 starts from
- ADRs 0038, 0039 (to be written) — the schema decisions

---

## 1. Purpose

Three scope items have been confirmed as in-scope since
`docs/28_phase4_plan.md` was written:

1. **Loan product fees** as a first-class schema concept.
2. **Loan restructuring** as a real workflow.
3. **Bank integration** in Phase 5, extending that phase from
   2 weeks to 3.

A fourth item — pre-Phase-4 schema additions — is a
precondition, not a scope change. It is documented here because
it must land before Phase 4 Part 1.

This document records the decisions. The two plan documents
named above are amended in place to match.

## 2. Amendment 1 — Loan product fees

### What changed

`docs/28_phase4_plan.md` §5.1 specified `loan_products` with a
single `penalty_rate_per_day` column for fees. That is
insufficient. A Ugandan SACCO or a lender charges some
combination of:

- processing fee (percentage of principal, upfront)
- insurance fee (percentage of principal, deducted at
  disbursement)
- SMS notification fee (fixed amount, per month)
- late payment fee (the existing penalty)
- early settlement fee (percentage of remaining principal)

Each has its own basis and timing. A single column cannot hold
them.

### What to add

A `loan_product_fees` table:

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `product_id` | `BIGINT FK` | ON DELETE CASCADE |
| `code` | `VARCHAR(20)` | Unique per product |
| `name` | `VARCHAR(80)` | Display label |
| `basis` | `VARCHAR(30)` | `percentage_of_principal` / `fixed` / `per_instalment` |
| `rate` | `NUMERIC(18, 6)` | Percentage or fixed amount, per `basis` |
| `timing` | `VARCHAR(30)` | `upfront` / `at_disbursement` / `accrued` |
| `active` | `BOOLEAN` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Unique: `(tenant_id, product_id, code)`. RLS: strict.

`loan_transactions` gains `fee_code VARCHAR(20) NULL` and
`fee_amount NUMERIC(18, 2) NULL` so that a fee event is a
distinct transaction kind alongside `disbursement`, `repayment`,
`penalty_accrual`, `interest_accrual`, `writeoff`, `adjustment`.

`GLService` gains a `loans.fee` source kind.

### Where it lands

Part 1. The `loan_product_fees` table is created in the same
migration as `loan_products`.

### Why now

This is the one conscious decision the lender-edition note
(`docs/27_lender_edition_note.md`, "The gaps", item 1) said must
be made in Phase 4. Retrofitting fees after five SACCOs and one
lender have configured their products means either a schema
change on live data or a per-customer workaround. A table costs
a day; the retrofit costs a month.

## 3. Amendment 2 — Loan restructuring

### What changed

`docs/28_phase4_plan.md` §4 does not include a restructuring
part. Real SACCOs restructure loans. The current plan has no
path for that.

### What to add

A new part, **Part 8a — Loan restructuring**, between the
current Part 8 (provisioning) and Part 9 (statement).

A `loan_restructurings` table:

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `original_loan_id` | `BIGINT FK` | → `loans.id` |
| `new_loan_id` | `BIGINT FK NULL` | Set on execution |
| `reason_code` | `VARCHAR(40)` | Grouped reasons |
| `reason_text` | `TEXT` | Free-form detail |
| `restructure_type` | `VARCHAR(30)` | `reschedule` / `refinance` / `top_up` |
| `old_terms` | `JSONB` | Snapshot: principal, rate, term, schedule |
| `new_terms` | `JSONB` | Proposed |
| `applied_at` | `TIMESTAMPTZ` | |
| `applied_by` | `BIGINT FK` | → `users.id` |
| `approved_at` / `approved_by` | `TIMESTAMPTZ` / `BIGINT FK` | |
| `executed_at` | `TIMESTAMPTZ` | When the new loan was created |
| `status` | `VARCHAR(20)` | `applied` / `approved` / `executed` / `rejected` |

RLS: strict. A new permission `loans.restructure` is held by
`tenant_admin` and `manager`.

### Workflow

1. **Apply.** A loan officer files a restructuring. The
   application snapshots the current loan's terms and proposes
   new ones. Reason code and text are required.
2. **Approve.** A manager approves or rejects.
3. **Execute.** The service:
   - Closes the original loan using the write-off path if the
     outstanding principal is above a threshold, or the normal
     close path if below (the SACCO's by-laws decide).
   - Creates the new loan from the new terms.
   - Links `new_loan_id` on the restructuring row.
   - Resets the IFRS 9 stage on the new loan to stage 1.

### What it enables

- A reason-coded report of why loans are restructured.
- Restructured loans tracked separately for provisioning (a
  restructured loan that goes into arrears again is higher
  risk).
- No data loss: the original loan remains on the books with its
  full history.

### Where it lands

Part 8a. It depends on the loan lifecycle (Part 4), the
repayment service (Part 5), and the write-off path (Part 8).

## 4. Amendment 3 — Bank integration extends Phase 5

### What changed

`docs/21_development_phases.md` Phase 5 is "Accounting + reports
+ partitioning," estimated 2 weeks. Bank account management,
statement import, and reconciliation are in-scope. That is a
material addition.

### What to add

Phase 5 is extended from 2 weeks to 3. The phase now covers:

| Part | Deliverable |
|---|---|
| 5.1 | Full accounting service layer (as before) |
| 5.2 | `bank_accounts` service and UI (list, create, edit, deactivate) |
| 5.3 | `bank_statement_imports`, `bank_statement_lines` tables |
| 5.4 | CSV upload, mapping wizard, duplicate detection |
| 5.5 | Bank reconciliation UI and matching algorithm |
| 5.6 | Consolidated cash position dashboard |
| 5.7 | Reports, exports, and partitioning (as before) |

The existing Phase 5 exit criteria are unchanged. Two are added:

- A SACCO accountant can import a bank statement, reconcile it,
  and export a reconciliation report.
- The consolidated cash position on the dashboard sums cash
  box, MoMo float, and all bank accounts, and agrees with the
  balance sheet's cash line.

### Why the extension

Bank integration is not a nice-to-have for the target market. A
SACCO with 5,000 members and 3 bank accounts cannot close its
books without it. Shipping Phase 5 without bank integration
produces an accounting module that SACCOs outgrow in their first
audit.

### Phasing within Phase 5

The three schema additions from §5 land **before** Phase 4
Part 1. The Phase 5 work itself is the service layer, the import
pipeline, and the UI.

## 5. Pre-Phase-4 schema additions

**Status: applied.** The three schema-addition migrations below
landed before Phase 4 Part 1. A fourth migration — the
`tenant_domains` RLS removal in §5.4 — was added during the
pre-condition pass on 2026-10-17. Migration head is
`0028_tenant_domains_no_rls`.

### 5.1 `0025_tenant_columns`

Adds to `tenants`:

| Column | Type | Default |
|---|---|---|
| `country_code` | `VARCHAR(2) NOT NULL` | `'UG'` |
| `entity_type` | `VARCHAR(20) NOT NULL` | `'sacco'` |
| `parent_tenant_id` | `BIGINT NULL FK → tenants.id` | — |

Plus a `CHECK (entity_type IN ('sacco', 'group', 'union',
'platform'))`, two indexes (`country_code`,
`parent_tenant_id`).

Nothing in the codebase reads these columns. They exist so that:

- A future union/hierarchy feature (v1.5) does not require a
  migration on `tenants` with active tenants.
- A future multi-country deployment (v2) can branch on
  `country_code` without a schema change.
- Regulator-reporting templates can be filtered by country.

Adding three columns today is two hours. Adding them in two
years is a data migration, an RLS review, and a coordinated
release.

### 5.2 `0026_bank_accounts`

Creates `bank_accounts`. Schema only. No service, no route, no
UI. Phase 5 fills in the behaviour.

This is the "phase the schema" approach: a SACCO can record its
bank accounts as soon as the table exists, and the reconciliation
feature arrives when the GL is ready.

### 5.3 `0027_backfill_bank_gl`

Adds `1050 Bank - In Transit` and `5051 Bank Charges` to
`DEFAULT_GL_ACCOUNTS`. Backfills existing tenants using the
disable-RLS-then-insert pattern from `0021_cash_gl_accounts`.

**Numbering note.** The bank-integration research proposed `5050
Bank Charges`. `5050` is taken by `5050 Cash Short` from Phase 3.
The new account is `5051`. ADR-0039 records why.

After this migration, `DEFAULT_GL_ACCOUNTS` grows from 21
entries to 23.

### 5.4 `0028_tenant_domains_no_rls`

Not in the original amendment plan. Added during the
pre-condition pass on 2026-10-17. Disables RLS on
`tenant_domains`. The resolver reads this table *before any
tenant context exists*, so the policy could only be satisfied
by a platform-admin escape clause. The table's real invariant is
global uniqueness of `domain` — a cross-tenant constraint RLS
cannot express. Same diagnosis as `audit_log` in migration
`0024`. See ADR-0040 and `docs/28_phase4_plan.md` §15.4.

## 6. Integration interfaces

Before Phase 4 Part 1, three abstract base classes are added
under `app/integrations/`:

- `app/integrations/mobile_money/base.py` — `MobileMoneyProvider`
- `app/integrations/id_verification/base.py` — `IDVerifier`
- `app/integrations/bank_statements/base.py` — `BankStatementImporter`

Each is an ABC with method signatures, no implementations. No
registry, no loader, no configuration. The interfaces are the
deliverable.

The purpose is not to build a plugin system. It is to force
clean boundaries now, before Phase 7 adds a mobile-money
integration and Phase 5 adds a statement importer. When the
second implementation of either interface appears (Airtel
alongside MTN, or a second bank's CSV format alongside the
first), the boundary is already there.

The interfaces are documented in ADR-0039.

## 7. Impact on the phase plan

| Phase | Before | After |
|---|---|---|
| Phase 4 | 3–4 weeks | 3–4 weeks (Part 8a adds a few days; Part 1's fee table adds a few hours) |
| Phase 5 | 2 weeks | 3 weeks |
| Phase 11 | — | — |
| v1.1+ | — | — |

Total roadmap shifts by one week. Phase 4's duration is
unchanged; the restructuring part replaces a comparable amount
of contingency that was not on the critical path.

## 8. Commit sequence

| # | Commit | Content | Status |
|---|---|---|---|
| 1 | Plan documents | This file; amendments to `21_development_phases.md` and `28_phase4_plan.md` | Done |
| 2 | ADRs 0038, 0039 | Tenant hierarchy and multi-country; bank accounts and integration interfaces | Done |
| 3 | `0025_tenant_columns` | Schema, model, docs, no backfill | Done |
| 4 | `0026_bank_accounts` | Table, RLS, no service | Done |
| 5 | `0027_backfill_bank_gl` | Two new GL codes, backfill | Done |
| 6 | Integration interfaces | Three ABCs | Done |
| 6a | `0028_tenant_domains_no_rls` | See §5.4 | Done |
| 7 | Phase 4 Part 1 begins | Migration `0029_loan_products` | Next |

Each commit leaves the test suite green. Commits 3–6 are
schema-only or interface-only; no existing behaviour changes.

## 9. Migration renumbering

Phase 4's migrations shift because `0028_tenant_domains_no_rls`
is the current head. `0025`–`0027` are claimed by the
pre-Phase-4 schema additions (§5.1–§5.3); `0028` by the
`tenant_domains` RLS removal (§5.4).

| Plan §10 (old) | Revised |
|---|---|
| `0024_loans` | `0029_loan_products` |
| `0025_loan_applications` | `0030_loan_applications` |
| `0026_loans` | `0031_loans` |
| — | `0032_loan_restructurings` (new) |
| `0027_loan_provisions` | `0033_loan_provisions` |
| `0028_backfill_loan_gl` | `0034_backfill_loan_gl` |

ADRs 0031 through 0037 reference the old numbers in their
"Implementation snapshot" sections. Those references are
corrected when each ADR is accepted (Commit 2 and later).

## 10. What is not in scope

The forward-looking research also names features deferred to
later phases. None of them are in scope here:

- Union/hierarchy feature (only the schema is added)
- Multi-country deployment (only the column is added)
- Plugin loader (only interfaces are added)
- Fixed deposits, standing orders, SMS campaigns — later phases
- Predictive analytics, cash flow forecasting — v1.5
- Offline-first PWA, native mobile — v1.1, v1.2
- Regulatory templates — Phase 9
- Multi-region routing — v2

Each has a phase or version. This document does not move them.

## 11. References

- `docs/28_phase4_plan.md` — the Phase 4 plan this amends
- `docs/21_development_phases.md` — the roadmap this amends
- `docs/27_lender_edition_note.md` — the fees rationale
- `docs/phase3_state.md` — the state Phase 4 starts from
- `docs/06_data_model.md` — the schema reference
- ADR-0002, ADR-0028 — the tenancy and GL conventions this
  document follows
- ADRs 0031–0037 — Phase 4 decisions
- ADR-0038 (to be written) — tenant hierarchy and multi-country
- ADR-0039 (to be written) — bank accounts and integration
  interfaces