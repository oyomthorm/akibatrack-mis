# Changelog

All notable changes to SACCO MIS are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## How to use this file

- **Added** — new features
- **Changed** — changes in existing functionality
- **Deprecated** — soon-to-be-removed features
- **Removed** — features removed in this release
- **Fixed** — bug fixes
- **Security** — security-relevant changes

Each release heading is a git tag: `## [v0.1.0-phase0] - 2026-10-13`.

The unreleased section at the top tracks work in progress on `main`.

---

## [v0.17.0-phase8] - 2026-10-27

### Added
- Member Portal (OTP auth, dashboard, loan application, statements)
- REST API v1 (JWT-secured endpoints for balances, statements, loan apps)
- USSD Gateway (balance, mini-statement, loan status, apply-terminal)
- Guarantor Consent workflow (one-time signed URLs)
- PWA Offline Queue (IndexedDB write capture, drain loop, offline UX)
- Migrations `0050_member_otp`, `0051_guarantor_consent_token`, `0052_guarantor_consent_token`

### Fixed
- `_reset_feature_flags` dev-data wipe issue (documented in `docs/23_handoff.md` §8)
- Test suite runtime investigation (ongoing; `test_send_timeout` flake gated)

### Testing
- 1902 passed, 2 skipped.
- Coverage ≥ 70% (CI enforced).

## [Unreleased]

Phase 8.3 REST API v1 endpoint surface complete (13 commits, `85c2c3f`).
Portal API extensions and mobile feature completion landed 2026-10-27 in
6 commits beyond 8.3: `966efec`, `40d5984`, `9820888`, `a077294`,
`2f45e05`, `fdb53ef`. Phase 8.4 USSD gateway complete 2026-10-27 in 2 commits:
`d96a8ec` (scaffolding + balance branch) and `dc0b47a`
(mini-statement + loan-status branches). Phase 8.5-8.6
(PWA offline queue, integration polish) not started.

**Test suite:** 1891 passed, 1 skipped.
**Migration head:** `0052_guarantor_consent_token`.

### Added

- USSD gateway (`/ussd/handler`) for feature-phone-adjacent members
  (ADR-0050 section 5). Stateless form-encoded POST with plain-text
  CON/END response. Four branches: balance, mini-statement, loan
  status, apply-for-loan (terminal). Tenant via subdomain; member via
  phone blind-index. No token, no session, no OTP per section 5.3 as
  corrected by R10. Latency: 53ms median, 153ms max (target <500ms).

- `/portal/api/*` bridge (mobile-facing, ADR-0050 R6 preview scope) now
  exposes:
  - `GET /api/loans/<id>` -- full loan header + last 20 LoanTransactions
  - `GET /api/applications/<id>` -- application header + status timeline
  - `POST /api/shares/purchase` -- buy shares with idempotency + ownership
    guard; replay returns 409, client refreshes rather than double-post
  - `POST /api/loans/<id>/repayments` -- post repayment with idempotency +
    FOR UPDATE discipline; same 409-replay contract
  - `GET /api/shares` augmented: `id` and `product_id` per account, so the
    mobile buy dialog can target a specific account
- Mobile app (gitignored, local-only): dashboard, savings, shares, and
  loans screens rebuilt with real data only -- every UGX amount is
  computed from a live API response or absent. New: loan detail,
  application detail, buy shares dialog, loan repayment dialog.
  `formatUgx()` helper (no intl dependency). Mock-data widgets removed
  from every screen.

### Changed

- `OtpService._effective_send_limit()` -- production keeps 3 sends/hour;
  `TESTING`/`DEBUG` mode returns 1000. Unblocks local dev iteration on
  the OTP flow without weakening the production anti-abuse control.

### Fixed

- **Mobile: apply-for-loan did not refresh the list on return.** The
  submit POST succeeded and popped `true`, but the caller ignored the
  pop result -- the new application did not appear until a manual
  pull-to-refresh. Now awaits `push<bool>` and reloads on `true`.
- **`start_stack.py` watcher race.** The watcher tab spawned at
  `MAX(sms_outbox.id)`; OTPs created before the watcher attached were
  silently skipped, producing the false negative "OTP stopped working."
  Now starts at `MAX(id) - 20`.
- **`OtpService.send()` silent rate-limit.** A blocked send (member at
  3/hour) previously produced zero feedback: the `/login` handler swallows
  the gate for anti-enumeration and returns 200. Now logs an INFO line
  `"OTP send rate-limited for member N (sends_last_hour=X, limit=Y)"`.
  HTTP response unchanged.

### Notes

- Portal API has no OpenAPI spec. The `/api/v1/*` endpoints have
  `app/api/v1/openapi.yaml`; `/portal/api/*` does not. Contract lives
  in module docstrings and test assertions. Tracked in
  `docs/23_handoff.md` section 8.
- Mobile app has zero automated tests; every feature verified via
  `flutter analyze` + manual `flutter run`. Tracked in section 8.
- `sms_enabled` test fixture duplicated in three test files with
  destructive teardown; not consolidated. Tracked in section 8.

---

## [v0.15.4-phase5-part4] - 2026-10-21

**Phase 5 Part 4 complete.** Period close and fiscal-year locks
(ADR-0044). Monthly close locks a month; fiscal-year close also posts
a closing entry that zeroes income and expense accounts into Retained
Earnings. Reopen reverses the closing entry (years) or lifts the date
lock (months). Manual journal adjustments refuse to post into a closed
period.

### Added

**Phase 5 Part 4 — Period close (2026-10-21)**

- `migrations/versions/0042_period_close.py` — `accounting_periods`
  table (strict RLS): `period_type` (month|year), `start_date` /
  `end_date` (inclusive), `label`, `status` (open|closed),
  `closing_entry_id` (year only, FK to `journal_entries`), audit
  columns for close and reopen. CHECK constraints on state
  invariants; UNIQUE `(tenant_id, period_type, start_date)`; three
  indexes including a partial `status = 'open'` index and a covering
  index for the lock-check range query.
- `AccountingPeriod` model in `app/tenants/accounting/models.py`.
- `app/tenants/accounting/services/period_close_service.py` —
  `close_month()`, `close_year()`, `reopen()`, `is_locked()`; pure
  helpers `_last_day_of_month`, `_add_year_minus_day`,
  `_fiscal_year_bounds`, `_fiscal_year_label`,
  `_build_closing_entry_lines`. `PeriodError(code)` with four refusal
  codes (`already_closed`, `not_closed`, `reason_too_short`,
  `already_reversed`).
- Adjustments-refusal wiring: `adjustment_service.submit()` and
  `approve()` call `PeriodCloseService.is_locked()` and raise
  `JournalAdjustmentError("period_locked", ...)` when the
  adjustment's posting date falls inside a closed period. ADR-0044
  §D8 as amended: the text says `AdjustmentService.post()`; the
  shipped method is `approve()`, and `submit()` gives early UX
  feedback.
- RBAC: `_PHASE5_PERIOD_PERMISSIONS` grants `period.close` to
  `tenant_admin` and `accountant`; `period.reopen` to `tenant_admin`
  only. Asymmetric by design — close is routine, reopen breaks the
  "no more entries here" guarantee (ADR-0044 §D11).
- CLI: `flask accounting close-month YYYY-MM [--tenant SLUG]`,
  `flask accounting close-year YYYY [--tenant SLUG]`,
  `flask accounting reopen-period ID --reason "..."`. Each iterates
  every tenant when `--tenant` is omitted.
- UI at `/accounting/periods` — list, close form, detail, reopen
  form. Sidebar "Periods" link gated on `period.close`. Detail page
  shows the closing-entry id for closed fiscal years, or "none — no
  activity" when the year closed with zero IS balances.
- Provisioning: `provision_tenant(fiscal_year_start_month=1)` and
  `ProvisioningService.create(fiscal_year_start_month=1)` accept the
  parameter (ADR-0044 §D3). Phase 5 fixes the value at provisioning
  time; all tenants default to 1 (calendar year). No code path
  changes it afterwards — see Revision R1 for the absence of
  `TenantService.update()`.
- `KNOWN_SOURCE_KINDS` gains `period.close`; `CASH_FLOW_CATEGORY`
  gains `period.close: "operating"` (formal classification only —
  the closing entry never touches a cash account, so the cash-flow
  query filters it out naturally per ADR-0044 §D5).
- 22 new tests: 17 unit in `test_period_close_service.py` (close
  month/year, reopen, lock check, pure helpers including leap-year
  edge case), 5 integration in `test_period_close.py` (list page,
  close-month POST, close-year POST with entry, reopen POST with
  reversal, short-reason rejection). Integration tests use a local
  `admin_client` fixture that promotes the seeded `manager` user to
  `tenant_admin` — `period.close` is deliberately not granted to
  manager.

### Changed

- `migrations/env.py` — the version-advance assertion now fires only
  on `upgrade`, not on `downgrade`. The second assertion block was
  unguarded and raised "Alembic version did not advance" immediately
  after a successful `downgrade`. Phase 5 Part 4 discovered and fixed
  this while verifying migration reversibility.
- `app/core/security/audit.py` — `AUDITED_TABLES` extended with the
  five Phase 5 tables and `loan_provisions` that were missing
  (`bank_statement_imports`, `bank_statement_lines`,
  `bank_reconciliations`, `journal_adjustments`,
  `accounting_periods`, `loan_provisions`). Two dead entries removed:
  `loan_schedules` (plural typo — the real table is `loan_schedule`)
  and `loan_repayments` (no such table — the ledger is
  `loan_transactions`).
- `app/conftest.py` — `TENANT_TABLES` and `_WIPE_ORDER` gain
  `accounting_periods`.
- `app/core/templates/layouts/base.html` — Accounting sidebar gains
  a "Periods" link gated on `period.close`.

### Fixed

- `period_close_service._add_year_minus_day` — leap-year edge case. A
  fiscal year starting on Feb 29 previously returned Feb 27 of the
  following year because the `except ValueError` branch subtracted an
  extra day. Now returns Feb 28, the correct last day of that fiscal
  year. Surfaced by `test_add_year_minus_day_leap` during Part 4
  development.

### Notes

- Test suite: **1506 passed, 1 skipped**. Breakdown: 1484 carried
  forward from Part 3 close + 17 Part 4 unit + 5 Part 4 integration.
- Migration head: `0042_period_close`. Single linear chain; no merges.
- ADRs 0041–0044 implemented; 0045 (bank GL codes) remains Proposed
  until Part 5.
