# Phase 3 Plan — Savings + Shares + Teller Cash

Working plan for Phase 3 of SACCO MIS. Companion to
`docs/21_development_phases.md` (the full roadmap) and
`docs/24_phase2_closure.md` (the phase that precedes this one).

**Status:** Complete.
**Duration (planned):** 3 weeks.
**Migrations applied:** `0016_branch_columns`, `0017_gl_core`,
`0018_savings`, `0019_shares`, `0020_cash`,
`0021_cash_gl_accounts`, `0022_cash_variance_check`,
`0023_dividends`, `0024_audit_log_no_rls`.
**Test suite at plan start:** 510 passed.
**Test suite at Phase 3 close:** 983 passed.

---

## 1. Mission

Phase 3 adds money. Where Phase 2 established *who* the members
are, Phase 3 establishes *what they hold with the SACCO*: savings
balances, share ownership, and the cash that moves through a
teller's drawer.

Three modules — savings, shares, cash — that share a common
concern: every money movement must post to the general ledger and
be reconcilable. Phase 3 is therefore the first phase that must
reason about accounting correctness, even though the full GL
service layer arrives in Phase 5.

Phase 3 is the **first operational UI**. At its close, a teller
can take a deposit, a manager can approve a withdrawal, a member
can buy shares, and a cash session can be reconciled. A SACCO that
only saved and shared — no lending — could run on the platform.

---

## 2. Exit criteria

From `docs/21_development_phases.md`:

1. **Interest accrual exact to the cent across month boundaries.**
2. **Concurrent deposits safe (row locks).**
3. **Trial balance balances after every test.**
4. **Cash session closes with zero variance on the happy path.**

All four criteria are verified as of Part 7 close. Each has a
named test:

| # | Criterion | Verified by |
|---|---|---|
| 1 | Interest accrual exact to the cent | `tests/integration/test_interest_posting.py::test_interest_accrual_exact_to_the_cent` |
| 2 | Concurrent deposits safe (row locks) | `tests/integration/test_savings_transactions.py::test_concurrent_deposits_do_not_lose_writes` |
| 3 | Trial balance balances after every test | `tests/integration/test_trial_balance.py::test_balanced_after_every_operation` |
| 4 | Cash session closes with zero variance | `tests/integration/test_cash_session.py::test_session_closes_with_zero_variance` |

---

## 3. Decisions settled

Six decisions were resolved before their respective parts began.
Each produced an ADR.

| # | Decision | ADR | Status |
|---|---|---|---|
| 1 | **Interest accrual algorithm** — flat, average daily balance, or tiered? Posting cadence? First partial month? | ADR-0024 | Implemented |
| 2 | **Maker-checker** — which transaction types and amounts require a second actor? | ADR-0025 | Implemented |
| 3 | **Share minimum** — fail or warn? What is the minimum relative to? | ADR-0026 | Implemented |
| 4 | **Cash session variance** — hard block or recorded event? How does it post? | ADR-0027 | Implemented |
| 5 | **GL posting timing and schema placement** — immediate or nightly? Journal tables in Phase 3 or Phase 5? | ADR-0028 | Implemented |
| 6 | **Dividend declaration and allocation** — how is the total split? Where do per-member allocations live? How is rounding resolved? | ADR-0029 | Implemented |

The six ADRs are on disk at `docs/adr/0024-*.md` through
`0029-*.md`. They are the source of truth for the specific rules
their respective parts implement.

---

## 4. Parts breakdown

Phase 3 is split into ten parts. The split follows the Phase 2
pattern: schema, then services, then routes, then UI, then tests,
then closing sweep.

