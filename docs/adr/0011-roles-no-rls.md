# ADR-0011: The `roles` Table Is Not RLS-Protected



- **Status:** Accepted, implemented in Phase 0

- **Date:** Phase 0 sign-off

- **Deciders:** Architect, Tech Lead

- **Related:** ADR-0002 (multi-tenancy), ADR-0012 (SET LOCAL)



---



## Context



Every tenant-scoped table in SACCO MIS is protected by Postgres

Row-Level Security (see ADR-0002). The isolation policy is:



```sql

USING (tenant_id = current_setting('app.current_tenant', true)::bigint)

WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint)

```



This is correct for tables whose rows belong to **exactly one tenant**.



The `roles` table is different. It holds the **system catalogue** of

standard roles used by every tenant:



```

tenant_admin, manager, accountant, loan_officer, teller,

auditor, member,

group_chair, group_secretary, group_treasurer

```



These roles are the same for every tenant. Their `tenant_id` column is

`NULL` because they are not tenant data — they are platform data.



When RLS was first enabled on `roles` (migration `0002_rls_policies`),

tenant provisioning failed with:



```

psycopg.errors.InsufficientPrivilege:

new row violates row-level security policy for table "roles"

```



The insert had `tenant_id = NULL`. The policy compared `NULL = <current>`,

which is `NULL` (falsy in a policy), so the insert was rejected.



The same problem occurs on reads: every tenant's session needs to see

the standard roles when rendering the user management UI. Under a strict

policy, the rows are invisible.



---



## Decision



**Do not enable Row-Level Security on the `roles` table.** The table is

platform-level, its rows are shared, and access is controlled by the

application and by the `sacco` role's grants.



Concretely:



- Migration `0004_roles_no_rls.py` removes the policy and disables RLS

&#x20; on `roles`:



&#x20; ```sql

&#x20; DROP POLICY IF EXISTS roles_tenant_isolation ON roles;

&#x20; ALTER TABLE roles DISABLE ROW LEVEL SECURITY;

&#x20; ```



- `0002_rls_policies.py` is updated so **fresh installs** never enable

&#x20; RLS on `roles` in the first place. The exclusion is documented in a

&#x20; comment in that file.



- `app/conftest.py` excludes `roles` from its `TENANT_TABLES` list so

&#x20; the test fixture mirrors production.



- The system roles are seeded by `flask seed-platform`, which runs as the

&#x20; `sacco` role and can insert `tenant_id = NULL` rows because RLS no

&#x20; longer applies.



---



## Consequences



### Positive



- **Provisioning works.** `provision_tenant` can insert the standard

&#x20; roles during tenant creation without any special-casing.

- **Reads work for every tenant.** The `identity` blueprint can list the

&#x20; roles without needing to bypass RLS.

- **Simplicity.** No special "shared rows" case in the RLS policy. The

&#x20; policy contract is uniform for every table that has one.



### Negative



- **One table is unprotected.** If an application bug allowed a tenant

&#x20; to modify `roles`, all tenants would be affected. Mitigation:

&#x20; - No route in Phase 0 allows editing `roles`.

&#x20; - Phase 1 will add role management with a `@require_permission("platform.roles.write")` decorator, restricted to platform admins.

&#x20; - An audit entry is written for any write to `roles`.

- **Custom tenant roles cannot live in `roles`.** Tenants that want

&#x20; their own role definitions need a separate table (see below).



### Neutral



- The `roles` table is small (10 rows) and rarely written. Its read path

&#x20; is not a performance concern.



---



## What "system catalogue" means here



Two categories of tables exist in the platform:



| Category | `tenant_id` | RLS? | Example |

|---|---|---|---|

| Tenant data | Always non-NULL | Yes — strict | `members`, `loans`, `savings_accounts` |

| Shared platform data | Always NULL | No | `roles` |

| Mixed (platform + tenant) | NULL or value | Yes — permissive | `audit_log` |



- **Tenant data** must not be visible to other tenants. RLS is the hard

&#x20; guarantee.

- **Shared platform data** is not tenant-specific; every tenant sees the

&#x20; same rows. RLS does not apply.

