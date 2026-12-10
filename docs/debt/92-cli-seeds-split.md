# Debt [92] — cli.py -> app/seeds/ refactor design

**Status:** Filed, not started. Sequenced after 11.0 audit (done 2026-11-07 session 21) and after `[51]` relationship resolution.

**Original filing:** `4844a61` — one-line "Split app/cli.py into app/seeds/{...}.py"
**Revised filing:** `d29a1b0` — phased plan `[92a]` / `[92b]` / `[92c]` after measurement
**This document:** working reference for whoever executes the refactor

## Current state (measured 2026-11-07, see `.recon_cli_92.log`)

| Metric | Value |
|---|---|
| File size | 176,342 bytes |
| Line count | 4,723 |
| `register_cli(app)` definition | L59 |
| `@app.cli.command()` (nested inside register_cli) | **14** |
| `@click.command` at module level | **0** |
| Module-level `_`-prefixed helper functions | 8 (L3675–L4646) |
| Test baseline (pre-refactor) | 10 passed / 0 failed / 45s |

## Why the original filing was wrong

`4844a61` assumed module-level `@click.command()` definitions — the standard Flask-CLI pattern. Reality: **all 14 commands are nested inside one function** (`register_cli`), lines 59–~3,674. They close over `app` and whatever else is in `register_cli`'s local scope.

Consequences for a naive split:

1. **Closure capture breaks.** Each nested function closes over `app` — moving to module level means passing it as parameter or importing.
2. **Registration mechanism changes.** `@app.cli.command("name")` → `@click.command("name")` + `app.cli.add_command(cmd)` in `register_cli`. Different shapes, different behavior, test `test_demo_seed_editions.py::test_demo_seed_editions_command_registered` tests the old mechanism.
3. **Not a 1-session change.** Realistic: 3 sessions for full parity.

## Related debt — `[51]` unresolved

`[51]` (L2081, handoff) says:

> "cli.py is ~4000 lines, **14 of 20 commands duplicate existing UI routes** (create-tenant, create-admin, seed-plans, close-month, close-year, reopen-period, bank create-account, savings accrue/post, loans accr..."

**The duplication is why cli.py is 4,723 lines.** A clean split of 14 duplicated commands is still 14 duplicated commands.

**Before `[92b]`/`[92c]` proceeds, decide:**
- Does `[92]` deduplicate (retire 14 commands in favor of shared service calls)?
- Or does `[92]` only restructure (split files, leave duplication in place)?
- `[51]` may subsume `[92]` entirely — needs its own recon before scheduling.

**Current position:** `[92]` addresses structure only. `[51]` addresses duplication. Filing note added in `d29a1b0`; full resolution deferred.

## Phased plan

### `[92a]` — Extract module-level helpers (lowest risk, highest value)

**Goal:** Move the 8 module-level `_` helpers (L3675–L4646) to `app/seeds/_common.py`.

Helpers (from `.recon_cli_92.log`):
- `_seed_cash_and_bank_lifecycle`
- `_seed_loan_lifecycle`
- `_reset_platform`
- `_ensure_tenant`
- `_print_group_state`
- `_seed_anomaly_data`
- `_seed_governance_members`
- `_seed_dsr_data`

**Add `[90]` here:** preflight assert `db current == db heads` at the top of `_common.py` — folds naturally, avoids the "assert 4 times in cli.py" anti-pattern that the current `[92]` revision was concerned about.

**Safety net:**
- Pre-refactor: 10-test baseline (`test_demo_seed_editions` + `test_demo_seeders` + `test_cli` = 10 passed)
- Post-refactor: same 10 must pass
- Post-refactor: `flask --app app demo-seed-editions --reset` against `sacco_dev`, diff `.demo_seed_run_v3.log` modulo ids/timestamps

**Estimated scope:** 1 session. Low risk — helpers are already module-level, no registration mechanism change.

**Captures ~80% of readability win at ~10% of the risk.**

### `[92b]` — Convert nested commands to module-level `@click.command`

**Goal:** Each of the 14 `@app.cli.command("name")` inside `register_cli` becomes a module-level `@click.command("name")`, registered explicitly via `app.cli.add_command()` in a thin `register_cli`.

**Changes:**
1. Every nested `def seed_xxx():` moves to module level
2. Signature becomes `def seed_xxx(app, ...)` or `def seed_xxx(...)` depending on closure need
3. `@app.cli.command("name")` → `@click.command("name")`
4. `register_cli` becomes ~30 lines of imports + `app.cli.add_command(...)` calls
5. Update `test_demo_seed_editions.py::test_demo_seed_editions_command_registered` to test the new mechanism

**Safety net:** same 10-test baseline + full demo-seed diff.

**Estimated scope:** 1–2 sessions. Medium risk — registration mechanism change, each command must be verified individually.

### `[92c]` — Split now-module-level commands into per-tenant files

**Goal:** Once `[92b]` is done, commands are module-level. Split into `app/seeds/{sacco,vsla,moneylender,hybrid}.py`.

**Safety net:** same 10-test baseline + full demo-seed diff.

**Estimated scope:** 1 session. Low risk once `[92b]` is green.

## Package location rationale

**Chosen:** `app/seeds/` (not `app/cli/seeds/`).

Converting `app/cli.py` → `app/cli/` (package) is a larger blast radius:
- Every `from app.cli import ...` in `create_app`, tests, `ops/scripts/*` would need touching
- Flask auto-registration patterns may be affected
- Treat as `[92b-sub]` if ever wanted — keep `[92]` additive

## What NOT to do during the refactor

- **Don't fix moneylender parity.** 3d32245 documented gaps (no cash session, no bank accounts, no rejected state, single branch, no governance). Carry forward verbatim. Enrich only if a real pilot needs it.
- **Don't deduplicate commands.** That's `[51]`, separate scope.
- **Don't change command names or options.** Byte-identical `--edition` choice, arg names, help strings. The 10-test baseline assumes current surface.

## Execution checklist (for `[92a]`, first phase)

1. Confirm HEAD is at the certified state (`53abd40` or later with clean tests)
2. Create `app/seeds/` directory + `__init__.py`
3. Create `app/seeds/_common.py` with the 8 helpers, `[90]` preflight assert
4. Update `app/cli.py` to `from app.seeds._common import ...`
5. Remove the 8 helper definitions from `cli.py`
6. Run 10-test baseline: `pytest -q tests/integration/test_demo_seed_editions.py tests/integration/test_demo_seeders.py tests/integration/test_cli.py` — must be 10 passed
7. Run `flask --app app demo-seed-editions --reset` against `sacco_dev`
8. Diff `.demo_seed_run_v3.log` vs new run — only ids/timestamps should differ
9. Commit with body citing both the test log AND the demo-seed diff

## Open questions

1. **`[51]` relationship** — is `[92]` subsumed? Needs decision before `[92b]`.
2. **`[90]` home** — fold into `[92a]` (recommended) or independent?
3. **`_common.py` boundary** — do `_seed_*` helpers move there, or stay in `cli.py` with only truly shared procedures in `_common`? Current plan: all 8 move; if `[92b]` later shows a helper is command-specific, move back to that command's file.
4. **Test coverage** — is 10 tests enough? Consider adding a `test_cli_registration_surface` that asserts command names + options byte-identical pre/post.

## Provenance

- Session: 2026-11-07 (session 21)
- Measurements: `.recon_cli_92.log` (this commit)
- Baseline: `.pytest_neighborhood.log` (10 passed / 0 failed / 45s)
- Filing commits: `4844a61` (original), `d29a1b0` (revised)
- Handoff reference: `docs/23_handoff.md` L75–L81