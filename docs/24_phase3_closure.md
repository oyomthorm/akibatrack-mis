# Phase 3 Closure — Savings, Shares, Teller Cash

Auditor-facing summary of Phase 3. Companion to
`docs/24_phase2_closure.md`. Written at Part 10 close (2026-10-15).

**Migration head:** `0024_audit_log_no_rls`.
**Test suite:** 983 passed, 0 failed.
**ADR range:** 0024–0030.
**Schema additions:** eleven tables, all tenant-scoped, all strict RLS.

---

## 1. What Phase 3 delivered

Phase 3 turned the platform from a member registry into a system a
SACCO that only saved and shared could run on. A teller can take a
deposit, a manager can approve a withdrawal above threshold, a
member can buy shares, the SACCO can declare a dividend, a
certificate can be printed, and a cash drawer can be reconciled at
day's end. Every one of those movements posts a balanced journal
entry in the same transaction as the member-visible change.

Three new modules: `app/tenants/savings`, `app/tenants/shares`,
`app/tenants/cash`. The accounting module gained the journal
tables and the trial-balance viewer.

## 2. Exit criteria

All four criteria from `docs/21_development_phases.md` are
verified by named tests:

| # | Criterion | Verified by |
|---|---|---|
| 1 | Interest accrual exact to the cent across month boundaries | `tests/integration/test_interest_posting.py::test_interest_accrual_exact_to_the_cent` |
| 2 | Concurrent deposits safe (row locks) | `tests/integration/test_savings_transactions.py::test_concurrent_deposits_do_not_lose_writes` |
| 3 | Trial balance balances after every test | `tests/integration/test_trial_balance.py::test_balanced_after_every_operation` |
| 4 | Cash session closes with zero variance on the happy path | `tests/integration/test_cash_session.py::test_session_closes_with_zero_variance` |

## 3. Schema

Thirteen new tables, all tenant-scoped with strict RLS (ADR-0002,
ADR-0018):

| Table | Migration | Purpose |
|---|---|---|
| `journal_entries` | `0017_gl_core` | Balanced journal header |
| `journal_lines` | `0017_gl_core` | Debit/credit lines |
| `savings_products` | `0018_savings` | Product definitions |
| `savings_product_rates` | `0018_savings` | Rate history |
| `savings_accounts` | `0018_savings` | One per member per product |
| `savings_transactions` | `0018_savings` | Deposits, withdrawals, interest |
| `share_products` | `0019_shares` | Share product definitions |
| `share_accounts` | `0019_shares` | One per member per product |
| `share_transactions` | `0019_shares` | Purchases, redemptions, transfers |
| `cash_sessions` | `0020_cash` | One per teller per day |
| `cash_movements` | `0020_cash` | Individual ins and outs |
| `dividend_declarations` | `0023_dividends` | Board resolutions |
| `dividend_allocations` | `0023_dividends` | Per-member entitlements |

Two support migrations:
- `0021_cash_gl_accounts` — seeds `4030 Cash Over` and
  `5050 Cash Short` for pre-Phase-3 tenants.
- `0022_cash_variance_check` — relaxes the variance-reason CHECK
  on `cash_sessions` so a zero-variance close does not require a
  reason.

## 4. GL posting

Every money movement posts a balanced journal entry in the same
transaction as the member-visible change (ADR-0028 §D7). The
mapping now matches the provisioned chart:

| Source | Debit | Credit |
|---|---|---|
| `savings.deposit` | `1000` Cash on Hand | `2000` Member Savings |
| `savings.withdrawal` | `2000` Member Savings | `1000` Cash on Hand |
| `savings.interest` | `5000` Interest Expense — Savings | `2000` Member Savings |
| `shares.purchase` | `1000` Cash on Hand | `2010` Member Shares |
| `shares.redemption` | `2010` Member Shares | `1000` Cash on Hand |
| `shares.dividend` | `3000` Retained Earnings | `2010` Member Shares |
| `cash.session.close.variance.short` | `5050` Cash Short | `1000` Cash on Hand |
| `cash.session.close.variance.over` | `1000` Cash on Hand | `4030` Cash Over |

Opening a cash session does not post. The drawer's starting cash
is a recorded count, not a movement.

## 5. ADRs

| ADR | Title | Status |
|---|---|---|
| ADR-0024 | Savings interest accrual algorithm | Accepted |
| ADR-0025 | Maker-checker thresholds and approval flow | Accepted |
| ADR-0026 | Share minimum enforcement | Accepted |
| ADR-0027 | Cash session variance handling | Accepted |
| ADR-0028 | General ledger posting timing and schema placement | Accepted |
| ADR-0029 | Dividend declaration and allocation | Accepted |
| ADR-0030 | Share certificate format and issuance | Accepted |

## 6. Tests

