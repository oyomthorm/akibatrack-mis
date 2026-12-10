# Phase 9 — D5 close + seven Schedule 4 generators (2026-11-02 evening)

**Companion to:** `2026-11-02_phase9-session-sweep.md` (written earlier the
same day, before D5 gazette verification was done). This file covers the
evening session — D5 verified against the real statutory instrument, all
seven prescribed UMRA forms shipped as working code.

**Arc:** Started with D5 as the sole remaining code blocker. Ended with
all seven prescribed UMRA forms (Schedule 4 of S.I. 51/2020) produced by
running code, 171 new tests, D5 gate satisfied, full Schedule 4 complete.

## State at close

| Fact | Value |
|---|---|
| `main` HEAD | `6137edb` |
| Last tag | `v0.17.0-phase9-part1a` (unchanged — captures 1a close only) |
| Full suite | 2118 pre-generator (verified `6d8fe9e`); ~2289 after (full run next session) |
| Migration head | `0054_recovery_codes_nullable` (unchanged) |
| D5 | **Closed** |
| Generators shipped | **7 of 7 prescribed forms** |
| Working tree | clean |

## Commits (15 total, all pushed)

### D5 close (4 commits)

- `5e35018` docs(regulatory): transcribe S.I. 51/2020 SACCO return schedule
  - `docs/regulatory/umra-returns-source.md` created. 10 SACCO returns
    catalogued (7 with prescribed forms in Schedule 4, 3 with obligation
    only — Regs. 28, 34(5), 54). 10 ambiguities documented (A1-A10).
- `9fedb32` feat(regulatory): seed SACCO return definitions from S.I. 51/2020
  - `SEED_ROWS` populated with 10 entries. Seed script's exit-2 and
    exit-3 fail-closed guards now pass.
- `5a1c0d6` test(regulatory): cover seed-return-definitions guards and idempotence
- `047b46c` test(regulatory): restore append-only and no-insert-on-missing-source guards

### Seven generators (7 commits, Schedule 4)

| Commit | Generator | Form | Tests |
|---|---|---|---|
| `3c403c4` | `sacco.risk_classification` | Form 1 | 26 |
| `803cea7` | `sacco.investment` | Form 2 | 26 |
| `69baaeb` | `sacco.capital_adequacy` | Form 3 | 25 |
| `0b52d67` | `sacco.liquidity` | Form 4 | 19 |
| `36146f0` | `sacco.balance_sheet` | Form 5 | 27 |
| `390f860` | `sacco.income_statement` | Form 6 | 24 |
| `6137edb` | `sacco.other_disclosures` | Form 7 | 24 |

### Session support (4 commits)

- `975c8f8` test(conftest): make_platform_user factory fixture + tests/conftest re-export
- `edf7185` chore(check_docs): line-level mojibake exemption marker
- `428fdf1` docs(handoff): §8 debt entries for the above
- `6d8fe9e` docs(handoff): count 2067→2118, D5-close paragraph, evening §8 entries

## Key decisions

**D5 verified against the correct source.** Session began with two PDFs
that turned out NOT to be S.I. 51:
- *Digital Lending Guidelines, Vol. 1, January 2024* — a parallel rule-making
  exercise for digital credit providers, contains no return schedule
- *SACCO & Microfinance Guidebook 2024* — a sector yearbook with articles,
  advertisements, and a directory of licensed institutions; contains one
  return obligation reference (quarterly asset classification & provisioning)
  but no form or schedule

Both are context, not the source. Real source: **S.I. 51 of 2020** — The
Tier 4 Microfinance and Money Lenders (SACCO) Regulations, 2020, published
in **Uganda Gazette No. 18, Volume CXIII, dated 20 March 2020**. The D5
gate worked exactly as designed: wrong sources rejected, correct source
verified, transcription proceeded against a document that cites every
regulation number and includes a Schedule 4 with Forms 1-7.

**A4 resolved as Form 3 composition.** Reg. 2 defines core capital as
"shareholders' equity in the form of issued and fully paid up shares
including retained earnings approved by the Authority". Form 3 line 1.1.12
composes core capital from share capital + statutory reserves + retained
earnings + **50% of current-year net surplus** + capital grants + general
reserves + other reserves - deductions. Two different readings.

Decision: **follow Form 3's composition**. Reasoning recorded in
`sacco_capital_adequacy.py` module docstring:
1. Form 3 is the operative filing instrument UMRA reads
2. Reg. 2's "approved by the Authority" qualifies which retained earnings,
   not whether current-year surplus counts
3. The 50% haircut is regulatory prudence (unaudited surplus may reverse)
4. Consistency with `sacco.investment` line 1.1 (both on same quarterly filing)

