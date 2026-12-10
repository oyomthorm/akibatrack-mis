# ADR-0014: Invoice Numbering and Billing vs Payments Table Split

- **Status:** Accepted, implemented in Phase 1 Part 2
- **Date:** Phase 1 Part 2
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:** ADR-0002 (multi-tenancy), ADR-0013 (plans not RLS)

---

## Context

Phase 1 Part 2 introduces the SaaS billing module. Two design
questions had to be settled before writing the code:

1. **How are invoice numbers generated?** They must be unique, human-
   readable, and traceable across a tenant's records.
2. **What do we call the payments table?** The billing module records
   payments against SaaS invoices. Phase 7 will introduce a *separate*
   flow for member savings and loan payments. If both use a table
   called `payments`, we will have two tables with the same name or
   an overloaded one.

Both questions affect the schema. Getting either wrong means a
migration and a coordinated rename later.

---

## Decision 1 — Invoice numbering

Invoices get a **human-readable, per-tenant sequential** number of
the form:

```
INV-<YYYY>-<NNNNNN>
```

- `INV` — literal prefix, identifies this as an invoice number.
- `<YYYY>` — the four-digit year of the invoice's issue date.
- `<NNNNNN>` — a zero-padded six-digit sequence, resetting each year.

Examples:

```
INV-2026-000001
INV-2026-000042
INV-2027-000001
```

The number is **unique per tenant**, enforced by:

```sql
UNIQUE (tenant_id, invoice_number)
```

### Why per-tenant

Two different tenants can each have `INV-2026-000001`. That's correct:
the number is meaningful within a tenant's records, not globally.
Forcing global uniqueness would leak information (tenant A would know
how many invoices tenant B has issued).

### Why yearly

Yearly resets make the number shorter than a running global sequence
and align with how most organizations reference financial documents
("the 2026 invoice series"). Six digits per year is enough for 999,999
invoices per tenant per year — far beyond any SACCO's needs.

### Why zero-padded

Fixed-width numbers sort correctly as strings. `ORDER BY
invoice_number` gives chronological order without parsing.

### Generation

`InvoiceService._next_invoice_number(tenant_id, issue_year)` runs:

```sql
SELECT invoice_number
FROM invoices
WHERE tenant_id = :tid
  AND invoice_number LIKE 'INV-<year>-%'
ORDER BY invoice_number DESC
LIMIT 1;
```

If a row is found, increment its trailing six digits by one.
Otherwise start at `000001`.

This runs inside the transaction that creates the invoice.

### Concurrency

The generator is not concurrency-safe by itself: two requests from the
same tenant at the same moment could read the same last number and
both try to write `INV-2026-000042`. The unique constraint on
`(tenant_id, invoice_number)` catches this — the second insert fails
with an `IntegrityError`.

In Phase 1 Part 2 we accept that failure as a rare event. Two
mitigations are available and can be added later without a schema
change:

- **Retry on IntegrityError.** Catch the error, regenerate, retry up
  to 3 times.
- **Row lock the last invoice.** `SELECT ... FOR UPDATE` prevents the
  race for a specific tenant.
- **Postgres sequence per (tenant, year).** A dedicated
  `invoice_sequences` table or a Postgres `SEQUENCE` with a
  per-tenant-and-year key. Overkill for Phase 1.

If billing ever becomes a critical concurrent path (e.g. hundreds of
invoices per second across the platform), we will adopt the row-lock
approach. For now, the retry-on-conflict pattern is sufficient.

### What this decision rejects

- **Global sequential numbers** (`INV-000001` globally) — leaks
  tenant activity, adds a cross-tenant contention point.
- **UUID-style numbers** — not human-readable.
- **No prefix** (`2026-000001`) — invoices become indistinguishable
  from other numbered documents when scanned.
- **Reusing numbers on void** — voided invoices keep their number.
  The `void` status marks them; the number stays in the sequence.

---

## Decision 2 — Billing vs Payments table naming

Two kinds of payments will exist in the platform:

1. **SaaS billing payments** — a tenant pays the platform for its
   subscription. Recorded against an `Invoice`. Phase 1 Part 2.
2. **Member payments** — a member pays the SACCO (savings deposit,
   loan repayment). Recorded against a `SavingsAccount` or `Loan`.
   Phase 3 and Phase 7.

If both live in a table called `payments`, we have two problems:

- The table will grow to contain unrelated rows, with nullable
  foreign keys for every possible parent.
- Querying "all SaaS payments" or "all member payments" becomes a
  filter on `WHERE invoice_id IS NOT NULL` — easy to get wrong.

### Decision

**Phase 1 Part 2 creates `payments` scoped to SaaS billing.** Every
row has a non-null `invoice_id`.

**Phase 3 or 7 will introduce a separate table** for member payments.
The most likely name is `member_payments`, with non-null
`tenant_id` and one of `savings_account_id` / `loan_id`.

**The `payments` name will not be reused.** Instead:

- **Preferred**: rename this table to `saas_payments` when Phase 3 or
  7 introduces `member_payments`. One migration, one rename, done.
- **Fallback**: leave `payments` as-is and name the new table
  `member_payments`. Disambiguation happens by table name.

The decision is deferred to whichever phase first introduces member
payments. This ADR is the reference both phases will consult.

