# ADR-0002: Multi-Tenancy via Shared DB + Row-Level Security

- **Status:** Accepted, implemented, verified in Phase 0
- **Date:** Phase 0 (design); updated at Phase 0 sign-off
- **Deciders:** Architect, Tech Lead
- **Related:** ADR-0011 (roles exception), ADR-0012 (SET LOCAL pattern)

---

## Context

SACCO MIS is a SaaS platform hosting two market segments:

1. UMRA-regulated Tier-4 SACCOs (100–5,000 members each).
2. Informal savings groups (10–50 members each).

Both must run from one deployment. Isolation between tenants is the
single most important security property — a leak between SACCOs would be
catastrophic (regulatory, legal, reputational).

We expect **thousands of tenants**. Two thirds will be small groups that
need to be onboarded cheaply and instantly. The remaining third will be
larger SACCOs with more demanding workloads.

Options considered:

| Option | Isolation | Cost per tenant | Ops complexity |
|---|---|---|---|
| Database per tenant | Very strong | High (provisioning, migrations, backups per DB) | High |
| Schema per tenant | Strong | Medium | Medium-High (schema migrations per tenant) |
| Shared schema + `tenant_id` + RLS | Strong when done right | Very low | Low |
| Shared schema + `tenant_id` (no RLS) | Weak — one bug leaks data | Very low | Low |

## Decision

Use a **shared database, shared schema** with a `tenant_id` on every
tenant-scoped table, and enforce isolation at **two independent layers**:

### Layer 1 — Application (SQLAlchemy)

- `TenantMixin` in `app/core/models/base.py` marks tenant-scoped models.
- A `before_flush` event stamps `tenant_id` from a contextvar on any new
  object.
- A `do_orm_execute` event injects `WHERE tenant_id = :current` on every
  SELECT touching a `TenantMixin` subclass.

### Layer 2 — Database (Postgres RLS)

- Every tenant-scoped table has `ENABLE ROW LEVEL SECURITY` and
  `FORCE ROW LEVEL SECURITY`.
- Policy:

  ```sql
  CREATE POLICY <table>_tenant_isolation ON <table>
    USING (tenant_id = current_setting('app.current_tenant', true)::bigint)
    WITH CHECK (tenant_id = current_setting('app.current_tenant', true)::bigint);
  ```

- The app connects as role `sacco`, which is **not** a superuser and does
  **not** have `BYPASSRLS`.

### Session context

Per request, `app.before_request` resolves the tenant (JWT claim →
`X-Tenant` header → subdomain → custom domain → dev fallback) and issues:

```python
db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant.id)}"))
```

`SET LOCAL` scopes the value to the current transaction only — no
leakage between requests that share a pooled connection.

Outside the request cycle (provisioning, CLI, scripts), the context must
be set explicitly.

## Consequences

### Positive

- **Cheap onboarding.** Creating a tenant is a row insert, not a
  database or schema provisioning step. A new group can sign up in
  under 10 minutes.
- **Low ops cost.** One schema to migrate. One backup policy. One set
  of metrics.
- **Strong isolation.** Even a query with a missing WHERE clause is
  stopped by RLS at the database level. Isolation does not depend on
  application correctness.
- **Cross-tenant analytics** for the platform operator is trivial —
  just connect with the superuser role.
- **Read replicas scale horizontally** — replicas see the same schema.

### Negative

- **Every new table must remember RLS.** A forgotten `ENABLE ROW LEVEL
  SECURITY` leaves the table unprotected. Mitigated by the test fixture
  `_apply_rls()` in `app/conftest.py` and by code review of migrations.
- **Noisy neighbors.** One tenant's heavy queries compete with others.
  Mitigated by per-tenant rate limits, per-tenant query timeouts, and
  (later) read-replica routing.
- **Restoring a single tenant's data is more complex** than with a
  database-per-tenant model. Mitigated by a PITR + filtered export
  procedure planned for Phase 9.
- **`SET LOCAL` cannot take bind parameters.** We interpolate a
  validated integer (see ADR-0012).

### Neutral

- The `roles` table is deliberately **not** RLS-protected (ADR-0011).
  Custom per-tenant roles will arrive in Phase 2 in a separate table.

## Implementation snapshot (Phase 0)

Verified on PostgreSQL 17 with the demo tenant:

| Verification | Result |
|---|---|
| `python -c "from app import create_app; create_app('dev')"` | `APP OK` |
| `flask db upgrade` on empty DB | clean, single head |
| `flask seed-demo-tenant` | tenant + config + roles + GL + admin created |
| `flask run` login as `admin@demo.ug` | dashboard rendered |
| `sacco` sees `users` count without context | `0` |
| `sacco` sees `users` count with `SET app.current_tenant = 1` | tenant 1's users only |
| `postgres` superuser sees `users` count | total across all tenants |
| Cross-tenant read attempt in tests | blocked |

Files:

- `app/core/models/base.py` — TenantMixin + events
- `app/core/tenancy/context.py` — contextvars
- `app/core/tenancy/resolver.py` — request-time resolution
- `app/core/tenancy/provisioning.py` — tenant bootstrap
- `app/__init__.py` — `before_request` sets DB context
- `migrations/versions/0002_rls_policies.py` — enables RLS
- `migrations/versions/0003_audit_log.py` — RLS on `audit_log`
- `migrations/versions/0005_roles_no_rls.py` — removes RLS from `roles`
- `app/conftest.py` — test-time RLS reapplication
- `tests/integration/test_multi_tenant_isolation.py`
- `tests/security/test_rls_enforced.py`

## Alternatives rejected

### Database per tenant

Rejected at the current scale. Managing hundreds of databases (migrations,
backups, monitoring, connection pools) is costly, and small groups cannot
justify it. A hybrid model can be added later for very large tenants
(Phase 3+) by routing their `DATABASE_URL` to a dedicated cluster — the
application code stays the same.

### Schema per tenant

Rejected because Alembic migrations must run per schema, which
multiplies deployment time by tenant count. Postgres tooling for
schema-per-tenant is weaker than for shared schema. The savings over
database-per-tenant are not enough to justify the operational burden.

### Shared schema without RLS

Rejected outright. A single bug (missing `WHERE`, forgot a filter on a
new query, raw SQL in a report) would leak data. RLS makes the database
enforce isolation regardless of application correctness, which is what
a regulated multi-tenant system requires.

## Revisit criteria

This decision should be revisited if:

- Any single tenant exceeds ~20% of database CPU or storage.
- Query latencies for a large tenant degrade below SLO due to noisy
  neighbors.
- Regulatory changes require physical data separation for certain
  tenants.
- Cross-region residency requirements become common.

In those cases, the shared schema remains, but that tenant's data may
be moved to a dedicated database via routing. The application code
needs no changes — only the connection URL resolver.

## References

- `docs/07_multi_tenancy.md`
- `docs/19_implementation_document.md`
- `docs/adr/0011-roles-no-rls.md`
- `docs/adr/0012-set-local-for-rls.md`
- PostgreSQL docs: Row Security Policies