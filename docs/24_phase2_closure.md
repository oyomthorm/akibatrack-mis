# Phase 2 Closure

Summary of Phase 2 of SACCO MIS. What was built, what it does,
what remains, and what Phase 3 starts from.

**Phase:** 2 — Members + KYC.
**Status:** Complete.
**Closed:** Phase 2 Part 10.
**Migration head:** `0015_gender_widen`.
**Test suite:** 510 passed, 0 failed.

For current state and next steps, see `docs/23_handoff.md`. For
the phase-by-phase delivery plan, see
`docs/21_development_phases.md`.

---

## 1. What Phase 2 was for

Phase 0 built the multi-tenant foundation. Phase 1 turned that
foundation into a usable product for tenant admins and platform
staff. Phase 2 added the first domain data: the people who save
with, borrow from, and share in the SACCO.

Members are the root of every subsequent phase. Savings accounts
belong to members. Loans belong to members. Share accounts belong
to members. Without a member record, none of those tables can
have rows.

Phase 2 also delivered the first live use of the PII encryption
layer that had been wired since Phase 0 (ADR-0006). Every NIN and
every phone number stored in a member record is ciphertext at
rest and blind-indexed for equality lookup.

---

## 2. Feature inventory

Ten parts, delivered in order. Each part has its own section in
`docs/25_phase2_plan.md`.

| # | Part | What it delivers |
|---|---|---|
| 1 | Schema + numbering | `members`, `next_of_kin`, `beneficiaries`, `member_documents`; `MBR-YYYY-NNNNNN` numbering (ADR-0020) |
| 2 | Member CRUD | List, detail, create, edit; PII masking by permission |
| 3 | KYC gate + status workflow | Six-state machine (ADR-0023); KYC policy gate on `active` (ADR-0021 §D2) |
| 4 | Next of kin + beneficiaries | Inline CRUD; share-sum invariant |
| 5 | Document uploads | Presigned PUT/GET; local and S3 backends (ADR-0022) |
| 6 | NIN/NIRA + phone | Format validation; NIRA client stub for Phase 8 |
| 7 | Search | Auto-detection: name, NIN, phone, member number |
| 8 | Bulk import | Excel parse, dry-run preview, batched inserts; 1,000 in < 30 s |
| 9 | Statement + card | Print-CSS HTML documents |
| 10 | Closing sweep | Docs, changelog, closure |

---

## 3. What Phase 2 enables end-to-end

**A member record**

A staff member opens `/members/new`, fills a form with the
member's name, date of birth, phone, and optionally a NIN, and
saves. The member receives a `member_no` (`MBR-YYYY-NNNNNN`) and
starts in `draft` status. Every write produces an audit row.

**KYC completion**

The staff member adds a photo, records next of kin, and (if the
member has a NIN) enters it. The member moves to `pending_kyc`
and then to `active` — but only when the tenant's KYC policy is
satisfied. A tenant that requires a NIN cannot activate a member
without one.

**Search**

The search bar auto-detects what was typed:

- `Nakato` — a name.
- `CM1234567890AB` — a NIN.
- `0772123456` — a phone.
- `MBR-2026-000001` — a member number.

Every search is tenant-scoped by RLS. NIN and phone lookups never
touch plaintext.

**Bulk import**

A SACCO migrating from a paper ledger uploads an Excel file. The
platform validates every row, reports errors by row number, and
shows a preview before any write. The user confirms. 1,000
members import in under 30 seconds — the Phase 2 exit criterion.

**Documents**

A staff member uploads a scanned NIN card. The browser computes
the file's SHA-256 and PUTs the bytes directly to S3 (production)
or a local directory (dev). The application never handles the
file bytes. A download URL is a 15-minute presigned link.

**Statement and card**

A staff member opens a member's profile and clicks "Statement".
The browser shows a print-ready HTML document, which the browser
can save as PDF. A "Print card" link produces a compact
85×54 mm card with the member's photo, number, and a QR code.

---

## 4. Tables added or modified in Phase 2

| Revision | Tables |
|---|---|
| `0012_members` | `members`, `next_of_kin`, `beneficiaries`, `member_documents` |
| `0013_uploaded_by_nullable` | `member_documents.uploaded_by` — nullable |
| `0014_phone_hash_index` | Index on `(tenant_id, phone_hash)` |
| `0015_gender_widen` | `members.gender` — `VARCHAR(10)` → `VARCHAR(20)` |

