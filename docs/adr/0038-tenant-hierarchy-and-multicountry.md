# ADR-0038: Tenant Hierarchy and Multi-Country Reserved Columns

- **Status:** Accepted (2026-11-05). Reserve-columns decision; migration `0025_tenant_columns` implements the three reserved columns.
- **Date:** Phase 4 planning
- **Deciders:** Architect, Tech Lead, Product Owner
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS) — the isolation
    model these columns sit on top of
  - ADR-0013 (`plans` and `plan_features` are not RLS-protected) —
    the platform-scoped table pattern
  - ADR-0017 (platform admin role split) — the platform staff model
  - `docs/29_phase4_scope_amendments.md` §5.1 — the decision
    record this ADR formalises
  - `docs/27_lender_edition_note.md` — the analysis that first
    named the "design for the next shape" discipline
  - `docs/01_vision_scope.md` — the roadmap's v1.5 union item and
    v2 multi-country item

---

## Context

The platform is built for flat tenancy. Every tenant is a SACCO,
a group, or a hybrid; every tenant has equal standing; no tenant
is above another. This is correct for the current market — the
platform has not launched, no union tenant exists, no non-Ugandan
tenant exists.

The roadmap (`docs/01_vision_scope.md` §7.3, deferred items)
identifies two future capabilities that change this:

1. **SACCO unions and umbrella bodies** (v1.5). A union aggregates
   20–100 SACCOs, pushes common products down, and consolidates
   regulatory reporting. This requires a tenant hierarchy: a union
   tenant that has SACCO tenants as children.

2. **Regional expansion** (v2). Kenya, Tanzania, Rwanda. Each has
   a different regulator, different ID validation, different
   phone format, different mobile money providers. This requires a
   per-tenant country attribute.

Both of these can be added at their respective versions with a
migration. The question is not *whether* they can be added — they
can. The question is what it costs to add them *later*, versus
what it costs to reserve the schema *now*.

### What the retrofit costs

Adding `parent_tenant_id` and `country_code` to `tenants` in two
years:

- **A migration on the `tenants` table with active tenants.** The
  table is small (hundreds to thousands of rows), so the migration
  itself is trivial. Not the concern.
- **A review of every query that assumes flat tenancy.** The
  resolver, the RLS policies, the audit-log attribution, the
  billing module, the platform admin console — every one of them
  was written assuming a tenant has no parent. Each must be
  re-examined. This is the expensive part.
- **A data backfill decision.** For existing tenants, what is
  `country_code`? `'UG'`, obviously — but that assumption must be
  verified with each tenant, not guessed.
- **Coordinated release.** The migration and the code that reads
  the new columns ship together. No tenant can be left on the old
  schema for a window.

Estimated effort: **two weeks** of focused work plus a release
management exercise.

### What reservation costs

Adding three columns today, before Phase 4:

- A migration `0025_tenant_columns` that adds three columns with
  defaults.
- One model edit in `app/platform/tenants/models.py`.
- One documentation edit in `docs/06_data_model.md`.
- No code reads the columns. Nothing tests them beyond the
  schema-drift check that already exists.

Estimated effort: **two hours**.

The asymmetry is the point. Three columns that nothing reads are
cheap now and expensive later. The rule the lender-edition note
established applies:

> Keep the door open with cheap decisions made at the right time.

This ADR reserves the door.

### What reservation is not

Reserving the schema is not the same as building the feature. After
`0025_tenant_columns`:

- No union tenant can be created.
- No child tenant is possible.
- No regulator other than UMRA is supported.
- No UI reads `country_code` or `entity_type`.

The columns exist, default sensibly, and are inert. The features
that use them are separate, versioned, and not in scope.

---

## Decision

### D1 — Three columns on `tenants`

Migration `0025_tenant_columns` adds:

| Column | Type | Nullable | Default | Constraint |
|---|---|---|---|---|
| `country_code` | `VARCHAR(2)` | NOT NULL | `'UG'` | — |
| `entity_type` | `VARCHAR(20)` | NOT NULL | `'sacco'` | `CHECK (entity_type IN ('sacco', 'group', 'union', 'platform'))` |
| `parent_tenant_id` | `BIGINT` | NULL | — | FK → `tenants.id` ON DELETE SET NULL |

Plus two indexes:

- `ix_tenants_country_code` on `country_code`
- `ix_tenants_parent_tenant_id` on `parent_tenant_id`

### D2 — `country_code` is a tenant attribute, not a deployment concern

`country_code` holds an ISO 3166-1 alpha-2 code. `'UG'` for
Uganda, `'KE'` for Kenya, `'TZ'` for Tanzania, `'RW'` for Rwanda.

The default `'UG'` is applied to every existing row. It is
accurate: every tenant on the platform is Ugandan.

The column exists so that a future feature can branch on it —
phone format, ID validation rules, regulator template selection,
default currency — without a schema change. Today, nothing
branches on it.