If UMRA clarifies differently later, change is a single constant
(`_CURRENT_SURPLUS_HAIRCUT`) in two modules.

**All generators share the same pattern.** `build_*_body` pure function +
`reconcile` guard + `@register`d class. Pattern established with Form 4
(first shipped) and reused mechanically for Forms 1, 2, 3, 5, 6, 7. Form 3
reuses Form 5's body; Form 7 reuses Forms 1, 2, 3, 4, 5.

**Three non-prescribed returns remain deferred.** `sacco.savings_statement`
(Reg. 34(5)), `sacco.equity_return` (Reg. 28(1)), `sacco.annual_financials`
(Reg. 54) are seeded but not generatable — no prescribed form in Schedule 4.
Blocked on UMRA publishing the forms.

## Lessons (add to §8 next session — all new this session)

**1. Zero non-ASCII in `.ps1` scripts.** PowerShell 5.1 reads `.ps1` files
as CP1252 when no BOM present. A `§` (U+00A7) in a here-string becomes two
chars at read time (`C2 A7` decoded as CP1252 `Â§`), then gets re-encoded <!-- check:ignore-mojibake -->
as UTF-8 — producing mojibake at write time. The session brief's "PowerShell
CP1252 trap" warning was written for byte-checking file content; it also
applies to the script itself. Fix: build symbols from `[char]0xXXXX`
escapes, or use ASCII prose (`section` not `§`).

**2. `_set_tenant` must set both RLS and contextvar.** `SET LOCAL
app.current_tenant = N` governs RLS. `set_tenant(Tenant)` sets the Python
contextvar that `get_tenant_id()` reads. Services with only RLS
(TrialBalanceService) work with `SET LOCAL` alone. Services with an
explicit `WHERE tenant_id = <ctx>` filter (IncomeStatementService,
BalanceSheetService) silently return empty when the contextvar is unset.
This looks like "generator returns zeros" but is a test-harness bug. Hit
twice this session (`390f860` Form 6, fixed same-session; pre-empted for
Forms 5, 3, 7). Reference: `app/conftest.py::use_tenant` does both.