- **Mixed tables** allow NULL (platform events) and non-NULL (tenant

&#x20; events) rows in the same table. The policy is permissive:



&#x20; ```sql

&#x20; USING (tenant_id IS NULL OR tenant_id = current_setting(...)::bigint)

&#x20; ```



&#x20; `audit_log` is the only mixed table in Phase 0. Platform-level events

&#x20; (e.g. tenant provisioning) have `tenant_id = NULL`; tenant-level events

&#x20; have a value.



---



## Alternatives rejected



### Alternative A — Give `roles` a permissive policy



Make the `roles` policy accept NULL:



```sql

USING (

&#x20; tenant_id IS NULL

&#x20; OR tenant_id = current_setting('app.current_tenant', true)::bigint

)

WITH CHECK (

&#x20; tenant_id IS NULL

&#x20; OR tenant_id = current_setting('app.current_tenant', true)::bigint

)

```



This works for reads and provisioning. It was **not chosen** because:



- It introduces a "special case" RLS policy on a table whose rows are

&#x20; never tenant-specific. RLS exists to filter tenant rows; there is

&#x20; nothing to filter here.

- Anyone with `INSERT` on `roles` can add arbitrary system roles to

&#x20; every tenant. Keeping the table simple and controlling access at the

&#x20; application layer is clearer.

- The pattern (permissive NULL) is correct for `audit_log`, but

&#x20; `audit_log` genuinely contains a mix. `roles` does not.



### Alternative B — Seed roles as a tenant-scoped copy



On tenant creation, insert a full copy of the standard roles with that

tenant's `id`. Then a strict RLS policy works.



Rejected because:



- Duplicates 10 rows per tenant (fine for hundreds, wasteful at

&#x20; thousands of tenants).

- Renaming a role becomes a migration that must touch every tenant's

&#x20; copy.

- A role rename would need a data migration with no clear atomicity

&#x20; across tenants.

- The natural model for a shared catalogue is one shared table.



### Alternative C — Disable RLS everywhere for shared tables



Rejected because it would also disable RLS on `audit_log`'s platform

events, removing protection for tenant rows.



---



## Phase 2 follow-up: custom tenant roles



Phase 2 will introduce **custom roles per tenant**. These will live in a

new table `tenant_roles` with:



- `tenant_id BIGINT NOT NULL`

- **Strict RLS**, identical to `members` and other tenant data.

- A foreign key to `roles.id` only for the base role, or a completely

&#x20; independent definition (decision deferred to Phase 2).



The `roles` table remains the platform catalogue for the standard 10

roles. `tenant_roles` extends it. This keeps the RLS contract clean:

the shared catalogue is unprotected, tenant-specific data is protected.



---



## Implementation snapshot



| File | Change |

|---|---|

| `migrations/versions/0002_rls_policies.py` | `roles` removed from `TENANT_TABLES` |

| `migrations/versions/0004_roles_no_rls.py` | Drops the policy and disables RLS on `roles` |

| `app/conftest.py` | `roles` removed from `TENANT_TABLES` |

| `docs/07_multi_tenancy.md` | Documents the exception in the RLS table |



Verified:



```sql

-- roles has RLS disabled

SELECT tablename, rowsecurity FROM pg_tables

&#x20;WHERE schemaname='public' AND tablename='roles';

-- roles | f



-- provisioning succeeds

flask seed-demo-tenant

-- Demo tenant ready. Login: admin@demo.ug / demo-password-1



-- every tenant sees all standard roles (10)

SET app.current_tenant = 1;

SELECT COUNT(*) FROM roles;   -- 10

```



---



## Revisit criteria



This decision should be revisited if:



- A tenant must be able to **create its own roles** without sharing them.

&#x20; (Phase 2 introduces `tenant_roles`, which resolves this without

&#x20; changing `roles`.)

- The `roles` table grows beyond tens of rows, indicating tenant-specific

&#x20; entries are being inserted.

- Compliance requires that role definitions themselves be isolated per

&#x20; tenant. (Unlikely — roles are a system concept.)



---



## References



- ADR-0002 — Multi-tenancy via shared DB + RLS

- ADR-0012 — `SET LOCAL app.current_tenant` via interpolated integer

- `docs/07_multi_tenancy.md`

- `migrations/versions/0002_rls_policies.py`

- `migrations/versions/0004_roles_no_rls.py`

- `app/conftest.py`

- PostgreSQL docs: Row Security Policies

