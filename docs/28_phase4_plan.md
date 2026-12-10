# Phase 4 Plan — Loans

Working plan for Phase 4 of SACCO MIS. Companion to
`docs/21_development_phases.md` (the full roadmap) and
`docs/24_phase3_closure.md` (the phase that precedes this one).

**Status:** Parts 1–5 complete. Part 6 next.
**Duration (planned):** 3–4 weeks. Parts 1–3 landed in two days.
**Migration head:** `0034_loans_hardening`.
**Test suite:** 1249 passed, 1 skipped.
**ADRs:** 0031–0040 (ten), accepted.
**Amended by:** `docs/29_phase4_scope_amendments.md` (Part 1
adds `loan_product_fees`; new Part 8a `loan_restructurings`;
migration numbers shift). ADR-0040 was added during the
pre-condition pass (2026-10-17, `tenant_domains` RLS removal).

---

## 1. Mission

Phase 4 adds lending. Where Phase 3 established *what members
hold*, Phase 4 establishes *what members owe*: loan contracts,
repayment schedules, interest on outstanding balances, arrears,
penalties, and loan loss provisioning.

A SACCO that saved, shared, and lent — the standard trio — can
run on the platform at Phase 4 close. A member can apply for a
loan, a credit officer can review it, a manager can approve it,
and the loan can be disbursed, repaid, and closed through its
full lifecycle.

Loans are the first artefact with a **schedule**: a repayment is
not a single event but a series over time, each posting its own
journal entry. Interest accrues on a balance that changes as
repayments land. Arrears and penalties add state to a loan that
no Phase 3 artefact has.

## 2. Exit criteria

Four criteria, each verified by a named test. As of Part 5 close:

All four criteria are now verified by passing tests. Part 4
closed Criteria 1, 3, and the "closed loan refuses repayment"
half of Criterion 4. Part 5 closed Criterion 2 (allocation is
deterministic).

| # | Criterion | Verified by | Status |
|---|---|---|---|
| 1 | Amortization schedule closes to zero across the full term | `test_schedule_closes_to_zero` | Done (Part 4) |
| 2 | Repayment allocation is deterministic (penalty → interest → principal) | `test_allocation_order_at_boundary` | Done (Part 5) |
| 3 | Trial balance balances after every loan operation | `test_balanced_after_every_loan_operation` | Partial (Parts 4–5 done) |
| 4 | Loan status transitions are enforced | `test_approved_to_rejected_is_refused` and `test_closed_loan_refuses_repayment` | Done |

Criterion 1 is the schedule-generation invariant: the sum of
principal components over all installments equals the disbursed
amount exactly, and the final installment's closing balance is
exactly zero. This is the same class of invariant as ADR-0029's
largest-remainder allocation — a fractional cent must land
somewhere deterministic, never vanish.

Criterion 3 is Phase 3's criterion extended to loans: every money
movement posts a balanced journal entry inline.

Criterion 4 is the state-machine discipline. It is what separates
"a loan was written off" from "a loan was written off and then
someone repaid it by accident."

## 3. Decisions to settle

Seven ADRs, all written and accepted before Part 1 began. The
Phase 3 experience: every part ran smoother when its decision
was already on paper.

| # | Decision | ADR |
|---|---|---|
| 1 | **Interest method** — flat, declining balance, or reducing balance? Rate stated monthly or annually? Rest period? | ADR-0031 |
| 2 | **Approval workflow** — single-step, or tiered by amount? Which permission gates each tier? Committee involvement? | ADR-0032 |
| 3 | **Repayment allocation order** — penalty → interest → principal, or a different order? Handling at boundaries. | ADR-0033 |
| 4 | **Arrears and penalties** — how is arrears measured? When does a penalty accrue? Flat fee or percentage? | ADR-0034 |
| 5 | **Loan loss provisioning** — aging buckets and rates. UMRA-typical: 1–30 (1%), 31–90 (5%), 91–180 (25%), 180+ (50% / 100%). | ADR-0035 |
| 6 | **Loan status workflow** — the state machine. Which states, which transitions, which are reversible. | ADR-0036 |
| 7 | **GL posting map** — which codes move on disbursement, interest accrual, repayment, penalty, write-off, provision. | ADR-0037 |

