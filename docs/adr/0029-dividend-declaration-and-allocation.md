# ADR-0029: Dividend Declaration and Allocation

- **Status:** Accepted, implemented in Phase 3 Part 6a
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0026 (share minimum enforcement) — dividends are paid on
    holdings that satisfy the minimum
  - ADR-0028 (GL posting timing and schema placement) — the
    aggregate posting rule this ADR follows
  - ADR-0030 (share certificate format) — the print-CSS pattern
    the dividend detail page uses
  - `docs/26_phase3_plan.md` section 4, Part 6a

---

## Context

A SACCO's surplus, after statutory reserves, may be distributed to
members as a dividend. The distribution is a board decision,
measured against a snapshot of shareholding, and paid out later.
Four questions must be settled:

1. **What is the measurement date?** Holdings on the day of the
   board's resolution? A later "ex-date" (record date)? The date of
   payment?

2. **How is the total split?** Pro-rata by share count? By par
   value? By a per-product rate?

3. **How does rounding work?** The total is a round UGX amount;
   pro-rata shares are not. Individual allocations must sum
   *exactly* to the total, or the GL entry does not balance.

4. **Where does the per-member allocation live?**
   `share_transactions` already declares `kind = 'dividend'` as a
   legal value, but its `shares > 0` CHECK assumes every row moves
   shares.

### Ugandan SACCO practice

- The board **declares** a total amount on a resolution date. The
  dividend is measured against holdings on the **record date**
  (typically a few weeks later). Payment follows.
- The distribution is **pro-rata by shares held**, not by par value,
  when all shares carry the same par value (the common case).
- A member who redeems *after* the record date still receives the
  dividend — the entitlement was earned on the record date.
- Rounding fractions are the SACCO's problem; the platform must
  resolve them deterministically, not by leaving a residual cent
  unposted.

The Phase 3 exit criterion *"trial balance balances after every
test"* constrains this directly: the sum of per-member allocations
must equal the declaration total to the cent, because the single GL
entry posts that total.

---

## Decision

### D1 — Three dates on every declaration

`declared_on` — the date the board resolved the dividend.
`ex_date` — the record date on which holdings are measured.
`paid_on` — the date the cash was disbursed; NULL until payment.

Part 6a delivers `declared_on`, `ex_date`, and `total_amount`.
Payment (`paid_on` on the declaration, `paid_at` on each allocation)
is Part 6b.

### D2 — `ex_date` must satisfy `declared_on <= ex_date <= today`

Back-dated declarations with an ex-date in the past are permitted:
the holdings are reconstructed from the share-transaction ledger
(see D3). A future ex-date — a dividend declared today, measured
against holdings that don't yet exist — is rejected with
`ex_date_in_future`. Supporting a future ex-date requires a
scheduler to run the allocation at midnight of the ex-date, which
is Phase 7 territory (Celery Beat). Part 6a allocates
synchronously.

### D3 — Holdings are reconstructed from the ledger as of end of `ex_date`

For each `ShareAccount`, shares held as of the ex-date:

```text
shares_at_ex = Σ(purchase.shares) + Σ(transfer_in.shares)
− Σ(redeem.shares) − Σ(transfer_out.shares)
where posted_at <= ex_date 23:59:59.999999 UTC
```


`dividend` rows do not change the count and are excluded.
`adjustment` rows are excluded and documented as out of scope for
the snapshot; corrections should be posted as paired
`redeem`/`purchase`, not as unsigned adjustments. Accounts whose
reconstructed holding is zero or negative are dropped from the
allocation.

### D4 — Allocation uses the largest-remainder method

`total_amount` is split pro-rata by `shares_at_ex`. To make
rounded allocations sum *exactly* to `total_amount`:

1. Compute each exact allocation
   `shares_i × total_amount / total_shares` at Decimal precision.
2. Floor each to whole cents.
3. Compute the residual in whole cents:
   `total_amount − Σ(floored)`.
