# [97a] Zero-byte code stub audit — scope decision

**Filed:** 2026-11-13 (session 31, commit `666ed7f`)
**Scoped:** 2026-11-13 (session 32, this doc)
**Execution target:** session 33+ (3 passes; see §4)
**Status:** OPEN (P12); framework approved; execution pending

---

## 1. What this debt actually is

During [97] recon on 2026-11-13, a repo-wide scan for tracked
0-byte files surfaced ~200, not the 9 in [97]'s original scope.
All ~200 have been present since `5d708b5` (Phase 0 init) and
never populated. They are **not** [99] corruption — verified
via `git cat-file -s HEAD:<path>` (blob is the universal empty
SHA `e69de29...`) and `git log --all --find-object=<sha>`
(blob never replaced).

The codebase is a **Phase-0 skeleton with a fully-implemented
core**. Financial statements, loans, savings, members, GL, SOD,
DSR — all real. Platform announcements, integrations, CD/CD,
K8s deploy, Terraform, HELP content — all scaffold-only.

The 2599-test cert (2600 after session 32's [59] regression
test) is honest for what is built. It says nothing about what
is not built.

## 2. Three framings that are all true

1. **Not a defect.** Empty `__init__.py`, pre-translation
   `messages.po`, and `.gitkeep` are correct idioms.
2. **Not [99].** No commit silently zeroed populated files;
   the stubs were committed empty at init.
3. **Real scaffolding debt.** ~200 files that "exist" but
   deliver nothing. Some point readers in the wrong direction
   (0-byte module says "implemented here" — it is not).

## 3. Classification — 13 categories

Every category takes one of two actions. No per-file decisions
at framework level. Verification per category (§4) may downgrade
a whole category to "keep + file new debt" if it turns out to be
referenced by populated code.

| # | Category | ~N | Action | Risk |
|---|----------|----|--------|------|
| A | `__init__.py` (package markers) | ~45 | **Keep empty** | none — Python idiom |
| B | `.gitkeep` | 1 | **Keep** | none — purpose |
| C | `i18n/*/messages.po` | 3 | **Keep empty** | none — pre-translation |
| D | Whole stub module trees: `app/platform/*`, `app/integrations/*`, `app/api/*`, `app/tasks/*` | ~100 | **Delete tree** | grep populated files for imports; delete per-tree only if unreferenced |
| E | `ops/k8s/*.yaml`, `ops/terraform/*.tf`, `ops/scripts/*.sh` | ~30 | **Delete** | grep Makefile + docs |
| F | `.github/workflows/cd-*.yml` | 2 | **Delete** | grep for CI references |
| G | `migrations/policies/*.sql` | 3 | **Verify then delete** | grep `migrations/` for path refs (alembic env, versions) |
| H | Static JS/CSS/assets: `htmx.min.js`, `alpine.min.js`, `tailwind.css`, `logo.svg` | ~5 | **Delete** | grep templates for `src=`/`href=` references |
| I | `app/core/templates/emails/*.html` | 2 | **Delete** | grep for template path; superseded by [56]→[97a] note |
| J | Top-level test stubs: `tests/security/*`, `tests/integration/*`, `tests/factories/*`, `tests/load/*` | ~30 | **Delete** | none — empty test = 0 cases |
| K | Tenant service stubs (`app/tenants/*/services/*.py` at 0 bytes) | ~40 | **Verify per file, delete if unreferenced** | grep imports |
| L | Tenant test stubs (`app/tenants/*/tests/*.py` at 0 bytes) | ~30 | **Delete** | none — package markers with no tests |
| M | Blueprint/routes/forms/models inside stub trees | (covered by D) | — | — |

**Estimated net file change if fully executed:** ~150–180
deletions, ~50 kept.

## 4. Execution plan — 3 passes, session 33

### Pass 1 — Safe deletes (no import risk, ~90 files)

Order: H → F → E → J → L → I