**3. `make_disbursed_loan` principal ≥ 10000.** Its internal `LoanProduct`
has `min_amount=10000.00`. Anything lower fails form validation (200
re-render instead of 302), then fails the fixture's `assert
resp.status_code in (302, 303)` at `app/conftest.py:1094`. Hit on Form 1's
integration test (`3c403c4`), fixed same-session.

**4. `gl_accounts` is seeded, not test data.** `ProvisioningService.create`
seeds the standard chart on first tenant use. `_wipe_tenant_tables` does
NOT clear `gl_accounts` (correct — it's config). Any test touching
`gl_accounts` must query-then-insert; direct insert violates
`ux_gl_account_tenant_code`. Hit on Form 4's integration test (`0b52d67`),
fixed same-session. Reference pattern:
`tests/integration/test_sacco_liquidity_pipeline.py::_make_gl`.

**5. Drop class-count from readback checks.** pytest is authoritative for
test count. `def test_` count and `class Test*` count both failed to match
my estimates multiple times across the session (liquidity, income
statement, investment, capital adequacy). Readback should verify
class-name presence (e.g. `-match 'class TestReconcile'`), not count.

**6. Undefined-ratio sentinel mismatch.** `sacco_investment` returns string
`"None"` for undefined ratios. `sacco_liquidity` returns Python `None`.
Different JSONB shapes for the same concept (`"None"` string vs `null`).
Form 7's `_to_ratio` adapter tolerates both, but generators should agree.
Python `None` (JSON `null`) is semantically correct for "undefined";
Form 2's string `"None"` should be changed. Cleanup commit deferred.

**7. PowerShell here-strings + triple-backtick markdown = mangled output.**
Multi-line `.ps1` scripts whose content includes markdown code fences
cannot be safely passed through chat. Every attempt to write
`NEW_START_STATEMENT.md` via PowerShell failed. Fix: use VS Code for
markdown content with code fences. Non-negotiable.

**8. Test helper signature must match caller.** `make_disbursed_loan` test
helper in Form 2 used keyword-only `**overrides` but tests called it with
a positional dict — `TypeError: takes 0 positional arguments but 1 was
given`. Match the helper signature to the caller pattern before shipping.

## Recorded but not in source doc — A15/A16/A17

Module docstrings of `sacco_other_disclosures.py` carry three ambiguities
without matching entries in `docs/regulatory/umra-returns-source.md`:

- **A15:** Form 7 line 4.7 institutional-capital minimum 8% has no
  matching regulation. Form print governs. Reg. 19(2)(b) describes a 2%
  takeover trigger (different concept — intervention floor, not prudential
  minimum).
- **A16:** Form 7 line 4.10 minimum statutory reserve 8% has no matching
  regulation in S.I. 51. Most plausible reading: core_capital /
  deposit_liabilities minimum, analogous to Form 3 line 4.5.
- **A17:** Form 7 section 6 conflicts with Form 2. Form 2 line 2.1 says
  land/asset MAX 15%; Form 7 line 6.2 says MIN 5%. Form 2 line 3.0 is
  financial/core (40% max); Form 7 line 6.4 is financial/asset (different
  denominator). Resolution: follow Form 2 (15% max, 40% max). Form 7's
  print is likely a typo.

## What's genuinely next

**B2 handoff update (deferred to next session, ~60 min):**
- `pytest -q` full suite → captures actual count (expect ~2289)
- `docs/23_handoff.md` §4 test count: 2118 → actual
- `docs/23_handoff.md` Phase 9 Part 1b close — add seven-generator list
- `docs/23_handoff.md` §8 — add the eight lessons above
- `docs/regulatory/umra-returns-source.md` — add A4/A15/A16/A17 amendments
- `check_docs.py` → green

**Real code debt (long parked, not urgent):**
- §4.4 schema-drift test extension — `test_schema_matches_migrations.py`
  checks column existence only. Would have caught the 0033→0034 incident.
  Candidate work for a dedicated session.
- `_resolve_loan` helper duplication across Parts 6/7/8 test files.
- `sms_enabled` fixture duplicated in 3 files with destructive teardown.

**Blocked (external):**
- Non-prescribed returns (savings, equity, annual) — awaiting UMRA form
  publication. Cannot proceed without source.

## Standing conventions (unchanged from 2026-11-02 sweep)

- Commit format: `type(scope): subject`
- Read-confirm-next-command, no chaining
- `git add` empty = stop
- **ASCII-only `.ps1` scripts** (real trap this session; see lesson 1)
- UTF-8 no-BOM file reads
- Readback: `parse OK` + `get_generator` resolves + `pytest` passes.
  **No class-count readbacks.**
- Anchor uniqueness: read exact bytes with `Get-Content | Select-Object
  -Skip N -First M` before use
- Doc edits: anchor uniqueness, byte-identical prefix/suffix, readback
  verify, no `Get-Content | Set-Content`
- Prefer VS Code for multi-line content; `[IO.File]::WriteAllText` for
  atomic single-line writes
- Apply tails are their own code block; revert commands under separate
  **"ONLY IF"** heading

## What not to do

- Do not run `check_docs.py` after a targeted pytest run — the targeted
  run overwrites `.pytest-last-run.xml` with a subset count, and
  `check_docs.py` fails on `[State] test summary` until the full suite
  rewrites it. Only run `check_docs.py` after `pytest -q`.
- Do not invent return form fields for the three non-prescribed returns.
  Wait for UMRA form publication.
- Do not skip `_set_tenant` in integration tests — services reading
  `get_tenant_id()` silently return empty when the contextvar is unset.
- Do not compute test counts by arithmetic across commits. A "replace"
  commit makes the delta non-additive. Use full-suite output.
- Do not use non-ASCII characters in `.ps1` scripts.
- Do not pass markdown with code fences through PowerShell here-strings.

## Where to look for what

- **Session state:** `docs/23_handoff.md` header + §4
- **Debt:** `docs/23_handoff.md` §8 (will have eight new entries after B2)
- **Return source of truth:** `docs/regulatory/umra-returns-source.md`
  (§1 return catalogue, §2 regulatory excerpts, §3 ambiguities A1-A10,
  §4 field-level transcription status)
- **Generator registry:** `app/tenants/regulatory/returns/__init__.py`
  (bottom-of-file import list shows what fires at app startup)
- **Pattern reference (smallest):** `app/tenants/regulatory/returns/sacco_liquidity.py`
- **Assembly reference (largest):** `app/tenants/regulatory/returns/sacco_other_disclosures.py`
- **D5 gate rationale:** `docs/adr/0046-regulatory-returns.md` D5
- **Prior session context:** `docs/23_handoff_sessions/2026-11-02_phase9-session-sweep.md`

**One-line version:** D5 closed against S.I. 51/2020, all seven prescribed
UMRA forms shipped with 171 tests across 15 commits (`main` @ `6137edb`,
tree clean); B2 handoff update + A4/A15/A16/A17 source-doc amendments are
next session's opening work, then §4.4 schema-drift is the next real code
item.