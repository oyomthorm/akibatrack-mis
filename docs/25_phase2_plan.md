# Phase 2 Plan — Members + KYC

Working plan for Phase 2 of SACCO MIS. Companion to
`docs/21_development_phases.md` (the full roadmap) and
`docs/24_phase1_closure.md` (the phase that precedes this one).

**Status:** planning.
**Duration (planned):** 2 weeks.
**Migration:** `0012_members`.
**Module:** `app/tenants/members/`.
**Predecessor:** Phase 1 complete — 261 tests, head `0011_recovery_codes`.

---

## 1. Mission

Phase 2 turns a tenant from an empty shell into an institution with
people. It is the first phase that writes member PII to the database,
and the first phase that exercises the pgcrypto + blind-index layer
wired but unused since Phase 0 (ADR-0006).

Every deliverable below is derived from `docs/21_development_phases.md`
section "Phase 2 — Members + KYC" and `docs/23_handoff.md` section 7.

---

## 2. Exit criteria

Straight from the phase plan.

1. Import 1,000 members in under 30 seconds.
2. Statement matches the GL.
3. Encrypted fields retrievable only by authorized roles.
4. `member_no` unique per tenant.

Note on criterion 2: the GL service is Phase 5. The Phase 2 statement
is a member-level ledger view, not a GL reconciliation. The criterion
means the statement's arithmetic is correct against seeded
transaction data.

---

## 3. Design decisions to settle

Six questions Phase 2 raises that the existing docs do not answer.
Each one affects schema or generates an ADR. Resolve all six before
writing migration `0012_members`.

| # | Decision | Blocks | ADR |
|---|---|---|---|
| 1 | `member_no` format — `MEM-00001`? `MBR/2026/00042`? Per-tenant, per-year, or global? | `members.member_no`, generator service, unique constraint | ADR-0020 |
| 2 | NIN validation depth — format-only, checksum, or NIRA stub call? | `kyc_service` shape | ADR-0021 |
| 3 | S3 layout — single bucket with `tenant/<id>/member/<id>/<doc>` prefix, or bucket per tenant? | Presigned-URL service, lifecycle policy | ADR-0022 |
| 4 | Search fields — name only, or name + NIN + phone? | `pg_trgm` indexes, blind-index use | folded into ADR-0020 |
| 5 | Member status states — `draft/active/suspended/exited`? | `CHECK` constraint, workflow, RLS interactions | ADR-0023 |
| 6 | Excel import contract — required vs optional columns, partial-failure behaviour | `import.html`, dry-run preview, tests | folded into functional spec |

These are captured in `docs/04_functional_spec_sacco.md` (currently a
placeholder) before any code is written. This mirrors Phase 1, where
ADR-0013 preceded migration `0006_plans` and ADR-0014 preceded
`0007_billing`.

---

## 4. Parts breakdown

Phase 1 was split into 11 parts. Phase 2 is scoped at 2 weeks, so
8–10 parts is reasonable. The split below follows Phase 1's pattern
(schema, then services, then routes, then UI, then tests, then
closing sweep) and groups work by deliverable, not by file.

| # | Part | Deliverable | Depends on |
|---|---|---|---|
| 1 | Schema + numbering | Migration `0012_members`; `Member` model; `member_number_service` | ADR-0020 |
| 2 | Member CRUD | List, detail, create, edit; permissions; basic tests | Part 1 |
| 3 | KYC fields + encryption | `nin_enc`/`nin_hash`, `phone_enc`/`phone_hash`; `kyc_service` | Part 1, ADR-0006 |
| 4 | Next of kin + beneficiaries | Two child tables; inline CRUD on member detail | Part 2 |
| 5 | Document uploads | `MemberDocument`; S3 presigned URLs; upload UI | Part 3, ADR-0022 |
| 6 | NIN/NIRA + phone normalization | NIRA stub; `normalize_phone`; validator tests | Part 3 |
| 7 | Search | FTS + `pg_trgm` on name; blind-index lookup on NIN/phone | Parts 2, 3 |
| 8 | Bulk import | Excel parse; dry-run preview; commit; rate-limited | Parts 2, 3, 6 |
| 9 | Statement + membership card | PDF generation; print CSS | Part 2 |
| 10 | Closing sweep | Test coverage; docs; deprecation scan | All |

Part 10 mirrors Phase 1 Part 11: no new features, only hardening,
docs, and consistency.

---

## 5. Schema

### 5.1 Tables

All four tables are tenant-scoped, inherit `TenantMixin`, and use
strict RLS. Each is added to `TENANT_TABLES` in `app/conftest.py`.

