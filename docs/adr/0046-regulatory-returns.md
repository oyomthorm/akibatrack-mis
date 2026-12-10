# ADR-0046 — Regulatory returns bounded context

- **Status:** Accepted (implemented 2026-11-03, Phase 9.1; Returns 9/10 deferred per amendment)
**Numbering note:** Plan file reserved ADR-0042 for this ADR; that slot was assigned to bank reconciliation (ADR-0042) in Phase 5. Slot 0043 collides with ADR-0043-manual-journal-entries. This ADR is issued as ADR-0046.
**Related:** ADR-0001 (modular monolith), ADR-0016/0017/0018 (RLS, tenancy), ADR-0041 (report section shape), `docs/31_phase9_plan.md`

## Context

UMRA is the Ugandan regulator for Tier 4 institutions. SACCOs must file periodic returns with legal liability. Returns are periodic, immutable once submitted, tied to a closed accounting period, and reconciled against the GL. The system has no path for producing, reviewing, submitting, and archiving such returns.

This ADR settles the bounded context, state model, and period-close coupling that Part 1a must implement before any return generator is written.

## Decisions

### D1 — Module location: `app/tenants/regulatory/`

Submodule of the tenants package, not a top-level `app/regulatory/`.

Rationale: returns are strictly tenant-scoped, RLS-covered, and co-located with the GL and period-close they depend on. A top-level module would re-implement tenant scoping and add a cross-package dependency on accounting internals. ADR-0001's modular monolith permits submodules; it does not require every bounded context to be a top-level package.

Consequence: regulatory code inherits tenant RLS for free; no separate tenancy infrastructure.

### D2 — Immutability: submission freezes the body; supersession creates a new row

`Return.body` is frozen when either (a) the return is superseded (`superseded_by_return_id IS NOT NULL`), or (b) at least one non-rejected `ReturnSubmission` exists for the return. Enforced at two layers:

- SQLAlchemy `before_update` listener rejects mutation of `body` when a submission exists.
- Service layer refuses to write through to a submitted return.

Regeneration of a non-`draft` return creates a **new** `Return` row with `supersedes_return_id` pointing at the frozen original; only a `draft` regenerates in place. The original remains in the audit trail with its submission history intact.

Rationale: legal liability. A regulator must be able to reconstruct exactly what was filed, when, and by whom. Mutating a filed return's body destroys that record.

Consequence: multiple `Return` rows may coexist for the same `(tenant, definition, period)`. The unique index must not be on `(tenant_id, definition_id, period_start, period_end)` alone. Use a partial unique index enforcing "one current revision per period": unique where `superseded_by_return_id IS NULL`. Historical rows have `superseded_by_return_id` set and are excluded from the constraint.

### D3 — Period-close coupling: hard link, hard invalidation

Every `Return` carries a `period_close_id` FK to the Phase 6 period-close artifact. Nullable in `draft` status (permits pre-close draft preparation), **required from `ready_for_review` onwards**, enforced by a CHECK constraint on `(status, period_close_id)`.

Reopening a period close sets `is_stale = true` on every `Return` referencing it, regardless of status. Stale returns:

- cannot transition out of `draft` to `ready_for_review` (service-layer guard)
- cannot transition from `approved` to `submitted` (belt-and-suspenders; rule 2 plus regeneration should prevent this)
- a `draft` clears `is_stale` by re-pointing `period_close_id` to a non-reopened close (the only in-place mutation that clears the flag)
- if non-draft, must be superseded by a fresh generation against the new period close (per D2)
- superseded rows keep `is_stale = true` forever (audit trail)
- display a "stale — regenerate" badge in the UI

`is_stale` is a **boolean**, not a status. A return can be simultaneously `acknowledged` (immutable submission history) and `is_stale = true` (underlying GL no longer valid for future filings). Status and staleness are orthogonal.

Rationale: filing against a period close whose GL has since been reopened would misrepresent the tenant's position. The reference must be hard, the invalidation automatic.

