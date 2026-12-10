# Phase 13 -- UI completeness + gating + moneylender edition

**Status:** Opened s53 (2026-11-15). Ready for s54 execution.
**Predecessor:** Phase 12 (debt closure) closed s52. Phase 11 (GA) closed s27.
**Purpose:** Complete the UI surface; audit dashboard gating by tenant and
permission; ship the moneylender edition; close Phase 9.1 residuals.

## Context

s52 declared Phase 12 complete at 17/17 parent debts. s53 recon found the
section-8 debt ledger contains additional OPEN rows outside Phase 12's
tracked subset:

- [88a-j]: ~85 zero-byte HTML templates across 10 module categories. Some
  sit on live routes that 500 when hit: accounting reports
  (balance_sheet, cash_flow, profit_loss), loans (schedule, writeoff),
  identity (users/list/detail/form). Others sit on dead modules safe to
  delete (member_portal). Others are placeholders for future features.
- [90]: dev DB auto-upgrade. ops/scripts/migrate.py exists (1569 bytes);
  status not updated. Likely shipped, needs verify.
- [92]: marked PARTIAL, actually CLOSED in s47. cli.py is 78 lines, not
  4723. Stale by 5 sessions.
- [98]: marked OPEN, actually CLOSED in s50. test_sod_retirement.py has
  the TEST_DATABASE_URL pin. Stale by 2 sessions.
- [55], [55-policy-decision]: Phase 11 hardening + external gate. Not
  Phase 13 blockers.

User input from s53 confirms: dashboard gating by tenant by permission
still needs work. Two dimensions:
  (a) 0-byte templates rendering nothing (mechanical)
  (b) incorrect gating on already-rendering routes (semantic)

ADR-0053 (moneylender edition) inventory is stale:

  Files ADR-0053 calls "0-byte" that actually shipped:
    collateral_service.py      14676 bytes  (Phase 10.1)
    interest_tasks.py           3008 bytes  (Phase 10.2)
    penalty_tasks.py            2900 bytes  (Phase 10.2)
    retention_tasks.py          1347 bytes  (Phase 10.2)

  Files ADR-0053 calls "0-byte" that actually DON'T EXIST (not 0-byte):
    amortization_service.py, appraisal_service.py,
    disbursement_service.py, restructuring_service.py,
    group_tasks.py, partition_tasks.py, report_tasks.py,
    reconciliation_tasks.py, reminder_tasks.py

Moneylender core is therefore smaller than ADR-0053 estimated: 2-3 sessions
to build the 4 missing loan services and wire the moneylender edition,
not 4-6 sessions to "fill stubs".

## Sub-phases

### Sub-phase status at s61 close (2026-11-15)

| Sub-phase | Status | Session(s) |
|---|---|---|
| 13.0    | COMPLETE | s54 |
| 13.0.5  | COMPLETE | s55 |
| 13.0.5.5 | COMPLETE (absorbed into 13.0.8a) | s59 |
| 13.0.6  | COMPLETE | s56-s57 |
| 13.0.7  | COMPLETE | s58 |
| 13.0.8  | COMPLETE | s59 (moneylender) + s60 (vsla) |
| 13.0.9  | COMPLETE | s61 |
| **13.0.x sub-arc** | **CLOSED** | s54-s61 |
| 13a     | PENDING  | 6-8 sessions |
| 13b     | PENDING  | 2-3 sessions |
| 13c     | PENDING  | 1.5 sessions |

s60-log correction notice (filed s61): s60 log at `dcb59b4` states that
13.0.9 closes Phase 13. Factually incorrect. 13.0.9 closes only the
13.0.x seed sub-arc; Phase 13 continues with 13a/13b/13c. Full correction
appended to `docs/sessions/2026-11-15_session_61.md`.

### 13.0 -- Ledger reconciliation + gating audit kickoff (0.75-1.0 session)

Verify and update stale ledger rows. Disposition [88a-j] as active
Phase 13 work. Refresh handoff section 10 (RLS map) and section 11
(permission catalogue) -- stale as-of Phase 5 Part 3, missing Phases 6/7/8/9.