**Why not a separate `countries` table?** A reference table would
add a join for every read that wants a country attribute (a name,
a currency, a phone format), for the benefit of normalisation that
four or five values do not warrant. When the platform has twelve
countries and each carries a configuration blob, a `countries`
table becomes the right shape. Today, a two-character string is
enough.

### D3 — `entity_type` describes the tenancy shape

`entity_type` is orthogonal to `edition`:

| Column | Describes | Values |
|---|---|---|
| `edition` | Which product module set the tenant uses | `sacco`, `group`, `hybrid` |
| `entity_type` | What shape the tenancy takes | `sacco`, `group`, `union`, `platform` |

The two overlap on `sacco` and `group` because the common case is
a flat tenant with the matching edition. They diverge on:

- `entity_type = 'union'` — a parent tenant that has children.
  It may have `edition = 'sacco'` because it operates like a
  SACCO.
- `entity_type = 'platform'` — reserved for a future platform-
  level tenant. Currently unused. The platform is not a tenant.

The `CHECK` constraint enforces the closed set. A future addition
widens the constraint in a migration; it does not break the
current one.

**Why not derive `entity_type` from `parent_tenant_id`?** A
tenant with no parent and no children is flat. A tenant with
children is a union. The derivation works, but it makes the type
ambiguous during transitions: a newly created union has no
children yet. `entity_type` makes the intent explicit at creation
time. It is three characters of storage for a clearer model.

### D4 — `parent_tenant_id` is a nullable self-referential FK

A tenant may have at most one parent. A tenant may have zero or
more children (implicit — the FK is on the child).

`ON DELETE SET NULL` — if a parent tenant is ever deleted, its
children become orphans (flat tenants) rather than being deleted
in a cascade. Deleting a SACCO because its union was dissolved
would be catastrophic. Orphaning is the correct behaviour.

The reference is self-referential: `tenants.parent_tenant_id`
points at `tenants.id`. No circular dependency risk beyond the
usual one: a tenant cannot be its own parent, but the CHECK for
that is deferred (see D6).

### D5 — The RLS policy is unchanged

`tenants` is not RLS-protected (ADR-0002 §5; it is the root
table). The three new columns do not change this.

RLS on *tenant-scoped tables* is unchanged. When a child tenant
exists, a query running in the child's context sees only the
child's rows, exactly as today. A query running in the parent's
context sees only the parent's rows. Hierarchy-aware RLS — where
a union can read its children's data — is a future decision that
this ADR does not make.

Reserving the columns does not commit the platform to any
particular RLS interpretation of hierarchy. When the union
feature lands (v1.5), that ADR makes the RLS decision.

### D6 — Two checks are deferred

Two invariants cannot be enforced by the database schema alone:

1. **A tenant cannot be its own parent.**
   `CHECK (parent_tenant_id <> id)` is not possible in PostgreSQL
   — a CHECK constraint cannot reference the row's own `id`
   column in this way. Enforcement is deferred to the service
   layer (`TenantService`), and the invariant is documented here
   so the service knows to enforce it.

2. **A cycle is not possible** (`A → B → C → A`). Deeper than one
   level. Same reason: no per-row CHECK can span multiple rows.
   Enforcement is deferred. A future `TenantService` method will
   walk the ancestor chain on every write and refuse a cycle.

Neither invariant can be violated today: `parent_tenant_id` is
never written. Both become enforceable when the union feature
lands. The ADR records them now so the feature does not ship
without them.

### D7 — No code reads the columns

After `0025_tenant_columns`:

- No service reads `country_code`.
- No service reads `entity_type`.
- No service reads `parent_tenant_id`.
- No route, template, or permission references any of them.

The only touchpoints are:

- The `Tenant` model in `app/platform/tenants/models.py` declares
  the columns so that the schema-drift test
  (`tests/architecture/test_schema_matches_migrations.py`)
  passes.
- The migration creates them.

This is deliberate. The columns are inert by design.

---

## Consequences

### Positive

- **The retrofit cost is eliminated.** When the union feature and
  the multi-country feature land, they do not require a migration
  on `tenants` with active tenants. They read existing columns.
- **The RLS review is deferred, not avoided.** Adding the columns
  now does not force a hierarchy-aware RLS decision. When that
  decision is made, it is a fresh one, not a rescue.
- **The cost is trivial.** Three columns on a table with tens or
  hundreds of rows. Two hours of work, one migration, one model
  edit, one documentation edit.
- **The alternative is worse.** Two weeks of retrofit in two
  years, plus the coordinated release.
- **The pattern repeats.** The lender-edition note established
  "make cheap forward-looking decisions at the right time." This
  ADR applies that pattern to tenancy.

### Negative

- **Three unused columns.** A reader of `models.py` sees them and
  wonders why they exist. Mitigation: the model carries a comment
  pointing at this ADR; the ADR is in the standard location.
- **A schema-drift risk that is not visible.** If a future
  migration forgets to update the model, the drift test catches
  it — but the test is a Phase 3 deliverable and Phase 4 does not
  rely on it. Mitigation: the drift test exists and runs.