#### `members`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_no` | `VARCHAR(20)` | Unique per tenant — format pending ADR-0020 |
| `first_name` | `VARCHAR(60)` | |
| `middle_name` | `VARCHAR(60)` | Nullable |
| `last_name` | `VARCHAR(60)` | |
| `nin_enc` | `BYTEA` | pgcrypto ciphertext (ADR-0006) |
| `nin_hash` | `CHAR(64)` | HMAC-SHA256 blind index, per-tenant key |
| `phone_enc` | `BYTEA` | |
| `phone_hash` | `CHAR(64)` | |
| `email` | `VARCHAR(120)` | Nullable, not encrypted |
| `date_of_birth` | `DATE` | |
| `gender` | `VARCHAR(10)` | |
| `address` | `VARCHAR(200)` | |
| `branch_id` | `BIGINT FK` | → `branches.id` |
| `photo_doc_id` | `BIGINT FK NULL` | → `member_documents.id` |
| `signature_doc_id` | `BIGINT FK NULL` | |
| `status` | `VARCHAR(20)` | `draft` / `active` / `suspended` / `exited` (pending ADR-0023) |
| `joined_at` | `TIMESTAMPTZ` | |
| `deleted_at` | `TIMESTAMPTZ NULL` | `SoftDeleteMixin` |
| `deleted_by` | `BIGINT NULL` | |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | |

Constraints and indexes:

- Unique: `(tenant_id, member_no)`, `(tenant_id, nin_hash)` where
  `nin_hash IS NOT NULL`.
- Indexes: `(tenant_id)`, `(tenant_id, status)`,
  `(tenant_id, last_name, first_name)`, GIN trigram on the
  full-name expression.

#### `next_of_kin`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | ON DELETE CASCADE |
| `full_name` | `VARCHAR(120)` | |
| `relationship` | `VARCHAR(40)` | |
| `phone_enc` | `BYTEA` | |
| `phone_hash` | `CHAR(64)` | |
| `address` | `VARCHAR(200)` | |
| `is_primary` | `BOOLEAN` | |

#### `beneficiaries`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | ON DELETE CASCADE |
| `full_name` | `VARCHAR(120)` | |
| `relationship` | `VARCHAR(40)` | |
| `phone_enc` / `phone_hash` | `BYTEA` / `CHAR(64)` | |
| `share_percent` | `NUMERIC(5,2)` | Sum must equal 100 per member |

#### `member_documents`

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK NOT NULL` | |
| `member_id` | `BIGINT FK` | |
| `kind` | `VARCHAR(30)` | `nin_card`, `photo`, `signature`, `other` |
| `s3_key` | `VARCHAR(255)` | Storage path; file never in DB |
| `mime_type` | `VARCHAR(80)` | |
| `size_bytes` | `BIGINT` | |
| `checksum_sha256` | `CHAR(64)` | Tamper-evidence |
| `uploaded_by` | `BIGINT FK` | → `users.id` |
| `uploaded_at` | `TIMESTAMPTZ` | |

### 5.2 RLS

Each table gets the standard strict policy (ADR-0002, ADR-0018):

    ALTER TABLE members ENABLE ROW LEVEL SECURITY;
    ALTER TABLE members FORCE ROW LEVEL SECURITY;
    CREATE POLICY members_tenant_isolation ON members
      USING (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
      )
      WITH CHECK (
        current_setting('app.is_platform_admin', true) = 'true'
        OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
      );

None of these tables are permissive. `NULLABLE_TENANT_TABLES` is
untouched.

### 5.3 Audit

All four tables are added to `AUDITED_TABLES` in
`app/core/security/audit.py`. The audit listener picks them up
automatically; no per-route code is needed.

`nin_enc`, `nin_hash`, `phone_enc`, and `phone_hash` are added to
`SKIP_FIELDS` so that PII never lands in the audit `old_value` or
`new_value` JSON.

---

## 6. Module structure

Following `docs/18_blueprint_conventions.md` section 2 and
`docs/23_handoff.md` section 7.3.

    app/tenants/members/
    ├── __init__.py
    ├── blueprint.py
    ├── routes.py
    ├── forms.py
    ├── permissions.py
    ├── models.py               # Member, NextOfKin, Beneficiary, MemberDocument
    ├── README.md
    ├── services/
    │   ├── __init__.py
    │   ├── member_service.py
    │   ├── member_number_service.py
    │   ├── kyc_service.py
    │   ├── document_service.py
    │   ├── import_service.py
    │   └── statement_service.py
    ├── templates/members/
    │   ├── list.html
    │   ├── detail.html
    │   ├── form.html
    │   ├── import.html
    │   ├── import_preview.html
    │   ├── statement.html
    │   ├── card.html
    │   └── partials/
    │       ├── _kin_table.html
    │       ├── _beneficiaries_table.html
    │       └── _documents_table.html
    ├── static/members/
    │   └── js/import_wizard.js
    └── tests/

Cross-module dependencies:

- `app.tenants.organization` — `Branch` for `branch_id`.
- `app.tenants.identity` — `User` for `uploaded_by`.
- `app.core.security.crypto` — `blind_index`, `encrypt_sql`,
  `decrypt_sql`.
- `app.core.utils.validators` — `normalize_phone` (already exists,
  see ADR-0006).

---

## 7. Services

| Service | Responsibility |
|---|---|
| `member_number_service` | Generate the next `member_no` for a tenant. Must be atomic; the unique constraint catches races (mirrors `InvoiceService._next_invoice_number`). |
| `member_service` | CRUD; status transitions; branch assignment; soft delete. |
| `kyc_service` | Validate NIN and phone; call `blind_index`; call the NIRA stub. |
| `document_service` | Issue presigned PUT URLs; record `MemberDocument` rows; verify checksum on completion. |
| `import_service` | Parse Excel; dry-run preview; commit; report per-row errors. |
| `statement_service` | Assemble the member ledger; render PDF. |

Services never import another blueprint's models. `member_service`
calls `BranchService` for branch lookup; it does not touch
`app.tenants.organization.models` directly.

---

## 8. Routes

Prefix: `/members`. All routes are `@login_required`.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/` | `members.read` | Paginated list with filters |
| GET | `/new` | `members.write` | Create form |
| POST | `/new` | `members.write` | Create |
| GET | `/<id>` | `members.read` | Detail with kin, beneficiaries, documents |
| GET | `/<id>/edit` | `members.write` | Edit form |
| POST | `/<id>/edit` | `members.write` | Update |
| POST | `/<id>/status` | `members.write` | Status transition |
| POST | `/<id>/delete` | `members.delete` | Soft delete (rare; manager-only) |
| GET | `/<id>/statement` | `members.read` | Statement (HTML) |
| GET | `/<id>/statement.pdf` | `members.read` | Statement (PDF) |
| GET | `/<id>/card.pdf` | `members.read` | Membership card (PDF) |
| GET | `/import` | `members.import` | Upload form |
| POST | `/import/preview` | `members.import` | Dry-run parse |
| POST | `/import/commit` | `members.import` | Commit |
| GET | `/search` | `members.read` | HTMX search endpoint |

