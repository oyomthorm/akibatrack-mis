# Platform — Billing

SaaS billing: invoices issued to tenants for their subscription, line
items on each invoice, and payments against them.

Introduced in **Phase 1 Part 2**.

---

## Purpose

Every tenant on the platform is on a subscription plan (see
`app/platform/plans/`). Billing turns that subscription into periodic
invoices and records payments until the invoice is settled.

Two payment paths are supported:

1. **Manual** — a platform staff member records a bank transfer, cash
   payment, or off-line MoMo payment against an invoice.
2. **MoMo (stub)** — the tenant receives an MTN MoMo request-to-pay.
   When the provider calls back, the payment is applied automatically.

The real MTN Collections integration arrives in Phase 7. The stub in
this module returns predictable responses so the billing flow can be
tested end-to-end today.

---

## Models

All three models are **tenant-scoped** and inherit `TenantMixin`
(RLS strict, ADR-0002). The mixin wires automatic `tenant_id` stamping
on insert and `WHERE tenant_id = :current` filtering on read.

### `Invoice`

One row per billing period per subscription.

| Field | Notes |
|---|---|
| `id` | PK |
| `tenant_id` | FK to `tenants.id` |
| `subscription_id` | FK to `subscriptions.id`, nullable |
| `invoice_number` | `INV-YYYY-NNNNNN`, unique per tenant |
| `period_start`, `period_end` | Billing period |
| `issue_date`, `due_date` | Default `issue_date = now()`, `due_date = issue + 7 days` |
| `subtotal`, `tax`, `total` | Recomputed from lines |
| `currency` | Default `UGX` |
| `status` | `draft` / `issued` / `paid` / `overdue` / `void` |
| `notes` | Free text |

Unique constraint: `(tenant_id, invoice_number)`.
Check constraint: `status IN ('draft','issued','paid','overdue','void')`.

Properties:

- `amount_paid` — sum of payments against the invoice (as `Decimal`)
- `balance` — `total - amount_paid` (as `Decimal`)

Method:

- `recalc_totals()` — recompute `subtotal` and `total` from `lines`

### `InvoiceLine`

A single billable item on an invoice.

| Field | Notes |
|---|---|
| `description` | Free text |
| `quantity` | Integer; default 1 |
| `unit_price` | Default 0 |
| `amount` | `quantity * unit_price` |

Method:

- `compute_amount()` — recompute `amount` from `quantity * unit_price`

### `Payment`

A payment against an invoice.

| Field | Notes |
|---|---|
| `amount` | Positive |
| `method` | `momo` / `bank` / `cash` |
| `provider_ref` | Provider's reference; **globally unique** |
| `paid_at` | Timestamp when confirmed |
| `notes` | Free text |

Check constraint: `method IN ('momo','bank','cash')`.
Unique constraint: `(provider_ref)`.

The `provider_ref` uniqueness constraint is what makes provider
callbacks idempotent — a repeated callback with the same reference is
a no-op.

---

## Services

### `InvoiceService`

`app/platform/billing/services/invoice_service.py`.

| Method | Purpose |
|---|---|
| `_next_invoice_number(tenant_id, year=None)` | Returns the next `INV-YYYY-NNNNNN` for a tenant |
| `generate_for_subscription(sub, period_start, period_end)` | Creates a draft invoice with one prorated line for the plan's monthly fee; computes totals; sets status to `issued` |
| `mark_paid(invoice, method, reference, actor_id, amount=None)` | Records a payment; idempotent on `provider_ref`; marks invoice `paid` when fully settled |
| `void(invoice, actor_id, reason)` | Marks the invoice `void`; appends the reason to notes |
| `list_for_tenant(tenant_id=None, status=None)` | RLS-filtered list, newest first |
| `get(invoice_id)` | Fetch by id |
| `overdue_count(tenant_id=None)` | Count of issued invoices past due |

### `MomoBillingService`

`app/platform/billing/services/momo_billing_service.py`.

| Method | Purpose |
|---|---|
| `initiate_payment(invoice, msisdn)` | Records a pending `Payment` with a `STUB-XXXXXXXXXXXX` reference; returns the payload a caller would POST to MTN |
| `handle_callback(payload)` | Idempotent callback handler; finds the `Payment` by `provider_ref`, marks it paid on success, updates the invoice |