Consequence: the period-close service gains an outward call. On `period_close.reopen()`, mark dependent returns stale via either a domain event or a direct call to `regulatory.mark_stale(period_close_id)`. Decide in 1a; the ADR's constraint is that the marking happens automatically, not via manual review.

### D4 — Catalogue is data, not code

`ReturnDefinition` (code, name, cadence, applies_to, active, version, effective_from) is a table. Adding a return type is an INSERT, not a migration. Definitions are append-only: a change to a definition that affects the shape of `Return.body` requires a new row with `version + 1` and `active = false` on the old row. Historical returns keep their FK to the now-inactive row, so their bodies remain interpretable. Mutating a definition row in place is forbidden.

Migration 0053 creates the schema. Seeding is via an idempotent ops script (`ops/scripts/seed_return_definitions.py`), matching the `seed_all_flags.py` pattern.

Rationale: UMRA's return schedule can change (new form, changed cadence, retired form). Schema-per-form requires a migration per change; row-per-form is a data update.

### D5 — Seeding gate: verified gazette, not vendor pages

Do not seed `ReturnDefinition` until the Ugandan statutory instrument (S.I. 51 of 2020, or its successor) has been read and its return schedule transcribed into `docs/regulatory/umra-returns-source.md`. All seeded rows cite that fixture.

Explicit non-source: the "Forms 1–7" schedule circulating in Odoo modules and consultancy blogs is **Kenyan SASRA, not UMRA**. It must not be used. Ugandan coverage names capital adequacy and liquidity as monthly filings; other forms are unverified.

Rationale: a foreign regulator's form numbers in the catalogue misdirect every downstream generator and mapper. This is the single highest-risk failure mode of Part 1c.

Consequence: 1a can ship schema and state machine without seeding. 1b cannot generate without at least two verified `ReturnDefinition` rows.

### D6 — First two returns for 1b (pending D5)

Recommended: **monthly capital adequacy** and **monthly liquidity statement** — the two Ugandan prudential filings that secondary sources describe as monthly. Both are single-ratio computations against Phase 6 GL data. Both verifiable in tests against published thresholds (10% core capital to total assets; 15% liquid assets to savings + short-term liabilities) — though the thresholds themselves are also pending D5 verification.

Deviation from the plan's default (PAR + quarterly financials): the plan optimises for code reuse (`BalanceSheetService`, `IncomeStatementService`). This choice optimises for (a) monthly frequency — the compliance burden actually borne by SACCO staff — and (b) the simplest possible generator shape, so 1b establishes the pattern with minimal incidental complexity. PAR remains the first 1c return.

**Pending D5.** If the verified gazette shows different monthly forms or different thresholds, D6 is superseded by the gazette's schedule.

### D7 — Submission format: canonical body JSONB; CSV + PDF as adapters

The system of record is `Return.body` (JSONB, variable shape per definition). Export is via adapters:

- CSV — `app/tenants/regulatory/exports/csv.py`
- PDF — `app/tenants/regulatory/exports/pdf.py`, using **reportlab** (not weasyprint; GTK dependency on Windows is out of scope)

Field names in exports are driven by `ReturnFieldMapping` (data table), not hardcoded per return. UMRA format changes are row updates, not code changes.

No API submission. UMRA exposes no portal API. Submission is human transcription from the export. `ReturnSubmission.acknowledgement_ref` records the UMRA-issued reference when staff enter it.

### D8 — Edition gating: SACCO first, VSLA deferred

`ReturnDefinition.applies_to` is an enum (`sacco`, `vsla`, `both`). The `ReturnGenerator` registry resolves the definition's `applies_to` against the tenant's edition and refuses generation for non-applicable tenants.

1a seeds only SACCO rows. VSLA returns are deferred — VSLAs' regulatory obligations depend on their legal registration and are not well-characterised by the 2020 SACCO Regulations.

