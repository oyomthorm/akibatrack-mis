# Phase 9 Part 1b + docs sweep — session sweep (2026-11-02)

**Companion to:** `2026-11-02_phase9-1b-pipeline-1e-skeleton.md` (mid-session
close, written before the docs sweep). This sweep covers the full day,
including the docs sweep that followed that handoff.

**Arc:** Started with Part 1a code shipped and only doc-close remaining.
Ended with Part 0 verified closed, 1b pipeline + seed + 1e skeleton
shipped, and a full docs sweep making sections 8, 10, and 11 current
through Phase 9. `check_docs.py` fully green.

## Final state

| Layer | State |
|---|---|
| `main` HEAD | `a95bc02` (synced with origin) |
| Full suite | 2067 passed, 1 skipped |
| `check_docs.py` | All checks passed |
| Part 1a | Tagged `v0.17.0-phase9-part1a` at `7c7bb2c` |
| Part 0 | Verified closed (P0-1 through P0-4) |
| 1b pipeline | Shipped, 12 tests |
| 1b seed script | Shipped, D5-gated, 7 tests |
| 1e skeleton | Shipped, 4 tests |
| Real generators | Blocked on D5 gazette |

**Test count progression:** 2044 (session start, verified) -> 2056
(after pipeline) -> 2067 (after seed + dashboard). +23 net.

## Commits (21 total, all pushed)

### Part 1a close (7 commits)

- `70597f0` feat(accounting): reopen() invalidates dependent regulatory returns
  - `PeriodCloseService.reopen()` lazy-imports and calls
    `ReturnService.mark_stale()`. One new test (`TestPeriodReopenHook`).
- `feab34b` docs(adr): ADR-0046 documents reject transitions
  - `approved -> draft` and `submitted -> draft`. State diagram corrected
    (reject is an event, not a status).
- `6ceaebf` docs(handoff): refresh test count to 2043/2044; migrations 0050-0054
- `9b03583` docs(handoff): Phase 9 Part 1a close section
- `7c7bb2c` docs(handoff): correct test count delta to +141 **[TAG: v0.17.0-phase9-part1a]**
- `dfc5e1f` docs(handoff): section 8 tag-name collision lesson
- `3665909` docs(handoff-sessions): phase 9 1a session handoffs

### Continuation (7 commits)

- `ac2280b` docs(phase9): Part 1b recon memo
  - `docs/32_phase9_1b_recon.md`. Q2 (VSLA) and Q3 (format) resolved
    as closed by ADR-0046 D7/D8. Q1 (which returns) is the only real
    blocker, gated on D5.
- `f012b97` feat(regulatory): return generator protocol + CSV export pipeline
  - `ReturnGenerator` ABC + `@register` decorator + fail-closed
    `get_generator()`. `export_csv()` with tenant-override mapping.
    12 tests.
- `c299acb` docs(phase9): refresh test count to 2056
- `0cf7962` docs(phase9): Part 0 resolution log — all four P0 items closed
  - P0-1 through P0-4 verified in code. The plan's "OPEN" labels were
    stale.
- `60d3849` feat(ops): seed_return_definitions.py with D5 fail-closed guard
  - Exits 2 if `docs/regulatory/umra-returns-source.md` missing; exits 3
    if `SEED_ROWS` empty. 7 tests. `SEED_ROWS` is empty today — the
    script refuses to run until D5 verification lands.
- `e38ebbc` feat(regulatory): index page skeleton (Part 1e)
  - `/regulatory/` route, gated by new `regulatory.read` permission.
    Lists available definitions + filed returns. 4 tests.
- `bd67dee` docs(handoff-sessions): 2026-11-02 session close

### Docs sweep (7 commits)

- `a7a5349` docs(handoff): refresh header, section 4 count, 4.2 prose, 14 tags
- `efa6e58` docs(handoff): add missing Phase 9 Part 1b close section
  - `a7a5349` claimed to include a close section but the anchor failed
    silently (multi-line anchor wrap). This commit adds the actual
    section.
- `f5a2777` docs(handoff): refresh section 10 RLS map through Phase 9 Part 1b
  - 22 new rows (accounting_periods, 12 group tables, 4 SMS tables,
    member_otp, 2 return tables, 2 return catalogue tables). Footer
    rewritten to be accurate as of today.
- `1cf99e4` docs(handoff): refresh section 11 permission catalogue through Phase 9 Part 1b
  - 5 new phase blocks: Parts 4/5, Phase 6, Phase 7, Phase 9.
- `8baac6a` docs(handoff): finish section 11 (Seven -> Fourteen block count paragraph)
  - `1cf99e4`'s anchor for this paragraph failed (multi-line wrap). This
    completes it.
- `c56625a` docs(handoff): section 8 debt — 2026-11-02 verification + RLS-pattern lessons
  - Two debt entries. See section 8 in the main handoff.