Tasks:
  - [92] PARTIAL -> CLOSED (s47 landed; cli.py = 78 lines)
  - [98] OPEN -> CLOSED (s50 fix present in test_sod_retirement.py)
  - [90] OPEN -> CLOSED pending migrate.py verification
  - [88a-j] reclassify from "OPEN (P11)" to "ACTIVE Phase 13 sub-phase 13a"
  - [55], [55-policy-decision] note "P11 hardening / external gate; not
    Phase 13 blocker"
  - handoff section 10 RLS map: add Phases 6/7/8/9 tables
  - handoff section 11 permission catalogue: add Phase 6/7/8/9 grants
  - DASHBOARD GATING AUDIT (front-loaded, see R2 below): enumerate every
    dashboard route; for each, record (i) tenant scoping mechanism (RLS,
    session context, query filter), (ii) permission gate
    (@require_permission), (iii) template-level gating (has_permission()).
    Produce docs/phase13_gating_audit.md. This audit informs 13a tier
    ordering; do not fix in 13.0, only enumerate.
  - Add check_docs.py [Head-SHA] check: verify handoff HEAD row matches
    git rev-parse --short HEAD. Closes gotcha #129 permanently.
  - Add check_docs.py [Placeholder] check: verify no <S*_C*> tokens remain
    unresolved. Closes gotcha #116 gap.

Exit: no section-8 pipe row whose text contradicts current reality.
gating_audit.md exists with all dashboard routes enumerated. check_docs
has two new checks, both green.

### 13.0.5 -- Demo seed consistency (0.5 session)

User question s54: are all demo seeds for tenants intelligent enough to
ensure consistency across the entire demo account and seed all data
needed in that tenant type?

Recon answer: mostly, with one gap.

  sacco       seed_demo_sacco(); 5 pytest tests. OK.
  vsla        seed_demo_vsla(); 0 pytest, but vsla-verify CLI has
              ConsistencyService. OK.
  hybrid      seed_demo_sacco() verbatim (ADR-0047 R1.6). OK.
  moneylender seed_demo_moneylender(); DOCUMENTED GAP: no cash
              sessions, no bank accounts. Filed [88-seed-moneylender-cash].

Tasks:
  - Layer 1: pytest asserting feature-flag map matches edition
    (sacco/hybrid savings=True shares=True; moneylender both False;
    group savings=False shares=True). 5 min.
  - Layer 2: pytest asserting data model matches edition for each
    demo tenant: moneylender has no SavingsProduct / ShareProduct /
    GovernanceMember rows; has 3 ML loan products; GL codes exclude
    SACCO-only codes (2000, 2010, 2030, 2050, 5000). 5 min.
  - Layer 3: fix [88-seed-moneylender-cash]: extend
    seed_demo_moneylender to create 1 cash session + 1 bank account.
    Add pytest asserting both exist. 0.25 session.
  - Optional: pytest for vsla/moneylender/hybrid demo data (currently
    0 tests each; only sacco has 5). 0.25 session if time.

Exit: Layer 1+2 tests added and green. [88-seed-moneylender-cash]
CLOSED. Optional pytest coverage.

Rationale for 0.5 (not 0.25): the fix itself is small (~30 lines)
but the test harness for 3 more editions is real work. If Layer 1+2
alone are enough, this can be 0.25 session.

### 13.0.5.5 -- Demo moneylender bank gap (0.15 session)

Close [88-seed-moneylender-bank]: seed 1 bank account + statement import
for moneylender demo tenant. Blocked on BankAccount model recon (GL code
mapping). Follows the sacco pattern from Phase 5 Part 5.

### 13.0.6 -- Phase A: service backdate params (1.0 session)

Add `posted_at: datetime | None = None` (default None -> datetime.now(UTC))
to:
  - savings.transaction_service.deposit / withdraw / _write_transaction
  - cash.session_service.open_session / close_session
  - cash.movement_service.record_in / record_out
  - loans.loan_service.disburse (extends existing disbursement_date)
  - loans.repayment_service.post (already has posting_date?)
  - group.services.meeting_close (business date)
  - savings._post_journal + loans equivalent (journal side)

Each change: preserve existing behavior when posted_at=None, thread
through to journal entries too (must not partial-backdate).

Tests per function: 1 new test asserting backdated row has correct
posted_at and journal balances.

Cert impact: +12 tests.

### 13.0.7 -- Phase B: SACCO 90-day history seeder (1.0 session)

`seed_demo_sacco_history(tenant, days=90, seed=42)`:
  - Loop days[0..90], skip weekends (optional)
  - 2-5 savings deposits/withdrawals per day
  - Occasional loan application (every 5-10 days)
  - Month-end interest accrual
  - Daily cash session open + movements + close (with proper posted_at)
  - Journal balance asserted at end

Uses Phase A backdate params. Demo integration via
`demo-seed-editions --history-days 90` flag.

Edge cases likely: interest accrual idempotency, cash session variance
accumulation, savings floor breaches. Budget 0.25 session for fixes.