## State model

`Return.status` lifecycle:

    draft → ready_for_review → approved → submitted → acknowledged
      ↑                          │           │
      └──────── reject ──────────┴───────────┘

Reject is an **event**, not a status: there is no `rejected` status value.
`ReturnService.reject()` sends both `approved` and `submitted` returns back
to `draft`, recording `rejection_reason` and `rejected_at` on the latest
`ReturnSubmission` row. After rejection the body is no longer frozen (D2
amendment, 2026-10-31) and may be regenerated in place by
`ReturnService.regenerate()`.

`Return.is_stale` is orthogonal (D3). `ReturnSubmission` is append-only, one row per submission event (initial + each resubmission). Columns: `return_id`, `submitted_at`, `submitted_by`, `approved_by`, `acknowledgement_ref` (nullable until UMRA acknowledges), `rejection_reason` (nullable), `revision_at_submission`.

## Consequences

- New migration 0053: `return_definitions`, `returns`, `return_submissions`, `return_field_mappings` + RLS + indices (partial unique on current revision per period, per D2)
- Four new tenant tables; add to `TENANT_TABLES` and `NULLABLE_TENANT_TABLES` as appropriate
- `period_close.reopen()` gains a call to `regulatory.mark_stale(period_close_id)`
- Maker-checker service (Phase 5) reused — one additional check path: submission requires a distinct second user, same pattern as existing usage
- UI surface: index, generate, review, submit, dashboard pages
- Notification: submit / acknowledge / reject events fire through existing SMS + email channels

## Alternatives considered

- **Top-level `app/regulatory/` module** — rejected in D1; RLS + tenancy complexity duplicated.
- **Status enum including `stale`** — rejected in D3; staleness is orthogonal to lifecycle.
- **Mutating submitted body on regeneration** — rejected in D2; destroys audit trail.
- **Unique index on (tenant, definition, period)** — rejected in D2; multiple revisions per period must coexist.
- **Seed from vendor "Forms 1–7" schedule** — rejected in D5; wrong regulator.
- **weasyprint for PDF** — rejected in D7; GTK dependency on Windows.

## Verification gates before 1a is closed

1. `docs/regulatory/umra-returns-source.md` exists with gazette citation and transcribed form list (D5).
2. At least two `ReturnDefinition` rows seeded from that source (D5); this is a 1b gate, not 1a (per handoff 2026-10-31).
3. Migration 0053 up/down/up runs clean; `returns` and `return_submissions` appear in `TENANT_TABLES` with `{table}_tenant_isolation` policies in the shape of `_apply_rls()` (platform_admin branch, NULLIF guard); `return_definitions` and `return_field_mappings` have RLS disabled following the `roles` precedent (migration 0005 pattern), with system rows at `tenant_id IS NULL` and application queries selecting system vs tenant-specific rows per call site (`.is_(None)` vs `== X`). (D1, D4, D7)
4. State machine tested for every transition including invalid ones; stale guard tested (D3).
5. Maker-checker enforcement tested (D3 consequence).
6. RLS boundary test: tenant A cannot read tenant B's returns (D1).

## Amendments

**2026-10-31** - 1a rulings before migration 0053 draft:

- D2: freeze predicate revised to supersession-aware: frozen when superseded OR latest submission is non-rejected.
- D2: supersession widened: regeneration of any non-draft return supersedes, not only after submission.
- D3: is_stale scope widened to all statuses; transition guards block draft -> ready_for_review and approved -> submitted while stale.
- D4: ReturnDefinition is append-only and versioned; mutating a definition row in place is forbidden.
- Gate #2: seeding moved to 1b; 1a ships the script with a fail-closed guard.
- Gate #3: returns and return_submissions in TENANT_TABLES with {table}_tenant_isolation RLS policies; return_definitions and return_field_mappings follow the roles precedent (RLS disabled, system rows at tenant_id NULL, application queries select system vs tenant-specific rows per call site).
- Gate #3 wording corrected after conftest pre-flight: the catalogue tables follow the `roles` precedent (RLS disabled by migration, system rows at tenant_id NULL, application-layer scoping), not NULLABLE_TENANT_TABLES.