- **The columns must be populated on tenant creation.** The
  provisioning code (`provision_tenant`) does not currently pass
  them. The database defaults apply. If a future provisioning
  path wants to set them, it must be taught. Mitigation: the
  defaults are correct for every tenant that exists or will exist
  in the next two years.
- **A multi-country feature still requires real work.** The
  column is a placeholder, not a solution. The country-specific
  phone format, ID validation, regulator template, currency
  default — all still to be built in v2. The column removes the
  schema migration, not the feature.

### Neutral

- **The migration is reversible.** Downgrade drops the three
  columns and two indexes. Nothing depends on them, so nothing
  breaks.
- **The migration is idempotent-enough.** A partial application
  is not a normal failure mode for Alembic; the migration is
  linear and single-headed. No special handling.
- **No test is added beyond the drift test.** The columns are
  inert, so there is nothing to test. The drift test confirms the
  model matches the migration.

---

## Alternatives rejected

### A — Wait until v1.5 and v2

Add the columns when the features that need them are built.

**Rejected.** The retrofit is 20× the cost of the reservation.
The lender-edition note made this argument in Phase 3 planning
and it was correct then; it is correct now.

### B — Add only `country_code`, defer hierarchy

Split the reservation: country now, hierarchy later.

**Considered.** `country_code` is the more likely column to be
read first (a multi-country feature is v2; a union is v1.5). But
the same argument applies to both: the retrofit cost is
disproportionate to the reservation cost. Splitting them means
two migrations, two model edits, two documentation edits — the
work is not halved.

**Rejected** for consistency. Both columns land together.

### C — A separate `tenant_hierarchy` table

Represent the parent-child relationship in its own table with
`parent_id`, `child_id`, `relationship_type`. Allows many
parents in the future; allows multiple relationship types.

**Rejected for Phase 4.** The current need is one parent per
child. A `parent_tenant_id` column is simpler and directly
expresses the invariant. A future ADR can move to a separate
table if multiple parents become necessary.

### D — A separate `tenants_meta` table

Keep `tenants` minimal; put extended attributes in a 1:1
companion table.

**Rejected.** A 1:1 companion table adds a join for every read
that wants an extended attribute, for the benefit of keeping the
main table lean. `tenants` is small and slow-growing; the lean
argument does not apply. The columns belong on `tenants`.

### E — A PostgreSQL enum for `entity_type`

Use `CREATE TYPE entity_type_enum AS ENUM (...)`. Cleaner in the
database.

**Rejected.** Adding a value to a Postgres enum requires `ALTER
TYPE ... ADD VALUE`, which in older Postgres versions could not
run inside a transaction. `VARCHAR` with a `CHECK` constraint is
easier to migrate and equally safe. This matches the pattern
established in ADR-0023 (`members.status`) and used throughout
the codebase.

### F — A PostgreSQL enum for `country_code`

A closed set of ISO codes is tempting.

**Rejected.** ISO 3166 is a large list and changes occasionally.
A two-character string with an application-layer validation (when
the feature lands) is simpler than maintaining the enum.

### G — Derive hierarchy from a materialised path

Store the ancestor chain as an array (`path[1..n]`), enabling
fast subtree queries.

**Rejected for Phase 4.** No subtree query exists yet. The path
column would be dead weight until the union feature lands, and
maintaining it correctly (on moves, on parent deletion) is real
work. `parent_tenant_id` is enough for the reservation.

---

## Implementation snapshot

Files affected by migration `0025_tenant_columns`:

| File | Role |
|---|---|
| `migrations/versions/0025_tenant_columns.py` | Adds three columns, two indexes, one FK, one CHECK |
| `app/platform/tenants/models.py` | `Tenant` gains the three columns and the CHECK |
| `docs/06_data_model.md` | The `tenants` table gains the three columns |
| `tests/architecture/test_schema_matches_migrations.py` | Already covers drift; no new test |

**No other file changes.** No service, no route, no template, no
test beyond the existing drift check.

The migration's `upgrade()` is:

```python
op.add_column(
    "tenants",
    sa.Column(
        "country_code", sa.String(2),
        nullable=False, server_default="UG",
    ),
)
op.add_column(
    "tenants",
    sa.Column(
        "entity_type", sa.String(20),
        nullable=False, server_default="sacco",
    ),
)
op.add_column(
    "tenants",
    sa.Column(
        "parent_tenant_id", sa.BigInteger(),
        sa.ForeignKey(
            "tenants.id",
            ondelete="SET NULL",
            name="fk_tenants_parent_tenant",
        ),
        nullable=True,
    ),
)

op.create_check_constraint(
    "ck_tenants_entity_type",
    "tenants",
    "entity_type IN ('sacco', 'group', 'union', 'platform')",
)

op.create_index(
    "ix_tenants_country_code", "tenants", ["country_code"],
)
op.create_index(
    "ix_tenants_parent_tenant_id", "tenants", ["parent_tenant_id"],
)