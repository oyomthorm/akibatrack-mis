# Savings module

Phase 3 — products, rates, accounts, transactions (deposit and
withdrawal), and (from Part 4) interest accrual.

## What this module owns

Four tables, all tenant-scoped, strict RLS (ADR-0002, ADR-0018):

| Table | Purpose |
|---|---|
| `savings_products` | Product catalogue. Unique on `(tenant_id, code)`. |
| `savings_product_rates` | Rate history. Unique on `(tenant_id, product_id, effective_from)`. |
| `savings_accounts` | One per member per product. Unique on `(tenant_id, account_no)`. |
| `savings_transactions` | Every deposit, withdrawal, interest posting, fee, adjustment. Immutable; corrections are reversals. |

`SavingsProduct.interest_rate` is a denormalised display cache of the
latest `SavingsProductRate.annual_rate`. The accrual engine (Part 4)
reads the rate row, never the cache.

## Layout

app/tenants/savings/
├── init.py # exports bp
├── blueprint.py # blueprint + routes import
├── routes.py # /savings/* views
├── forms.py # FlaskForm classes
├── permissions.py # savings.read, savings.transact, ...
├── models.py # the four tables
├── services/
│ ├── product_service.py # catalogue CRUD, rate history
│ ├── account_service.py # open/close/list/get
│ ├── transaction_service.py # deposit, withdraw, GL posting
│ ├── interest_service.py # Part 4: accrual engine
│ └── maker_checker_service.py # threshold + approver verification (ADR-0025)
├── templates/savings/
│ ├── products/{list,form,detail}.html
│ └── accounts/{list,form,detail,deposit,withdraw}.html
└── tests/ # (tests currently live under tests/)


## Services

Each service `flush()`es but does not `commit()`. The caller owns the
transaction boundary. This is what makes "GL posting in the same
transaction as the member-visible change" possible (ADR-0028).

| Service | Responsibility |
|---|---|
| `product_service` | Create, edit, activate, deactivate a product; append and read rate history. |
| `account_service` | Open (auto-generates `SAV-NNNNNNNN`), close (refuses non-zero balance unless forced), list, get. |
| `transaction_service` | `deposit()` and `withdraw()`. Both lock the account row with `SELECT ... FOR UPDATE`. Both post a balanced journal entry inline. Withdrawals consult the product minimum unless `override_minimum=True`. |
| `maker_checker_service` | `is_required()` and `require_approval()`. Reads the tenant threshold from `TenantConfig.settings["maker_checker_threshold"]`, defaults to 500,000 UGX (ADR-0025 §D1). Verifies the approver's username/password, refuses self-approval, checks the `transactions.approve` permission. |
| `interest_service` | Part 4. Daily accrual, monthly posting. |

## Concurrency

Every balance mutation reads the account row with
`SELECT ... FOR UPDATE`. Two concurrent deposits on the same account
serialize on that lock. The pattern:

```python
db.session.execute(
    select(SavingsAccount)
    .options(
        lazyload(SavingsAccount.member),
        lazyload(SavingsAccount.product),
    )
    .where(...)
    .with_for_update()
).scalar_one_or_none()

The lazyload(...) options are required: SavingsAccount declares
member and product as lazy="joined", and Postgres rejects
FOR UPDATE on the nullable side of an outer join.
GL posting rules

Per ADR-0028 §D7 as amended by the actual chart in
app/core/tenancy/provisioning.py:
Source	Debit	Credit
savings.deposit	1000 Cash on Hand	2000 Member Savings
savings.withdrawal	2000 Member Savings	1000 Cash on Hand
savings.interest	5000 Interest Expense — Savings	2000 Member Savings

The source_kind string is the first column, exactly. Part 4 adds
the interest rule.
Maker-checker (ADR-0025)

A withdrawal above the tenant threshold requires a second person's
credentials. The four refusal codes and their meanings:
Code	Meaning
approval_required	Above threshold, no credentials supplied.
approval_invalid_credentials	Username or password wrong, user inactive, or user in a different tenant.
self_approval_refused	Approver is the same user as the maker.
approver_lacks_permission	Approver's role lacks transactions.approve.

The route implements the two-step flow described in ADR-0025 §D6:
first submit re-renders with the approver fields visible; second
submit carries the credentials. Nothing is written between the two
submits.
Routes
Path	Methods	Permission	Purpose
/savings/	GET	savings.read	Redirect to product list
/savings/products	GET	savings.read	Product list
/savings/products/new	GET, POST	savings.product.manage	Create product
/savings/products/<id>	GET	savings.read	Detail + rate history
/savings/products/<id>/edit	GET, POST	savings.product.manage	Edit product
/savings/products/<id>/activate	POST	savings.product.manage	Activate
/savings/products/<id>/deactivate	POST	savings.product.manage	Deactivate
/savings/products/<id>/rates/new	POST	savings.product.manage	Append rate
/savings/accounts	GET	savings.read	Account list
/savings/accounts/new	GET, POST	savings.transact	Open account
/savings/accounts/<id>	GET	savings.read	Account detail
/savings/accounts/<id>/close	POST	savings.approve	Close account
/savings/accounts/<id>/deposit	GET, POST	savings.transact	Record a deposit
/savings/accounts/<id>/withdraw	GET, POST	savings.transact	Record a withdrawal (two-step above threshold)
Module conventions

    Services never read g.tenant; use get_tenant_id() from
    app.core.tenancy.context.

    Money is NUMERIC(18, 2); rates are NUMERIC(5, 2). Round rates
    at the boundary, not in the middle of an accrual calculation.

    A wrong transaction is reversed, not edited
    (SavingsTransaction.reversed_by_transaction_id +
    reversal_reason).

    Account numbers are per-tenant, formatted SAV-NNNNNNNN. The
    service generates them; the unique constraint is the truth.

    Every money movement posts a balanced journal entry in the same
    transaction as the balance change. If the journal write fails, the
    whole operation rolls back.

Deferred

    Interest accrual engine — Part 4.

    Passbook printing — Part 9.

    Member self-service passbook view — Phase 8.

    Loan disbursement approval — Phase 4 (ADR-0025 will revisit whether
    loan disbursements go through the same maker-checker flow).

text


---

## 4. `docs/phase3_state.md` — replace in full

```markdown
# Phase 3 — Working State

Handoff document for resuming Phase 3 of SACCO MIS from any point.
Not an auditor-facing document — that is `docs/24_phase2_closure.md`
and its successors. This file exists so that a new chat session,
a new developer, or the same developer a week later can pick up
exactly where the previous session left off.

**Last updated:** Phase 3 Part 3 close (2026-10-15).
**Migration head:** `0018_savings`.

---

## 1. State snapshot

| Field | Value |
|---|---|
| Phases complete | 0, 1, 2 |
| Phase in progress | 3 (Savings + shares + teller cash) |
| Phase 3 Parts complete | 1 (schema + GL core), 2 (products + accounts), 3 (transactions), 8 (GL viewer) |
| Migration head | `0018_savings` |
| Applied to `sacco_dev` | Yes, up to `0018_savings` |
| Test suite | **698 passed, 0 failed** |
| Test DB | Rebuilt by fixtures from models; migrations are **not** run against it |
| Repo path | `D:\Dev_Apps\sacco_mis` |
| Demo login | `http://127.0.0.1:8000/auth/login?__tenant=demo`, `admin` / `demo-password-1` (2FA enrolled) |

---

## 2. What Phase 3 has produced

### 2.1 ADRs (five, on disk)

| ADR | Title | Status |
|---|---|---|
| ADR-0024 | Savings interest accrual algorithm | proposed (implementation in Part 4) |
| ADR-0025 | Maker-checker thresholds and approval flow | **implemented** in Part 3 |
| ADR-0026 | Share minimum enforcement | proposed (implementation in Part 5) |
| ADR-0027 | Cash session variance handling | proposed (implementation in Part 7) |
| ADR-0028 | General ledger posting timing and schema placement | **implemented** in Part 1 |

### 2.2 Plan and state documents

- `docs/26_phase3_plan.md` — the working plan for the phase.
- `docs/phase3_state.md` — this file.
- `docs/27_lender_edition_note.md` — a consideration note; no decision, no work scheduled.

### 2.3 Migrations

| Revision | Purpose | Applied |
|---|---|---|
| `0016_branch_columns` | `branches.address`, `branches.phone` — a Phase 2 fix that claimed the number first | yes |
| `0017_gl_core` | `journal_entries`, `journal_lines` with strict RLS | yes |
| `0018_savings` | `savings_products`, `savings_product_rates`, `savings_accounts`, `savings_transactions`; seeds four default products per tenant | yes |

