# Sanitization notice — Akibatrack-MIS fork

**Origin:** forked from `sacco_mis@e121bd3` (multi-edition: SACCO, Group, Money-lender, Hybrid).

**This fork:** retains the **Group (VSLA / Akiba) edition only**.

Status is tracked here so future sessions resume cleanly. Single source of truth for post-fork sanitization.

## Sanitization state

### Deleted (Phase D s1 — commit `8818753`)
- `app/seeds/sacco.py` (1,608 lines) — pure sacco seeder
- `app/seeds/moneylender.py` (870 lines) — pure ml seeder
- `app/editions/sidebars/sidebar_sacco.html` (294 lines)
- `app/editions/sidebars/sidebar_moneylender.html` (229 lines)
- 6 pure sacco/ml test files (~1,100 lines)

### Edited to group-only (Phase D s1 — commit `8818753`)
- `app/core/templates/layouts/base.html` — sidebar dispatcher narrowed to `group` include
- `app/platform/tenants/forms.py`, `app/tenants/onboarding/forms.py` — edition selectors narrowed to `group`
- `app/cli.py`, `app/seeds/editions.py` — demo seeding narrowed to VSLA
- `app/conftest.py` — docstring only

## Residuals still present (future phases)

### Phase 2b — regulatory returns
- `app/tenants/regulatory/returns/ml_*.py` — Money-lender return definitions (dead)
- `app/tenants/regulatory/returns/sacco_*.py` — SACCO return definitions (partially dead; VSLA may reuse shape — verify loader)
- `app/tenants/regulatory/models.py:RETURN_APPLIES_TO` — still lists `sacco` / `moneylender`

### Phase 2c — CLI + API savings surface
- `app/seeds/commands/savings.py` — CLI sub-command `savings_group`
- `app/api/v1/routes/savings.py` — JSON API; `@require_feature("savings")` gated inert for group tenants

### Phase 2d — savings module decoupling (the big one)
- `app/tenants/savings/` — 13 real source files. Inert at runtime for `group` tenants (`savings=False`) but imported by 15+ shared modules (`portal`, `ussd`, `dashboard`, `loans`, `members/dsr`, `shares/models`, `anomaly/rules/transaction_rules`). Full deletion requires coordinated decoupling of all consumers.

### Phase 2e — test file cleanup
- 34 non-savings test files use savings as part of broader fixtures — need rewrites, not deletions.

### Phase 2f — `sacco_mis_core` decoupling
- External package providing `FLAG_DEFAULTS_BY_EDITION`. Inline and drop before considering the fork fully independent.

## Historical documentation
- ADRs, phase closures, and session logs referring to SACCO or Money-lender editions are retained as historical record.
- Marked with `HISTORICAL` banners at file top where relevant.

## Live spec
- `docs/05_functional_spec_group.md` — group functional spec
- `docs/adr/0047-group-edition.md` — group edition architecture