Fifteen routes. The Phase 1 platform admin console has 13; comparable.

---

## 9. Permissions

Declared in `permissions.py`, mapped in `app/core/security/rbac.py`.

| Permission | Roles |
|---|---|
| `members.read` | `tenant_admin`, `manager`, `teller`, `loan_officer`, `accountant`, `auditor` |
| `members.write` | `tenant_admin`, `manager`, `loan_officer` |
| `members.delete` | `tenant_admin`, `manager` |
| `members.import` | `tenant_admin`, `manager` |
| `members.pii.read` | `tenant_admin`, `manager` |

The last permission is new in Phase 2. Not everyone who can read a
member can see the raw NIN. The list and detail templates mask it
unless the user holds `members.pii.read`. This directly satisfies
exit criterion 3.

---

## 10. Migration `0012_members`

Contents:

1. Create `members`, `next_of_kin`, `beneficiaries`, `member_documents`.
2. Enable and force RLS on all four; create isolation policies.
3. Add unique constraints: `(tenant_id, member_no)`,
   `(tenant_id, nin_hash)`.
4. Add indexes: `(tenant_id)`, `(tenant_id, status)`,
   `(tenant_id, last_name, first_name)`, GIN trigram on the
   full-name expression.
5. Ensure `pg_trgm` is enabled (it is, per `docs/23_handoff.md`
   section 3; the migration is defensive only).
6. Reversible.

After applying:

    flask db heads        # must print one line
    flask db current      # must print 0012_members

If `flask db upgrade` silently fails, use
`python ops/scripts/migrate.py` (ADR-0015, Phase 1 Part 11).

Also update `app/conftest.py`:

    TENANT_TABLES += [
        "members",
        "next_of_kin",
        "beneficiaries",
        "member_documents",
    ]

If this is forgotten, the RLS tests will pass vacuously — the tables
will not have policies in the test DB.

---

## 11. Tests

Primary file: `tests/integration/test_members_crud.py`, plus
additions to `tests/security/`.

| Area | Test |
|---|---|
| CRUD | Create, read, update, soft delete |
| Numbering | Sequential per tenant; unique across tenants; yearly reset if applicable |
| RLS | Tenant A cannot read Tenant B's member |
| PII | `nin_enc` is ciphertext at rest; `nin_hash` matches `blind_index`; decrypt requires `members.pii.read` |
| Search | Name search via `pg_trgm`; NIN search via blind index; RLS still applies |
| Import | 1,000 rows in under 30 seconds (exit criterion); dry-run produces no writes; partial failure reports row numbers |
| Statement | Arithmetic correct against seeded transactions |
| Card | PDF renders; no PII leak in metadata |
| Audit | Every write produces an audit row; `nin_enc` and friends absent from snapshots |