4. Sort members by *fractional remainder* descending; tie-break by
   `shares_at_ex` descending, then `account_id` ascending.
5. Add one cent to the first `residual` members in that order.

By construction the residual is strictly less than the number of
eligible members, so no member receives more than one extra cent.
The result sums to `total_amount` exactly, so the GL entry balances
and no "rounding suspense" account is needed.

This is the Hamilton (largest-remainder) method. The alternative —
rounding each allocation half-up and posting a residual to a
suspense account — is rejected: it creates an account that is
neither member equity nor SACCO surplus, and it will not zero on
its own.

### D5 — Per-member allocations live in a new table, `dividend_allocations`

Not in `share_transactions`. Reasons:

- `share_transactions.shares` carries `CHECK (shares > 0)` because a
  share transaction moves shares. A dividend moves value, not
  shares. Writing `shares = 0` would require relaxing a constraint
  that is meaningful for every other kind.
- A dividend allocation needs columns that have no place on a share
  ledger row: `declaration_id`, `shares_at_ex_date` (the basis, kept
  for audit), `paid_at` (per-member payment, Part 6b).
- The GL is aggregate; the sub-ledger is per-member. A dividend is
  an aggregate posting against a per-member allocation, exactly as
  a share redemption is an aggregate posting against a per-member
  holding change. `share_transactions` is the per-member ledger for
  *share count*; `dividend_allocations` is the per-member ledger for
  *dividend value*. Two different sub-ledgers.

The `kind = 'dividend'` value remains in `share_transactions`'s
CHECK. A future scrip-dividend feature (dividend paid in newly
issued shares) would legitimately use it; today it is unused and
harmless.

### D6 — The GL entry is a single aggregate posting at declaration time

```text
source_kind = "shares.dividend"
source_id = declaration.id
posting_date = ex_date
lines = [
{"code": "3000", "debit": total_amount}, # Retained Earnings
{"code": "2010", "credit": total_amount}, # Member Shares
]
```


Payment — moving value from `2010 Member Shares` to
`1000 Cash on Hand` for each member — is Part 6b and posts its own
entry per member at payment time.

### D7 — Declaration and allocation are one atomic operation

`declare_and_allocate()` writes the declaration row, the allocation
rows, and the GL entry in the caller's transaction. There is no
state in which a declaration exists but its allocations don't. A
failure anywhere rolls back everything — no partial dividend.

An alternate two-step flow (declare, then allocate in a separate
call) invites drift between the header's `total_amount` and the sum
of its allocations. Rejected.

### D8 — A declaration is immutable once allocated; corrections are reversals

Once written, a declaration and its allocations are read-only. A
correction posts a reversing GL entry (`DR 2010 / CR 3000` for
`total_amount`), flips the declaration's status to `reversed`, and
the board declares a new corrected dividend. This mirrors the
immutability convention of `savings_transactions` and
`share_transactions`.

Part 6a does not implement the reversal path — it is documented
here so the schema (which has a `status` value `'reversed'`) is not
silent on it. Part 10 or a follow-up adds the route.

### D9 — Refusal codes

| Code | Trigger |
|---|---|
| `invalid_amount` | `total_amount <= 0` or not a Decimal |
| `ex_date_in_future` | `ex_date > today` |
| `ex_date_before_declared_on` | `ex_date < declared_on` |
| `no_eligible_holders` | Σ `shares_at_ex` across all accounts is zero |

The route surfaces these as flash messages; the service raises
`DividendError(code, message)`.

### D10 — Permission: `shares.dividend.declare`

Held by `tenant_admin` only (per plan section 9). Viewing
declarations uses `shares.dividend.read`. No override permission: a
dividend is a board decision, not a transaction subject to a
manager check.

### D11 — Certificate gating (ADR-0026 §D12) is not relevant to 6a

Certificates are Part 6b. The gating rule — a certificate issues
only for a holding at or above `minimum_shares` — will be enforced
at certificate generation, not at dividend declaration.

---

## Consequences

### Positive