### 2.4 Code landed

**Accounting (Part 1):**
- `app/tenants/accounting/models.py` — `JournalEntry`, `JournalLine`
- `app/tenants/accounting/services/gl_service.py` — `post()`, `reverse()`
- `app/tenants/accounting/services/trial_balance_service.py` — `compute()`
- `app/tenants/accounting/routes.py` — trial-balance viewer

**Savings — Part 1 (schema):**
- `app/tenants/savings/models.py` — the four tables

**Savings — Part 2 (products + accounts):**
- `app/tenants/savings/permissions.py`
- `app/tenants/savings/blueprint.py`
- `app/tenants/savings/forms.py` — `ProductForm`, `RateForm`, `OpenAccountForm`, `CloseAccountForm`
- `app/tenants/savings/routes.py` — products + accounts routes
- `app/tenants/savings/services/product_service.py`
- `app/tenants/savings/services/account_service.py`
- `app/tenants/savings/templates/savings/products/{list,form,detail}.html`
- `app/tenants/savings/templates/savings/accounts/{list,form,detail}.html`

**Savings — Part 3 (transactions):**
- `app/tenants/savings/services/maker_checker_service.py` — `is_required()`, `require_approval()`, four refusal codes
- `app/tenants/savings/services/transaction_service.py` — `deposit()`, `withdraw()` with row locks and inline GL posting
- `app/tenants/savings/forms.py` — `DepositForm`, `WithdrawForm` added
- `app/tenants/savings/routes.py` — `deposit`, `withdraw` handlers with two-step approval
- `app/tenants/savings/templates/savings/accounts/{deposit,withdraw}.html`

**Core edits:**
- `app/core/security/rbac.py` — `transactions.approve` granted to `tenant_admin` and `manager`
- `app/core/tenancy/context.py` — `_tenant_id` snapshot contextvar; `get_tenant_id()` reads it; `tenant_context` maintains the pair
- `app/core/models/base.py` — no change, but the RLS listener (`_apply_rls_before_cursor_execute`) depends on `get_tenant_id()` reading the snapshot
- `app/core/templates/layouts/base.html` — sidebar `Savings` section
- `app/__init__.py` — registers the savings blueprint

**Tests:**
- `tests/unit/test_gl_posting.py` — 35 cases (Part 1)
- `tests/unit/test_maker_checker_service.py` — 14 cases
- `tests/unit/test_savings_product_service.py` — 22 cases
- `tests/unit/test_savings_account_service.py` — 16 cases
- `tests/unit/test_savings_transaction_service.py` — 12 cases
- `tests/integration/test_gl_entries.py` — 14 cases (Part 1)
- `tests/integration/test_trial_balance.py` — 11 cases (Part 1)
- `tests/integration/test_savings_products.py` — 18 cases
- `tests/integration/test_savings_accounts.py` — 15 cases
- `tests/integration/test_savings_transactions.py` — 21 cases, including the two exit-criterion tests

---

## 3. What Phase 3 still needs

### 3.1 Immediate next artifact

**Phase 3 Part 4 — Interest accrual.**

Deliverables (per `docs/26_phase3_plan.md` §4):

1. `app/tenants/savings/services/interest_service.py` — daily
   accrual into `SavingsAccount.interest_accrued_unposted`, monthly
   posting that resets the buffer.
2. A Celery Beat task for the monthly posting run.
3. GL posting: `savings.interest` — debit `5000 Interest Expense —
   Savings`, credit `2000 Member Savings`.
4. Tests: unit tests over hand-computed principal/days/rate
   scenarios, integration tests over simulated months, and the
   exit-criterion test `test_interest_accrual_exact_to_the_cent`.

Part 4 requires ADR-0024 to be read carefully. The three algorithm
families (flat, average daily balance, tiered), the first-partial-month
rule, and rounding at the boundary all matter to the cent.

### 3.2 Subsequent parts

| Part | Focus | Status |
|---|---|---|
| 1 | Schema + GL core | ✅ Complete |
| 2 | Savings products + accounts | ✅ Complete |
| 3 | Savings transactions | ✅ Complete |
| 4 | Interest accrual | Next |
| 5 | Shares | Pending |
| 6 | Dividends | Pending |
| 7 | Teller cash | Pending |
| 8 | GL viewer + trial balance | ✅ Complete |
| 9 | Passbook + statements | Pending |
| 10 | Closing sweep | Pending |