| # | Part | Status | Deliverable |
|---|---|---|---|
| 1 | Schema + GL core | ✅ Complete | Migrations `0017_gl_core`, `0018_savings`; `journal_entries`, `journal_lines`, `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions`; the four accounting services; the trial-balance viewer |
| 2 | Savings products + accounts | ✅ Complete | Product CRUD; account open/close; list and detail views |
| 3 | Savings transactions | ✅ Complete | Deposit; withdrawal with two-step maker-checker; `SELECT ... FOR UPDATE` concurrency; GL posting inline; HTTP routes and templates |
| 4 | Interest accrual | ✅ Complete | `interest_service`; daily accrual, monthly post, `settle_and_close`. Celery Beat deferred to Phase 7. |
| 5 | Shares | ✅ Complete | Share products; purchase, transfer, redemption; minimum enforcement |
| 6a | Dividends — declaration and allocation | ✅ Complete | `dividend_service` with largest-remainder allocation; `DividendDeclaration`, `DividendAllocation` models; migration `0023_dividends`; three routes; ADR-0029 |
| 6b | Share certificates | ✅ Complete | `certificate_service` gated on ADR-0026 §D12; print-CSS certificate page; one route; ADR-0030 |
| 7 | Teller cash | ✅ Complete | Cash session open/close; movements; denomination counts; variance handling |
| 8 | GL viewer + trial balance | ✅ Complete | Trial balance service and viewer; journal coverage test |
| 9 | Passbook + statements | ✅ Complete | Print-CSS savings passbook; share statement; share certificate |
| 10 | Closing sweep | ✅ Complete | Coverage; docs; deprecation scan; Phase 3 closure doc |

Parts 3–7 each add money movements. Each calls `GLService.post()`
in the same transaction as the member-visible change. There is no
separate "wire the GL posting" part — the posting is inline.

---

## 5. Schema

### 5.1 Tables

Thirteen new tables, all tenant-scoped with strict RLS.

**Already created (Part 1):**

| Table | Migration | Purpose |
|---|---|---|
| `journal_entries` | `0017_gl_core` | Balanced set of journal lines |
| `journal_lines` | `0017_gl_core` | One per account affected |
| `savings_products` | `0018_savings` | Product definitions |
| `savings_product_rates` | `0018_savings` | Rate history per product |
| `savings_accounts` | `0018_savings` | One per member per product |
| `savings_transactions` | `0018_savings` | Every deposit, withdrawal, interest, fee, adjustment |

**Created in Parts 5, 6a, 7:**

| Table | Migration | Purpose |
|---|---|---|
| `share_products` | `0019_shares` | Share product definitions |
| `share_accounts` | `0019_shares` | One per member |
| `share_transactions` | `0019_shares` | Every purchase, transfer, redemption |
| `cash_sessions` | `0020_cash` | One per teller per day |
| `cash_movements` | `0020_cash` | Individual ins and outs |
| `dividend_declarations` | `0023_dividends` | A board's dividend resolution |
| `dividend_allocations` | `0023_dividends` | Per-member entitlements, with basis and amount |

Thirteen new tables total, all tenant-scoped with strict RLS.

Two support migrations accompanied the above:
- `0021_cash_gl_accounts` seeds `4030 Cash Over` and
  `5050 Cash Short` for tenants created before Phase 3.
- `0022_cash_variance_check` relaxes the variance-reason CHECK on
  `cash_sessions` to allow zero-variance closes without a reason.

### 5.2 Column conventions

Unchanged from Phases 0–2. `NUMERIC(18, 2)` for money, `TIMESTAMPTZ`
for timestamps, `VARCHAR(N)` + `CHECK` for enums.

### 5.3 RLS

Every new table gets the standard strict policy (ADR-0018). None is
permissive. All are in `TENANT_TABLES` in `app/conftest.py`.

### 5.4 Audit

Every new table is in `AUDITED_TABLES`. No new `SKIP_FIELDS` — the
money tables do not carry PII.

---

## 6. Module structure

Three new modules, following the layout in
`docs/18_blueprint_conventions.md` §2 and the Phase 2 exemplar:

```

app/tenants/savings/
├── __init__.py
├── blueprint.py
├── routes.py
├── forms.py
├── permissions.py
├── models.py               # SavingsProduct, SavingsProductRate,
│                           # SavingsAccount, SavingsTransaction
├── README.md
├── services/
│   ├── __init__.py
│   ├── product_service.py
│   ├── account_service.py
│   ├── transaction_service.py
│   ├── interest_service.py
│   └── maker_checker_service.py
├── templates/savings/
└── tests/

app/tenants/shares/
├── (same shape)
├── services/
│   ├── product_service.py
│   ├── account_service.py
│   ├── transaction_service.py
│   ├── dividend_service.py     # Part 6a — declare_and_allocate()
│   └── certificate_service.py  # Part 6b — 0-byte placeholder
└── templates/shares/dividends/
    ├── list.html               # Part 6a
    ├── new.html                # Part 6a
    └── detail.html             # Part 6a

app/tenants/cash/
├── (same shape)

```

