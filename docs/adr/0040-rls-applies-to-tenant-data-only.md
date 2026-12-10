# ADR-0040 — RLS applies to tenant data, not to global routing or invariant tables

**Status:** Accepted
**Date:** 2026-10-17
**Supersedes:** none
**Related:** ADR-0011 (roles catalogue), ADR-0017 (platform staff),
            ADR-0028 (GL placement), migration 0024, migration 0028

## Context

Row-level security in this system is a *per-tenant* boundary. The
policy on a tenant table compares `tenant_id` against
`app.current_tenant`. That is the right tool when every read of the
table occurs inside a tenant context and every row belongs to exactly
one tenant.

Two tables do not fit that shape:

- **`audit_log`.** It carries a global hash chain. Verifying the chain
  requires reading rows across all tenants. Migration `0024` removed
  RLS; every reader became trivial and the chain test simplified to a
  segment-scoped read.

- **`tenant_domains`.** The domain resolver reads it *before any
  tenant context exists* — the request that resolves
  `<slug>.<BASE_DOMAIN>` to a tenant has no tenant yet, by definition.
  The policy can only be satisfied by a platform-admin escape clause,
  which every resolver read must carry. Domain names are not
  confidential: they arrive in the `Host` header on every request. The
  table's real invariant is *global uniqueness of `domain`*, which is a
  cross-tenant constraint that RLS cannot express. That is what the
  unique index is for.

The two cases share a diagnosis: **the table's integrity constraint is
global; RLS is per-tenant; the two are structurally at odds.**

## Decision

A table carries RLS if and only if **every read of it can be scoped to
a tenant by construction**. Two categories of table therefore carry no
RLS:

1. **Global-invariant tables** — tables whose correctness depends on
   reading rows across tenants (`audit_log`).
2. **Pre-context routing tables** — tables read before a tenant context
   exists (`tenant_domains`).

For both categories:

- Write access is enforced at the application layer, via a permission
  declared in `app/core/security/rbac.py` and recorded in the catalogue
  in `docs/22_expanded_repository_tree.md`.
- The table's cross-tenant integrity constraint is a database
  constraint (unique index, foreign key), not a policy.
- The removal is recorded in an ADR and in the RLS map
  (`docs/23_handoff.md` §10).

## Consequences

- `tenant_domains` no longer requires an escape clause on every
  resolver read. The `include_all_tenants=True` workaround and the
  `app.is_platform_admin` GUC dance go away for this table.
- A tenant-scoped session can read all domain rows. This is expected
  and is covered by a test so it does not get "fixed" back.
- The `TENANT_TABLES` list in `app/conftest.py` loses `tenant_domains`.
  The central wipe is unaffected: the row is still deleted in FK order.
- **This ADR is not a licence to drop RLS elsewhere.** A table carrying
  real tenant data — member PII, balances, transactions — keeps RLS. If
  a future table's reads *can* be scoped to a tenant, they must be.
  The test is: "can every read of this table name the tenant in the
  WHERE clause before the read executes?" If yes, it gets RLS.