Full schema reference in `docs/06_data_model.md` §13.

---

## 5. Modules added in Phase 2

| Module | Path | Purpose |
|---|---|---|
| Members | `app/tenants/members/` | Member records, KYC, documents, search, import, statement |
| Storage | `app/core/storage/` | Document storage interface; S3 and local backends |

Full repository layout in `docs/20_repository_structure.md` and
`docs/22_expanded_repository_tree.md`.

---

## 6. Test coverage at Phase 2 end

510 tests, all passing on PostgreSQL 17.

| Category | Where | What it covers |
|---|---|---|
| Unit — RBAC | `tests/unit/test_rbac.py` | 49 tests |
| Unit — state machine | `tests/unit/test_member_state_machine.py` | Every permitted and refused transition |
| Unit — KYC | `tests/unit/test_kyc_service.py` | NIN format, policy gate |
| Unit — phone | `tests/unit/test_phone_validation.py` | Uganda mobile and landline |
| Unit — shares | `tests/unit/test_beneficiary_shares.py` | Sum invariants |
| Unit — search | `tests/unit/test_search_detection.py` | Field auto-detection |
| Unit — import | `tests/unit/test_import_parsing.py` | Header and date parsing |
| Unit — storage keys | `tests/unit/test_storage_keys.py` | Key format and extension mapping |
| Integration — CRUD | `tests/integration/test_members_crud.py` | Create, read, update, RLS, masking |
| Integration — lifecycle | `tests/integration/test_member_lifecycle.py` | Status transitions with persistence |
| Integration — kin + beneficiaries | `tests/integration/test_kin_beneficiaries.py` | CRUD + share sum |
| Integration — documents | `tests/integration/test_document_uploads.py` | Presign, complete, download, delete |
| Integration — search | `tests/integration/test_member_search.py` | Every field strategy, RLS isolation |
| Integration — import | `tests/integration/test_member_import.py` | Stage, preview, commit; 1,000-row exit criterion |
| Integration — statement + card | `tests/integration/test_statement_card.py` | Renders, PII exclusion on card |

The suite runs in about 85 seconds on the developer machine.
Of that, the 1,000-row import test is roughly 5–10 seconds;
the rest is the accumulated integration suite from Phases 0
and 1.

---

## 7. Known debts at closure

Tracked here so they do not get lost. None block Phase 3.

### 7.1 Next-of-kin and beneficiary import not wired

`import_service.py` accepts the columns in the header set but
does not yet create `NextOfKin` or `Beneficiary` rows. The
schema is ready; the extra inserts are a Phase 2 follow-up.

### 7.2 Server-side checksum recomputation

ADR-0022 §D7 calls for the server to recompute the SHA-256 of
each stored document and compare it against the client's
checksum. Phase 2 stores the client's value; a `TODO (Phase 9)`
marks the follow-up.

### 7.3 Async document deletion

`DocumentService.delete` calls the storage backend synchronously.
Phase 7 moves the storage call to a Celery task.

### 7.4 Async bulk import

The 1,000-row import runs synchronously in the POST. For
10,000 rows it would benefit from Celery. Phase 7.

### 7.5 Statement audit row

The spec (§11.4) says statement generation should be audited.
A GET route does not trigger the audit listener, so no audit row
is written. Adding one requires a manual `AuditLog` insert.
Deferred to Phase 9.

### 7.6 No statement PDF pipeline

Statements and cards are HTML with print CSS. A server-side PDF
generator (`WeasyPrint` or `wkhtmltopdf`) is deferred to Phase 5,
alongside GL statements and regulatory returns. See
`docs/25_phase2_plan.md` §11.3 for the reasoning.

### 7.7 Fuzzy name matching deferred

Name search uses word-by-word `LIKE %word%`, not
`word_similarity`. The trigram index is in place. Phase 5, when
tenant volumes rise, is the natural place to switch.

### 7.8 Documentation gaps

The following remain placeholders and belong to later phases:

| Doc | Target phase |
|---|---|
| `docs/05_functional_spec_group.md` | 6 |
| `docs/10_api_spec.yaml` | 8 |
| `docs/11_integrations.md` | 7 |
| `docs/12_regulatory_mapping.md` | 9 |
| `docs/13_threat_model.md` | 9 |
| `docs/15_onboarding_playbook.md` | 11 |
| `docs/16_pricing.md` | 11 |
| `docs/00_overview.md` | 11 |