**2026-11-01** - state model section updated: explicit `approved → draft` and `submitted → draft` reject transitions documented (they existed in `transitions.py` docstring but were absent from this ADR). Corrected the state diagram's misleading `→ rejected → draft` rendering — rejection is an event, not a status value.
**2026-11-03** - non-prescribed returns ruling (Return 8, 9, 10):

Return 8, 9, 10 are seeded definitions whose regulations impose obligations but supply no prescribed form (source doc Returns 8-10, ambiguities A2 and A3). The source doc's prior guidance ("Do not write a generator until the form is confirmed") is over-broad: the three returns differ in shape, and one is generatable today.

- **Return 8 (Reg. 34(5), statement of savings) - GENERATE.** Subject is specified: withdrawable and non-withdrawable savings, monthly. A SACCO-defined body (`period_end`, `withdrawable_total`, `non_withdrawable_total`, optional member/cohort breakdowns) is defensible. The CSV route (2026-11-03) exports the body as-is; UMRA format changes become body-shape changes, not query changes. Amend source doc A3 to permit this.

- **Return 9 (Reg. 28(1), quarter return on equity) - DEFER.** Content is ambiguous: (a) ROE ratio; (b) return-of-equity distribution/redemption event; (c) equity block of Form 3 (per source doc A2). Three computations, one form name. Wrong number in right format is worse than no number. Keep source doc A2 as-is.

- **Return 10 (Reg. 54(1)-(2), annual return) - DEFER to Phase 10.** Contents are enumerated (audited BS, audited IS, cash flows, changes in equity, statement of responsibility, auditors opinion, material amounts) and IFRS is the format - no gazette form needed. Gap is attachments (audited statements, auditors opinion are uploaded documents), not data. Attachments need a table + file storage + access control + retention policy - Phase 10 scope. Return 10's data assembly is derivable today from Form 5/6 services, but filing is out of scope until attachments exist.

**Code consequence:** one new generator (`sacco.savings_statement`), its tests, and its addition to the import list in `app/tenants/regulatory/returns/__init__.py`. `sacco.equity_return` and `sacco.annual_financials` remain seeded-but-ungeneratable; `get_generator()` returns None; the template badge stays "not implemented".

**Adjacent defect noted, out of scope:** `app/tenants/regulatory/templates/regulatory/index.html` line 36 hardcodes "not implemented" for every definition row, including the seven forms that ship generators. Fix tracked as Phase 9 cleanup.

---

## Amendment 2026-11-03 -- Verified against S.I. 51/2020 original

The decision record above was written against a transcription in `docs/regulatory/umra-returns-source.md`. On 2026-11-03 the original S.I. 51/2020 PDF was uploaded and re-checked. Findings:

- **Phantom "Form 8" confirmed.** Schedule 4's table of contents lists "Form 8 - Other disclosures", but the body of the instrument contains only Forms 1-7. The form titled "Other Disclosures" in the body is Form 7. No Form 8 exists; no future publication will produce one. This corroborates the earlier claim.
- **Return 8 (Reg. 34(5)) has no prescribed form.** The regulation requires "a statement of savings return on its withdrawable and non-withdrawable savings", but no Schedule 4 form prescribes the body. The "SACCO-defined body" ruling is therefore correct, not a workaround.
- **Return 9 (Reg. 28) remains ambiguous.** "Submit a quarter return on equity" with no prescribed form and no body definition. Deferral stands.
- **Return 10 (Reg. 54) remains blocked on attachments.** The regulation enumerates audited statements, auditors' opinion, and committee responsibility statement -- all require Phase 10 attachment infrastructure. Deferral stands.

No ruling changes. This amendment records the verification, not a decision.
