# [40c] C-risky indexes - migration plan

Filed: 2026-11-13 session 36 (recon). Execution: session 37.

## Scope

22 indices across 5 tables (bank_accounts, egress_events,
loan_products, loan_product_rates, loan_product_fees). 4 DROP,
8 KEEP-and-declare, 10 KEEP-no-action (PKs + uniques).

## Current state

All 22 indices exist in PostgreSQL. Zero are declared in app/
models (0 Index(), 0 __table_args__ with Index for these 5 tables).
Raw autogenerate at session 21 produced phantom diff because model
is silent about these DB-created indices.

## DROP (4 indices, HIGH confidence, structural redundancy)

| Index | Table | Reason |
|---|---|---|
| ix_bank_accounts_tenant_active | bank_accounts | Leading col of ix_bank_accounts_tenant + WHERE active ok at table size |
| ix_egress_events_tenant_id | egress_events | Leading col of ix_egress_events_tenant_created |
| ix_loan_product_rates_tenant_product | loan_product_rates | Leading 2 cols of uq_loan_product_rates_tenant_product_date |
| ix_loan_product_fees_tenant_product | loan_product_fees | Leading 2 cols of uq_loan_product_fees_tenant_product_code |

## KEEP-and-declare (8 indices - add Index() to model)

| Index | Table | Columns |
|---|---|---|
| ix_bank_accounts_gl | bank_accounts | (gl_account_id) |
| ix_bank_accounts_tenant | bank_accounts | (tenant_id) |
| ix_egress_events_created | egress_events | (created_at DESC) |
| ix_egress_events_host_created | egress_events | (host, created_at DESC) |
| ix_egress_events_tenant_created | egress_events | (tenant_id, created_at DESC) |
| ix_egress_events_tenant_user | egress_events | (tenant_id, user_id) |
| ix_egress_events_user_id | egress_events | (user_id) |
| ix_loan_products_tenant_active | loan_products | (tenant_id, active) |

## KEEP-no-action (10 indices - PKs and uniques, auto-handled)

All 5 *_pkey indices + 5 unique constraints
(ux_bank_accounts_*, uq_loan_products_tenant_code,
uq_loan_product_rates_*, uq_loan_product_fees_*).
SQLAlchemy declares PKs and uniques via primary_key=True /
UniqueConstraint in model, so no explicit Index() needed.

## Divergence from session-21 audit

Audit md wanted all 7 C-risky indices DROPped. This matrix
KEEPs 4 of them + adds 1 the audit missed. Rationale:
audit was written before query patterns observed.

| Index | Audit | Matrix | Why |
|---|---|---|---|
| ix_bank_accounts_gl | DROP | KEEP | Reconciliation join path |
| ix_egress_events_created | DROP | KEEP | Append-only, time-ordered queries |
| ix_egress_events_tenant_created | DROP | KEEP | Per-tenant time-ordered views |
| ix_loan_products_tenant_active | DROP | KEEP | Hot path: active products |
| ix_egress_events_tenant_id | (not in audit) | DROP | Missed; redundant with tenant_created |

## Execution plan (session 37)

Step 1: add Index() to 5 model files (bank_account, egress_event,
loan_product, loan_product_rate, loan_product_fee) - 8 declarations
Step 2: migration 0071 drops 4 redundant indices
Step 3: apply, verify flask db migrate sees zero drift
Step 4: rollback drill, targeted tests, full suite

## Verification (session 37)

1. flask db migrate -m check produces stub with zero index drift
2. flask db upgrade 0070 -> 0071 clean
3. Rollback drill: downgrade 0070, upgrade 0071, clean roundtrip
4. pytest test_schema_matches_migrations passes
5. Full suite 2600/4/0 (no new tests, no code logic changed)

## Production safety

DROP INDEX acquires SHARE lock (not EXCLUSIVE); non-blocking for
reads but blocks concurrent writes briefly. For pilot SACCO:
schedule 22:00-06:00 EAT window; or use DROP INDEX CONCURRENTLY
(requires no other transaction active in same session).
