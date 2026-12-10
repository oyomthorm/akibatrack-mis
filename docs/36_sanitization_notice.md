# Sanitization notice - Akibatrack-MIS fork

**Origin:** forked from `sacco_mis@e121bd3` (multi-edition: SACCO, Group, Money-lender, Hybrid).

**This fork:** retains the **Group (VSLA / Akiba) edition only**.

Status is tracked here so future sessions resume cleanly. Single source of truth for post-fork sanitization work.

## Sanitization state (as of commit `088a63f`)

### Deleted

**Phase D s1** (commit `8818753`, -4,375 lines):
- `app/seeds/sacco.py` (1,608 lines) - pure sacco seeder
- `app/seeds/moneylender.py` (870 lines) - pure ml seeder
- `app/editions/sidebars/sidebar_sacco.html` (294 lines)
- `app/editions/sidebars/sidebar_moneylender.html` (229 lines)
- 6 pure sacco/ml integration test files
- 12 stale `.pytest_full_*.log` files (~5.2 MB) + caches + `__pycache__`

**Phase 2b** (commit `62b1239`, -11,895 lines):
- `app/tenants/regulatory/` - entire bounded context (33 files)
  - `models.py`, `routes.py`, `service.py`, `approval.py`, `transitions.py`, `permissions.py`, `blueprint.py`, `__init__.py`
  - `exports/csv.py`
  - `returns/` - 12 generators (8 `sacco_*`, 4 `ml_*`) + registry `__init__.py`
  - `services/dashboard_service.py`, `services/period_service.py`
  - `templates/regulatory/` - admin_dashboard, index, return_detail
  - `tests/` - 5 files
- `ops/scripts/seed_return_definitions.py` (406 lines)
- 8 `tests/integration/test_sacco_*_pipeline.py`
- 7 `tests/unit/test_sacco_*_generator.py`
- 4 `tests/integration/test_regulatory_*.py`
- 2 `tests/*/test_seed_return_definitions.py`

**Phase 2c** (commit `07a3843`, -772 lines):
- `app/seeds/commands/savings.py` (51 lines) - flask savings CLI subcommand group
- `app/api/v1/routes/savings.py` (284 lines) - 3 JSON endpoints
- `tests/integration/test_api_savings.py` (428 lines) - 15 API tests

### Edited to group-only

**Phase D s1** (commit `8818753`):
- `app/core/templates/layouts/base.html` - sidebar dispatcher narrowed to group-only
- `app/platform/tenants/forms.py`, `app/tenants/onboarding/forms.py` - edition selectors narrowed to group
- `app/cli.py`, `app/seeds/editions.py` - demo seeding narrowed to VSLA
- `app/conftest.py` - docstring only

**Phase 2b** (commit `62b1239`):
- `app/__init__.py` - removed regulatory blueprint import, models import, register_blueprint call
- `app/core/templates/layouts/base.html` - removed UMRA returns nav item
- `app/core/security/rbac.py` - removed `_PHASE9_REGULATORY_PERMISSIONS` block
- `app/conftest.py` - trimmed `TENANT_TABLES` returns + return_submissions, chain, self-FK break, RLS loop
- `app/tenants/accounting/services/period_close_service.py` - removed lazy `ReturnService.mark_stale`
- `tests/architecture/test_route_authz_coverage.py` - removed regulatory exemption tuple

**Phase 2c** (commit `07a3843`):
- `app/cli.py` - removed `savings_group` import, `add_command`, docstring Savings block
- `app/api/v1/routes/__init__.py` - removed `savings` from import tuple, updated Phase 8.3 docstring

### Phase 2a - docs identity (commit `389eda9`)

- `README.md` - H1 retitled to `Akibatrack-MIS (Group edition)`, fork provenance banner added
- `pyproject.toml` - `project.description` updated
- 4 historical doc banners added: `04_functional_spec_sacco.md`, `adr/0053-moneylender-edition.md`, `27_lender_edition_note.md`, `30_demo_tenants.md`
- `docs/regulatory/moneylender-returns-source.md` deleted

## Residuals still present (future phases)

### Phase 2d - savings module decoupling (the big one)

- `app/tenants/savings/` - 13 real source files (39 total with tests + templates)
- Group edition has `savings=False`; module fully inert at runtime
- Imported by 15+ shared modules outside `savings/`:
  - `app/tenants/portal/api.py` (16 hits), `app/tenants/portal/routes.py` (3)
  - `app/tenants/ussd/handler.py` (10)
  - `app/tenants/dashboard/services/kpi_service.py` (6)
  - `app/tenants/loans/services/{application,guarantor,loan}_service.py` (12 total)
  - `app/tenants/members/services/dsr_service.py` (2)
  - `app/tenants/shares/models.py` (2)
  - `app/core/anomaly/rules/transaction_rules.py` (52)
  - `app/conftest.py` - `savings_*` fixtures
- Full deletion requires coordinated decoupling of every consumer. Estimated 30+ files.
- `TENANT_TABLES` savings_* entries can only be trimmed once `models.py` is deleted, since `create_all` builds those tables from ORM models.
- `tests/integration/test_savings_*.py` (5 files) - move with module

### Phase 2e - 34 test files using savings fixtures

- 34 non-savings test files use savings in broader workflows (loan tests, DSR tests, portal tests, UI smoke)
- Requires per-test-file rewrite, not deletion
- Depends on Phase 2d

### Phase 2f - sacco_mis_core (OPTIONAL, reframed)

**What it looks like at `07a3843`:** `sacco_mis_core` is imported by 19 files across the fork. It is **not** a sacco/moneylender-specific library - its modules are edition-agnostic:

- `sacco_mis_core.db` - SQLAlchemy engine + session
- `sacco_mis_core.logging`, `sacco_mis_core.signals`, `sacco_mis_core.redis_client`
- `sacco_mis_core.models.base` - `TenantMixin`, `TimestampMixin` - base for every model
- `sacco_mis_core.security.{crypto,limiter,tokens}` - crypto, rate-limit, JWT primitives
- `sacco_mis_core.tenancy.context` - tenant context storage
- `sacco_mis_core.{dates,formatters,money,pagination,validators,member_labels}` - pure utils
- `sacco_mis_core.editions` - flag/label defaults (only edition-aware module)

**Importers:** `app/extensions.py`, `app/logging.py`, `app/redis_client.py`, `app/signals.py`, `app/core/editions.py`, `app/core/models/base.py`, `app/core/security/{crypto,limiter,tokens}.py`, `app/core/tenancy/context.py`, `app/core/utils/{dates,formatters,member_labels,money,pagination,validators}.py`, `app/editions/{flags,labels,__init__}.py`.

**Reframe:** inlining and dropping the dependency is a **2-3 session mini-project**, not a single phase:

1. Copy `editions` contents into `app/editions/` (smallest step, 4 files)
2. Copy core utils into `app/core/utils/` (6 modules)
3. Replace `app/extensions.py` `db` with local instantiation - **critical path**, breaks on any mismatch with `sacco_mis_core.db` config
4. Replace `app/core/models/base.py` shim with local copy of `TenantMixin` / `TimestampMixin`
5. Replace security primitives, `tenancy.context`, signals, logging, redis_client
6. Drop `sacco_mis_core` from `sys.path` / editable install

Each sub-phase needs **full pytest re-run** (not just narrow gate) because it touches foundational db/model setup.

**Recommendation:** 2f is **optional**. `sacco_mis_core` has no sacco-specific behavior - keeping it does not make the fork sacco-flavored. ADRs 0060/0061/0062 document the extraction as intentional shared-library boundaries. Remove only if the goal becomes "fork fully independent of the monorepo."

## Historical documentation

- ADRs, phase closures, and session logs referring to SACCO or Money-lender editions are retained as historical record.
- Marked with `HISTORICAL` banners at file top where relevant.
- ADR 0047 (Group edition), ADR 0025 (maker-checker), ADR 0026 (share minimum), ADR 0027 (cash variance), ADR 0029 (dividend), ADR 0044 (period close), and every other edition-agnostic ADR remain live and applicable to this fork.

## Live spec

- `docs/05_functional_spec_group.md` - group functional spec
- `docs/adr/0047-group-edition.md` - group edition architecture

## Trap register (session s1 - A through N)

13 traps fired during phases D s1 through 2c. Full register lives at `docs/debt/94-powershell-conventions.md` (filing deferred to a hygiene session).

Session-specific findings worth preserving here:

- **Trap H (repeated):** literal `#` inside a PowerShell paste that ends up inside a Python string literal gets line-broken by the paste engine. Use `chr(35)` in Python source, or regex `.*` to skip the `#`-containing portion of the pattern.
- **Trap L:** `python script.py` puts the script's directory at `sys.path[0]`, NOT cwd. Boot scripts run from `$env:TEMP` resolve `app` via editable install to the monorepo path. **Every file-based boot script MUST `sys.path.insert(0, fork_root)` and assert `APP_FILE=` is a fork path.**
- **Trap N:** `powershell -File script.ps1` opens `.ps1` files as CP1252 unless a BOM is present. Non-ASCII UTF-8 bytes (em-dashes, smart quotes) mojibake at parse time; any quote byte inside the mojibake terminates strings prematurely, causing brace mismatches and total parse failure. **`.ps1` run via `-File`: pure ASCII, or UTF-8 WITH BOM.**

## Session economics (s1 retrospective)

- **Landed on origin:** D s1 (`8818753`), 2a (`389eda9`), 2b (`62b1239`), 2c (`07a3843`)
- **Cumulative:** 99 files touched, approximately -17,133 lines net. Routes 353 -> 342 (-11 registry routes).
- **Cost distribution:** 2b required 7 mutation attempts across 12 traps (A through L). 2c required 1 attempt after patterns were proven. Cost concentrated in phase 2b's foundational trap discovery.
- **Deferred:** 2d (30+ files, deep architectural decoupling - fresh session, 3-5 pastes), 2e (34 test rewrites - follows 2d), 2f (optional, 19+ files, foundational - 2-3 sessions), full-suite cert refresh
- **Cert refresh trigger:** cannot run meaningfully until 2d lands (test-isolation issues at `62ad447` baseline deferred the cert in phase D s1; environment problems documented in session logs).



## Session 2 progress

Phases landed since Session 1 baseline:

- `38f6571` 2d-1: savings-transaction anomaly rules (-783)
- `193ec1d` 2d-2a: DSR savings tuples (-2)
- `0f15e70` 2d-2b: total_savings KPI from dashboard (-33)
- `088a63f` 2d-2b-prime: dashboard savings quick-link (-17)

Runtime: fork-owned DB is live.

- DB: `akiba_dev`  role=akiba  75 migrations from empty  seeded group tenant
- Test DB: `akiba_test`
- HTTP verified: POST /auth/login admin/demo-password-1 -> 302 /group/ ; GET /group/ and /members/ both 200
- Total savings provably absent from rendered dashboard HTML (2d-2b verified at HTTP layer)

Still open: 2d-2c (USSD), 2d-3 (Portal), 2d-4 (loans+module+conftest+8 tests), 2e (25 mixed tests), 2f (optional sacco_mis_core). Cert refresh first order next session.

Traps J-R documented in commit messages; full register filing to docs/debt/94 deferred.