| Module | Unit | Integration | Total |
|---|---|---|---|
| GL | 35 | 25 | 60 |
| Savings | 86 | 80 | 166 |
| Shares | 43 | 60 | 103 |
| Cash | 30 | 25 | 55 |
| UI smoke | — | 5 | 5 |
| Role smoke | — | 52 | 52 |
| Phases 0–2 (unchanged) | — | — | 540 |
| **Total** | — | — | **983** |

The suite grew from 510 at plan start (end of Phase 2) to 983 — 473
new tests, well above the 150–200 target the plan set. Suite
runtime is under two minutes on the dev workstation.

The last two rows landed **after** the phase's formal closure at
Part 10, following a browser walkthrough that surfaced four UI
defects the 924-test suite could not see. `test_ui_smoke.py` guards
the "route flushed but did not commit" class; `test_role_smoke.py`
is a parametrized 200/403 matrix covering six staff roles against
the module landing pages.

## 7. Gaps and deferrals

Tracked in full in `docs/phase3_state.md` §5. The material ones:

- **Dividend payment.** Part 6a declares (DR `3000` / CR `2010`).
  Moving value from `2010` to `1000` per member and setting
  `dividend_allocations.paid_at` is Phase 4 or later.
- **Celery Beat for interest accrual.** `interest_service` is
  callable from the CLI; scheduled execution is Phase 7.
- **Cash movements from savings and shares.** A savings deposit
  taken at a teller window does not yet write a matching
  `cash_movement`. Phase 7 wires this.
- **Per-product dividend rates.** All shares in a declaration are
  pro-rated against a single total (ADR-0029 §D4). Revisit only
  if a real tenant requires it.
- **Server-side PDF pipeline.** Statements and certificates are
  print-CSS HTML. Phase 5/9 upgrades to PDF.

## 8. Conventions established

Seven conventions added to `docs/18_blueprint_conventions.md`
(§20–§26): migration ID length; services use `get_tenant_id()` not
`g.tenant`; test against reality not the spec; column width vs.
value length; test cleanup for RLS tables; migrations that seed
across tenants; migration columns must match the model.

Two more learned during Parts 6a/6b and recorded in
`docs/phase3_state.md` §4.6:

- **Factory fixtures must be get-or-create.** A fixture that
  inserts a row keyed by `(tenant_id, username)` or
  `(tenant_id, code)` must query first, update if found, and
  insert only if not.
- **Fixtures whose return value crosses a context boundary
  return primitives, not ORM objects.** `commit()` expires every
  attribute; `expunge` detaches; the next attribute access on a
  detached instance raises `DetachedInstanceError`.

Part 10 also delivered the central test wipe, the reusable HTTP
client fixture, and the schema-drift test. See §9.

## 9. Infrastructure delivered in Part 10

- **Central test wipe.** `app/conftest.py` now provides one
  autouse fixture (`_wipe_tenant_tables`) that wipes every
  test-created row in FK-safe order. The eight per-file wipes are
  gone. The wipe deliberately does not touch `branches`, `users`,
  or `user_sessions` — those are owned by session-scoped fixtures
  (`ProvisioningService`, `seed_user`).
- **`tenant_context` accepts `int | Tenant`.** A detached Tenant
  model or a plain integer id both work.
- **`http_client` fixture.** A reusable logged-in client with the
  tenant's `Host` header, extracted from the working pattern in
  `test_shares_http.py`.
- **Schema-drift test.**
  `tests/architecture/test_schema_matches_migrations.py` asserts
  every column the model metadata declares exists in the live DB.
- **Flash block in `base.html`.** Flashed messages now render on
  every page; child templates no longer need their own block.
- **UI smoke tests.** `tests/integration/test_ui_smoke.py` — five
  tests that POST a form, follow the redirect, and assert the
  resource is in the DB. Catches routes that flush without
  committing.
- **Role smoke tests.** `tests/integration/test_role_smoke.py` —
  a parametrized matrix of (role, path, expected_status) covering
  six staff roles. Catches a `@require_permission` decorator that
  was removed or misspelled, and a role-map change that widens or
  narrows access unintentionally.
  
## 10. Sign-off

Phase 3 is closed when:

- [x] Suite is at **983 passed, 0 failed**.
- [x] `flask db heads` prints `0024_audit_log_no_rls` (single line).
- [x] `flask db upgrade` runs cleanly on an empty DB.
- [x] `flask db downgrade -1` works; re-upgrade is clean.
- [x] `DEFAULT_GL_ACCOUNTS` has 21 entries including `4030` and
      `5050`.
- [x] ADRs 0024–0030 all have status "Accepted".
- [x] This file is on disk.
- [x] `docs/phase3_state.md` reflects the closed phase.

Signed off: Phase 3 Part 10 close, 2026-10-15.