Each ADR is a standalone document under `docs/adr/`. The seven
are the source of truth for the parts that follow. ADRs 0038–0040
covered the pre-condition decisions: tenant hierarchy, bank
accounts, and RLS-only-applies-to-tenant-data.

### 3.1 A note on Ugandan SACCO practice

The default decisions should reflect real Ugandan SACCOs:

- **Interest method.** Declining balance with a monthly rest is
  the modern norm. Flat interest is still common in smaller
  SACCOs and in member-facing marketing ("3% per month on the
  original balance"). The ADR supports both, with declining
  balance as the default.
- **Rates are stated monthly** in Uganda ("2% per month").
  Converted to annual for storage and reporting.
- **Loans are capped against savings.** A common by-law: "loan
  shall not exceed 3× the member's savings balance". This is a
  product parameter (`max_savings_multiple`), not a hard rule.
- **Guarantors.** Most SACCOs require 2–3 guarantors for any
  loan above a small amount. Guarantors pledge their savings as
  collateral. This is a distinct feature — see Part 2a.
- **Approval.** Small loans (under ~500k UGX) are approved by
  the loan officer or manager. Larger loans go to a loan
  committee. ADR-0032 names the thresholds and the permissions.
- **Penalties.** Usually a fixed fee per day of arrears, or a
  percentage of the overdue amount per month. Flat daily is
  simpler and more common.
- **Aging buckets.** UMRA classifies loans past 30, 90, 180,
  and 365 days. The rates per bucket vary; a typical pattern is
  1%, 5%, 25%, 50%, 100%.

## 4. Parts breakdown

Eleven parts. Parts 4–8 each add money movements and must post a
balanced journal entry inline.

| # | Part | Deliverable |
|---|---|---|
| 1 | Schema + loan products | Migration `0029_loan_products` (done) and `0030_backfill_loan_gl` (done); `loan_products`, `loan_product_rates`, `loan_product_fees`. GL chart extension for allowance, credit, and recovery accounts. |
| 2 | Loan applications | Migration `0031_loan_applications` (done); `loan_applications` table. Application form, list, detail. Status: `draft`, `submitted`, `under_review`, `approved`, `rejected`, `withdrawn`, `disbursed`. |
| 2a | Guarantors | Same migration as Part 2 (`0031_loan_applications`, done); `loan_guarantors` table. Add/remove guarantors on a submitted application. |
| 3 | Approval workflow | Migration `0032_loan_approval_threshold` (done; adds `approval_threshold` to `loan_products` per ADR-0032 §D1). Review, approve, reject routes. Tiered by amount (ADR-0032). |
| 4 | Loan accounts + disbursement | Migrations `0033_loans` (done) and `0034_loans_hardening` (done); `loans`, `loan_schedule`, `loan_transactions` tables. Schedule generation. Disburse — DR `1100` / CR `1000`. |
| 5 | Repayment posting | No new migration (uses `0033_loans` tables). Repayment records, allocation (ADR-0033), journal entries. Done (Part 5). |
| 6 | Interest accrual on outstanding balances | No new migration. Daily accrual; monthly post. CLI: `flask loans accrue`, `flask loans post-interest`. |
| 7 | Arrears + penalties | No new migration. Aging computation. Penalty accrual (ADR-0034). CLI: `flask loans penalise`. |
| 8 | Loan loss provisioning | Migration `0036_loan_provisions`; `loan_provisions` table. Bucket assignment, provision posting, reversal on recovery (ADR-0035). CLI: `flask loans provision`. |
| 8a | Loan restructuring | Migration `0035_loan_restructurings`; `loan_restructurings` table. Apply, approve, execute workflow. Close the original loan and create the new one. Permission `loans.restructure` on `tenant_admin` and `manager`. |
| 9 | Statement + passbook | No new migration. Print-CSS loan statement (same pattern as Phase 3 Part 9). |
| 10 | Closing sweep | Coverage, docs, `docs/24_phase4_closure.md`, `docs/phase4_state.md`. |

Part 2a is deliberately small and orthogonal — guarantors can be
added without touching the rest of the application flow. If a
SACCO's by-laws don't require them, the part can be skipped.

**Note on Part 8 vs Part 8a.** The plan numbers them 8 and 8a
because the ADRs and their tables were allocated in that order,
but execution order is **8 before 8a**: restructuring closes an
existing loan via the write-off path, so the write-off code must
exist first. §14 sequences them correctly.

## 5. Schema

Ten new tables, all tenant-scoped with strict RLS.

| Table | Migration | Purpose | Status |
|---|---|---|---|
| `loan_products` | `0029_loan_products` | Product definitions | Done (Part 1) |
| `loan_product_rates` | `0029_loan_products` | Rate history per product | Done (Part 1) |
| `loan_product_fees` | `0029_loan_products` | Per-product fee catalogue | Done (Part 1) |
| `loan_applications` | `0031_loan_applications` | Applications and their state | Done (Part 2) |
| `loan_guarantors` | `0031_loan_applications` | Guarantors on an application | Done (Part 2) |
| `loans` | `0033_loans` | The active loan contract | Done (Part 4) |
| `loan_schedule` | `0033_loans` | One row per scheduled installment | Done (Part 4) |
| `loan_transactions` | `0033_loans` | Disbursements, repayments, penalties, write-offs | Done (Part 4) |
| `loan_restructurings` | `0035_loan_restructurings` | Restructuring applications and executions | Pending (Part 8a) |
| `loan_provisions` | `0036_loan_provisions` | Provisions and reversals | Pending (Part 8) |

Migrations `0030_backfill_loan_gl` and
`0032_loan_approval_threshold` are data/schema migrations that
add no tables — they extend the GL chart and `loan_products`
respectively. See §10.

Every new table is added to:

- `TENANT_TABLES` in `app/conftest.py`
- `AUDITED_TABLES` in `app/core/security/audit.py`
- `_WIPE_ORDER` in `app/conftest.py` (in FK-safe order)

### 5.1 Key columns

**`loan_products`:**

| Column | Type | Notes |
|---|---|---|
| `code` | VARCHAR(20) | Unique per tenant |
| `name` | VARCHAR(80) | |
| `interest_method` | VARCHAR(30) | `flat`, `declining_balance` |
| `interest_rate` | NUMERIC(18, 6) | Monthly rate, e.g. `2.000000` for 2%/month |
| `min_amount`, `max_amount` | NUMERIC(18, 2) | |
| `min_term_months`, `max_term_months` | INTEGER | |
| `max_savings_multiple` | NUMERIC(6, 2) | Cap on loan vs savings, e.g. 3.00 |
| `requires_guarantors` | INTEGER | 0, 2, 3 |
| `penalty_rate_per_day` | NUMERIC(18, 6) | Optional |
| `schedule_frequency` | VARCHAR(20) | `daily`, `weekly`, `monthly`, `bullet`; NOT NULL, DEFAULT `'monthly'`; ADR-0031 + §7.4 lender-edition decision (Part 1) |
| `approval_threshold` | NUMERIC(18, 2) | NOT NULL, DEFAULT 500000.00; ADR-0032 §D1 tier boundary (Part 3) |
| `active` | BOOLEAN | |

**`loans`:**

| Column | Type | Notes |
|---|---|---|
| `member_id` | BIGINT | FK |
| `product_id` | BIGINT | FK |
| `application_id` | BIGINT | Nullable; FK if direct |
| `principal` | NUMERIC(18, 2) | Snapshot at disbursement |
| `interest_rate` | NUMERIC(18, 6) | Snapshot from product |
| `interest_method` | VARCHAR(30) | Snapshot |
| `schedule_frequency` | VARCHAR(20) | Snapshot from product; drives the amortisation engine (Part 4) |
| `term_months` | INTEGER | |
| `disbursed_at` | TIMESTAMPTZ | |
| `maturity_date` | DATE | |
| `status` | VARCHAR(20) | `active`, `in_arrears`, `closed`, `written_off` |
| `balance_principal` | NUMERIC(18, 2) | |
| `balance_interest` | NUMERIC(18, 2) | Accrued but unpaid |
| `balance_penalty` | NUMERIC(18, 2) | |
| `balance_credit` | NUMERIC(18, 2) | NOT NULL, DEFAULT 0.00; overpayment liability per ADR-0033 §D5 (Part 4) |

**`loan_schedule`** — one row per installment:

| Column | Type |
|---|---|
| `loan_id` | BIGINT |
| `installment_no` | INTEGER |
| `due_date` | DATE |
| `principal_due` | NUMERIC(18, 2) |
| `interest_due` | NUMERIC(18, 2) |
| `penalty_due` | NUMERIC(18, 2) |
| `principal_paid` | NUMERIC(18, 2) |
| `interest_paid` | NUMERIC(18, 2) |
| `penalty_paid` | NUMERIC(18, 2) |
| `status` | VARCHAR(20) — `pending`, `partial`, `paid`, `overdue` |

**`loan_transactions`** — the ledger of movements:

| Column | Type |
|---|---|
| `loan_id` | BIGINT |
| `kind` | VARCHAR(20) — `disbursement`, `repayment`, `penalty_accrual`, `interest_accrual`, `fee`, `writeoff`, `adjustment` |
| `amount` | NUMERIC(18, 2) |
| `allocated_to_principal` | NUMERIC(18, 2) |
| `allocated_to_interest` | NUMERIC(18, 2) |
| `allocated_to_penalty` | NUMERIC(18, 2) |
| `fee_code` | VARCHAR(20) — nullable; scope amendments §2 (Part 4) |
| `fee_amount` | NUMERIC(18, 2) — nullable; scope amendments §2 (Part 4) |
| `posted_at` | TIMESTAMPTZ |
| `posted_by_user_id` | BIGINT |

## 6. Module structure

One new module:

```text
app/tenants/loans/
├── __init__.py
├── blueprint.py
├── routes.py
├── forms.py
├── permissions.py
├── models.py
├── README.md
├── services/
│   ├── __init__.py
│   ├── product_service.py
│   ├── application_service.py
│   ├── guarantor_service.py
│   ├── approval_service.py
│   ├── loan_service.py
│   ├── schedule_service.py
│   ├── repayment_service.py
│   ├── interest_service.py
│   ├── penalty_service.py
│   ├── provision_service.py
│   └── statement_service.py
└── templates/loans/
    ├── products/
    │   ├── list.html
    │   ├── form.html
    │   └── detail.html
    ├── applications/
    │   ├── list.html
    │   ├── form.html
    │   ├── detail.html
    │   ├── _guarantors.html
    │   ├── review.html
    │   └── reject.html
    ├── loans/
    │   ├── list.html
    │   ├── detail.html
    │   └── schedule.html
    ├── disburse.html
    ├── repay.html
    └── statement.html

```

## 7. Services

| Service | Responsibility | Phase 3 analogue |
|---|---|---|
| product_service | CRUD for products and rate history | savings.product_service |
| application_service | Create, submit, withdraw applications; state machine | new pattern |
| guarantor_service | Add, remove, verify guarantors | new pattern |
| approval_service | Review, approve, reject; tiered (ADR-0032) | savings.maker_checker_service |
| loan_service | Create the contract, disburse, close, write off | savings.account_service |
| schedule_service | Generate the amortization schedule | new pattern |
| repayment_service | Post a repayment, allocate (ADR-0033) | savings.transaction_service |
| interest_service | Accrue interest on outstanding balances | savings.interest_service |
| penalty_service | Compute aging, accrue penalties (ADR-0034) | new pattern |
| provision_service | Assign buckets, post provisions (ADR-0035) | new pattern |
| statement_service | Print-CSS statement context | shares.statement_service |

The analogues matter: savings.interest_service is the template
for loans.interest_service; shares.statement_service is the
template for loans.statement_service. New patterns need
design care; analogues need only care about not breaking.
## 8. Routes

Prefix /loans/:

- Products — list, new, detail, edit (4 routes, done Part 1).

- Applications — list, new, detail, edit, submit, withdraw (6 routes, done Part 2).

- Guarantors — add, remove, accept, decline (4 routes, done Part 2).

- Approval — review, approve, reject (3 routes, done Part 3).

- Loans — list, detail, schedule, disburse, write-off (5 routes, Part 4).

- Repayments — form, post (2 routes, Part 5).

- Statement — /loans/<id>/statement (1 route, Part 9).

- Reports — portfolio (aging), arrears (2 routes, Parts 7–8).

- Restructuring — apply, approve, execute (3 routes, Part 8a).

Shipped through Part 5: 26 routes. Planned total: 30–35.
## 9. Permissions

The _PHASE4_LOANS_PERMISSIONS block in
app/core/security/rbac.py is the seventh permission block,
wired into ROLE_PERMISSIONS via the same walker as the six
Phase 3 blocks. It now holds twelve permissions across six roles.
| Permission | Roles |
|---|---|
| loans.read | tenant_admin, manager, loan_officer, accountant, auditor |
| loans.apply | tenant_admin, manager, loan_officer |
| loans.review | tenant_admin, manager, loan_officer |
| loans.approve | tenant_admin, manager, loan_officer (subject to ADR-0032 §D1 tier, small loans only) |
| loans.approve.large | tenant_admin, manager |
| loans.reject | tenant_admin, manager, loan_officer |
| loans.product.manage | tenant_admin, manager |
| loans.disburse | tenant_admin, manager |
| loans.writeoff | tenant_admin only |
| loans.repay | tenant_admin, manager, loan_officer, teller |
| loans.restructure | tenant_admin, manager |
| loans.provision.run | accountant |

transactions.approve (the maker-checker permission from
ADR-0025) is not reused for loan approval. ADR-0032 §D2
decided the two controls are separate: a loan approval is a
decision to create a contract; a withdrawal approval is a
second-person confirmation in the moment. Different audit
meaning, different roles, different thresholds.

tenant_admin holds loans.apply by the "tenant admin holds
every module permission" convention seen in savings, shares, and
cash. ADR-0032 §D2's table originally listed only loans.approve.large
and loans.reject for tenant_admin; the §D2 table was corrected
in Part 2 to include all four approval-scope permissions.
tenant_admin and loans.apply is covered by convention, not by
the ADR; add a footnote to ADR-0032 §D2 when it next gets an edit.
## 10. Migrations

| Revision | Contents | Status |
|---|---|---|
| 0029_loan_products | loan_products, loan_product_rates, loan_product_fees. | Done (Part 1) |
| 0030_backfill_loan_gl | GL accounts 1090, 2050, 5060 for pre-Phase-4 tenants. Uses the same disable-RLS pattern as 0021_cash_gl_accounts. | Done (Part 1) |
| 0031_loan_applications | loan_applications, loan_guarantors. | Done (Part 2) |
| 0032_loan_approval_threshold | Adds approval_threshold NUMERIC(18,2) NOT NULL DEFAULT 500000.00 to loan_products, per ADR-0032 §D1. | Done (Part 3) |
| 0033_loans | loans, loan_schedule, loan_transactions. | Done (Part 4) |
| 0034_loans_hardening | Status/kind CHECKs, UNIQUE (tenant_id, application_id), FK ON DELETE SET NULL on posted_by_user_id, and RLS policy fix on the three loan tables. Consumed the 0034 slot; planned restructurings/provisions shift to 0035/0036. | Done (Part 4) |
| 0035_loan_restructurings | loan_restructurings. | Pending (Part 8a) |
| 0036_loan_provisions | loan_provisions. | Pending (Part 8) |

Before authoring any migration, run flask db heads and use the
printed revision as down_revision.
10.1 GL chart extension

DEFAULT_GL_ACCOUNTS in app/core/tenancy/provisioning.py gains
three entries:

- 1090 Allowance for Loan Losses

- 2050 Member Loan Credits

- 5060 Loan Recoveries

Twenty-three accounts became twenty-six in Part 1. The
0030_backfill_loan_gl migration added the same three to every
tenant that predated Part 1.

The rest of the loan chart is already present:
| Code | Name | Use |
|---|---|---|
| 1100 | Loans Receivable | Principal outstanding |
| 1110 | Interest Receivable | Accrued but unpaid interest |
| 4000 | Interest Income — Loans | Posted interest income |
| 4010 | Fees & Charges | Loan-processing fees |
| 4020 | Penalty Income | Penalty income |
| 5030 | Loan Loss Provision | The expense side of provisioning |
| 5060 | Loan Recoveries | Recovery of previously written-off principal |
## 11. Tests
11.1 Unit tests (pure)

- Amortization math — flat, declining balance, at term boundaries.

- Schedule rounding — final installment adjustment, hand-computed for a 12-month loan at 2%/month.

- Allocation arithmetic — penalty → interest → principal, at boundary (a repayment that exactly clears penalty + interest).

- Arrears aging — bucket assignment by days past due.

- Provision computation — bucket × rate summed.

11.2 Service tests

- Full loan lifecycle: apply → approve → disburse → repay → close.

- Every loan money movement posts a balanced journal entry.

- Trial balance balances after every operation.

- A closed loan refuses further repayment.

- A written-off loan refuses disbursement.

- A rejected application cannot be disbursed.

- Concurrent repayments do not lose a write (row lock on loans).

- Interest accrual over a simulated month.

- Penalty accrual over a simulated month of arrears.

11.3 HTTP tests

- List, detail, form rendering for products, applications, loans.

- Permission gating per role.

- RLS isolation between tenants.

- Loan statement rendering.

11.4 The exit criterion tests

- test_schedule_closes_to_zero — disburses a loan, sums the principal components across the schedule, asserts the sum equals the principal and the final row's closing balance is exactly zero.

- test_allocation_order_at_boundary — posts a repayment equal to penalty + interest exactly, asserts principal is untouched and the next repayment goes entirely to principal.

- test_balanced_after_every_loan_operation — parameterised across every loan money movement.

- test_closed_loan_refuses_repayment — closes a loan, asserts the repayment route refuses.

11.5 Target

Phase 4 is comparable to Phase 3. Target: 150–200 new tests,
bringing the suite from 1153 to roughly 1,300.

Runtime. The suite currently takes ~13 minutes; the per-test
engine.dispose() in _wipe_tenant_tables is the dominant cost.
Dropping it and keeping only _db.session.remove() halves the
wall time and does not affect correctness — DELETE does not
need the exclusive locks the dispose was releasing. This is a
low-priority optimisation tracked in docs/23_handoff.md §8.
## 12. Explicit non-goals

Phase 4 does not:

- Add mobile-money disbursement or repayment. Phase 7.

- Send SMS or email notifications on loans. Phase 7.

- Handle group lending (a group loan with multiple borrowers). Phase 6.

- Support multiple simultaneous loans per member beyond what the ADRs permit. A SACCO may or may not allow it; the ADR decides.

- Add a member self-service loan application. Phase 8.

- Partition loan tables. Phase 5.

## 13. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Schedule rounding leaves a residual cent | High | Largest-remainder pattern from ADR-0029 applied to amortization; explicit hand-computed tests. |
| Allocation order ambiguous at boundaries | Medium | ADR-0033 §D2 written and reviewed before Part 5. |
| Approval thresholds ambiguous | Medium | ADR-0032 §D1 written and reviewed before Part 3. |
| Loan loss provisioning drifts from regulator expectations | Medium | ADR-0035 uses UMRA-typical buckets; adjust when the regulator publishes specific rates. |
| Concurrency on loan balance | Medium | Row-level SELECT ... FOR UPDATE on loans; dedicated concurrency test. |
| GL posting path missed | Medium | Every loan money movement test asserts a balanced journal. |
| Interest accrual double-counts | Medium | The interest_accrued_unposted pattern from savings_accounts; single half-up round at posting. |

Two risks previously listed as "Low" — the Phase 3 platform
console bugs and RLS null-tenant issues on users/user_sessions
— are closed and have been removed from this table. Details in
docs/23_handoff.md §4.3 and docs/phase3_state.md §2.6.
## 14. Recommended sequence

- ADRs 0031–0040 — accepted 2026-10-17.

- Part 1 — Schema + loan products. Migrations 0029_loan_products and 0030_backfill_loan_gl. Done 2026-10-17.

- Part 2 — Applications + Part 2a guarantors. Migration 0031_loan_applications. Done 2026-10-18.

- Part 3 — Approval workflow. Migration 0032_loan_approval_threshold; approval_service.py. Done 2026-10-18.

- Part 4 — Loans + disbursement. Migrations 0033_loans and 0034_loans_hardening. Done 2026-10-18.

- Part 5 — Repayment posting. Done 2026-10-19.

- Part 6 — Interest accrual. Next.

- Part 7 — Arrears + penalties.

- Part 8 — Provisioning. Migration 0036_loan_provisions.

- Part 8a — Restructuring. Migration 0035_loan_restructurings. Executes after Part 8 because restructuring uses the write-off path.

- Part 9 — Statement.

- Part 10 — Closing sweep.

Parts 1–3 landed in two days. The remaining parts are the
3–4 weeks the plan originally scoped.
## 15. Pre-conditions

Status: all closed (2026-10-17). No pre-condition remains
before Part 1.
15.0 Pre-Phase-4 schema additions — applied

Migrations 0025_tenant_columns, 0026_bank_accounts, and
0027_backfill_bank_gl are applied to sacco_dev. The three
integration interfaces under app/integrations/ are on disk.
See docs/29_phase4_scope_amendments.md §5–§6.
15.1 Platform console hardening — closed

The 404s on /platform/{billing,plans,tenants}/ for platform
admins were traced to app/__init__.py::_before's no-tenant
allowlist being endpoint.startswith("platform_admin.") — it
did not cover blueprints added after the console. Replaced with
request.blueprint in _TENANTLESS_BLUEPRINTS (frozen set:
platform_admin, platform_tenants, plans, billing,
platform_status). tests/integration/test_platform_ui_smoke.py
covers 9 routes × 3 sweeps (200 as platform admin, 403 as tenant
admin, 302 anonymous) — 27 tests + 1 documented empty
parametrize. tests/integration/test_platform_admin.py at 18/18.
15.2 RLS null-tenant fix — closed

Both policies already carried the null-tenant clause; the
0025_users_rls_nullable migration named in earlier versions of
this section was unnecessary.
15.3 check.py extension — closed

python ops/scripts/check.py reports demo-tenant health, GL
chart, bank accounts, member-to-account consistency, and trial
balance. Delivered during Phase 4 pre-work.
15.4 tenant_domains RLS review — closed

Migration 0028_tenant_domains_no_rls disables RLS. ADR-0040
documents the reasoning: the resolver reads this table before
any tenant context exists, and the table's real invariant is
global uniqueness of domain — a cross-tenant constraint RLS
cannot express. tests/integration/test_tenant_domains.py
covers the resolver under no tenant context, cross-tenant read,
unique-index enforcement, and a guard that RLS stays disabled.
## 16. Deliverables mapped to exit criteria

| Exit criterion | Delivered by |
|---|---|
| Schedule closes to zero | Part 4 — schedule_service, with hand-computed tests |
| Allocation is deterministic | Part 5 — repayment_service, with boundary tests |
| Trial balance balances | Parts 4–8 — every money movement posts inline |
| Status transitions enforced | Part 4 — loan_service state machine |
## 17. Docs to update on completion

| File | Change |
|---|---|
| docs/06_data_model.md | Loans — Part 10 |
| docs/20_repository_structure.md | Module tree, migration list — Part 10 |
| docs/22_expanded_repository_tree.md | Module files, migration list, ADR list — Part 10 |
| docs/23_handoff.md | Roll to Phase 5; head 0036_loan_provisions (or whichever is last); test count — Part 10 |
| docs/21_development_phases.md | Phase 4 marked complete with per-part detail — Part 10 |
| docs/24_phase4_closure.md | New — mirrors 24_phase3_closure.md — Part 10 |
| docs/phase4_state.md | New — mirrors phase3_state.md; follow the same <phase>_state.md naming convention — Part 10 |
| CHANGELOG.md | [Unreleased] tracks progress; ## [v0.14.0-phase4] at close |
| docs/adr/ | ADRs 0031–0037 — statuses updated on close |
| docs/04_functional_spec_sacco.md | Section 15 (Loans) |
| app/tenants/loans/README.md | Done — Part 1 |
## 18. References

- docs/21_development_phases.md — full roadmap

- docs/23_handoff.md — current state

- docs/24_phase3_closure.md — Phase 3 wrap-up

- docs/phase3_state.md — Phase 3 resume point

- docs/26_phase3_plan.md — the pattern this document follows

- docs/18_blueprint_conventions.md — §20–§26

- ADR-0024 — savings interest accrual (the template for loans)

- ADR-0025 — maker-checker (the sibling control, not reused)

- ADR-0028 — GL posting timing and schema placement

- ADR-0029 — dividend allocation (the largest-remainder pattern for amortization rounding)

- ADR-0030 — share certificate (the print-CSS pattern for the loan statement)

- ADRs 0031–0037 — Phase 4 decisions (accepted 2026-10-17)

- ADRs 0038–0040 — Tenant hierarchy, bank accounts, and RLS-only-applies-to-tenant-data decisions (accepted during pre-work and Part 2)