- Reversibility verified: `flask db upgrade` and
  `flask db downgrade 0041_journal_adjustment_lines` both ran clean
  against the dev database; `accounting_periods` exists at 0042 and
  does not at 0041.
- Part 4 delivered its exit criterion (ADR-0044 §D13) — close
  transfers, reopen reverses, lock blocks — each verified by a named
  test.
- ADR-0044 carries Revision R1 (pre-implementation drift
  correction): migration renumber (0040 → 0042),
  `fiscal_year_start_month` lives on `tenant_configs` not `tenants`,
  and implementation-snapshot path fixes. R1 also records that no
  `TenantService.update()` method exists, so the D3 refusal is
  vacuous rather than unimplemented.

---

## [v0.15.3-phase5-part3] - 2026-10-20

**Phase 5 Parts 2 and 3 complete.** Bank reconciliation (Part 2)
and manual journal entries (Part 3), plus the Part 2.5 bridge that
wires the bank module's unmatched statement lines to the
journal-adjustment review queue. Combined tag — Part 2 did not
receive its own tag because the bridge to Part 3 is what makes the
reconciliation workflow complete.

Parts 4 (period close) and 5 (bank GL codes) remain.

### Added

**Phase 5 Part 2 — Bank reconciliation (2026-10-19 to 2026-10-20)**

- `migrations/versions/0039_bank_reconciliation.py` — three
  strict-RLS tables: `bank_statement_imports` (CSV uploads, sha256
  dedup key), `bank_statement_lines` (per-row, `balance_after`
  nullable to support continuity check), `bank_reconciliations`
  (frozen GL snapshot at finalise).
- `app/tenants/bank/` module — sibling of `savings/`, `shares/`,
  `loans/`, `reports/`, not a sub-package of `accounting/`:
  `blueprint.py` (`template_folder="templates"`),
  `permissions.py`, `classification.py` (`BankError`, status
  enums, labels, badges), `routes.py` (`strict_slashes=False` on
  the index route), `forms.py`, `models.py`,
  `services/importer_service.py`,
  `services/reconciliation_service.py`,
  `templates/bank/{index,import,detail}.html`.
- Generic CSV importer with header aliasing (`date`,
  `description`, `reference`, `debit`, `credit`, `balance_after`);
  UTF-8-sig and CP1252 decoding; ISO / d-m-Y / m-d-Y date parsing;
  currency-symbol and thousands-separator handling;
  balance-continuity validation per ADR-0042 §D2; sha256 dedup.
- Reconciliation service — `auto_match` (date ±1 day, amount,
  direction; picks closest-date candidate; refuses already-matched
  entries), `match_manually`, `unmatch`, `finalise` (writes a
  `bank_reconciliations` row with `gl_closing_balance` frozen from
  the GL, `difference`, matched/unmatched counts).
- Routes at `/bank/`: index, import, detail, auto-match, manual
  match, unmatch, finalise. All gated by `bank.reconcile`
  (ADR-0042 §D11 interim).
- RBAC: `_PHASE5_BANK_PERMISSIONS` grants `bank.reconcile` to
  `tenant_admin`, `manager`, `accountant`. Withheld from
  `auditor`, `teller`, `loan_officer`.
- 17 bank-specific tests (10 importer/reconciliation + 7 HTTP).

**Phase 5 Part 3 — Manual journal entries (2026-10-20)**

- `migrations/versions/0040_journal_adjustments.py` —
  `journal_adjustments` table (maker-checker review queue):
  unique `reference` per tenant, `description` + `reason` (both
  NOT NULL and distinct), `period_year` / `period_month`,
  `total_debit` / `total_credit` (CHECK balanced), `status`,
  `prepared_by_user_id`, `approved_by_user_id`,
  `journal_entry_id`. Strict RLS.
- `migrations/versions/0041_journal_adjustment_lines.py` —
  `journal_adjustments.lines` JSONB column, staging DR/CR lines
  before posting (decimal strings, not floats, to avoid JSONB
  round-trip drift).
- `app/tenants/journal_adjustments/` module — sibling of `bank/`,
  `reports/`, `savings/`, `shares/`, `loans/`:
  `blueprint.py` (`url_prefix="/accounting/journal-adjustments"`,
  `strict_slashes=False` on the index route),
  `permissions.py`, `classification.py`, `models.py`, `forms.py`,
  `routes.py`, `services/adjustment_service.py`,
  `templates/journal_adjustments/{index,new,detail}.html`.
- `adjustment_service` — `prepare` / `submit` / `approve` /
  `reject` / `void`. State machine
  (`draft → pending_approval → posted | rejected`,
  `posted → voided`) enforced in-service. Self-approval refused
  per-row (not per-role) even when the same user holds both
  `.prepare` and `.approve`. Approve posts via `GLService.post`
  with `source_kind="journal.adjustment"` at the last day of the
  period. Void reverses at the original `posting_date` so a void
  nets to zero in the same accounting period.
- RBAC: `_PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS` grants `.read`
  to `tenant_admin`, `manager`, `accountant`, `auditor`;
  `.prepare` to `tenant_admin`, `manager`, `accountant`;
  `.approve` to `tenant_admin`, `manager`. Separation of duties:
  the accountant prepares but cannot approve.
- 23 Part 3 tests (11 unit + 6 integration + 6 role-smoke rows).

**Part 2.5 wiring (2026-10-20)** — the deferred ADR-0042 §D11 item

- `GET /bank/lines/<id>/prepare-adjustment` derives the bank-side
  line from the statement line (credit → DR bank GL, debit → CR
  bank GL), composes `reference = BANK-<import_id>-<line_no>`,
  and redirects to `/accounting/journal-adjustments/new` with
  query-param prefill.
- `journal_adjustments.new()` reads the prefill params from
  `request.args` on GET; the bank-side leg is pre-staged, the
  counter-line is left blank (guessing the correction is exactly
  what maker-checker exists to avoid).
- Detail page shows a "Record adjustment" button on unmatched
  lines when the user has `journal.adjustment.prepare`.
- 6 bridge tests (button visibility, credit-line redirect,
  debit-line redirect, cross-tenant 404, form prefill, end-to-end
  import → bridge → prepare → submit → approve → posted JE).

### Changed

- `app/__init__.py` — registers `bank` and `journal_adjustments`
  blueprints.
- `app/conftest.py` — `TENANT_TABLES` and `_WIPE_ORDER` gain the
  three bank tables and `journal_adjustments`. The wipe gains
  `SET LOCAL lock_timeout = '30s'` and
  `SET LOCAL statement_timeout = '60s'` inside its
  `engine.begin()` block — a leaked Postgres lock from an earlier
  test now fails after 30s with a traceback naming the table,
  rather than hanging.
- `app/core/security/rbac.py` —
  `_PHASE5_BANK_PERMISSIONS` and
  `_PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS` blocks appended
  (role → list shape, matching Phase 3/4).
- `tests/security/test_rls_invariants.py` — the strict-RLS
  assertion is extracted to `_assert_strict_rls()`; parametrized
  separately for the three bank tables and `journal_adjustments`.
- `tests/integration/test_role_smoke.py` — 10 new matrix rows
  across the two modules.
- `docs/18_blueprint_conventions.md` §27–§29 added during the
  docs sweep that closed this release: peer money-movement
  modules, module-level `classification.py`, blueprint
  construction checklist.

### Fixed

- `reconciliation_service.auto_match` — `db.session.flush()` added
  after each match inside the loop. The `NOT EXISTS` clause in
  `_candidates_for_line` reads `bank_statement_lines` from the DB,
  but the in-memory `line.matched_journal_entry_id = entry_id`
  assignment was not flushed; two statement lines with the same
  amount and date could double-match the same journal entry. The
  `test_auto_match_rejects_already_matched_entry` test guards this.
- `adjustment_service.void` — `GLService.reverse()` requires
  `posting_date`. Fixed the call site to pass
  `posting_date=entry.posting_date`, which nets the reversal to
  zero in the same period.
- `tests/unit/test_journal_adjustment_service.py` — a duplicated
  `test_self_approval_refused` definition shadowed the fixed copy
  with a stale one that used a fabricated `actor_id` and hit an
  FK violation. Consolidated to one definition using
  `seed_user["id"]`.

### Notes

- Test suite: **1484 passed, 1 skipped**. Breakdown:
  1479 carried forward from Part 1 close (1424) plus the 23 Part
  3 tests and 10 role-smoke rows and 17 Part 2 tests, plus the 6
  Part 2.5 bridge tests.
- Migration head: `0041_journal_adjustment_lines`. Single linear
  chain; no merges.
- ADRs 0042 and 0043 implemented; 0044 (period close) and 0045
  (bank GL codes) remain Proposed until Parts 4 and 5 land.
- No new tables beyond the four the two migrations introduce. The
  bank reconciliation tables and `journal_adjustments` all have
  strict RLS (no `NULL`-tenant escape hatch) — every row belongs
  to exactly one tenant.
- Three structural patterns were established and are now the
  convention for future peer money-movement modules:
  1. **Peer modules, not sub-packages.** `bank/` and
     `journal_adjustments/` live at `app/tenants/<module>/`,
     sibling of `reports/`, `savings/`, `shares/`, `loans/`. URL
     family does not imply code-structure family — the bank URL
     prefix `/bank/` and the journal-adjustment prefix
     `/accounting/journal-adjustments` are URL choices, not
     package-layout choices.
  2. **`classification.py`** — a module-local error class, status
     enums, display labels, and Bootstrap badge maps in one file.
     Prevents status drift across service and template.
  3. **Blueprint construction checklist** —
     `template_folder="templates"` (when the blueprint renders
     HTML) and `strict_slashes=False` on `/`-rooted routes when
     `url_prefix` is set. Both omissions produce subtle failures:
     `TemplateNotFound` at request time, and 308 Permanent
     Redirect on the no-slash URL.

#### Phase 5 Part 1 (historical — tagged `v0.15.1-phase5-part1`)

**Phase 5 Part 1 complete.** The three financial statements
(income statement, balance sheet, cash flow) as HTML reports with
CSV export, plus the Phase 4 seed-bug migration that made the
balance sheet balance. Tagged `v0.15.1-phase5-part1`. Parts 2–5
of Phase 5 remain.

### Added

**Phase 5 Part 1 — Financial statements (2026-10-19)**

- `app/tenants/reports/` module — read-only, no models. Blueprint,
  routes, forms, permissions, classification constants, four
  services, five templates.