**Stub behavior:** the reference begins with `STUB-`, so it is obvious
in logs and in the database that the payment came from the stub path.
When Phase 7 replaces the stub with real MTN calls, the reference
format changes to the provider's.

---

## Routes

Prefix: `/platform/billing`.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/` | `billing.read` | List invoices (filter by status) |
| `GET` | `/<id>` | `billing.read` | Invoice detail with lines and payments |
| `GET` | `/<id>/receipt` | `billing.read` | Printable receipt |
| `POST` | `/<id>/mark-paid` | `billing.write` | Record a payment manually |
| `POST` | `/<id>/void` | `billing.write` | Void the invoice |
| `POST` | `/<id>/pay-momo` | `billing.write` | Initiate a MoMo request-to-pay (stub) |

---

## Templates

`app/platform/billing/templates/billing/`:

- `list.html` — invoice table with filter and status badges
- `detail.html` — invoice detail with lines, payments, and action forms
- `receipt.html` — printable receipt (opens the print dialog on load)

These are the only templates in this module. Earlier draft templates
(`invoices.html`, `invoice_detail.html`, `receipts.html`) were removed
in the Phase 1 Part 3 cleanup.

---

## Permissions

Declared in `permissions.py`:

- `billing.read`
- `billing.write`

Granted to `tenant_admin` in `app/core/security/rbac.py`. When the
platform admin console is built (Phase 1 Part 4), these may move to a
dedicated `platform_admin` role.

---

## Migration

`migrations/versions/0007_billing.py`:

- Creates `invoices`, `invoice_lines`, `payments`
- Enables RLS + isolation policy on all three
- Adds:
  - `UNIQUE (tenant_id, invoice_number)` on invoices
  - `UNIQUE (provider_ref)` on payments
  - `CHECK (status IN ...)` on invoices
  - `CHECK (method IN ...)` on payments
- Reversible

Migration `0009_billing_hardening.py` casts `invoice_lines.quantity`
from `Numeric(18, 2)` to `Integer`. No other schema changes; the unique
constraint and check constraints already existed from `0007_billing`.

---

## Tests

`tests/integration/test_billing_flow.py`:

- `test_invoice_totals_match_lines` — subtotal equals sum of line amounts
- `test_mark_paid_is_idempotent` — calling twice does not double-pay
- `test_rls_isolation_between_tenants` — Tenant A cannot see Tenant B's
  invoices
- `test_momo_callback_marks_paid_once` — repeated callback with the same
  reference marks the invoice paid exactly once

---

## Idempotency

Two distinct idempotency guarantees:

1. **Invoice numbering** — `(tenant_id, invoice_number)` is unique.
   Concurrent generation fails on the second insert with
   `IntegrityError`. Callers may retry (rare in practice).

2. **Payments** — `provider_ref` is globally unique. A repeated
   callback from MoMo or Airtel with the same reference finds the
   existing payment and returns without double-crediting.

`InvoiceService.mark_paid` also short-circuits if the invoice is
already `paid`.

---

## Events

Emits (via `app/signals.py`):

- None directly. Payment receipt may publish a signal in a later phase.

Subscribes:

- None.

---

## Dependencies

- `app.platform.plans.models` — `Plan`, `Subscription`
- `app.platform.tenants.models` — `Tenant`
- `app.core.models.base` — `TenantMixin`, `TimestampMixin`
- `app.core.security.rbac` — `require_permission`
- `app.core.utils.money` — `to_money`
- `app.extensions` — `db`

Does **not** depend on `app.tenants.*`. Billing is a platform concern.

---

## Not to be confused with

`app/tenants/payments/` (Phase 7) is the **member payments** module —
savings deposits and loan repayments. It is a separate flow with a
separate table (`member_payments`, planned) and separate permissions.

See `docs/adr/0014-invoice-numbering.md` for the naming split.

---

## References

- `docs/06_data_model.md` §5 (Billing tables)
- `docs/19_implementation_document.md` §17.2 (As-built, Phase 1 Part 2)
- `docs/adr/0013-plans-not-rls.md`
- `docs/adr/0014-invoice-numbering.md`
- `app/platform/plans/README.md`