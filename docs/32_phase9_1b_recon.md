# Phase 9 Part 1b — Recon memo (2026-11-01)

**Status:** Recon complete. Pipeline shipped 2026-11-01; awaiting D5 gazette verification for real generators.
**Purpose:** Record what the three `[NEEDS INPUT]` items from
`docs/31_phase9_plan.md` §"Open questions blocking subphases" actually
gate, and identify unblocked pipeline work that can ship ahead of them.
**Base:** Part 1a closed, tagged `v0.17.0-phase9-part1a` (`7c7bb2c`).
Migration head `0054_recovery_codes_nullable`. Full suite 2044/1.

## Summary

Of the three UMRA questions the plan and handoff treat as blockers, two
are already answered by ADR-0046 and require no further input. Only one
is a real blocker, and it's a verification task (read the gazette), not
a prioritization debate.

Unblocked pipeline work is larger than previously recorded. The
`ReturnGenerator` protocol, CSV export, dashboard skeleton, and
reconciliation guard can all ship with a dummy `ReturnDefinition` and
prove the plumbing before any real return content exists.

## Question resolution

### Q2 — VSLA-tier obligation: RESOLVED by ADR-0046 D8

ADR-0046 D8 states: "1a seeds only SACCO rows. VSLA returns are
deferred — VSLAs' regulatory obligations depend on their legal
registration and are not well-characterised by the 2020 SACCO
Regulations." The `applies_to` enum (`sacco`/`vsla`/`both`) on
`ReturnDefinition` supports later VSLA rows; the `ReturnGenerator`
registry resolves `applies_to` against tenant edition per the same D8.

**Recommendation:** Q2 is closed. No 1b or 1c work depends on it. A
VSLA return schedule is a future phase, gated on VSLAs' legal-
registration question, not on Part 1b.

### Q3 — UMRA accepted submission format: RESOLVED by ADR-0046 D7

ADR-0046 D7 states: "No API submission. UMRA exposes no portal API.
Submission is human transcription from the export." The system of
record is `Return.body` (JSONB). Export is via adapters (CSV in 1b,
PDF in 1c) whose field names are driven by `ReturnFieldMapping` (data
table, not code).

The format a human transcribes *from* is orthogonal to the return
generation pipeline. CSV is sufficient for 1b. PDF becomes valuable
in 1c if compliance staff print returns for signature.

**Recommendation:** Q3 is closed. No further business input required
for 1b. PDF remains a 1c decision, not a 1b gate.

### Q1 — Which UMRA returns prioritized: REAL BLOCKER, gated on D5

ADR-0046 D5 sets the rule: "Do not seed `ReturnDefinition` until the
Ugandan statutory instrument (S.I. 51 of 2020, or its successor) has
been read and its return schedule transcribed into
`docs/regulatory/umra-returns-source.md`."

ADR-0046 D6 makes a provisional recommendation: **Monthly Capital
Adequacy** and **Monthly Liquidity Statement**, deviating from the
plan's default (PAR + Quarterly Financial Statement). The reasoning
is monthly frequency (matches compliance burden) and simplest
generator shape.

**D6 is provisional.** If the verified gazette shows different
monthly forms or different thresholds, D6 is superseded by the
gazette's schedule. Neither D6 nor the plan's default should be
treated as final until D5 verification lands.

**Recommendation:** Q1 is the only true blocker. It resolves by
reading the gazette (or a verified statutory citation), not by
debate. D6's recommendation stands as the working default while
the gazette check is pending.

## Blocked vs unblocked work

| Work item | Blocked by Q1? | Notes |
|---|---|---|
| `ReturnGenerator` protocol (ABC) | **No** | Pure interface; testable with a fake generator |
| `app/tenants/regulatory/exports/csv.py` | **No** | Input: body + `ReturnFieldMapping` rows; testable with a fake definition |
| Regulatory dashboard skeleton (Part 1e) | **No** | Reads `ReturnDefinition.cadence` + `Return` status; framework only |
| Reconciliation guard (Part 1d skeleton) | **Partially** | Guard can ship; needs a dummy generator to exercise against |
| `TestReturnGenerator` fixture | **No** | Test-only, seeded into the test DB; proves the protocol |
| `seed_return_definitions.py` fail-closed guard | **No** | Shell can ship; refuses to seed without `umra-returns-source.md` |
| Real Capital Adequacy generator | **Yes** | Needs D5 verified gazette + real field mapping |
| Real Liquidity Statement generator | **Yes** | Same |
| PAR return | **Yes** — 1c | Plan default; needs D5 verification of whether it's monthly or quarterly |
| Quarterly FS return | **Yes** — 1c | Plan default; same caveat |
| Any further returns | **Yes** | Needs complete UMRA return list (1c scope) |