Target: 40–60 new tests, bringing the suite from 261 to approximately
300–320. Exact number is whatever falls out of coverage of the above.

---

## 12. Explicit non-goals

Phase 2 does not:

- Create savings accounts. That is Phase 3.
- Create loans. That is Phase 4.
- Post anything to the GL. The `gl_accounts` table stays schema-only.
- Add a member portal login. That is Phase 8.
- Add NIRA production integration. The stub is a stub.
- Add USSD or SMS to members. That is Phase 7.
- Add group-specific workflows (cycles, meetings). That is Phase 6.

Naming a non-goal is as important as naming a goal. Phase 1's
closure document follows this pattern; Phase 2 should too.

---

## 13. Deliverables mapped to exit criteria

| Exit criterion | Delivered by |
|---|---|
| Import 1,000 members in under 30 seconds | Part 8 — `import_service`, batch insert, tuned batch size |
| Statement matches the GL | Part 9 — `statement_service` plus tests |
| Encrypted fields retrievable only by authorized roles | Part 3 — `nin_enc` and `phone_enc` plus the `members.pii.read` gate |
| `member_no` unique per tenant | Part 1 — unique constraint plus `member_number_service` |

Every criterion traces to a specific part. If a part is cut, a
criterion breaks. That is the reason for the part structure.

---

## 14. Docs to update on completion

| File | Change |
|---|---|
| `docs/06_data_model.md` | Move section 13 entries for the four tables into the schema body; add `0012_members` to section 16 |
| `docs/20_repository_structure.md` | Mark `app/tenants/members/` present; update test counts |
| `docs/22_expanded_repository_tree.md` | Same |
| `docs/23_handoff.md` | Roll to Phase 3; new head `0012_members`; new test count |
| `docs/21_development_phases.md` | Mark Phase 2 Complete; add part-by-part detail mirroring Phase 1 |
| `docs/24_phase2_closure.md` | New — mirrors `docs/24_phase1_closure.md` |
| `CHANGELOG.md` | New `## [v0.12.0-phase2]` section |
| `docs/adr/` | ADR-0020 through ADR-0023 as listed in section 3 |
| `app/tenants/members/README.md` | New — responsibilities, models, routes, permissions |

---

## 15. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Numbering race under concurrent inserts | Medium | Unique constraint plus retry-on-`IntegrityError` (mirrors ADR-0014) |
| Excel import memory blow-up on large files | Medium | Streaming parse (openpyxl read-only mode); batch inserts |
| S3 not available in dev | High | Local filesystem fallback behind the same `document_service` interface |
| PII leaking into logs or audit | Medium | `SKIP_FIELDS` in audit; scrub in logging; tested explicitly |
| NIRA stub mocking the wrong shape | Medium | Keep the stub's interface close to the eventual Phase 8 real API |
| `pg_trgm` index performance at scale | Low | Per-tenant partial indexes; BRIN on `created_at` if list grows |
| Test suite runtime creeping up | Medium | Bulk-import test runs once, not per assertion |

---

## 16. Recommended sequence

1. Decisions and docs first — write `docs/04_functional_spec_sacco.md`
   and ADR-0020. Nothing else starts until these exist.
2. Part 1 — schema, migration, and `member_number_service`. Get the
   DB right before touching routes.
3. Part 2 — CRUD and tests. This is the spine of the module.
4. Part 3 — encryption. Small in code, large in consequence; test
   it hard.
5. Parts 4 through 9 — kin, documents, validators, search, import,
   PDFs. Mostly parallelizable.
6. Part 10 — closing sweep. Docs, tests, deprecations.

The whole phase is two weeks of focused work. The first two days are
decisions and schema; the middle week is services and routes; the
last two days are the sweep. If the decisions in section 3 slip,
the phase slips with them. If they land early, the phase has slack.

---

## 17. References

- `docs/21_development_phases.md` — phase-by-phase roadmap
- `docs/23_handoff.md` — current state and next task
- `docs/24_phase1_closure.md` — Phase 1 wrap-up
- `docs/06_data_model.md` — schema reference; section 13 lists the
  deferred member tables
- `docs/18_blueprint_conventions.md` — module layout rules
- `docs/07_multi_tenancy.md` — RLS mechanics
- `docs/08_security.md` — security design
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0006 — pgcrypto plus blind index for field-level encryption
- ADR-0012 — `SET LOCAL app.current_tenant` via interpolated integer
- ADR-0016 — `after_begin` listener re-applies RLS context
  (historical; superseded by `before_cursor_execute`)
- ADR-0017 — platform admin role split
- ADR-0018 — platform admin RLS context
- ADR-0019 — Flask-Login session protection