### 3.3 Migration sequence

| Revision | Contents | Status |
|---|---|---|
| `0016_branch_columns` | Phase 2 fix | ✅ Applied |
| `0017_gl_core` | The journal tables | ✅ Applied |
| `0018_savings` | The savings tables | ✅ Applied |
| `0019_shares` | `share_products`, `share_accounts`, `share_transactions` | Pending |
| `0020_cash` | `cash_sessions`, `cash_movements` | Pending |
| `0021_cash_gl_accounts` | Seeds `4030 Cash Over`, `5050 Cash Short` | Pending |

**Before authoring any migration, run `flask db heads` and use the
printed revision as `down_revision`.**

---

## 4. Conventions accumulated across Phases 1–3

### 4.1 Already in `docs/18_blueprint_conventions.md`

- **§20** — Migration revision ID length ≤ 32 chars.
- **§21** — Services must not read `g.tenant`.
- **§22** — Test against reality, not the spec.
- **§23** — Column width vs. value length.
- **§24** — Test cleanup for RLS-protected tables: raw DBAPI connection.
- **§25** — Migrations that seed across tenants: INSERTs before RLS is enabled.
- **§26** — Migration columns must match the model.

### 4.2 Migration discipline

- Linear, single head.
- Every `upgrade()` has a matching `downgrade()`.
- The test DB is built from `db.create_all()`, not from migrations.

### 4.3 GL posting rules

ADR-0028 §D7 matches the provisioned chart. See the savings
`README.md` for the table.

### 4.4 Context and RLS invariants

- `get_tenant_id()` reads a snapshot contextvar (`_tenant_id`) taken
  at `set_tenant()` time. It does **not** read the `Tenant` object's
  attribute, because SQLAlchemy's `expire_on_commit` empties the
  instance `__dict__` on every commit, and reading the attribute
  would trigger a lazy load that re-enters the RLS listener
  (infinite recursion).
- Anything that sets `_tenant` must also set `_tenant_id`. This
  includes `set_tenant()` and `tenant_context()`. A future helper
  that touches only one of the pair will cause silent RLS failures.
- The `tenant` and `tenant_model` fixtures should return **detached**
  Tenant objects (via `db.session.expunge(...)`) so a commit inside
  a test body does not expire them.

### 4.5 Permission checks

- The single permission API is
  `app.core.security.rbac.has_permission(user, permission)`.
  Both the route decorator `@require_permission(...)` and service
  checks route through it.
- Wildcards: `savings.*` grants all `savings.<action>`, `*.read`
  grants any `<resource>.read`.
- The Jinja-exposed helper is `has_perm('permission.string')`.

---

## 5. Known gaps

Tracked in `docs/24_phase2_closure.md` §7, plus additions from
Phases 3 Part 2–3:

| Gap | Target phase |
|---|---|
| Next-of-kin and beneficiary import not wired | Phase 3 or 5 |
| Server-side checksum recomputation for documents | Phase 9 |
| Celery-based document deletion | Phase 7 |
| Celery-based bulk import | Phase 7 |
| Statement generation audit row | Phase 9 |
| Server-side PDF pipeline | Phase 5 |
| Fuzzy name matching (trigram similarity) | Phase 5 |
| NIRA production call | Phase 8 |
| Migration/model drift check in CI | Phase 3 Part 10 |
| `datetime.utcnow()` warnings in `sqlalchemy/sql/schema.py` | SQLAlchemy release |
| Per-file autouse cleanup fixtures are fragile; a single `conftest.py` wipe driven by `TENANT_TABLES` would prevent cross-file collisions and deadlocks | Phase 3 Part 10 |
| `tenant`/`tenant_model` fixtures should return detached Tenant objects; `tenant_context` should accept an int or a detached Tenant | Phase 3 Part 10 |
| HTTP tests in savings use a real login POST; the same pattern should be lifted into `conftest.py` as a reusable fixture | Phase 3 Part 10 |

---

## 6. How to resume

### Step 1 — Verify disk state

```powershell
cd D:\Dev_Apps\sacco_mis
.\.venv\Scripts\Activate.ps1

$env:FLASK_ENV = "dev"
$env:FLASK_APP = "app:create_app"

flask db heads          # expect: 0018_savings (head)
flask db current        # expect: 0018_savings
python -c "from app import create_app; create_app('dev'); print('APP OK')"