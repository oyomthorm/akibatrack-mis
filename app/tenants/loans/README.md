# Loans module

Phase 4. Part 1 delivers the product catalogue
(`loan_products`, `loan_product_rates`, `loan_product_fees`).
Parts 2–10 add applications, guarantors, approval, disbursement,
repayment, interest, penalties, provisions, restructuring, and
statements.

## Decisions

- ADR-0031 — interest method (flat vs declining balance)
- ADR-0035 — loan loss provisioning buckets and rates
- ADR-0037 — GL posting map
- ADR-0032 — approval tiers
- ADR-0033 — repayment allocation order
- ADR-0034 — arrears and penalties
- ADR-0036 — status state machine

## Conventions

- Services call `GLService.post()` in the same transaction as any
  money movement (ADR-0028).
- Every model inherits `TenantMixin`; RLS policy in the migration.
- Products carry first-class fee definitions (scope amendments §2)
  and a `schedule_frequency` column supporting daily/weekly/monthly/
  bullet (docs/23_handoff.md §7.4).