---

## 8. What Phase 2 does NOT do

Explicit non-goals, so that no one expects them.

- **No savings, shares, or loans.** Those are Phases 3 and 4.
- **No teller cash session.** Phase 3.
- **No interest accrual.** Phase 3.
- **No GL posting.** The `gl_accounts` table is still
  schema-only. Phase 5.
- **No NIRA call.** The client exists as a stub. Phase 8.
- **No member portal login.** Members are not users. Phase 8.
- **No Group Edition workflows.** Phase 6.
- **No live payments.** Phase 7.
- **No PDF pipeline.** Phase 5.

---

## 9. What Phase 3 starts from

Phase 3 is Savings + shares + teller cash. It begins with:

- A working member lifecycle (six states, KYC gate, audit).
- An encryption + blind-index layer already in production.
- A document storage layer with both S3 and local backends.
- A search service that any future module can extend.
- 510 green tests.
- All conventions documented in `docs/18_blueprint_conventions.md`.

### Planned deliverables

- Savings products (Ordinary, Fixed, Target, Children).
- Savings accounts, deposits, withdrawals (maker-checker above
  threshold).
- Interest accrual (Celery Beat; flat / average balance /
  tiered).
- Passbook view + print CSS.
- Standing orders / recurring deposits.
- Share products, purchases, transfers, redemptions.
- Minimum share enforcement.
- Dividend declaration + distribution.
- Share certificates (PDF).
- Teller cash session open/close with denomination counts.
- GL posting for every money movement.

### Planned tables

- `savings_products`, `savings_accounts`, `savings_transactions`
- `share_products`, `share_accounts`, `share_transactions`
- `cash_sessions`, `cash_movements`

### Planned migrations

- `0016_savings`
- `0017_shares`
- `0018_cash`

### Exit criteria

- Interest accrual exact to the cent across month boundaries.
- Concurrent deposits safe (row locks).
- Trial balance balances after every test.
- Cash session closes with zero variance on the happy path.

See `docs/21_development_phases.md` for the full phase
description and `docs/23_handoff.md` §7 for the exact next
task.

---

## 10. Commit and tag history for Phase 2

| Tag | Commit subject |
|---|---|
| `v0.12.0-phase2-part1` | Schema + numbering |
| `v0.12.1-phase2-part2` | Member CRUD |
| `v0.12.2-phase2-part3` | KYC gate + status workflow |
| `v0.12.3-phase2-part4` | Next of kin + beneficiaries |
| `v0.12.4-phase2-part5` | Document uploads |
| `v0.12.5-phase2-part6` | NIN/NIRA + phone |
| `v0.12.6-phase2-part7` | Search |
| `v0.12.7-phase2-part8` | Bulk import |
| `v0.12.8-phase2-part9` | Statement + card |
| `v0.12.0-phase2` | Closing sweep (final) |

Later commits may consolidate tags; `git tag -l` is the source
of truth.

---

## 11. Summary

Phase 2 turned an empty tenant into an institution with people.
A staff member can register a member, verify their identity,
upload their documents, search for them, import thousands at
once, and print a statement. Every action is audited; every
sensitive field is encrypted; every search is tenant-scoped.

The phase also delivered the infrastructure that Phases 3 and 4
will lean on: the first live use of the pgcrypto layer, a
document storage abstraction that already has an S3 backend
ready for production, and a search service whose field-detection
helpers are pure and testable.

The phase ended with a small pile of hardening: three schema
adjustments (`0013`, `0014`, `0015`) that closed gaps between
models and services, and a documentation sweep that added the
discipline lessons to `docs/18_blueprint_conventions.md` so the
next phase does not repeat them.

**Phase 3 — Savings + shares + teller cash — begins from a
well-tested, thoroughly documented base.**

---

## 12. References

- `docs/23_handoff.md` — current state, next task
- `docs/21_development_phases.md` — phase-by-phase plan
- `docs/25_phase2_plan.md` — the Phase 2 working plan
- `docs/19_implementation_document.md` — full as-built
- `docs/20_repository_structure.md` — module layout
- `docs/22_expanded_repository_tree.md` — file-level map
- `docs/06_data_model.md` — schema reference
- `docs/07_multi_tenancy.md` — tenancy mechanics
- `docs/08_security.md` — security design
- `docs/18_blueprint_conventions.md` — module conventions
- `docs/adr/` — all ADRs (0020–0023 are Phase 2's)