- `classification.py` — `CASH_ACCOUNTS`, `CASH_FLOW_CATEGORY`,
  `CASH_FLOW_LABELS`, `INCOME_STATEMENT_SECTIONS`,
  `BALANCE_SHEET_SECTIONS`; `ReportError`.
- `services/period.py` — `ReportPeriod`, `prior_period`,
  `prior_fiscal_year_end`.
- `services/income_statement_service.py`,
  `services/balance_sheet_service.py`,
  `services/cash_flow_service.py`.
- Routes: `/reports/` (landing), `/reports/income-statement`,
  `/reports/balance-sheet`, `/reports/cash-flow`; each with
  `?format=csv` sibling.
- Permissions: `report.view`, `report.export` (ADR-0041 §D9) —
  held by `tenant_admin`, `manager`, `accountant`, `auditor`.
- Reports sidebar section in `app/core/templates/layouts/base.html`,
  gated on `report.view`.
- 54 tests across `tests/unit/` and `tests/integration/`. The
  Phase 5 Part 1 exit criterion is
  `tests/integration/test_reports_balance.py::test_balance_sheet_balances_after_every_operation`.

**Migration `0038_fix_gl_account_types`**

- Corrects three `gl_accounts` rows seeded by Phase 4 with wrong
  `type` values: `1090 ASSET`→`asset`, `2050 LIABILITY`→
  `liability`, `5060 EXPENSE`→`income`. The `5060` bug (Loan
  Recoveries seeded as `expense` when ADR-0037 §D10 says income)
  had silently excluded Loan Recoveries activity from the income
  statement since Phase 4 — invisible because no Phase 4 test
  posted to `5060`. Phase 5 Part 1's balance sheet guard
  surfaced it on first contact.

**Documentation**

- `docs/30_phase5_plan.md` — Phase 5 working plan.
- `docs/adr/0041-financial-statement-formats.md` (Proposed).
- `docs/adr/0042-bank-reconciliation-workflow.md` (Proposed;
  pending Part 2).
- `docs/adr/0043-manual-journal-entries.md` (Proposed; pending
  Part 3).
- `docs/adr/0044-period-close-and-fiscal-year-locks.md`
  (Proposed; pending Part 4).
- `docs/adr/0045-bank-account-gl-codes.md` (Proposed; pending
  Part 5).

### Changed

- `app/tenants/reports/forms.py` — `ReportPeriodForm` gains
  `validate_end` so a reversed date range shows a form error
  rather than a 500.
- `app/core/security/rbac.py` — `_PHASE5_REPORTS_PERMISSIONS`
  block.
- `app/core/templates/layouts/base.html` — Reports sidebar
  section.

### Fixed

- `app/core/tenancy/provisioning.py` — `DEFAULT_GL_ACCOUNTS`:
  `1090` (`asset`), `2050` (`liability`), `5060` (`income`) types
  corrected (paired with migration `0038_fix_gl_account_types`
  for existing tenants).

### Notes

- Test suite: **1424 passed, 1 skipped** (54 new Part 1 tests).
- Migration head: `0038_fix_gl_account_types`.
- ADRs 0041–0045 are on disk as Proposed. 0041's implementation
  is complete; 0042–0045 are scheduled for Parts 2–5.
- No new tables. The reports module reads `journal_lines` and
  `gl_accounts`. Migration `0038` is a data fix, no schema change.
- The three financial statements' classification constants
  (`CASH_FLOW_CATEGORY`, `INCOME_STATEMENT_SECTIONS`,
  `BALANCE_SHEET_SECTIONS`) are guard-enforced: a new source-kind
  or chart account that is not classified raises `ReportError` at
  render time. See `docs/phase3_state.md` §2.8 for detail.

---

## [v0.14.0-phase4] - 2026-10-19

**Phase 4 complete.** Loans: eight parts plus a post-close
hardening pass. Delivered loan products, applications, guarantors,
approval workflow, accounts, disbursement, amortisation, repayment
allocation, interest accrual, arrears and penalties, provisioning,
and suspension — with the general ledger correct at every step.

### Added

**Phase 4 pre-work (2026-10-16)** — schema reservations and
integration interfaces so that Parts 1–10 and the Phase 5 bank
integration do not require migrations on tables with live rows.

- `migrations/versions/0025_tenant_columns.py` — reserves
  `country_code`, `entity_type`, `parent_tenant_id` on `tenants`
  (ADR-0038). No reader; the schema-drift test confirms the model
  matches.
- `migrations/versions/0026_bank_accounts.py` — reserves the
  `bank_accounts` table (ADR-0039). Schema only; services land in
  Phase 5.
- `migrations/versions/0027_backfill_bank_gl.py` — adds
  `1050 Bank - In Transit` and `5051 Bank Charges` to the GL chart
  and backfills existing tenants.
- `app/integrations/mobile_money/base.py` — `MobileMoneyProvider`
  ABC (Phase 7).
- `app/integrations/id_verification/base.py` — `IDVerifier` ABC
  (Phase 8).
- `app/integrations/bank_statements/base.py` —
  `BankStatementImporter` ABC (Phase 5).
- `flask demo-reset` — one command from a partial DB to a fully
  seeded demo tenant.
- `flask state` — reports tenant count, entity counts, GL chart
  size, bank accounts, member-to-account consistency, and
  trial-balance status.
- `flask seed-demo-sacco` extended with bank accounts and
  consistency verification.
- `tests/architecture/test_integrations_importable.py` (5 tests).
- Suite: 983 → 988.

**Phase 4 pre-conditions closed (2026-10-17)** — the three items
tracked in `docs/23_handoff.md` §7.2 from the prior version of that
document.

- **`tenant_domains` RLS removed.** Migration
  `0028_tenant_domains_no_rls` disables RLS; ADR-0040 documents
  the reason; `tests/integration/test_tenant_domains.py` (4 tests)
  covers resolver-under-no-tenant, cross-tenant read, unique-index
  enforcement, and a guard that RLS stays disabled.
- **Platform console reachable.** `app/__init__.py::_before` had a
  no-tenant allowlist of `endpoint.startswith("platform_admin.")`.
  Replaced with `request.blueprint in _TENANTLESS_BLUEPRINTS`
  (frozen set: `platform_admin`, `platform_tenants`, `plans`,
  `billing`, `platform_status`).
  `tests/integration/test_platform_ui_smoke.py` covers 9 routes ×
  3 sweeps (200 as platform admin, 403 as tenant admin, 302
  anonymous) — 27 tests + 1 documented empty parametrize.
  `tests/integration/test_platform_admin.py` at 18/18.
- **`audit_log` / `_WIPE_ORDER` contradiction resolved in favour
  of the code.** The tuple entry is kept; the comment block above
  `_WIPE_ORDER` rewritten to say the wipe fires (FK-safe order,
  poison-row isolation between tests, segment-scoped chain test
  does not need accumulation). Per-module purge in
  `tests/integration/test_audit_viewer.py` retained as
  belt-and-braces.
- Suite: 988 → 1019.

**Phase 4 Part 1 — Loan products (2026-10-17)**

- `migrations/versions/0029_loan_products.py` — `loan_products`,
  `loan_product_rates`, `loan_product_fees` with strict RLS.
  CHECKs on `interest_method`, `schedule_frequency`, and fee
  `basis`/`timing`.
- `migrations/versions/0030_backfill_loan_gl.py` — `1090
  Allowance for Loan Losses`, `2050 Member Loan Credits`,
  `5060 Loan Recoveries`. `DEFAULT_GL_ACCOUNTS` 23 → 26.
- `app/tenants/loans/` module: `blueprint.py`, `forms.py`,
  `models.py`, `permissions.py`, `routes.py`, `README.md`,
  `services/product_service.py`,
  `templates/loans/products/{list,form,detail}.html`.
- `LoanProduct`, `LoanProductRate`, `LoanProductFee` models.
- `_seed_default_loan_products()` in
  `app/core/tenancy/provisioning.py` — seeds four products per
  tenant (`EMERG`, `BUSINESS`, `DEVELOP`, `AGRI`); `demo-reset`
  calls the same seeder so existing tenants get them too.
- `_PHASE4_LOANS_PERMISSIONS` block in `app/core/security/rbac.py`
  — seventh extension block, wired into `ROLE_PERMISSIONS` via the
  same walker as the six Phase 3 blocks.
- `LoanProductForm` uses `InputRequired` (not `DataRequired`) on
  numeric fields that admit zero — `DataRequired` treats `0` as
  falsy and rejects valid products whose `requires_guarantors`,
  `interest_rate`, `min_amount`, or `max_savings_multiple` is
  zero.
- Tests: `tests/unit/test_loan_product_service.py` (15),
  `tests/integration/test_loan_products.py` (8),
  `tests/integration/test_loan_product_gl.py` (5).
- `test_ui_smoke.py` (+1), `test_role_smoke.py` (+11).
- Suite: 1019 → 1059.

**Phase 4 Part 2 — Loan applications + guarantors (2026-10-18)**

- `migrations/versions/0031_loan_applications.py` —
  `loan_applications`, `loan_guarantors` with strict RLS. Snapshot
  JSONB freezes product terms at submit time;
  `threshold_at_submission` records the approval tier boundary
  (ADR-0032 §D9). Rejection code + reason pair enforced by CHECK.
- `LoanApplication`, `LoanGuarantor` models.
- `application_service` — `create`, `update`, `submit`,
  `withdraw`, `revise_from_withdrawn`. `_VALID_TRANSITIONS` table
  documents all seven states; Part 2 implements the transitions
  up through submission and withdrawal. Snapshot is frozen before
  mutation so a lazy load in `_freeze()` cannot trigger an
  autoflush inside a half-mutated transaction.
- `guarantor_service` — `add`, `remove`, `accept`, `decline`.
  Self-guarantee refused, duplicate refused, savings-backed pledge
  checked against the guarantor's balance.
- Routes: 11 new under `/loans/applications/` and
  `/loans/guarantors/`.
- Templates: `loans/applications/{list,form,detail,_guarantors}.html`.
- `tenant_admin` gains `loans.apply` — matching the "tenant admin
  holds every module permission" pattern in savings, shares, cash.
- Sidebar: Loans section gains Applications + New application,
  with `.nav-action` styling that distinguishes create links from
  navigation links across all sections.
- Demo seed: five applications spanning the Part 2 state machine
  (2 draft, 2 submitted, 1 withdrawn) with four guarantors
  (2 accepted, 2 proposed).
