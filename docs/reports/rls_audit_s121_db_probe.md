# RLS DB verification -- s121 [[rls-audit-v4-db]]

Live `pg_policy` introspection against `sacco_dev` (PostgreSQL 17.4). Authoritative final-state verification supersedes v5/v6 static-extractor approaches, which cannot reliably handle the mixed-era migration patterns in this codebase (see [[rls-audit-v3]] s120 closure).

## Method

- Direct `psycopg.connect()` to `sacco_dev` (URL: `postgresql+psycopg://` -> `postgresql://` strip)
- `SELECT FROM pg_policies WHERE schemaname='public'` for per-table `qual` + `with_check`
- PA detection: `is_platform_admin` substring in either USING or WITH CHECK expression
- Cross-referenced against the 13-table baseline-pa-audit subset (s119 verified set)

## Result

- DB version: PostgreSQL 17.4 on x86_64-windows
- Tables with RLS enabled: **73**
- Policies registered: **73**
- Baseline subset rows returned: 13

### Per-table PA status (s119 baseline set)

| Table | PA status |
|---|---|
| `branches` | no_PA |
| `dividend_allocations` | no_PA |
| `dividend_declarations` | no_PA |
| `gl_accounts` | no_PA |
| `invoice_lines` | no_PA |
| `invoices` | no_PA |
| `password_resets` | no_PA |
| `payments` | no_PA |
| `subscriptions` | no_PA |
| `tenant_configs` | no_PA |
| `tenant_feature_flags` | no_PA |
| `user_sessions` | **HAS_PA** |
| `users` | **HAS_PA** |

## Correction: 13 -> 11

s119 classified 13 tables as without-PA, based on the s116 static-extractor result minus the s118 16-table false-positive correction. The DB probe proves 2 of those 13 actually DO have PA bypass:

- `users` -- added by migration `0010_platform_admin.py`
- `user_sessions` -- added by migration `0010_platform_admin.py`

**True without-PA count: 11** (not 13).

The 11 remaining no-PA tables are exactly the pre-0042 baseline set minus `users` + `user_sessions`: `branches`, `dividend_allocations`, `dividend_declarations`, `gl_accounts`, `invoice_lines`, `invoices`, `password_resets`, `payments`, `subscriptions`, `tenant_configs`, `tenant_feature_flags`.

## Safety clearance preserved

s119 traced 4 candidate files (provisioning.py, graduation_prompt_tasks.py, vsla.py, moneylender.py) for code paths that set platform_admin and query these tables. **None of the 4 touches `users` or `user_sessions`** -- those are auth infrastructure, not part of the tenant-operational data the 4 candidate files manipulate. s119's clearance for the 11 remaining no-PA tables is unchanged.

s121 classification correction changes the audit *number* (13 -> 11), not the audit *verdict* (zero code paths depend on PA-read for the no-PA set).

## Why 0010 was missed by static extractors

v3-v5 static extractors anchored migration discovery on `ENABLE ROW LEVEL SECURITY` in the same file. Migration 0010_platform_admin.py is a `DROP POLICY` + `CREATE POLICY` pair (per s120 recon tag `[DROP,CREATE]`) on `users` + `user_sessions` -- it never re-enables RLS, so it was invisible to the discovery filter. The v6 extractor attempt in s120 tried to fix this via state-machine tracking but failed self-test on unrelated extraction bugs before reaching 0010. The DB probe confirms the class of migrations the static route was structurally unable to catch.

## Deliverable

- This report (supersedes the 13-table subset of [[rls-baseline-pa-audit]])
- [[rls-audit-v4-db]] CLOSED
- The 11-table without-PA set is verified safe per s119 clearance, with `users` + `user_sessions` reclassified as PA-bearing (11 not 13).
- No code change.