The `app/tenants/accounting/` module was extended in Part 1:

```

app/tenants/accounting/
├── models.py               # GLAccount, JournalEntry, JournalLine
├── permissions.py          # accounting.read, accounting.post
├── routes.py               # trial balance viewer
├── services/
│   ├── gl_service.py       # post(), reverse()
│   └── trial_balance_service.py
└── templates/accounting/
    └── trial_balance.html

```

---

## 7. Services

| Service | Module | Status | Responsibility |
|---|---|---|---|
| `savings.product_service` | Savings | Part 2 | CRUD for products |
| `savings.account_service` | Savings | Part 2 | Open, close, list accounts |
| `savings.transaction_service` | Savings | Part 3 | Deposit, withdraw; concurrency-safe |
| `savings.interest_service` | Savings | Part 4 | Accrual engine; posting |
| `savings.maker_checker_service` | Savings | Part 3 | Threshold check; approver verification |
| `shares.product_service` | Shares | Part 5 | CRUD for products |
| `shares.account_service` | Shares | Part 5 | Open, list share accounts |
| `shares.transaction_service` | Shares | Part 5 | Purchase, transfer, redemption |
| `shares.dividend_service` | Shares | ✅ Part 6a | Declare, allocate (largest-remainder), post the aggregate GL entry |
| `shares.certificate_service` | Shares | ✅ Part 6b | Printable share certificate context, gated on ADR-0026 §D12 |
| `cash.session_service` | Cash | Part 7 | Open, close, reconcile |
| `cash.movement_service` | Cash | Part 7 | Record ins and outs |
| `accounting.gl_service` | Accounting | ✅ Part 1 | Post balanced journal; reverse |
| `accounting.trial_balance_service` | Accounting | ✅ Part 1 | Compute trial balance |

---

## 8. Routes

Prefix conventions:

- `/savings/` — list, detail, new account, deposit, withdraw, passbook.
- `/shares/` — list, detail, purchase, redeem, certificate.
- `/cash/` — session list, open, close, movement.
- `/accounting/` — trial balance (delivered in Part 1).

Planned route count: ~40 across the three modules.

---

## 9. Permissions

New permissions Phase 3 will declare:

| Permission | Roles | Status |
|---|---|---|
| `accounting.read` | `tenant_admin`, `manager`, `accountant`, `auditor`, `platform_admin` | ✅ Part 1 |
| `accounting.post` | `accountant` | reserved for Phase 5 |
| `savings.read` | `tenant_admin`, `manager`, `teller`, `accountant`, `auditor` | Part 2 |
| `savings.transact` | `tenant_admin`, `manager`, `teller` | Part 2 |
| `savings.approve` | `tenant_admin`, `manager` | Part 3 |
| `savings.product.manage` | `tenant_admin`, `manager` | Part 2 |
| `shares.read` | `tenant_admin`, `manager`, `accountant`, `auditor` | Part 5 |
| `shares.transact` | `tenant_admin`, `manager` | Part 5 |
| `shares.dividend.declare` | `tenant_admin` | ✅ Part 6a |
| `shares.dividend.read` | `tenant_admin`, `manager`, `accountant`, `auditor` | ✅ Part 6a |
| `cash.session.open` | `teller`, `manager` | Part 7 |
| `cash.session.close` | `teller`, `manager` | Part 7 |
| `cash.variance.override` | `tenant_admin`, `manager` | Part 7 |
| `transactions.approve` | `tenant_admin`, `manager` | Part 3 (ADR-0025) |

The exact role mapping is provisional and will be finalised when
each part lands.

---

## 10. Migrations

| Revision | Contents | Status |
|---|---|---|
| `0016_branch_columns` | `branches.address`, `branches.phone` — a Phase 2 fix that landed during Phase 3 | ✅ Applied |
| `0017_gl_core` | `journal_entries`, `journal_lines` | ✅ Applied |
| `0018_savings` | `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions`; seeds four default products for every existing tenant | ✅ Applied |
| `0019_shares` | `share_products`, `share_accounts`, `share_transactions` | ✅ Applied |
| `0020_cash` | `cash_sessions`, `cash_movements` | ✅ Applied |
| `0021_cash_gl_accounts` | Backfill `4030 Cash Over`, `5050 Cash Short` for pre-existing tenants | ✅ Applied |
| `0022_cash_variance_check` | Relax the variance-reason CHECK on `cash_sessions` | ✅ Applied |
| `0023_dividends` | `dividend_declarations`, `dividend_allocations` with strict RLS | ✅ Applied |
| `0024_audit_log_no_rls` | Drop RLS on `audit_log`; the hash chain is global, not per-tenant | ✅ Applied |