### 13.0.8 -- Phase C: VSLA + moneylender 90-day loop (1.0 session)

VSLA: 13 weekly meetings x 20 members x (savings + loan + fines).
Moneylender: 5-10 loans disbursed over 90 days, mix of on-time / arrears.

Weekly meeting close needs cash-chain invariant. Loans need
repayment_service.post with backdated posting_date (Phase A).

### 13.0.9 -- Phase D: integration + close (0.5-1.0 session)

  - `demo-seed-editions --history-days 90` flag threaded through all 4
    seeders
  - Fresh-DB run end-to-end (~2-3 min per edition = 10-12 min)
  - Fix any residual invariants
  - Session log + scope close + cert update

Total Phase A-D: 3.5-4.0 sessions. Slips to 4.5 if Phase B/C hit
non-trivial edge cases.

### 13a -- UI completion + gating fixes (6-8 sessions, three tiers)

Two intertwined jobs:
  1. Fill 0-byte templates (mechanical, ~85 files)
  2. Fix gating mismatches surfaced by 13.0's audit (semantic)

Tier 1 -- Live-route 500s (2 sessions)

  Highest-priority: routes that 500 today.
  - [88b] accounting: balance_sheet.html, cash_flow.html, profit_loss.html
    (referenced from reports/routes.py)
  - [88d] loans: schedule.html, writeoff.html (referenced from loans/routes.py)
  - [88h] identity: users/list.html, users/detail.html, users/form.html
    (users CRUD stubs 500 if hit)

  Per template: fill from the calling route's context (the route already
  exists; the template just needs to exist and render the data the route
  passes). Add an HTTP smoke test for each route at the endpoint level.

  Exit: no route on the repository's live route table (probed by
  check_docs or a dedicated route scanner) 500s on 0-byte template render.

Tier 2 -- Dashboard + gating (2-3 sessions)

  - [88a] dashboard role views: sacco.html, group.html, accountant.html,
    officer.html, teller.html + 2 component partials
  - Fix every mismatch enumerated by 13.0's gating_audit.md: any route
    missing @require_permission; any template rendering content the caller
    lacks permission for; any dashboard widget visible to a role that
    should not see it.
  - [88j] live-route templates: savings/{open, statement, deposit, receipt,
    withdraw}, shares/dividends, cash/session_close
  - [88c] notification/report previews: umra_return, par, portfolio,
    savings_summary, shares_summary, income_expense -- Phase 9.1
    generators exist, templates missing

  Exit: gating_audit.md's mismatch count = 0. Every [88a] view renders for
  the correct roles only, verified by role-parametrized HTTP tests.

Tier 3 -- Platform, onboarding, cleanup (2-3 sessions)

  - [88e] platform admin: analytics/announcements/support/status/
    impersonation/usage (12 templates)
  - [88g] onboarding wizard: 7 templates. Coordinate with [87] onboarding
    story reframe -- if [87] lands, onboarding becomes edition-neutral and
    the wizard shape may change; sequence 13a Tier 3 after [87] resolution
    or file [87] as Phase 13.0 sub-item.
  - [88i] core components: member_picker, money_input, navbar, sidebar,
    tenant_badge (site-wide {% include %} audit before delete if unused)
    + email templates (welcome, statement; pair with [97a-email])
  - [88f] member_portal: DELETE module + 9 templates (vestigial; live portal
    is app/tenants/portal/)
  - [88j] remainder: ussd/simulator, payments, help, compliance,
    organization

  Exit: every [88*] row is CLOSED (shipped or deleted-as-dead-module).
  Section-8 ledger reflects.

### 13b -- Moneylender edition (2-3 sessions)

Build 4 missing loan services from scratch (not fill 0-byte):
  - amortization_service.py
  - appraisal_service.py
  - disbursement_service.py
  - restructuring_service.py

Wire 5 task stubs as needed by moneylender (verify with ADR-0053 D9):
  - group_tasks.py (only if group+moneylender overlap exists)
  - partition_tasks.py (journal partitions, ADR-0005)
  - report_tasks.py (scheduled reports)
  - reconciliation_tasks.py (bank reconciliation cron)
  - reminder_tasks.py (SMS reminders)

Plus per ADR-0053:
  - Moneylender generators (4 returns per ADR-0053)
  - Moneylender dashboard filter
  - End-to-end smoke: provision -> loan -> repay -> report

Exit: moneylender tenant can complete loan lifecycle in staging.
All 4 loan services exist and are tested. Generators produce CSV.
ADR-0053 sections D5-D9 verified as implemented.