Verification before each category delete:

    # H: static assets
    git grep -nE '<script[^>]+src=|href=' app/ --include='*.html'       | Select-String 'htmx|alpine|tailwind|logo'

    # F: CD workflows
    git grep -nE 'cd-prod|cd-staging' .github/ README.md docs/

    # E: infra scaffolds
    git grep -nE 'terraform|kubectl|ops/scripts' Makefile README.md docs/

    # I: email templates
    git grep -nE 'templates/emails' app/

    # J, L: test stubs
    # No verification needed — empty test = 0 cases

**One commit per category** (6 commits). Each commit body cites the
verification grep as evidence-of-no-reference. Rollback = `git revert <sha>`.

### Pass 2 — Import-verified module trees (~100 files)

Order: D (platform → integrations → api → tasks) → K (services)

Verification per tree root:

    python -c "import app.platform.analytics"  # must succeed
    git grep -rn 'from app.platform.analytics' app/ tests/ | Measure-Object
    # If count > 0 → tree is referenced; SKIP tree, file new debt [97a-<tree>]
    # If count = 0 → safe to delete tree

**One commit per tree** (5–10 commits depending on skip count). If a
tree turns out referenced, downgrade that tree to "populate" (new debt)
rather than delete.

### Pass 3 — RLS policies (~3 files)

Verification:

    git grep -nE 'migrations/policies' migrations/ docs/

If unreferenced: delete (1 commit). If referenced by alembic env or a
migration: downgrade to "populate" (new debt [97a-rls]).

## 5. Relationship to other debts

- **[97] CLOSED session 31** — deleted 9 zero-byte docs. [97a] is the
  larger discovery that [97] missed; no overlap after [97] landed.
- **[56] FOLDED** — `email_service.py` is 0-byte; category I includes
  `templates/emails/*.html` but `email_service.py` itself is under
  `app/integrations/email/` (category D). Both folded into [97a].
- **[99] UNRELATED** — [99] is *runtime* file disappearance during full
  suite; [97a] is *in-repo* zero-byte stubs. No shared root cause.
- **[52] / [53] / [55]** — separate debts; unaffected by [97a] work.

## 6. Non-execution in session 32 — why

Framework above is the *decision*. Execution is session 33+ because:

1. Session 32 is already [59]-focused (code + regression test committed).
2. Executing 150+ deletions mid-session mixes two concerns.
3. Each pass needs its own verification grep before committing — best
   done as a focused, well-rested session.

## 7. Success criteria

After full execution:

- `git ls-files | ForEach-Object { (Get-Item $_).Length } | Where-Object { $_ -eq 0 } | Measure-Object`
  returns **< 50** (only categories A, B, C).
- `python -m pytest --collect-only -q | Select-Object -Last 5` count
  unchanged (deleted test files were 0-case; count must not drop).
- `python ops/scripts/check_docs.py` → 10/10 green.
- Full suite cert unchanged or better.

If any of the above regresses, revert the offending commit and file
the specific file as a new debt.

## 8. Non-goals

- Populating stubs (that is future feature work, not cleanup).
- Auditing test **coverage** of populated modules (separate concern).
- Fixing [99] (unrelated).
- Schema migrations (unrelated).

---

*Filed session 32, 2026-11-13. Execution: session 33+.*

## 9. Session 33 execution result (2026-11-13)

**Executed** (3 commits, 53 files deleted):
- H (5 static assets) — verified 0 refs across `app/`
- J (20 top-level test stubs) — verified 0 importers of the
  4 deleted factories; 7 `tests.factories` imports all target
  `user.py` and `tenant.py` (retained)
- L (28 tenant test stubs) — 0-byte -> 0 tests collected

**Deferred** (filed as sub-debts in §5, four entries):
- `[97a-cd]` F (2 CD workflows) — ADR-0056 explicit dependency
- `[97a-infra]` E (31 ops files) — structural docs/20 + docs/22 dependency
- `[97a-email]` I (2 email templates) — dynamic rendering via
  `email_service.py` (0-byte, category K, Pass 2)
- `[97a-other]` 66 uncategorized files — needs focused module-tree review

**Pass 1 remainder:** 0 files — all six original categories
addressed (executed or deferred with rationale).
