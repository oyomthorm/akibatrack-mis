# ADR-0013: `plans` and `plan_features` Are Not RLS-Protected



- **Status:** Accepted, implemented in Phase 1 Part 1

- **Date:** Phase 1 Part 1

- **Deciders:** Architect, Tech Lead

- **Related:** ADR-0002 (multi-tenancy), ADR-0011 (roles exception)



---



## Context



Every tenant-scoped table in SACCO MIS is protected by Postgres

Row-Level Security (see ADR-0002). The isolation policy is:



```sql

USING (tenant_id = current_setting('app.current_tenant', true)::bigint)

WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint)

```



This assumes every row in the table belongs to exactly one tenant.



The Phase 1 plans module introduces three new tables:



- `plans` — the subscription tiers offered by the SaaS platform

&#x20; (Free, Standard, Premium, Enterprise).

- `plan_features` — the capabilities attached to each plan

&#x20; (core, sms, api_access, custom_domain, on_prem).

- `subscriptions` — a tenant's active subscription to a plan.



The first two are shared across every tenant:



- Every tenant must be able to see every plan (for the pricing page,

&#x20; for choosing an upgrade, for the platform admin console).

- The rows are the same for everyone. A "Standard plan" row is not

&#x20; owned by any tenant — it is a platform concept.

- Plans rarely change and are managed by platform staff only.



Their `tenant_id` is `NULL` because the concept does not apply.



If we applied the strict RLS policy from ADR-0002 to `plans`, then:



1. **Reads would return zero rows** for every tenant, because

&#x20;  `tenant_id = current_setting('app.current_tenant')` never matches

&#x20;  `NULL`.

2. **Seeding would fail** because the migration inserts rows with

&#x20;  `tenant_id = NULL` and the `WITH CHECK` clause would reject them.

3. Every plan lookup in the app would need to bypass RLS, which

&#x20;  defeats the purpose of having RLS in the first place.



`subscriptions` is different. Each subscription row belongs to exactly

one tenant, and it's the kind of data (billing status, plan choice) a

tenant shouldn't be able to see for any other tenant. It requires

strict RLS like every other tenant-scoped table.



---



## Decision



**Three explicit decisions:**



### 1. `plans` is not RLS-protected



The table is platform-scoped. Its rows are a shared catalogue. Access

is controlled by:



- Route decorators (`@require_permission(PLANS_READ / PLANS_WRITE)`).

- The `sacco` role's grants (only SELECT/INSERT/UPDATE/DELETE, no

&#x20; superuser).



RLS is disabled on `plans` in migration `0006_plans`:



```python

# No ALTER TABLE plans ENABLE ROW LEVEL SECURITY.

```



### 2. `plan_features` is not RLS-protected



Same reasoning as `plans`. It is a child of `plans` (FK with

`ON DELETE CASCADE`) and shares the same scope.



### 3. `subscriptions` IS RLS-protected



Subscriptions are tenant data. The migration enables RLS exactly as for

any other tenant-scoped table:



```sql

ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;

ALTER TABLE subscriptions FORCE ROW LEVEL SECURITY;

CREATE POLICY subscriptions_tenant_isolation ON subscriptions

&#x20; USING (tenant_id = current_setting('app.current_tenant', true)::bigint)

&#x20; WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint);

```



`app/conftest.py` includes `subscriptions` in `TENANT_TABLES` so the

test fixture mirrors production behavior.



---



## Consequences



### Positive



- **Plans are readable by every tenant.** The pricing page, upgrade

&#x20; flow, and platform admin console work without any bypass.

- **Seeding works.** The migration inserts the four default plans with

&#x20; `tenant_id` unset, and RLS doesn't interfere.

- **Tenant isolation for subscriptions is preserved.** A tenant cannot

&#x20; see another tenant's subscription via any query.

- **Simpler mental model.** Same reasoning as ADR-0011 for `roles`:

&#x20; shared platform data is not protected by tenant-scoped RLS; only

&#x20; tenant data is.



### Negative



- **Two more tables are unprotected.** If an application bug allowed a

&#x20; tenant to modify `plans`, all tenants would be affected. Mitigation:

&#x20; - Only `tenant_admin` (temporarily) and `platform_admin` (later)

&#x20;   have `plans.write`.

&#x20; - Writes to `plans` and `plan_features` are audited via the

&#x20;   `AuditLog` events (the `AUDITED_TABLES` set in

&#x20;   `app/core/security/audit.py` should be extended to include them

&#x20;   in a follow-up).

&#x20; - The admin UI is behind `@require_permission(PLANS_WRITE)`.

- **A future custom-plans feature cannot live in `plans`.** If a

&#x20; specific tenant ever needs a bespoke plan, it must go in a separate

&#x20; table (`tenant_plans`) with strict RLS.



### Neutral



- `plans` has 4 rows and `plan_features` has \~20 rows. There is no

&#x20; performance concern from leaving them unprotected.



---



## Where this fits in the RLS landscape



After Phase 1 Part 1, the RLS map looks like this:



| Table | RLS | Reason |

|---|---|---|

| `tenants` | no | Root table |

| `tenant_configs` | yes | Tenant data |

| `tenant_domains` | yes | Tenant data |

| `tenant_feature_flags` | yes | Tenant data |

| `roles` | no | System catalogue (ADR-0011) |

| `branches` | yes | Tenant data |

| `users` | yes | Tenant data |

| `user_sessions` | yes | Tenant data |

| `password_resets` | yes | Tenant data |

| `audit_log` | yes (permissive) | Mixed |

| `gl_accounts` | yes | Tenant data |

| **`plans`** | **no** | **Platform catalogue (this ADR)** |

| **`plan_features`** | **no** | **Platform catalogue (this ADR)** |

| **`subscriptions`** | **yes** | **Tenant data** |

| `alembic_version` | no | Alembic internal |



---



## Alternatives rejected



### Alternative A — Permissive RLS policy on `plans`



Make the `plans` policy accept `NULL`:



```sql

USING (tenant_id IS NULL OR tenant_id = current_setting('app.current_tenant', true)::bigint)

```



Rejected because:



- It introduces a special case where there is nothing to filter.

- Anyone with `INSERT` on `plans` could add arbitrary catalogue rows.

- The pattern was already rejected for `roles` in ADR-0011.



### Alternative B — Assign every tenant its own copy of each plan



On tenant creation, insert four rows into a tenant-scoped `plans` table.



Rejected because:



- Duplicates 4 rows per tenant, plus \~20 features per tenant.

- Any plan change (name, price, limit) becomes a migration touching

&#x20; every tenant.

- A global "current price of Standard plan" query becomes impossible

&#x20; without aggregation.



### Alternative C — Put subscriptions in a separate database



Rejected because it splits tenant data across databases, complicating

backups, migrations, and reporting. `subscriptions` is small and

belongs with the rest of the tenant's data.



---



## Future evolution



When the **platform admin console** arrives (Phase 1 Part 4), it will

introduce a `platform_admin` role. At that point:



- `plans.write` will be moved from `tenant_admin` to `platform_admin`.

- `plans.read` may be kept on `tenant_admin` (so a tenant can see the

&#x20; plans available to upgrade to) or moved entirely to `platform_admin`

&#x20; and replaced with a read-only public plan list on the pricing page.

- The decision is deferred to Part 4.



If a tenant ever needs a bespoke plan, we'll create a

`tenant_plans` table with strict RLS (a per-tenant override of the

shared plan), leaving the shared `plans` catalogue intact.



---



## Implementation snapshot



| File | Change |

|---|---|

| `migrations/versions/0006_plans.py` | Creates the three tables; no RLS on `plans`/`plan_features`; RLS on `subscriptions` |

| `app/platform/plans/models.py` | `Plan`, `PlanFeature`, `Subscription` |

| `app/core/security/rbac.py` | `plans.read`, `plans.write` on `tenant_admin` (temporarily) |

| `app/conftest.py` | `subscriptions` in `TENANT_TABLES`; `plans`/`plan_features` excluded |

| `docs/06_data_model.md` | RLS map includes the three tables |

| `docs/07_multi_tenancy.md` | Same |



Verified:



```sql

SELECT tablename, rowsecurity FROM pg_tables

&#x20;WHERE schemaname='public'

&#x20;  AND tablename IN ('plans','plan_features','subscriptions');

-- plans          | f

-- plan_features  | f

-- subscriptions  | t

```



Reads work for every tenant:



```sql

SELECT code, name FROM plans ORDER BY sort_order;

-- free | Free

-- standard | Standard

-- premium | Premium

-- enterprise | Enterprise

```



Cross-tenant subscription read blocked:



```sql

-- As tenant 1, cannot see tenant 2's subscription

SET app.current_tenant = 1;

SELECT * FROM subscriptions WHERE tenant_id = 2;   -- returns 0 rows

```



---



## Revisit criteria



This decision should be revisited if:



- A tenant must have a bespoke plan. → Introduce `tenant_plans` with

&#x20; strict RLS.

- A compliance requirement forces platform-scoped tables to be

&#x20; isolated per tenant. → Unlikely; would require sharding.

- The `plans` table grows beyond \~50 rows and becomes a de-facto

&#x20; tenant-specific catalogue. → Reconsider the model.



---



## References



- ADR-0002 — Multi-tenancy via shared DB + RLS

- ADR-0011 — `roles` is not RLS-protected

- ADR-0012 — `SET LOCAL app.current_tenant` via interpolated integer

- `docs/06_data_model.md` — RLS map

- `docs/07_multi_tenancy.md`

- `migrations/versions/0006_plans.py`

- `app/platform/plans/models.py`

- PostgreSQL docs: Row Security Policies