The original plan had three migrations (`0016_savings`,
`0017_shares`, `0018_cash`). Phase 3 added:
- `0016_branch_columns` — a Phase 2 fix that claimed the number
  before `0016_gl_core` was written. The GL migration was
  renumbered to `0017_gl_core`.
- `0017_gl_core` — the journal tables, per ADR-0028's decision to
  move the schema from Phase 5 into Phase 3.
- `0021_cash_gl_accounts` — the over/short accounts that ADR-0027
  relies on.

Before authoring any migration, run `flask db heads` and use the
printed revision as `down_revision`.

---

## 11. Tests

### 11.1 Unit tests (pure)

- Interest calculation — flat, average balance, tiered; rounding
  rules; month boundaries; leap years; partial first months
  (Part 4).
- Maker-checker thresholds — decision table (Part 3).
- Share minimum arithmetic — with and without transfers (Part 5).
- Variance calculation (Part 7).
- Journal entry balance assertion (Part 1 — `test_gl_posting.py`,
  ~35 cases).

### 11.2 Service tests (DB, no HTTP)

- Deposit and withdraw on a live account; balance integrity
  (Part 3).
- Concurrency: two deposits in parallel do not lose a write
  (Part 3).
- Interest accrual over a simulated month (Part 4).
- Share purchase, transfer, redemption; minimum enforcement
  (Part 5).
- Cash session open, movements, close; variance (Part 7).
- GL posting: every savings transaction produces a balanced entry
  (Part 3).
- Trial balance balances after every operation (Part 1 —
  `test_trial_balance.py`).

### 11.3 HTTP tests

- List, detail, and form rendering for each module.
- Permission gating for each route.
- RLS isolation: Tenant A cannot see Tenant B's accounts or
  transactions.

### 11.4 The exit criterion tests

- `test_interest_accrual_exact_to_the_cent` — runs a synthetic
  month with a known principal and asserts the accrued interest
  to two decimal places.
- `test_concurrent_deposits_safe` — spawns two sessions and
  asserts no lost update.
- `test_trial_balance_balances_after_every_operation` — a
  parameterised test that runs every money movement and asserts
  the trial balance nets to zero. Delivered in Part 1 as
  `test_balanced_after_every_operation`.
- `test_cash_session_closes_with_zero_variance` — a happy-path
  session with denomination counts that match.

### 11.5 Target

Phase 3 is larger than Phase 2. Target: **150–200 new tests**,
bringing the suite from 510 to roughly **660–710**. Runtime
target: under three minutes.

At Phase 3 close the suite is at **983** — 473 new tests since
the plan began, well above the 150–200 target. The final figure
includes 57 tests added after formal closure, following a
browser walkthrough: `test_ui_smoke.py` (5) and
`test_role_smoke.py` (52). The walkthrough surfaced four UI
defects the earlier suite could not see, which is why the
post-close additions exist.

---

## 12. Explicit non-goals

Phase 3 does **not**:

- Create loans. That is Phase 4.
- Add manual journal entries. Phase 5.
- Produce financial statements (P&L, balance sheet). Phase 5.
- Reconcile a bank account. Phase 5.
- Add regulatory returns. Phase 9.
- Partition the high-volume tables. Phase 5.
- Send SMS or email notifications on transactions. Phase 7.
- Add a member self-service passbook view (the member portal).
  Phase 8.

The Phase 3 passbook is a staff-facing view, printed by a teller
or manager.

---

## 13. Deliverables mapped to exit criteria

| Exit criterion | Delivered by |
|---|---|
| Interest accrual exact to the cent across month boundaries | Part 4 — `interest_service`, with unit tests over simulated months |
| Concurrent deposits safe (row locks) | Part 3 — `transaction_service`, with a dedicated concurrency test |
| Trial balance balances after every test | Part 1 — `gl_service`, `trial_balance_service`; every money movement posts balanced entries |
| Cash session closes with zero variance on the happy path | Part 7 — `cash.session_service`, with a happy-path test |

---

## 14. Docs to update on completion