- **Allocation is deterministic and auditable.** Rounding never
  leaves a suspense balance. The sub-ledger
  (`dividend_allocations`) records the basis (`shares_at_ex_date`)
  so an auditor can recompute any member's entitlement from the row
  alone.
- **The GL entry is one line pair per declaration, not one per
  member.** A 500-member SACCO posts two journal lines, not 1,000.
- **Back-dated declarations are supported.** A board that resolves
  today against last month's holdings is a normal case; the ledger
  reconstruction handles it.

### Negative

- **A future ex-date is not supported.** A board that wants to
  declare today against next month's record date must wait or use a
  memo. Deferred to Phase 7.
- **A `dividend_allocations` table is an extra join** for the member
  statement (Part 9).
- **The largest-remainder residual is one cent per affected member**
  and can look arbitrary to a member who receives it — mitigated by
  exposing the exact amount (which is what they receive) and the
  basis (`shares_at_ex`) on the detail page.

### Neutral

- **Multiple share products are handled uniformly**: the snapshot
  sums across products by account, and each account's allocation is
  computed against the aggregate. If a future SACCO wants
  per-product dividend rates, a new ADR supersedes D4; the schema
  (one allocation per `share_account`, which is one per product)
  already supports it.

---

## Alternatives rejected

### A — Round half-up, post residual to a suspense account

Rejected — no such account exists in `DEFAULT_GL_ACCOUNTS`, and
creating one for a one-cent-per-declaration problem is
disproportionate.

### B — Pay the residual to the largest holder

Deterministic but biased; a member with 40% of shares would receive
every residual cent across every dividend. The Hamilton method
spreads residual cents by fractional entitlement, which is fairer
and equally deterministic.

### C — Store allocations in `share_transactions` with `shares = 0`

Requires a migration that weakens
`ck_share_transactions_shares_positive` for a kind that doesn't
belong on that table.

### D — Snapshot holdings at `declared_on`

Ignores the ex-date concept entirely; a board that declares on the
1st against a record date on the 15th would measure the wrong
holdings.

### E — Allow future ex-dates with a scheduler in 6a

Requires Celery Beat, which is Phase 7 (ADR-0024 §D8). Deferred.

---

## Implementation snapshot

Files delivered in Phase 3 Part 6a:

| File | Role |
|---|---|
| `migrations/versions/0023_dividends.py` | `dividend_declarations`, `dividend_allocations` |
| `app/tenants/shares/models.py` | `DividendDeclaration`, `DividendAllocation` |
| `app/tenants/shares/services/dividend_service.py` | `declare_and_allocate()`, `allocate_amounts()`, `_holdings_by_account()`, `DividendError` |
| `app/tenants/shares/permissions.py` | `shares.dividend.declare`, `shares.dividend.read` |
| `app/tenants/shares/forms.py` | `DividendDeclarationForm` |
| `app/tenants/shares/routes.py` | Three routes under `/shares/dividends/` |
| `app/core/security/rbac.py` | `_PHASE3_DIVIDEND_PERMISSIONS` block |
| `tests/unit/test_dividend_allocation.py` | 22 tests |
| `tests/integration/test_dividend_service.py` | 13 tests |
| `tests/integration/test_dividend_http.py` | 5 tests |

---

## Revisit criteria

- A SACCO requires a **per-product dividend rate** rather than a
  single total pro-rated across all shares.
- A regulator mandates a **specific rounding rule**.
- The unused `kind = 'dividend'` on `share_transactions` is never
  taken up and its presence confuses readers — remove it in a later
  migration.
- A future ex-date is required — introduce a scheduler in Phase 7.

---

## References

- `docs/26_phase3_plan.md` section 4, Part 6a
- ADR-0026 — share minimum enforcement (the certificate gate)
- ADR-0028 — GL posting timing and schema placement
- ADR-0030 — share certificate format
- `docs/06_data_model.md` — `dividend_declarations`,
  `dividend_allocations`
- `docs/04_functional_spec_sacco.md` — section 13 (Savings and
  shares)