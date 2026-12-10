# [51] CLI dedupe decision

Filed: 2026-11-13 session 42. Unblocks [92b] + [92c].
Status: DECISION COMPLETE. Execution of deletes in [92b] session 43+.

## Finding

[92b]/[92c] filing said "14 of 20 CLI commands duplicate UI routes".
Recon found 11 commands (not 20), of which only 2 are true dedupe
candidates. The 14-of-20 premise was inflated.

Commands analyzed (all @app.cli.command nested functions in app/cli.py).
Evidence columns: external refs (docs/tests/CI/Makefile) + internal
ctx.invoke callers + body size.

## Per-command decision matrix

| Command | Body | Refs | Verdict | Rationale |
|---|---|---|---|---|
| init-db | 4 | 0 | DELETE | db.create_all(); superseded by flask db upgrade; bypasses migrations |
| seed-demo-tenant | 44 | 6 | KEEP | Makefile + docs/07 + docs/14 callers |
| create-tenant | 21 | 2 | KEEP | docs/30 demo tenants |
| create-admin | 33 | 0 | KEEP | Pairs with create-tenant; /signup wizard is public, not admin-provisioning |
| seed-plans | 10 | 0 | DELETE | PlanService.seed_defaults() already runs in migration 0006 + demo-reset + init cmd |
| rotate-secrets | 417 | 0 | KEEP | CLI-only security ops; no UI equivalent |
| seed-demo-vsla | 594 | 2 | KEEP | tests/integration/test_group_consistency + test_demo_seeders |
| vsla-verify | 56 | 3 | KEEP | tests/integration/test_demo_seeders + test_group_consistency |
| seed-demo-moneylender | 540 | 0 | KEEP-internalize | Called by demo-seed-editions.callback (L1998); convert to non-decorated helper in [92b] |
| demo-seed-editions | 107 | 5 | KEEP | docs/23 handoff + docs/debt/92 + Makefile |
| state | 157 | 9 | KEEP | docs/19 + docs/23 + docs/14 diagnostics |

## Execution plan

Session 42 (this session): DELETE 2 (init-db, seed-plans) as [92b] head start.
Session 43 ([92b] main):
- INTERNALIZE seed-demo-moneylender (remove decorator, call from demo-seed-editions)
- Module-level refactor of 9 remaining commands (@click.command + add_command)

## [92b] scope (revised)

Filing estimated 14 of 20. Actual (s42): 2 DELETE + 1 INTERNALIZE + 9 REFACTOR = 12.
SCOPE CORRECTION s43: 12 @app.cli.command total (not 9); 3 missed by s42
recon: seed-platform, demo-reset, seed-demo-sacco. Real [92b] scope:
12 REFACTOR + 1 INTERNALIZE + 2-line docstring cleanup + 4 subgroups
already at module level (proof-of-pattern). 12 helpers remain for [92c].
Downscope of 2 commands. [92b] remains a ~1-2 session refactor (was 2-3).
[92c] (split app/cli.py into app/seeds/*.py) unchanged - large structural move.