| File | Change |
|---|---|
| `docs/06_data_model.md` | Savings, shares, cash, GL — done in Phase 3 docs sweep |
| `docs/20_repository_structure.md` | Module tree and migration list — done |
| `docs/22_expanded_repository_tree.md` | Module files, migration list, ADR list — done |
| `docs/23_handoff.md` | Rolled to Phase 4; head `0024_audit_log_no_rls`; 983 tests |
| `docs/21_development_phases.md` | Phase 3 marked Complete |
| `docs/24_phase3_closure.md` | Delivered — mirrors `24_phase2_closure.md` |
| `CHANGELOG.md` | `[Unreleased]` tracks progress; `## [v0.13.0-phase3]` at close |
| `docs/adr/` | ADRs 0024–0028 — statuses updated on close |
| `docs/04_functional_spec_sacco.md` | Sections 13 (Savings and shares) and 14 (Teller cash) |
| `app/tenants/savings/README.md` | Done — Part 2 |
| `app/tenants/shares/README.md` | Done — Part 5 |
| `app/tenants/cash/README.md` | Done — Part 7 |

---

## 15. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Interest calculation has off-by-one errors on month boundaries | High | Dedicated unit tests with hand-computed expected values; test the first partial month and the leap year explicitly |
| Concurrency bugs in deposit and withdrawal | Medium | Row-level `SELECT ... FOR UPDATE` on the account row before computing the new balance; concurrency test with two sessions |
| GL posting missing a code path | Medium | Every money movement test asserts a balanced journal; a journal coverage test iterates every money table |
| Maker-checker thresholds ambiguous | Medium | ADR-0025 written and reviewed before Part 3 |
| Share minimum breaks an existing redemption flow | Low | ADR-0026 written before Part 5 |
| Cash variance handling unclear at the GL level | Medium | ADR-0027 written before Part 7 |
| Trial balance criterion can only be checked if GL tables exist by end of Phase 3 | — | Resolved: journal tables in Part 1 (ADR-0028) |
| Phase 3 is three modules; coordination overhead | Medium | Each module is independent; Parts 5–7 can proceed in parallel once Part 1 is done |
| Migration/model column drift | Medium | Schema-drift test or CI autogenerate check — Part 10 (see `docs/18_blueprint_conventions.md` §26) |

---

## 16. Recommended sequence

1. **Decisions and docs first** — ADRs 0024–0028. ✅ Done.
2. **Part 1 — Schema + GL core** — migrations `0016`, `0017`,
   `0018`. ✅ Done.
3. **Part 2 — Savings products + accounts** — ✅ Done.
4. **Part 3 — Savings transactions** — ✅ Done.
5. **Part 4 — Interest accrual** — ✅ Done (Celery Beat deferred to Phase 7).
6. **Part 5 — Shares** — ✅ Done.
7. **Part 6a — Dividends (declaration + allocation)** — ✅ Done.
8. **Part 6b — Share certificates** — ✅ Done.
9. **Part 7 — Teller cash** — ✅ Done.
10. **Part 8 — GL viewer + trial balance** — ✅ Done.
11. **Part 9 — Passbook + statements** — ✅ Done.
12. **Part 10 — Closing sweep** — ✅ Done.

The whole phase is three weeks of focused work. All ten parts
(1–5, 6a, 6b, 7, 8, 9, 10) are complete.

---

## 17. References

- `docs/21_development_phases.md` — phase-by-phase roadmap
- `docs/23_handoff.md` — current state and next task
- `docs/24_phase2_closure.md` — Phase 2 wrap-up
- `docs/phase3_state.md` — Phase 3 resume point
- `docs/06_data_model.md` — schema reference
- `docs/18_blueprint_conventions.md` — module layout rules
- `docs/07_multi_tenancy.md` — RLS mechanics
- `docs/08_security.md` — security design
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0012 — `SET LOCAL app.current_tenant` via interpolated integer
- ADR-0018 — platform admin RLS context
- ADR-0020 through ADR-0023 — Phase 2 decisions
- ADR-0024 — savings interest accrual
- ADR-0025 — maker-checker thresholds and approval flow
- ADR-0026 — share minimum enforcement
- ADR-0027 — cash session variance handling
- ADR-0028 — GL posting timing and schema placement
- ADR-0029 — dividend declaration and allocation
- ADR-0030 — share certificate format and issuance
- `docs/25_phase2_plan.md` — the pattern this document follows