## Proposed first 1b session scope

**Goal:** Ship the pipeline, not the content. End the session with a
working generate → review → export flow driven by a test-only
definition.

Concrete deliverables:

1. `app/tenants/regulatory/returns/__init__.py` — `ReturnGenerator`
   ABC with `generate(tenant, period_start, period_end) -> dict` and
   `code` class attribute. A `get_generator(definition_code)` factory
   that returns None for unregistered codes (fail-closed, matching
   D5's seeding gate).

2. `app/tenants/regulatory/exports/csv.py` — `export_csv(return_) ->
   str`. Reads `Return.body` keys, looks up `ReturnFieldMapping` rows
   by `definition_id` to translate internal field names to UMRA field
   names, emits CSV. Unmapped fields = `RegulatoryError("unmapped_field")`.

3. `app/tenants/regulatory/tests/test_return_pipeline.py` —
   `TestReturnGenerator` that returns `{"_test": True, "value": 42}`.
   A `ReturnFieldMapping` row maps `_test` → `TEST`, `value` → `VALUE`.
   Asserts: draft → generate → export → CSV content matches fixture.

4. No `ReturnDefinition` seeding. No real generators. The dummy
   fixture is test-scoped.

**Why this scope:** it proves the protocol, the mapping, and the
export before any UMRA content exists. When the gazette check lands,
adding the real Capital Adequacy generator is a self-contained file
plus a `ReturnFieldMapping` seed — smaller, faster, no pipeline work
left to design.

**Estimated effort:** 1 session (2-3 hours), matching plan's 1b
"~2-3 sessions" total because this is the foundation session and the
real generators come later.

## Open questions still genuinely open

1. **Q1 (which returns)** — awaiting gazette verification per D5.
2. **Complete UMRA return list** (1c scope) — same, depends on D5.
3. **PDF timing** — 1c or later? Not blocking 1b.
4. **Deadlines view data source** (Part 1e) — do `ReturnDefinition`
   rows need a `due_day_of_month` column, or is cadence + period
   enough for the "due this month" filter? Minor schema question;
   resolvable in 1e.

## Recommended reading order for next session

1. **`docs/31_phase9_plan.md`** §"Open questions blocking subphases"
   (5 minutes — confirms the three questions)
2. **`docs/adr/0046-regulatory-returns.md`** D5 + D6 (5 minutes — the
   gazette rule and the provisional recommendation)
3. **This memo** (5 minutes — resolves two questions, scopes the
   unblocked work)
4. **`app/tenants/regulatory/service.py`** (10 minutes — `ReturnService`
   API; the pipeline will call `create_draft`, `regenerate`,
   `mark_ready_for_review` in sequence)

After those four reads, the session should open with: "Write
`returns/__init__.py` with the `ReturnGenerator` ABC."

## Footnotes

### Part 0 status inconsistency

`docs/31_phase9_plan.md` line 5 says Part 0 is CLOSED with all four
items resolved. The body of Part 0 says P0-2, P0-3, P0-4 are OPEN
(roughly 40 minutes of work). The handoff §8 corroborates the body
(`test_send_timeout` is still `PYTEST_SKIP_FLAKY_SEND_TIMEOUT`-gated).

Part 0 is not fully closed. This doesn't block Part 1b, but Part 3's
sequencing treats Part 0 as done. If the three open items don't ship
before Part 3, they become permanent debt. Named here so it's on
record for whoever plans Part 3.

### Tag versioning

The plan says target tag `v0.18.0-phase9` and Base `v0.17.0-phase8`.
Actual 1a close used `v0.17.0-phase9-part1a`; at close time
`git tag --list "v0.17*"` returned only that tag, so the plan's base
tag is either non-existent or on a remote not yet fetched. When
Parts 1b-1e are collectively tagged, the number will need a decision:
continue the `v0.17.0-phase9-*` pattern, or bump to `v0.18.0-phase9`
for the complete phase. Not urgent; noted so it isn't forgotten.