### 13c -- Phase 9.1 + 8.6 residuals (1.5 sessions)

  - Full 1e dashboard: deadline view, "due this month" filter, cross-tenant
    view (currently skeleton-only)
  - make_platform_user shared fixture (RLS-safe user creation pattern;
    currently duplicated; consolidate into app/conftest.py)
  - Phase 8.6 integration polish per ADR-0050 section 8.6

Exit: ADR-0046 section 1e list empty. ADR-0050 section 8.6 closed.
make_platform_user consolidates to conftest.py.

## Exit criteria

1. No [88*] row in handoff section 8 is OPEN.
2. gating_audit.md has 0 unresolved mismatches.
3. Moneylender tenant can provision -> loan -> repay -> report in staging.
4. 4 missing loan services exist and are tested.
5. ADR-0053 section 10.2 verified as complete.
6. ADR-0046 section 1e dashboard full version ships.
7. ADR-0050 section 8.6 integration polish ships.
8. handoff section 10 (RLS map) and section 11 (permission catalogue)
   reflect Phases 6/7/8/9.
9. check_docs has [Head-SHA] and [Placeholder] checks (both green).
10. Full suite green; cert advances.

## Open questions for 13.0 first hour (R1, R2 -- from s53)

R1 -- "gating by tenant by permission" interpretation. Three possible:
  (a) RLS-level: dashboard queries leak cross-tenant data (SECURITY, must
      fix immediately, out of scheduled phase work)
  (b) Permission-level: dashboard widgets render for users who lack the
      permission (product bug, scheduled)
  (c) Both -- RLS fine, permission gating is the gap
  13.0 recon: probe dashboard queries for tenant scoping; probe each route
  for @require_permission decorator; record R1 answer in gating_audit.md
  header. If (a), escalate before 13a Tier 1.

R2 -- Tier 1 vs Tier 2 priority:
  (a) Tier 1 first (500s, then audit) -- user-visible bug fix first
  (b) Gating audit first (enumerate before fixing symptoms) -- recon-first
  (c) Parallel -- one session each, then merge
  s53 leaning: (b) per s48-s52 recon-first discipline. 13.0 front-loads
  the audit. 13a Tier 1 ships in s55-s56, Tier 2 in s57-s59, informed by
  the audit. If a live-route 500 is on a specific role, that specific
  probe can ship ahead of the general Tier 1 batch in a hotfix commit.

## Deferred to Phase 14

- Roadmap's orphaned "Phase 12" table (v1.1, v1.2, v1.5, v2). Rewrite as
  Phase 14+ contingent on real pilot feedback (none documented as of s52).
- [97a-*] child rows (CD, infra, email, other) -- tracked, not urgent
- [55] D5 soft-flag rules -- blocked on [55-policy-decision] (external)
- Returns 9 / 10 -- deferred per ADR-0046 amendment 2026-11-03
- PDF adapter -- blocked on UMRA answer
- Phase 9.2b external compliance -- pen test procurement not started

## Session plan (provisional)

| Session | Sub-phase | Focus |
|---|---|---|
| s54 | 13.0 | Ledger reconcile + gating audit + check_docs [Head-SHA] |
| s55-s56 | 13a Tier 1 | Accounting reports, loan schedule/writeoff, identity CRUD |
| s57-s58 | 13a Tier 2 | Dashboard views + gating fixes + live-route templates |
| s59-s60 | 13a Tier 3 | Platform, onboarding, core, member_portal delete |
| s61-s62 | 13b | Moneylender services + generators + smoke |
| s63 | 13c | Phase 9.1 residuals + 8.6 |

Total: 10-13 sessions. Slips to 14-15 if gating audit reveals systemic
RLS refactoring.

## Gotchas recorded

#128 (from s52, formally filed here): Select-Object -EQ is invalid; a
    binding error inside `if` condition aborts the whole `if` block silently.
    Use `[string]::IsNullOrEmpty((git status --porcelain))`.

#129 (from s52): After fix-up commit lands post-docs-close, handoff HEAD
    row stays at docs-close SHA, not fix-up SHA. check_docs doesn't
    validate `| HEAD |` against `git rev-parse HEAD` (gotcha #116 gap).
    Fix in 13.0: add check_docs.py [Head-SHA] check.

#130 (s53): ADR inventory drifts from filesystem reality. ADR-0053 lists
    "0-byte" files that are actually SHIPPED (14KB+) or actually MISSING
    (never existed as 0-byte). Rule: before planning work from an ADR
    file, verify each named file's actual size and existence. ADR text is
    a snapshot; the filesystem is truth.