### What this decision rejects

- **A single `payments` table with nullable FKs.** Common anti-
  pattern; leads to bugs, unclear ownership, and index bloat.
- **A polymorphic parent** (`payable_type` + `payable_id`). Flexible
  but loses FK integrity; not worth it for two known cases.
- **Naming the billing table `invoice_payments`** from the start.
  Clearer but longer. `payments` with a rename option is acceptable
  because of the low tenant count and easy migration.

---

## Consequences

### Positive

- **Invoice numbers are human-readable and traceable.** A support
  ticket can reference "invoice INV-2026-000042" unambiguously
  within a tenant.
- **Yearly reset keeps numbers short.** `INV-2026-000001` is easier
  to say than `INV-000000000001`.
- **Per-tenant uniqueness protects tenant privacy.** Tenants cannot
  infer each other's invoice volume.
- **Billing vs member payments are clearly separated.** Each table
  has a single, clear owner and a single FK.
- **The split makes RLS simpler.** `payments` (SaaS billing) has
  `tenant_id`; `member_payments` will too. No cross-family joins.

### Negative

- **Invoice numbering is not concurrency-safe** without additional
  work (see above). Mitigation planned when the need arises.
- **A future rename of `payments` → `saas_payments`** will touch
  models, services, routes, tests, and any raw SQL. Small but real
  cost. Acceptable because the alternative (getting the name wrong
  now) is worse.
- **Two numbering years overlap.** An invoice issued in December 2026
  has `INV-2026-xxxxxx`; an invoice issued in January 2027 starts at
  `INV-2027-000001`. Sequence-wise they are not contiguous, but the
  year prefix makes this obvious and correct.

### Neutral

- The `provider_ref` column on `payments` is globally unique. This
  makes MoMo and bank callbacks idempotent (see ADR-0010, drafted).
- The `payments` table does not currently include any tax fields
  beyond a `tax` column on `invoices`. Multi-currency and multi-tax
  support is deferred to v2.

---

## Alternatives considered and rejected

### Global invoice numbers

`INV-000000001`, `INV-000000002`, ... shared across all tenants.

Rejected: leaks aggregate platform activity; requires a global
sequence that becomes a write bottleneck; unnecessary complexity.

### Invoice numbers as database sequences

One Postgres `SEQUENCE` per tenant (or per tenant-year).

Rejected for Phase 1: thousands of sequences is unmanageable. Can be
revisited if a specific tenant ever needs extremely high invoice
throughput.

### UUID invoice numbers

`INV-a1b2c3d4-...`

Rejected: unreadable in support and audit contexts.

### No prefix

`2026-000001`.

Rejected: ambiguous when adjacent documents exist (purchase orders,
credit notes, etc.).

### One payments table with a polymorphic parent

Rejected: loses FK integrity; too flexible for two known cases.

---

## Implementation snapshot

| File | Role |
|---|---|
| `app/platform/billing/models.py` | `Payment` model; `Invoice.invoice_number` unique per tenant |
| `app/platform/billing/services/invoice_service.py` | `_next_invoice_number` generator; `mark_paid` idempotency on `provider_ref` |
| `migrations/versions/0007_billing.py` | `UNIQUE (tenant_id, invoice_number)` on invoices; `UNIQUE (provider_ref)` on payments |
| `tests/integration/test_billing_flow.py` | `test_invoice_totals_match_lines`, `test_mark_paid_is_idempotent` |

Verified:

```sql
-- Two invoices for the same tenant get sequential numbers
SELECT invoice_number FROM invoices ORDER BY id;
-- INV-2026-000001
-- INV-2026-000002

-- Same number can exist in two tenants (unique per tenant)
SELECT tenant_id, invoice_number FROM invoices ORDER BY tenant_id, id;
-- 1 | INV-2026-000001
-- 1 | INV-2026-000002
-- 2 | INV-2026-000001
```

```powershell
pytest -q
# 139 passed
```

---

## Revisit criteria

### Invoice numbering

- **Concurrent invoice creation becomes common.** Add row-locking in
  `_next_invoice_number` and retry-on-conflict in `InvoiceService`.
- **A tenant reaches 999,999 invoices in a year.** Extend the sequence
  to eight digits or introduce a per-tenant sequence table.
- **Regulatory requirement changes the format.** E.g., UMRA mandates a
  specific prefix. Renumbering would need a migration; safe because
  the prefix is stored in the row, not derived.

### Billing vs payments split

- **Phase 3 or Phase 7 introduces member payments.** At that point,
  decide whether to rename `payments` → `saas_payments` or leave
  `payments` and name the new one `member_payments`. Whichever we
  choose, update this ADR with the outcome.
- **A third payment family appears** (e.g., inter-tenant transfers,
  refunds). Rethink the naming and consider a suffix convention.

---

## References

- ADR-0002 — Multi-tenancy via shared DB + RLS
- ADR-0010 — Idempotency for payment callbacks
- ADR-0013 — `plans` and `plan_features` are not RLS-protected
- `docs/06_data_model.md` — Billing section
- `docs/19_implementation_document.md` §17.2
- `app/platform/billing/models.py`
- `app/platform/billing/services/invoice_service.py`
- `migrations/versions/0007_billing.py`
- `tests/integration/test_billing_flow.py`