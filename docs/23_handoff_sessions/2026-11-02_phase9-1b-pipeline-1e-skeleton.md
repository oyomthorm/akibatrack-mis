Continuing SACCO MIS (Flask + PostgreSQL, multi-tenant, RLS).
Repo: https://github.com/oyomthorm/sacco-mis (private)
Local: D:\Dev_Apps\sacco_mis

State: Phase 9 Part 1a CLOSED + tagged. 1b pipeline/seed/1e skeleton
SHIPPED. Everything pushed and synced.
- main HEAD: e38ebbc (synced with origin/main)
- tag: v0.17.0-phase9-part1a at 7c7bb2c
- full suite: 2067 passed, 1 skipped (verified 2026-11-02)
- migration head: 0054_recovery_codes_nullable

Shipped this session (13 commits, all on origin):
- 70597f0 feat(accounting): reopen() invalidates dependent returns
- feab34b docs(adr): ADR-0046 reject transitions
- 6ceaebf docs(handoff): test count + migrations 0050-0054
- 9b03583 docs(handoff): Phase 9 Part 1a close section
- 7c7bb2c docs(handoff): +141 correction    ← tag v0.17.0-phase9-part1a
- dfc5e1f docs(handoff): §8 tag-name collision lesson
- 3665909 docs(handoff-sessions): phase 9 1a handoffs committed
- ac2280b docs(phase9): Part 1b recon memo (docs/32_phase9_1b_recon.md)
- f012b97 feat(regulatory): ReturnGenerator ABC + CSV export pipeline
- c299acb docs(phase9): refresh test count to 2056
- 0cf7962 docs(phase9): Part 0 resolution log (P0-1..P0-4 all closed in code)
- 60d3849 feat(ops): seed_return_definitions.py with D5 fail-closed guard
- e38ebbc feat(regulatory): index page skeleton (Part 1e)

=== WHAT'S OPEN ===

1. **D5 gazette verification** (business task — gates ALL real generators)
   Read Ugandan S.I. 51 of 2020 (or successor). Transcribe the return
   schedule into docs/regulatory/umra-returns-source.md. Then populate
   SEED_ROWS in ops/scripts/seed_return_definitions.py. This flips the
   D5 fail-closed gate and unblocks real Capital Adequacy + Liquidity
   generators (ADR-0046 D6 recommendation, provisional until D5).
   Until D5, the seed script correctly exits 2 — this is not a bug.

2. **§10 RLS map + §11 permission catalogue refresh** (unblocked, tedious)
   Both stale as-of Phase 5 Part 3. Missing: all Phase 6 group tables,
   Phase 7 SMS tables, Phase 8.1 member_otp, Phase 9 return tables +
   regulatory.read/approve perms. One dedicated docs session.

3. **§4.2 trailing prose in docs/23_handoff.md** (small, stale)
   "Head was a single revision: 0049_rls_pa_branch" contradicts the
   0050-0054 rows now above it. One-line fix, noted in the 1a close
   section as a dedicated docs-pass follow-up.

4. **make_platform_user shared fixture** (debt, real cost)
   Test users with tenant_id=NULL (platform-scoped) is the ONLY way to
   create users in RLS-active tests without SET LOCAL gymnastics. This
   session hit the exact failure twice (fixed at e38ebbc). A shared
   app/conftest.py helper prevents the third time. See §8 _seed_baseline
   entry.

=== RECOMMENDED FIRST ACTIONS ===

Read in this order (from docs/32_phase9_1b_recon.md):
  1. docs/31_phase9_plan.md §"Open questions blocking subphases"
  2. docs/adr/0046-regulatory-returns.md D5 + D6
  3. docs/32_phase9_1b_recon.md
  4. app/tenants/regulatory/service.py (ReturnService API)

Then pick:
  - If you have the statutory instrument → D5 verification (business)
  - If not → §10/§11 docs refresh (§4.2 prose in the same session)
  - The 1b pipeline and 1e skeleton are done; further 1b code is D5-gated

=== CONVENTIONS ===

Standard. See docs/23_handoff.md §9. Two lessons from this session:
- Read the paste before proposing the next command. ("I'll write the
  docs edit after the suite" → then proposed git commit for a doc edit
  that never happened. Git caught it.)
- Apply documented patterns, don't re-derive them. The §8 RLS user-creation
  rule and test_service.py's _ensure_users both existed; I violated both
  by writing tenant-scoped users. Reading documentation is not applying it.

PowerShell: PS 5.1 has NO Select-String -Recurse; use
Get-ChildItem -Recurse | Select-String. Byte-check for mojibake with
Python hex (bytes.fromhex), not PS literals — PS literals hit the CP1252
trap the byte-check exists to avoid.

=== WHAT NOT TO DO ===

- Don't run the seed script expecting success — it exits 2 by design
  until D5 lands.
- Don't populate SEED_ROWS without the gazette — D5 is a hard rule.
- Don't retag v0.17.0-phase9-part1a — captures 1a close, not post-close
  bookkeeping.
- Don't open a 1b code session expecting real generators — they don't
  exist and can't until D5.
- Don't use Select-String -Recurse — doesn't exist in PS 5.1.

One-line version: Part 1a shipped + tagged, 1b pipeline/seed/1e skeleton
shipped (2067/1 full suite, all pushed); next real block is D5 gazette
verification (business), or §10/§11 docs refresh (unblocked).