- Tests: `tests/unit/test_application_service.py` (16),
  `tests/unit/test_guarantor_service.py` (11),
  `tests/integration/test_loan_applications.py` (8),
  `tests/integration/test_loan_guarantors.py` (5),
  `test_role_smoke.py` (+8).
- Suite: 1059 → 1107.

**Phase 4 Part 3 — Approval workflow (2026-10-18)**

- `migrations/versions/0032_loan_approval_threshold.py` — adds
  `approval_threshold NUMERIC(18,2)` to `loan_products` (default
  500,000). Per ADR-0032 §D1.
- `application_service` extended with `review`, `approve`,
  `reject`, `revise_from_rejected`.
- `approval_service` — tier decision by amount, self-approval
  refusal, rejection code + reason pairing (ADR-0032 §D4/§D5).
- Routes: `/loans/applications/<id>/review`, `/approve`,
  `/reject`.
- Templates: `applications/review.html`,
  `applications/reject.html`.
- Tests: `tests/unit/test_approval_service.py` (25),
  `tests/integration/test_loan_approval.py` (9).

**Phase 4 Part 4 — Loan accounts and disbursement (2026-10-18)**

- `migrations/versions/0033_loans.py` — `loans`, `loan_schedule`,
  `loan_transactions` with strict RLS.
- `migrations/versions/0034_loans_hardening.py` — CHECK
  constraints, `UNIQUE (tenant_id, application_id)`, FK `ON
  DELETE SET NULL`, RLS policy fix (platform-admin branch +
  NULLIF guard). Retrofits a schema-drift defect in 0033
  (invisible to the test suite because `db.create_all()` builds
  the test DB from models).
- `loan_service` — `create_from_application`, `disburse`,
  `close`, `write_off`, `assert_repayable`.
- `schedule_service` — flat and declining amortisation; daily,
  weekly, monthly, bullet; largest-remainder rounding so the
  closing balance is exactly zero.
- Routes: six `/loans/accounts/*` handlers.
- Templates: `accounts/{list,detail,schedule,disburse,write_off}.html`.
- Tests: `tests/unit/test_schedule_service.py`,
  `tests/integration/test_loan_accounts.py` (5).

**Phase 4 Part 5 — Repayment posting (2026-10-19)**

- `allocation.allocate()` — pure function per ADR-0033 §D8
  (penalty → interest → principal → credit, FIFO by bucket).