- `a95bc02` docs(handoff): refresh section 8 CP1252 entry to be byte-check clean
  - Removed the illustrative mojibake examples that `check_docs.py` flagged
    as corruption. Qualified the "head remains 0052" prose at line 2290
    as historical. `check_docs.py` now green.

## Key decisions

- **Q2 (VSLA-tier regulatory obligation) — resolved, not deferred.**
  ADR-0046 D8 already excluded VSLA returns from Phase 9. The recon
  memo (commit `ac2280b`) formally closes the question.
- **Q3 (submission format) — resolved, not deferred.** ADR-0046 D7
  already decided human-transcription-from-export, CSV in 1b, PDF in
  1c. Q3 was a false blocker.
- **Q1 (which UMRA returns) — the only real blocker.** Gated on D5
  (read S.I. 51 of 2020, transcribe to
  `docs/regulatory/umra-returns-source.md`). Not a code session.
- **Part 0 was already done.** P0-1 through P0-4 were all closed in
  code before this session. The plan's "OPEN" labels were historical.
  Docs refresh (commit `0cf7962`) corrected the record; no code changes
  needed.
- **1e as skeleton, not full.** Full 1e needs deadline computation,
  which needs `ReturnDefinition.cadence` semantics verification, which
  needs D5. Skeleton ships the route + template + RBAC without
  inventing that semantics.

## Lessons (already in section 8 — summarized here for cross-reference)

**1. Verification patterns must distinguish section existence from
section reference.** Three failures this session, all same family:
- `efa6e58`: my "Phase 9 Part 1b close" verification matched the
  *header reference* at line 5, not a real section. Passed for wrong
  reason.
- `a7a5349` abort: anchor spanned two physical lines in the file; I
  wrote it as one. Abort guard caught it.
- `^Fourteen` false-negative: "Fourteen" was at line-end after wrap;
  `^` anchor never matched.

Rule: `^## X` for section existence, plain substring for content that
might wrap, `Get-Content | Select-Object -Skip N -First M` for
known-position edits.

**2. Documented patterns must be applied, not re-derived.** The
`_seed_baseline()` RLS pattern (tenant_id=NULL via
NULLABLE_TENANT_TABLES) was already in section 8 and
`test_service.py::_ensure_users`. Violated anyway in
`test_dashboard_http.py` — created tenant-scoped users without
`SET LOCAL`, got `InsufficientPrivilege`. Fixed at `e38ebbc`. Pattern
is two lines; still worth a `make_platform_user` shared fixture.

**3. Tag list must be read before proposing a version number.**
Proposed `v0.16.0-phase9-part1a` before checking `git tag --list`;
`v0.16.0-phase7-sms` was already taken. Required delete + retag to
`v0.17.0-phase9-part1a`. Rule: read
`git tag --list --sort=-creatordate` before proposing a tag name.

**4. `check_docs.py` mojibake heuristic false-positives on section 8
debt entries that describe mojibake.** The CP1252 trap debt entry
contained a literal mojibake example; the checker flagged it. Fixed
by reformatting the line (loses visual example). Longer-term:
`check:ignore-mojibake` inline marker or regex-based skip. **Not yet
in section 8 — add next docs pass.**

## What's genuinely next

**Blocked (business):**
- D5 gazette verification. Read S.I. 51 of 2020, transcribe return
  schedule to `docs/regulatory/umra-returns-source.md`, populate
  `SEED_ROWS` in `ops/scripts/seed_return_definitions.py`. The only
  true code blocker for real return generators.

**Unblocked (small, cheap):**
- `make_platform_user` fixture in `app/conftest.py` — flagged in
  today's section 8 entry. ~15 min, one commit.
- `check_docs.py` mojibake exemption — flagged in this file's lesson
  4, not yet in section 8. Add debt entry next time.

**Unblocked (larger):**
- Part 1e growth. Deadline view needs D5. Platform cross-tenant view
  doesn't but is more surface than "skeleton" implies.

## Where to look for what

- **Session state:** `docs/23_handoff.md` header + section 4
  (counts + migration head)
- **Debt:** `docs/23_handoff.md` section 8 (2 entries from this session)
- **RLS map:** `docs/23_handoff.md` section 10 (refreshed today,
  Phase 9 Part 1b accurate)
- **Permission catalogue:** `docs/23_handoff.md` section 11
  (refreshed today)
- **Part 1b recon reasoning:** `docs/32_phase9_1b_recon.md`
- **Mid-session close:**
  `docs/23_handoff_sessions/2026-11-02_phase9-1b-pipeline-1e-skeleton.md`
- **This file:** comprehensive sweep, including the docs sweep that
  followed that handoff

**One-line version:** Part 0 verified closed, 1b pipeline/seed/1e
shipped (2067/1 full suite), full docs sweep through Phase 9,
`check_docs.py` green; next real work is D5 (business), or the two
small unblocked follow-ups (`make_platform_user`, `check_docs.py`
mojibake exemption).