- `repayment_service.post()` — row lock (§D9), schedule FIFO
  (§D10), transaction row (§D7), inline GL posting (interest and
  penalty both `CR 1110`, matching the corresponding accruals per
  ADR-0033 §D5 amended and Part 7's penalty amendment),
  auto-close on zero balance (ADR-0036 §D4).
- Route: `/loans/accounts/<id>/repay`.
- Template: `accounts/repay.html`.
- `loans.repay` permission — `tenant_admin`, `manager`,
  `loan_officer`, `teller`.
- Tests: `tests/unit/test_loan_allocation.py` (10),
  `tests/integration/test_loan_repayments.py` (8).

**Phase 4 Part 6 — Interest accrual (2026-10-19)**

- `migrations/versions/0035_loans_accrual.py` —
  `loans.last_accrued_date`, `loans.interest_accrued_unposted`;
  `ck_loan_transactions_kind += 'interest_accrual'`.
- `accrual_service` — pure `accrue_one()`, calendar-month day
  count reconciling with `schedule_service` (ADR-0031 §D8);
  exclusive-start anchor; month-end posting; inline GL
  `DR 1110 / CR 4000` per ADR-0037 §D3.
- CLI: `flask loans accrue --as-of --dry-run`.
- `loans.interest` added to `KNOWN_SOURCE_KINDS`.
- Tests: `tests/unit/test_loan_accrual.py` (19),
  `tests/integration/test_loan_accrual.py` (12),
  `tests/integration/test_loan_lifecycle.py` (5 — the exit
  criterion tests).

**Phase 4 Part 7 — Arrears and penalties (2026-10-19)**

- `migrations/versions/0036_loans_penalty.py` —
  `loans.days_past_due`, `penalty_rate_per_day`,
  `penalty_accrued_unposted`, `penalty_accrued_total`,
  `last_penalty_date`, `grace_days`, `penalty_cap_percent`;
  `loan_products.grace_days`, `penalty_cap_percent`;
  `ck_loan_transactions_kind += 'penalty_accrual'`.
- `aging.py` — `compute_dpd`, `compute_overdue_amount`,
  `aging_bucket`, `recompute_and_apply` (drives `active ↔
  in_arrears` status flip per ADR-0034 §D2).
- `penalty_service.py` — daily accrual on the non-compounding
  base (principal + interest only, §D5), grace period (§D3),
  lifetime cap (§D7), month-end posting.
- Repayment GL amendment: penalty CR moves from `4020` to `1110`
  to pair with the accrual's `DR 1110` (ADR-0037 §D4/§D5).
- CLI: `flask loans penalise --as-of --dry-run`.
- `loans.penalty` added to `KNOWN_SOURCE_KINDS`.
- Tests: `tests/unit/test_aging.py` (23),
  `tests/unit/test_loan_penalty.py` (7),
  `tests/integration/test_loan_penalty.py` (12).

**Phase 4 Part 8 — Provisioning + suspension (2026-10-19)**

- `migrations/versions/0037_loans_provisioning.py` —
  `loan_provisions` table; `loans.status_reason`,
  `status_reason_code`, `status_changed_at`.
- `provision_service.py` — `compute_required`, `run_provision`,
  per-tenant rate override via
  `TenantConfig.settings.loan_provision_rates` (ADR-0035 §D11),
  idempotent within a run date (§D12).
- `aging_bucket` reworked to ADR-0035 §D1 buckets (`'1'..'5'`).
- `loan_service.suspend()` / `resume()` with §D10 DPD freeze;
  `write_off` accepts `suspended`; `status_reason*` recorded on
  every manual transition.
- Route: `/loans/reports/aging` — read-only (ADR-0035 §D10).
- CLI: `flask loans provision --as-of --dry-run`.
- `loans.provision` added to `KNOWN_SOURCE_KINDS`.
- `flask demo-reset` wipe order corrected for the loan family
  (`loan_transactions`, `loan_provisions`, `loan_schedule`,
  `loans` before `loan_applications`).
- Tests: `tests/unit/test_provisioning.py` (16),
  `tests/integration/test_loan_provision.py` (7),
  `tests/integration/test_loan_suspension.py` (7),
  `tests/integration/test_loan_aging_report.py` (3).

**Phase 4 post-close hardening pass (2026-10-19)**

- Fail-closed config: `app/config.py` gained `validate()`
  classmethods on all four environment classes; `create_app()`
  calls `config_class.validate()`. Guards: dev-default secrets
  in staging/prod, `memory://` rate limiting, empty
  `TRUSTED_HOSTS`, non-HTTPS scheme, insecure session cookie,
  disabled CSRF, mutually-exclusive `MAIL_USE_TLS`/`MAIL_USE_SSL`,
  `sacco_dev` URI in prod.
- Flask-Login session invalidation on password change:
  `app/core/security/session_guard.py`; `_load_user` compares
  `session["_tv"]` to `user.token_version`; login routes
  snapshot the version on four paths.
- `SET LOCAL app.enc_key` on every connection — fixes a latent
  crypto bug.
- `KNOWN_SOURCE_KINDS` in `gl_service.py` — validates every
  `source_kind` at `post()` time; `test.*` (dot) namespace
  reserved for `test_gl_entries.py`.
- Rate limits on 2FA verification routes.
- `wsgi.py` rewritten: fail-closed `FLASK_ENV`, memoized
  `get_app()`, `atexit` pool disposal.
- `app/core/security/startup_checks.py` — Postgres role check,
  pgcrypto check, default credential warning, Redis posture
  warning, DEBUG warning.
- Tests: `tests/architecture/test_config_guards.py` (10 new
  tests, one per guard plus a happy-path); `test_gl_entries.py`
  adjusted for the source-kind guard.

### Changed

- `app/__init__.py` — `_TENANTLESS_BLUEPRINTS` replaces the
  endpoint-prefix check; registers the loans blueprint;
  `_import_models` imports `app.tenants.loans.models`.
- `app/conftest.py` — `TENANT_TABLES` gains `loan_products`,
  `loan_product_rates`, `loan_product_fees`, `loan_applications`,
  `loan_guarantors`; `_WIPE_ORDER` gains the same five tables plus
  `dividend_declarations`/`dividend_allocations`; `audit_log` out
  of `TENANT_TABLES` (RLS disabled in 0024); `tenant_domains` out
  of `TENANT_TABLES` (RLS disabled in 0028).
- `app/core/security/rbac.py` — `_PHASE4_LOANS_PERMISSIONS` block
  added; `tenant_admin` gains `loans.apply`.
- `app/core/security/audit.py` — `AUDITED_TABLES` gains the five
  loan tables.
- `app/core/templates/layouts/base.html` — Loans sidebar section
  gains Applications and New application; `.nav-action` class
  applied consistently to create-link items across all sections.
- `migrations/env.py` — version-advance assertion skipped when
  `alembic_version` does not exist (fixes `flask db current` on a
  fresh DB; the query used to raise `UndefinedTable`).
- `tests/conftest.py` — **explicit import list** replaces
  `from app.conftest import *`. Python's star import skips every
  name starting with an underscore; four autouse fixtures in
  `app/conftest.py` are underscore-prefixed, so a star import
  silently dropped all four (including `_wipe_tenant_tables`) for
  every test under `tests/`. Tests under `app/**/tests/` inherit
  directly and were unaffected. That asymmetry was the root cause
  of a six-hour member-leak debug during Part 2. New autouse
  fixtures must be added to the explicit list by name.
- `app/conftest.py::_wipe_tenant_tables` — **DELETE (not TRUNCATE)
  with `set_platform_admin(True)`.** TRUNCATE requires ACCESS
  EXCLUSIVE locks; any idle pooled connection stalls it — a hang,
  not a failure. DELETE only takes row locks. Setting the
  contextvar makes the `before_cursor_execute` listener issue
  `SET LOCAL app.is_platform_admin = 'true'` before each statement,
  bypassing RLS. `session.remove()` and `engine.dispose()` before
  the `engine.begin()` block release locks the prior test's
  connection was holding.

### Fixed

- `app/core/storage/local.py` — `DocumentStoreError` import added;
  the exception was raised but never imported. (Part 1 lint
  cleanup.)
- `app/platform/admin/services/impersonation_service.py` — PEP 563
  forward references enabled via `from __future__ import
  annotations`; the type hints referenced `ImpersonationSession`
  before its local import.
- `app/core/storage/__init__.py` — unused `hashlib` import removed.
- `app/core/tenancy/context.py` — `contextmanager` import moved to
  top of file.
- `tests/integration/test_password_reset.py` — `contextmanager`
  import moved to top of file.
- `tests/integration/test_savings_transactions.py` — dead
  attribute-access line the auto-fix left behind removed.
- `tests/integration/test_shares_http.py` — duplicate
  `tenant_model` fixture removed.
- `migrations/versions/0011_recovery_codes.py` — diagnostic prints
  removed.
- `tests/integration/test_platform_admin.py` —
  `_end_all_impersonation_sessions` consolidated; writes
  `'manual'` (the CHECK constraint on
  `impersonation_sessions.ended_reason` does not permit
  `'test_cleanup'`).

### Notes

- Test suite: **1370 passed, 1 skipped**. The skip is a documented
  empty parametrize in `test_platform_ui_smoke.py`
  (`PLATFORM_POST_ROUTES` intentionally empty until per-route form
  fields are verified).
- Migration head: `0037_loans_provisioning`. Single linear chain,
  no merges.
- ADRs 0031–0037 accepted (loans). ADRs 0038–0040 accepted
  (Phase 4 pre-work and pre-conditions).
- `docs/28_phase4_plan.md`, `docs/29_phase4_scope_amendments.md`,
  `docs/phase4_complete.md`,
  `docs/adr/0038-tenant-hierarchy-and-multicountry.md`,
  `docs/adr/0039-bank-accounts-and-integration-interfaces.md`, and
  `docs/adr/0040-rls-applies-to-tenant-data-only.md` all landed
  during the Phase 4 arc.
- Test-suite runtime at Phase 4 close was ~9.5 minutes (573 s).
  Later runs on the same machine measured 14:20 for the same
  1370-test suite; per-test `engine.dispose()` in the central
  wipe remains the dominant cost. Dropping the dispose saves a
  large fraction of that and does not affect correctness; the
  `ResourceWarning`s in the output come from the dispose and are
  cosmetic.
- Five empty service stubs in `app/tenants/loans/services/`
  (`amortization_service.py`, `appraisal_service.py`,
  `collateral_service.py`, `disbursement_service.py`,
  `restructuring_service.py`) remain as housekeeping items.
- The seven Phase 4 exit criteria (per
  `docs/phase4_complete.md` §2.3) are each verified by a named
  test. See `docs/phase3_state.md` §1.2 for the mapping.

---

## [v0.13.0-phase3] - 2026-10-15

Phase 3 complete. Parts 1–10 delivered, plus a post-close sweep
following a browser walkthrough. Phase 4 (Loans) next.

**Test suite at Phase 3 close:** 981 passed, 0 failed.

### Added

**Phase 3 Part 1 — Schema + GL core**

- `migrations/versions/0016_branch_columns.py` — a Phase 2 fix
  that landed during Phase 3 (adds `branches.address` and
  `branches.phone`).
- `migrations/versions/0017_gl_core.py` — `journal_entries`,
  `journal_lines` with strict RLS. Implements ADR-0028.
- `migrations/versions/0018_savings.py` — `savings_products`,
  `savings_product_rates`, `savings_accounts`,
  `savings_transactions`. Seeds four default products and their
  initial rate rows for every existing tenant.
- `app/tenants/accounting/models.py` — `JournalEntry`,
  `JournalLine` added.
- `app/tenants/accounting/services/gl_service.py` — `post()`,
  `reverse()`, and the pure line-validation helpers.
- `app/tenants/accounting/services/trial_balance_service.py` —
  `compute()` returns the trial balance as of a date.
- `app/tenants/accounting/permissions.py` — `accounting.read`,
  `accounting.post`.
- `app/tenants/accounting/routes.py` — trial-balance viewer at
  `/accounting/trial-balance`.
- `app/tenants/accounting/templates/accounting/trial_balance.html`.
- `app/tenants/savings/models.py` — four model classes.
- `_seed_default_savings_products()` in
  `app/core/tenancy/provisioning.py` — seeds the four products for
  new tenants. Mirrors the SQL seed in `0018_savings`.
- `DEFAULT_GL_ACCOUNTS` extended with `4030 Cash Over` and
  `5050 Cash Short`. Twenty-one accounts total.
- Tests: `tests/unit/test_gl_posting.py` (~35 cases),
  `tests/integration/test_gl_entries.py` (14),
  `tests/integration/test_trial_balance.py` (11).

**Phase 3 Part 2 — Savings products and accounts**

- `app/tenants/savings/permissions.py`, `blueprint.py`,
  `forms.py`, `routes.py`.
- `app/tenants/savings/services/product_service.py`,
  `account_service.py`.
- Templates: `savings/products/{list,form,detail}.html`,
  `savings/accounts/{list,form,detail}.html`.
- Fifteen routes registered under `/savings/`.
- Tests: `tests/unit/test_savings_product_service.py` (22),
  `tests/unit/test_savings_account_service.py` (16),
  `tests/integration/test_savings_products.py` (18),
  `tests/integration/test_savings_accounts.py` (15).

**Phase 3 Part 3 — Savings transactions**

- `app/tenants/savings/services/transaction_service.py` —
  `deposit()`, `withdraw()` with `SELECT ... FOR UPDATE` on the
  account row. Both post a balanced journal entry inline
  (ADR-0028 §D7).
- `app/tenants/savings/services/maker_checker_service.py` —
  `is_required()`, `require_approval()`; four refusal codes
  (ADR-0025 §D5).
- Routes: `POST /savings/accounts/<id>/deposit` and
  `/withdraw`. Two-step approval for above-threshold withdrawals.
- Templates: `savings/accounts/deposit.html`,
  `savings/accounts/withdraw.html`.
- Tests: `tests/unit/test_maker_checker_service.py` (14),
  `tests/unit/test_savings_transaction_service.py` (12),
  `tests/integration/test_savings_transactions.py` (21, including
  the concurrency test).

**Phase 3 Part 4 — Interest accrual**

- `app/tenants/savings/services/interest_service.py` —
  `accrue_account()`, `post_account()`, `accrue_all_active()`,
  `post_all()`; the pure helpers `compute_range()`,
  `daily_amount()`. Implements ADR-0024.
- `app/tenants/savings/services/account_service.settle_and_close()`
  — the close-with-interest flow (ADR-0024 §D11).
- CLI commands in `app/cli.py`: `flask savings accrue`,
  `flask savings post`. Celery Beat wiring deferred to Phase 7.
- Tests: `tests/unit/test_interest_service.py` (22),
  `tests/integration/test_interest_posting.py` (13, including the
  exit criterion `test_interest_accrual_exact_to_the_cent`).

**Phase 3 Part 5 — Shares**

- `migrations/versions/0019_shares.py` — `share_products`,
  `share_accounts`, `share_transactions` with strict RLS.
  Implements ADR-0026.
- `app/tenants/shares/` module: `models.py`, `permissions.py`,
  `blueprint.py`, `forms.py`, `routes.py`.
- `app/tenants/shares/services/product_service.py`,
  `account_service.py`, `transaction_service.py` — purchase,
  redeem (with override flow), transfer, redeem-all-for-exit.
- Twelve routes under `/shares/`.
- Templates: `shares/products/{list,form}.html`,
  `shares/accounts/{list,detail}.html`, `buy.html`,
  `redeem.html`, `transfer.html`, `register.html`.
- Tests: `tests/unit/test_shares_product_service.py` (21),
  `tests/integration/test_shares_products_accounts.py` (14),
  `tests/integration/test_shares_transactions.py` (19),
  `tests/integration/test_shares_http.py` (9).

**Phase 3 Part 6a — Dividends (declaration and allocation)**

- `migrations/versions/0023_dividends.py` — `dividend_declarations`
  and `dividend_allocations` with strict RLS. Implements ADR-0029.
- `app/tenants/shares/models.py` — `DividendDeclaration`,
  `DividendAllocation` added. `ShareTransaction` unchanged;
  `kind = 'dividend'` remains in its CHECK but is not used by the
  new path (see ADR-0029 §D5).
- `app/tenants/shares/services/dividend_service.py` — the two public
  symbols `declare_and_allocate()` and `allocate_amounts()`, plus
  the internal `_holdings_by_account()` snapshot and the
  `DividendError` refusal type. Allocation uses the largest-remainder
  (Hamilton) method, so per-member amounts sum exactly to the
  declaration total — no suspense account is needed.
- `app/tenants/shares/permissions.py` — `shares.dividend.declare`
  (`tenant_admin` only) and `shares.dividend.read` (also granted to
  `manager`, `accountant`, `auditor`).
- `app/tenants/shares/forms.py` — `DividendDeclarationForm`.
- `app/tenants/shares/routes.py` — three routes under
  `/shares/dividends/`: list, new (declare), detail.
- Templates: `shares/dividends/{list,new,detail}.html`.
- `app/core/security/rbac.py` — `_PHASE3_DIVIDEND_PERMISSIONS`
  block appended.
- Tests: `tests/unit/test_dividend_allocation.py` (22),
  `tests/integration/test_dividend_service.py` (13),
  `tests/integration/test_dividend_http.py` (5). The unit tests
  cover the largest-remainder arithmetic directly, including the
  degenerate one-cent-for-two-members case and a parametrised sum
  invariant across ten real-world shapes.

**Phase 3 Part 6b — Share certificates**

- `app/tenants/shares/services/certificate_service.py` — the
  previously-empty placeholder is now the certificate context
  builder. `certificate_context()` reads a `ShareAccount` and
  returns a dict the print-CSS template consumes. Gate is
  ADR-0026 §D12 via ADR-0030 §D3: a holding is eligible when it
  is greater than zero and at or above the product's
  `minimum_shares`. Two refusal codes — `no_shares_held` and
  `below_share_minimum` — name the two distinct failure modes.
- `app/tenants/shares/routes.py` — `GET
  /shares/accounts/<id>/certificate`. No new permission; gated on
  `shares.read`.
- `app/tenants/shares/templates/shares/certificate.html` —
  print-CSS certificate page matching the Phase 2 statement and
  membership-card pattern.
- `app/tenants/shares/templates/shares/accounts/detail.html` —
  a "Share certificate" link, gated on eligibility.
- Tests: `tests/integration/test_certificate_service.py` (13)
  and `tests/integration/test_certificate_http.py` (5). Coverage
  includes the at-exactly-minimum boundary, the below-minimum
  refusal, the zero-holding refusal, the deactivated-product
  case, and non-revocation when a holding drops below the minimum
  after a first certificate is printed.
- No migration. No new model. No new permission. The reference
  string `SHR-{account_id:08d}` identifies the account, not the
  print (ADR-0030 §D7).

**Phase 3 Part 7 — Teller cash**

- `migrations/versions/0020_cash.py` — `cash_sessions`,
  `cash_movements` with strict RLS. Implements ADR-0027.
- `migrations/versions/0021_cash_gl_accounts.py` — backfill
  `4030 Cash Over`, `5050 Cash Short` for pre-Phase-3 tenants.
- `migrations/versions/0022_cash_variance_check.py` — relax the
  variance-reason CHECK to allow zero-variance closes.
- `app/tenants/cash/` module: `models.py`, `permissions.py`,
  `blueprint.py`, `forms.py`, `routes.py`.
- `app/tenants/cash/services/movement_service.py`,
  `session_service.py`.
- Seven routes under `/cash/`.
- Templates: `sessions.html`, `session_detail.html`,
  `session_open.html`, `movements.html`, `denominations.html`.
- Tests: `tests/unit/test_variance_arithmetic.py` (30),
  `tests/integration/test_cash_session.py` (17, including the exit
  criterion `test_session_closes_with_zero_variance`),
  `tests/integration/test_cash_http.py` (8).

**Phase 3 Part 8 — GL viewer + trial balance**

- `app/tenants/accounting/templates/accounting/trial_balance.html`
  — the viewer page. As-of date selector, account rows with debit
  and credit totals, and a balancing footer.
- `tests/integration/test_trial_balance.py` — the exit criterion
  `test_balanced_after_every_operation` iterates every money
  movement and asserts the trial balance nets to zero after each.

**Phase 3 Part 9 — Passbook + statements**

- `app/tenants/savings/services/passbook_service.py` —
  `passbook_context()` builds a print-CSS passbook with the
  transaction history and running balance.
- `app/tenants/shares/services/statement_service.py` —
  `statement_context()` interleaves share transactions and
  dividend allocations into a chronological list.
- Routes: `GET /savings/accounts/<id>/passbook`,
  `GET /shares/accounts/<id>/statement`. Both record a
  best-effort audit row.
- Templates: `savings/passbook.html`, `shares/statement.html` —
  print-CSS pages matching the Phase 2 statement pattern and the
  Part 6b certificate.
- Tests: `tests/integration/test_passbook.py` (6),
  `tests/integration/test_share_statement.py` (7).

**Phase 3 Part 10 — Closing sweep**

- `docs/24_phase3_closure.md` — the auditor-facing closure summary.
- Central test wipe in `app/conftest.py` — replaces eight per-file
  cleanup fixtures with one `_wipe_tenant_tables` autouse fixture,
  driven by `_WIPE_ORDER`. Skips `branches`, `users`, and
  `user_sessions` (owned by session-scoped fixtures), rolls back
  and re-raises on failure.
- `tenant_context` accepts `int | Tenant` — a `_coerce_tenant`
  helper loads the model from an id.
- `tests/architecture/test_schema_matches_migrations.py` —
  the schema-drift guard. Two tests: model→DB and DB→model.
- `app/conftest.py` — a reusable `http_client` fixture and the
  `no_db` marker for tests that install a stub over `db.session`.
- `app/core/templates/layouts/base.html` — flash block added so
  flashed messages render on every page.

**Phase 3 post-close — UI and role smoke tests**

- `tests/integration/test_ui_smoke.py` — five tests that POST a
  valid form, follow the redirect, and assert the resource is in
  the database. Catches the "service flushes, route forgets to
  commit, request discards the work" class. Added after a browser
  walkthrough revealed a shares product create that flushed but
  never committed — the response redirected, the follow-up GET
  404'd, and nothing was written.
- `tests/integration/test_role_smoke.py` — a parametrized matrix
  of (role, path, expected_status) covering six staff roles:
  `tenant_admin`, `manager`, `teller`, `accountant`, `auditor`,
  `loan_officer`. 52 cases. Catches a `@require_permission`
  decorator that was removed or misspelled, and a `rbac.py`
  change that widens or narrows access unintentionally.
- `_seed_default_shares_products()` in
  `app/core/tenancy/provisioning.py` — seeds one `ORD` product
  (par value 10,000 UGX, minimum 5 shares) for every new tenant.
  Tenants created before Phase 3 are not backfilled by this; the
  UI's "Products → New" form is the intended manual path.
- Test suite grew from 924 to 981 (57 new tests, all post-close).

**Phase 3 — Cross-cutting**

- `app/core/tenancy/context.py` — `_tenant_id` snapshot contextvar.
  `get_tenant_id()` reads it; `tenant_context` maintains the pair.
  Narrowed the exception catch to `DetachedInstanceError` only.
  `tenant_context` accepts `int | Tenant` (post-close).
- `app/core/security/rbac.py` — six extension blocks appended at
  the bottom: `_PHASE3_ACCOUNTING_PERMISSIONS`,
  `_PHASE3_SAVINGS_PERMISSIONS`,
  `_PHASE3_TRANSACTIONS_PERMISSIONS` (maker-checker),
  `_PHASE3_SHARES_PERMISSIONS`,
  `_PHASE3_CASH_PERMISSIONS`,
  `_PHASE3_DIVIDEND_PERMISSIONS`.
  `transactions.approve` granted to `tenant_admin` and `manager`.
  `shares.dividend.declare` granted to `tenant_admin` only.
- `app/core/templates/layouts/base.html` — sidebar sections for
  Savings, Shares, Cash, Accounting; trial-balance link; dividends
  link; flash block.
- `app/__init__.py` — registers the savings, shares, cash
  blueprints; imports their model modules.
- `app/conftest.py` — `TENANT_TABLES` extended with the eleven new
  tables; central wipe `_WIPE_ORDER`; `http_client` fixture;
  `no_db` marker; `pytest_configure` registers the marker.
- `app/core/security/audit.py` — `AUDITED_TABLES` extended with
  the eleven Phase 3 tables.
- `app/core/tenancy/provisioning.py` —
  `_seed_default_savings_products()` and
  `_seed_default_shares_products()` called from
  `provision_tenant`; `DEFAULT_GL_ACCOUNTS` extended to 21 entries.
- Seven ADRs written and implemented: ADR-0024 through ADR-0030.

### Changed

- `app/core/security/audit.py` — `AUDITED_TABLES` gains the four
  savings tables, three shares tables, two cash tables, and the
  two journal tables.
- `app/conftest.py` — `TENANT_TABLES` gains the same twelve tables;
  the central wipe is introduced and the eight per-file cleanup
  fixtures are removed.
- `app/__init__.py` — registers the savings, shares, cash
  blueprints; imports their model modules.
- `app/core/templates/layouts/base.html` — sidebar sections for
  Savings, Shares, Cash, Accounting; dividends and trial-balance
  links; flash block.
- `app/core/tenancy/context.py` — `get_tenant_id()` reads the
  `_tenant_id` snapshot contextvar rather than the `Tenant`
  object's attribute. `get_tenant_id()` now catches only
  `DetachedInstanceError` rather than the broader `Exception`.
  `tenant_context` accepts `int | Tenant`.
- `app/tenants/savings/forms.py` — `OpenAccountForm.member_id`
  is a `SelectField` with `coerce=int`. Was an `IntegerField`.
- `app/tenants/savings/routes.py` — `new_account` populates
  `form.member_id.choices` from the tenant's active members.
- `app/tenants/savings/templates/savings/accounts/detail.html`
  — the action bar (Deposit, Withdraw, Passbook) is shown on
  every non-closed account. Was gated on `status == 'active'`.
- `app/tenants/shares/routes.py` — every write route now calls
  `db.session.commit()` after its service call and before the
  redirect. Eight call sites. The shares services use `flush()`
  and document "caller owns the transaction boundary"; the
  routes never did.

### Fixed

- Test cleanup for RLS-protected tables uses a raw DBAPI
  connection. The SQLAlchemy listener does not fire on raw
  cursors, so the `SET LOCAL` issued by the fixture cannot be
  overwritten between statements. See
  `docs/18_blueprint_conventions.md` §24.
- `savings_products.deleted_by` and `savings_accounts.deleted_by`
  added to migration `0018_savings` — they were declared by
  `SoftDeleteMixin` on the models but omitted from the migration.
- Migrations that write to an already-RLS-enabled table now
  disable RLS for the write and re-enable after. Discovered in
  `0021_cash_gl_accounts`; the `SET LOCAL
  app.is_platform_admin` approach does not survive the statement
  boundary in an Alembic migration context.
- `cash_sessions` variance-reason CHECK relaxed by
  `0022_cash_variance_check` — the original constraint required a
  reason whenever `variance` was non-NULL and rejected the happy
  path where variance is zero.
- The certificate HTTP test fixture `_seed_holder` returns the
  account **id**, not the ORM object. The previous version
  committed and expunged inside the tenant context, which left a
  detached instance whose `id` access in the test raised
  `DetachedInstanceError`. Fixtures whose return value is
  consumed outside the context that created them return
  primitives, not models.
- Test factories for the dividend HTTP tests are get-or-create
  rather than create-only. A create-only factory for a user keyed
  by `(tenant_id, username)` collides with a previous test's row
  whenever the per-file wipe fails to delete it; the fix is the
  same pattern `seed_user` uses.
- The dividend test wipe no longer deletes `branches` or `users`.
  Both are owned by session-scoped fixtures (`ProvisioningService`
  and `seed_user`), and a wipe that removes either trips an FK from
  `users.branch_id` or `audit_log.actor_user_id`, silently rolling
  back the entire cleanup transaction. The wipe's job is
  test-created data, not fixture-owned data.
- Shares write routes now commit their transactions explicitly
  (`app/tenants/shares/routes.py`, eight call sites). Previously
  the services flushed and the routes never committed, so every
  shares write — product create, purchase, redemption, transfer —
  was discarded at request teardown. Discovered via a browser
  walkthrough; `tests/integration/test_ui_smoke.py` now guards
  against regression.
- An `after_request` hook that committed every 2xx/3xx response
  was tried and rejected. It expired every ORM object in the
  session, which caused `ObjectDeletedError` on the next request
  in tests where the app context spans requests. Routes commit
  their own transactions; the smoke tests are the safety net for
  the ones that do not.
- The savings account-open form's `member_id` field is now a
  `SelectField` with choices populated from the current tenant's
  active members. Previously an `IntegerField`, which required
  the user to know the numeric member id and rendered as a blank
  input.
- The savings account detail page shows its Deposit, Withdraw,
  and Passbook action links on every non-closed account.
  Previously gated on `status == 'active'`, which hid the links
  on any account whose status was not exactly that string.
- `_seed_default_shares_products` seeds one `ORD` product per new
  tenant. Previously new tenants had no share product at all;
  the Shares module was unusable until one was created by hand.

### Notes

- Test suite: **981 passed, 0 failed**.
- Migration head: `0023_dividends`.
- Seven Phase 3 ADRs produced and implemented: 0024–0030.
- `docs/26_phase3_plan.md`, `docs/27_lender_edition_note.md`,
  `docs/phase3_state.md`, and `docs/24_phase3_closure.md` are new.
- All four Phase 3 exit criteria verified by named tests; see
  `docs/phase3_state.md` §1.1.
- Phase 3 grew from 510 tests at plan start to 981 at close — 471
  new tests across unit, integration, architecture, and security
  layers. The final 57 landed after formal Part 10 closure, when
  a browser walkthrough surfaced four UI defects the earlier
  suite could not see.

---

## [v0.12.0-phase2] - 2026-10-14

**Phase 2 complete.** Members, KYC, documents, search, bulk import,
statement, and membership card.

### Added

**Phase 2 Part 1 — Schema + numbering**

- `app/tenants/members/` module.
- Models: `Member`, `NextOfKin`, `Beneficiary`, `MemberDocument`.
- `MemberNumberService` — `MBR-YYYY-NNNNNN`, per tenant, per year
  (ADR-0020).
- Migration `0012_members` — four tenant-scoped tables with strict
  RLS; NIRA slot columns reserved on `members` (ADR-0021 §D4).
- ADR-0020 (member numbering).
- ADR-0021 (NIN validation and NIRA slot).
- ADR-0022 (document storage layout).
- ADR-0023 (member status workflow).
- `docs/04_functional_spec_sacco.md` sections 3–12.
- `docs/25_phase2_plan.md`.

**Phase 2 Part 2 — Member CRUD**

- List, detail, create, edit routes at `/members/`.
- `MemberForm` with client and server validation.
- PII masking on detail view for users without
  `members.pii.read`.
- `tests/integration/test_members_crud.py`.

**Phase 2 Part 3 — KYC gate + status workflow**

- `KycService` — L1 NIN format check (ADR-0021 §D2).
- `MemberService.transition()` — the six-state machine
  (ADR-0023 §D2).
- `StatusChangeForm`, `/members/<id>/status` route.
- KYC gate on the `pending_kyc → active` transition.
- `tests/unit/test_kyc_service.py`,
  `tests/unit/test_member_state_machine.py`,
  `tests/integration/test_member_lifecycle.py`.

**Phase 2 Part 4 — Next of kin + beneficiaries**

- `NextOfKinService`, `BeneficiaryService`.
- Pure share-sum validators: `validate_does_not_exceed_100`,
  `validate_sums_to_100`.
- Inline CRUD on the member detail page.
- `tests/unit/test_beneficiary_shares.py`,
  `tests/integration/test_kin_beneficiaries.py`.

**Phase 2 Part 5 — Document uploads**

- `app/core/storage/` — `DocumentStore` interface with two
  backends: `LocalDocumentStore` (dev/test), `S3DocumentStore`
  (staging/prod).
- `DocumentService` — presign, complete, download, delete.
- Per-kind size limits and MIME allow-lists (ADR-0022 §D9).
- Client-side SHA-256 in `static/js/upload.js`.
- Dev storage routes at `/__dev_storage__/...`.
- Migration `0013_uploaded_by_nullable` — allows system-generated
  documents with no human uploader.
- `tests/unit/test_storage_keys.py`,
  `tests/integration/test_document_uploads.py`.

**Phase 2 Part 6 — NIN/NIRA + phone normalization**

- `app/tenants/members/services/nira_client.py` — Phase 8 slot.
- `KycService.verify_phone`, `KycService.normalize_phone`.
- Uganda mobile and landline prefix support (7, 3, 4).
- `tests/unit/test_phone_validation.py`.

**Phase 2 Part 7 — Search**

- `SearchService` — auto-detects field (name, NIN, phone,
  member number) from the query.
- Name search: word-by-word substring, order-independent.
- NIN and phone: exact blind-index lookup.
- JSON endpoint `/members/search`.
- Migration `0014_phone_hash_index`.
- `tests/unit/test_search_detection.py`,
  `tests/integration/test_member_search.py`.

**Phase 2 Part 8 — Bulk import**

- `ImportService` — parse, validate, preview, commit.
- Excel (.xlsx) via `openpyxl` in read-only mode.
- Partial-success semantics: valid rows are imported; invalid
  rows are reported by row number.
- Batched inserts (500/flush); encrypted in one call per batch.
- Exit criterion met: 1,000 members in under 30 seconds.
- Migration `0015_gender_widen` — `VARCHAR(10)` → `VARCHAR(20)`
  for `members.gender`.
- `tests/unit/test_import_parsing.py`,
  `tests/integration/test_member_import.py`.

**Phase 2 Part 9 — Statement + membership card**

- `StatementService` — assembles the statement and card contexts.
- Standalone print-CSS templates: `statement.html`, `card.html`.
- Inline document content route for card photo embedding.
- `tests/integration/test_statement_card.py`.

### Changed

- **`app/__init__.py`** — imports `app.tenants.members.models`;
  registers the members blueprint; calls
  `register_dev_storage_routes(app)` when the backend is
  `local`.
- **`app/core/security/audit.py`** — `AUDITED_TABLES` gains the
  four member tables, deduplicated; `SKIP_FIELDS` gains
  `nin_enc`, `nin_hash`, `phone_enc`, `phone_hash`.
- **`app/conftest.py`** — `TENANT_TABLES` gains the four member
  tables.
- **`app/config.py`** — `DOCUMENT_STORE_BACKEND`,
  `MEMBER_DOCS_BUCKET`, `MEMBER_DOCS_REGION`,
  `MEMBER_DOCS_ENDPOINT_URL`.
- **`app/core/security/rbac.py`** — `members.read`,
  `members.write`, `members.delete`, `members.import`,
  `members.pii.read` added to the relevant roles.
- **`app/tenants/members/models.py`** — `gender` widened to
  `VARCHAR(20)`; `MemberDocument.uploaded_by` nullable.
- **`.gitignore`** — `instance/member_documents/`,
  `instance/imports/`.

### Fixed

- `datetime.utcnow()` swept from `app/core/models/base.py` and
  `app/platform/billing/services/` (four sites). Remaining
  `DeprecationWarning`s originate in SQLAlchemy internals.

### Security

- Member PII (`nin_enc`, `phone_enc`) encrypted with pgcrypto;
  `nin_hash`, `phone_hash` are per-tenant HMAC-SHA256 blind
  indices (ADR-0006).
- `members.pii.read` gates the unmasked display of NIN and
  phone. `members.read` alone shows masked values.
- Documents live in private S3 (production) or local storage
  (dev). Presigned URLs have a 15-minute TTL.
- The dev storage backend signs URLs with `SECRET_KEY`; the
  staging/production backends use S3's signature v4.
- Search on NIN and phone goes through the blind index; partial
  matches are impossible by construction.
- The membership card deliberately excludes NIN, phone, and
  address.

### Notes

- Test suite grew from 261 (end of Phase 1) to **510**.
- Migration head: `0015_gender_widen`.
- 29 new pure unit tests run in under 1 second; the suite's
  runtime is dominated by integration tests.

## [v0.11.0-phase1] - 2026-10-14

**Phase 1 complete.** Tenant lifecycle, platform admin console, 2FA
enrolment, feature flags, branches CRUD, audit viewer, password reset,
and the closing sweep.

### Added

**Phase 1 Part 1 — Plans**

- `app/platform/plans/` module.
- Models: `Plan`, `PlanFeature`, `Subscription`.
- `PlanService`, `SubscriptionService`.
- Admin UI at `/platform/plans/`.
- Permissions: `plans.read`, `plans.write`.
- Migration `0006_plans`.

**Phase 1 Part 2 — Billing**

- `app/platform/billing/` module.
- Models: `Invoice`, `InvoiceLine`, `Payment`.
- `InvoiceService`, `MomoBillingService` (stub).
- Routes at `/platform/billing/`.
- Migration `0007_billing`.

**Phase 1 Part 3 — Signup wizard**

- `app/tenants/onboarding/` module.
- Model: `TenantSignup` (staging table).
- Services: `WizardService`, `VerificationService`,
  `VerificationEmailService`.
- Routes at `/signup/`.
- Migration `0008_tenant_signups`.

**Phase 1 Part 4 — Platform admin console**

- `platform_admin` role and `platform.*` permissions (ADR-0017).
- `ImpersonationSession` model.
- `app/platform/admin/` module with 13 routes.
- Services: `admin_service`, `impersonation_service`,
  `platform_user_service`.
- Consent-based impersonation with full audit trail (ADR-0017 section D5).
- Migration `0010_platform_admin`.
- `users.tenant_id` and `user_sessions.tenant_id` are now nullable.

**Phase 1 Part 6 — Password reset**

- `PasswordResetService`, `EmailService`.
- Routes `/auth/forgot-password` (5/min) and
  `/auth/reset-password/<token>`.
- Email templates.
- Security: no enumeration, single-use tokens, 1-hour expiry,
  session revocation on success.

**Phase 1 Part 7 — 2FA enrolment + recovery codes**

- `RecoveryCode` model.
- `RecoveryCodeService`.
- Routes: `/auth/2fa/required`, `/enroll`, `/recovery-codes`,
  `/regenerate-codes`, `/disable`, `/recovery`.
- Enforced for privileged roles via `ENFORCE_2FA_FOR_PRIVILEGED`
  (True in prod, False in tests).
- Migration `0011_recovery_codes`.

**Phase 1 Part 8 — Feature flags**

- `app/tenants/features/` module.
- `TenantFeatureFlag` model (moved from `platform/tenants`).
- Registry of known flags in `registry.py`.
- `FeatureService` with per-request, tenant-keyed cache.
- `@require_feature` decorator (aborts 404 when a flag is off).
- Tenant admin UI at `/features/`.
- `reconcile_with_plan(plan, tenant_id=None)` called from
  `SubscriptionService.subscribe`.

**Phase 1 Part 9 — Branches CRUD**

- `app/tenants/organization/` module.
- `Branch` model (moved from `platform/tenants`).
- `BranchService` with code uniqueness, last-active-branch
  protection, delete-with-users protection.
- Routes at `/organization/branches/`.
- Default HQ branch created during provisioning.

**Phase 1 Part 10 — Audit viewer**

- `app/tenants/audit/` module expanded.
- `AuditService` with filterable list, detail, and hash-chain
  verification.
- Routes `/audit/`, `/audit/<id>`, `/audit/verify`.

**Phase 1 Part 11 — Closing sweep**

- Pool-level RLS reset via `PoolEvents.checkout` in
  `app/core/models/base.py`.
- Migration version assertion in `migrations/env.py`.
- `ops/scripts/migrate.py` — workaround for the Flask-Migrate silent
  failure.
- `@require_feature` integration test.
- Test fixture hygiene: `_reset_feature_flags` autouse fixture.

**Tests**

- Test suite grew from 135 (end of Phase 0) to **261 passing,
  0 failing**.
- New test files:
    - `tests/integration/test_billing_flow.py`
    - `tests/integration/test_signup_wizard.py`
    - `tests/integration/test_platform_admin.py`
    - `tests/integration/test_password_reset.py`
    - `tests/integration/test_two_factor_enrollment.py`
    - `tests/integration/test_feature_flags.py`
    - `tests/integration/test_feature_flag_enforcement.py`
    - `tests/integration/test_branches_crud.py`
    - `tests/integration/test_audit_viewer.py`
    - `tests/security/test_rls_platform_admin.py` (deleted — its
      coverage was reorganized: the platform-admin RLS-flag mechanism
      is asserted in `tests/security/test_rls_invariants.py`, and the
      console's integration behaviour is covered by
      `tests/integration/test_platform_admin.py`)

**Documentation**

- ADR-0017 — Platform admin role split and platform staff accounts.
- ADR-0018 — Platform admin RLS context.
- `docs/24_phase1_closure.md` — phase 1 summary.

### Changed

- **`app/config.py`** — added `ENFORCE_2FA_FOR_PRIVILEGED`
  (True in BaseConfig; False in TestConfig).
- **`app/core/security/rbac.py`** — restored full `ROLE_PERMISSIONS`
  lists; added `platform_admin`, `audit.verify`, `branches.*`,
  `features.*`. Moved `plans.*` and `billing.*` from `tenant_admin`
  to `platform_admin`.
- **`app/__init__.py`** — registers the `features` and `organization`
  blueprints; adds a `teardown_request` hook that clears the feature
  flag cache; registers test-only routes when `TESTING=True`.
- **`app/core/models/base.py`** — replaced the `after_begin` RLS
  listener with `before_cursor_execute` on `Engine` (during Phase 1
  Part 4); added a `PoolEvents.checkout` listener (Part 11).

### Fixed

- **`FeatureService.reconcile_with_plan`** now accepts an explicit
  `tenant_id` — required when called from the platform admin context,
  which has no tenant.
- **`SubscriptionService.subscribe`** now accepts a `notes` keyword —
  the platform admin plan change form passes the admin's note.
- **Feature flag cache** is now keyed by `(tenant_id, flag)` and
  cleared per request. Previously keyed by `flag` alone, which could
  leak flag state between tenants.
- **RLS session variables** are reset at connection checkout, not just
  per statement. This prevents stale state from surviving across
  pooled checkouts.
- **Test fixtures** no longer hold app contexts across their yields;
  they return primitives. This eliminated the "Popped wrong app
  context" and 302-on-200 flakiness.
- **`datetime.utcnow()`** calls in application code replaced with
  `datetime.now(UTC)` (Python 3.13 deprecation).

### Security

- **Impersonation** requires tenant-admin consent
  (`support_access_enabled` in `tenant_configs.settings`) and an
  explicit reason. Every impersonation action is annotated with
  `_impersonation` in the audit row's `new_value` (ADR-0017 section D5).
- **2FA enforcement** for privileged roles. Enrolment is mandatory
  before login completes; recovery codes are single-use and stored
  as SHA-256 hashes.
- **Password reset** tokens are single-use, 1-hour expiry, no
  enumeration (same response for known/unknown email), and revoke
  all user sessions on success.
- **Feature flag decorator** aborts 404, not 403, to avoid leaking the
  existence of a feature the tenant cannot use.

---

## [v0.1.0-phase0] - 2026-10-13

Phase 0: multi-tenant foundation on PostgreSQL with Row-Level Security
enforced.

### Added

**Application foundation**

- Flask application factory (`app/__init__.py`) with `Dev`, `Test`,
  `Staging`, and `Prod` configurations.
- Extension wiring for SQLAlchemy, Alembic, Flask-Login, Flask-WTF,
  Flask-JWT-Extended, Flask-Mail, Flask-Limiter, Celery.
- Structured logging with `request_id` correlation.
- Blinker signals namespace.
- Namespaced Redis client.

**Multi-tenancy**

- `TenantMixin` with SQLAlchemy `before_flush` and
  `do_orm_execute` events.
- Tenant context contextvars.
- Tenant resolver: JWT → `X-Tenant` header → subdomain → custom
  domain → dev fallback.
- RLS-aware tenant provisioner.
- Postgres RLS policies on 9 tenant-scoped tables with
  `NULLIF(..., '')` guard.

**Security**

- Argon2id password hashing.
- JWT issue/revoke with `token_version`.
- RBAC with permission strings and decorators.
- TOTP 2FA scaffolding.
- pgcrypto helpers and HMAC-SHA256 blind index.
- Vault / AWS Secrets Manager loader.
- Content-Security-Policy, HSTS, COOP/COEP, X-Frame-Options.
- Per-tenant and per-IP rate limiter.
- Login anomaly scoring.
- Hash-chained audit log.

**Platform modules**

- `platform/tenants` — tenant lifecycle.
- `platform/status` — public status page.

**Tenant modules**

- `tenants/identity` — users, roles, sessions, login, password reset.
- `tenants/dashboard` — post-login landing page.
- `tenants/audit` — audit log model + placeholder viewer.
- `tenants/accounting` — `GLAccount` model.

**CLI**

- `flask init-db`
- `flask seed-platform`
- `flask seed-demo-tenant`
- `flask create-admin`

**Migrations**

- `0001_initial`
- `0002_rls_policies`
- `0003_audit_log`
- `0004_gl_accounts`
- `0005_roles_no_rls`

**Tests**

- 135 tests passing on PostgreSQL 17.

**Infrastructure**

- Docker + Docker Compose for local dev.
- GitHub Actions CI.

**Documentation**

- 25 markdown files in `docs/`.
- 12 Architecture Decision Records (ADRs).

### Changed

- Migrations are linear and reversible, single head.
- All datetimes are timezone-aware UTC.

### Fixed

- `SET LOCAL` no longer breaks after commits.
- RLS policies tolerate an unset `app.current_tenant`.
- Audit chain links correctly across multiple rows in a single flush.

### Security

- Postgres RLS enforced on 9 tenant-scoped tables.
- `roles` deliberately exempt (system catalogue, ADR-0011).
- Hash-chained audit log for tamper evidence.
- Field-level encryption ready for member PII (Phase 2 activation).
- Argon2id password hashing.
- TOTP 2FA scaffolding for privileged roles.
- CSRF protection on all forms.

### Known limitations

- Field encryption (pgcrypto) is wired but not yet applied to a live
  field — first use is member NIN in Phase 2.
- Feature flags are stored but not enforced — Phase 1.
- Audit log has no UI — Phase 1.
- `branches` table exists; CRUD arrives in Phase 1.
- Backup/PITR, monitoring, and K8s manifests are Phase 11.

---

## Version roadmap

| Version | Phase | Focus | Status |
|---|---|---|---|
| v0.1.0-phase0 | 0 | Foundations: tenancy, auth, RLS, audit | released |
| v0.11.0-phase1 | 1 | Tenant lifecycle, platform admin, 2FA, features, branches, audit viewer | released |
| v0.12.0-phase2 | 2 | Members + KYC | released |
| v0.13.0-phase3 | 3 | Savings + shares + teller cash | released |
| v0.14.0-phase4 | 4 | Loans | released |
| v0.15.1-phase5-part1 | 5 | Financial statements (Phase 5 Part 1) | released |
| v0.15.3-phase5-part3 | 5 | Bank reconciliation + manual journal entries (Phase 5 Parts 2–3) | released |
| v0.15.0-phase5 | 5 | Full Phase 5 (Parts 4–5 remaining) | in progress |
| v0.16.0-phase6 | 6 | Group Edition | planned |
| v0.17.0-phase7 | 7 | Payments + notifications | planned |
| v0.18.0-phase8 | 8 | Member portal + USSD + API | planned |
| v0.19.0-phase9 | 9 | Compliance + hardening + pen test | planned |
| v0.20.0-phase10 | 10 | Pilot | planned |
| v1.0.0 | 11 | General Availability | planned |

---

## Release checklist

Run through this before tagging a release:

- [ ] All tests pass on PostgreSQL (`pytest -q`).
- [ ] `ruff check app tests` is clean.
- [ ] `bandit -r app -ll -q` reports no HIGH findings.
- [ ] `pip-audit` reports no HIGH/CRITICAL CVEs.
- [ ] `flask db upgrade` applies cleanly on an empty DB.
- [ ] `flask db heads` prints a single head.
- [ ] `flask db downgrade -1` works and re-upgrade is clean.
- [ ] `python check.py` shows expected counts on `sacco_dev`.
- [ ] Browser smoke test: login, dashboard, one write path.
- [ ] `CHANGELOG.md` has an entry under the new version.
- [ ] Git tag created and pushed: `git tag -a vX.Y.Z -m "..."`.
- [ ] GitHub Release created with notes copied from the changelog.
- [ ] Docs updated to reflect the release.

---

## Links

- Repository: https://github.com/oyomthorm/sacco-mis
- Releases: https://github.com/oyomthorm/sacco-mis/releases
- Issues: https://github.com/oyomthorm/sacco-mis/issues
- Security policy: `SECURITY.md`
- Contributing guide: `CONTRIBUTING.md`