# Debt [96] -- Sidebar partials by edition (base.html restructure)

**Status:** Filed 2026-11-08. Deferred to Phase 11.3, alongside [88] template cleanup.

**Motivation:** commit `53abd40` fixed a real bug -- moneylender tenants saw dead savings/shares/governance links in the sidebar, all of which 404'd via `@require_feature`. The fix works. But it deepens a structural problem: `base.html` is one ~966-line file with a single `{% if edition_in('group') %}...{% else %}...{% endif %}` branch containing all editions' sidebars. Every edition-aware concern becomes another conditional. The `{% else %}` fallthrough silently inherits sacco for any unknown edition.

**This document:** proposes extracting only the sidebar into per-edition partials. Not the whole `base.html`.

## Current state (2026-11-08, post-53abd40)

- `base.html`: ~966 lines
- Sidebar branch: single `{% if edition_in('group') %}...{% else %}...{% endif %}` around L497-L940
- Edition-gated links (from 53abd40): savings, shares, governance -- three of many sacco-branch links
- Test: `test_nav_edition_coverage.py` -- 4 tests, asserts 3 specific label strings per edition. Smoke test, not coverage
- `app/core/templates/components/sidebar.html` is a 0-byte stub (see [88]); superseded by this design, to be deleted in [88] cleanup
## Three concerns (from 2026-11-08 discussion)

1. **Fallthrough is silent.** A fifth edition (tier-4 cooperative, etc.) inherits sacco's sidebar with no warning, no test failure, no dev-visible signal.
2. **Un-gated sacco links.** The sacco branch still contains sections that may 404 for moneylender: Cash Session, Bank Accounts, Reports, Interest Accrual. `53abd40` gated three; more may be needed. Unknown today -- no sweep test.
3. **Test overstates coverage.** The test file name implies "every sidebar link, every edition, verified." It asserts three labels across four editions. Real coverage requires sweeping every `<a href>` inside `<aside class="app-sidebar">` and asserting no 404s.

## Proposed structure

~~~
app/core/templates/
  layouts/
    base.html                    # unchanged: top nav, footer, scripts, modals
  components/
    sidebar.html                 # existing 0-byte stub -- delete as part of [88]
    sidebar_sacco.html           # new: sacco + hybrid
    sidebar_vsla.html            # new: group edition
    sidebar_moneylender.html     # new: moneylender edition
    navbar.html                  # unchanged
~~~

`base.html` around L497 becomes:

~~~jinja
{% if edition_in('group') %}
  {% include "components/sidebar_vsla.html" %}
{% elif edition_in('moneylender') %}
  {% include "components/sidebar_moneylender.html" %}
{% elif edition_in('sacco', 'hybrid') %}
  {% include "components/sidebar_sacco.html" %}
{% else %}
  {% if config.DEBUG %}
    <aside class="app-sidebar sidebar">
      <div class="alert alert-warning m-3">
        Unknown edition -- sidebar not configured. Add a branch above.
      </div>
    </aside>
  {% endif %}
{% endif %}
~~~

**Alternative considered:** a context processor injecting `sidebar_template` from a `SIDEBAR_BY_EDITION` dict, with unknown edition raising `RuntimeError`. This is fail-loud-er, but adds a new mechanism the codebase does not currently use for layout dispatch. **Recommendation: inline `{% if/elif %}`** -- matches codebase convention (`edition_in` is already a registered Jinja global), with a dev-only `{% else %}` warning block.

## Why partials, not full base.html x 4

Full `base.html` per edition is the intuitive next step but has real costs:

- **~70% of base.html is shared** -- top nav, user menu, flash messages, toast container, modal scaffolding, footer, script includes. 4 files = 4x fix cost for every shared bug (dark mode toggle, notification bell, breadcrumb tweak).
- **Hybrid trap.** Per handoff section 7, hybrid's sidebar is sacco's sidebar ("shared feature profile"). Full-file split forces `base_hybrid.html` to either duplicate sacco's 966 lines (drift hazard) or extend `base_sacco.html` (recreates the conditional-in-template structure the refactor is meant to escape).
- **No DRY gain where DRY matters.** Most of what would be duplicated is what should not be duplicated.

Partials get ~all readability benefit at ~15% of the cost.

## What this fixes

- **Fail-loud on missing edition.** A new edition surfaces a dev-visible warning block, not silent sacco fallback. Forces an explicit decision when adding an edition.
- **Sweep test becomes clean.** "For each sidebar partial, extract every `<a href>`, GET it with the same client, assert != 404." One parametrized test, 3 iterations. Currently impossible to write cleanly because sidebars are inside conditionals and the test harness can't isolate "the sidebar" from "the page."
- **Per-edition readability.** A moneylender developer opens `sidebar_moneylender.html` (~200 lines today), not 500 lines of sacco branches with three feature gates.
- **Adding an edition is a checklist.** File + `{% elif %}` branch + test parametrization entry. No hidden inheritance.
- **`base.html` shrinks by ~440 lines.** Remains the layout shell.

## What this does NOT fix (honest)

- **Concern 2 remains.** Extracting the sacco sidebar into a separate file does not remove un-gated sacco links from it. It moves the problem. Actual fix: (a) sweep test to identify which links 404 per edition, (b) targeted `feature_enabled()` gates on the offenders. **Partials enable the sweep test; partials alone do not fix dead links.**
- **Hybrid-to-sacco coupling remains implicit.** `{% elif edition_in('sacco', 'hybrid') %}` -- if hybrid ever diverges from sacco's sidebar, someone must remember this. A comment in `base.html` at the branch point documents it. Not a code-level guard.
- **Does not eliminate all conditionals in base.html.** Top nav, breadcrumb, permission-aware menu items may still use `{% if has_perm(...) %}`. That is legitimate -- permission-conditional was never the problem. Edition-conditional was.

## Constraints

1. **Hybrid shares sacco's sidebar.** Per handoff section 7. If hybrid ever needs a distinct sidebar, add `{% elif edition_in('hybrid') %}` above the `sacco` branch. Do not pre-empt.
2. **Moneylender feature profile is incomplete.** `savings=False, shares=False, governance=False` today (per ADR-0053 D16). Other sacco-branch links (cash, bank, reports) may also 404. Do NOT assume the current three gates are exhaustive. The sweep test is what reveals this.
3. **Do NOT add new gating during this refactor.** This is a pure structural move. Verification is "identical HTML output for each edition, before vs after, modulo whitespace." Mixing content-level gating into the refactor makes that verification impossible to confirm at a glance.
4. **`sidebar.html` stub is not touched here.** Delete as part of [88] zero-byte template cleanup, since it has no referrer and is superseded by the three new partials.

## Verification of the refactor

Pre/post HTML byte-diff for each edition's `/` render:

~~~python
# For each edition (sacco, group, moneylender, hybrid):
# 1. Provision demo tenant at that edition
# 2. GET /
# 3. Save resp.data to file
# 4. Compare against pre-refactor render (captured before change)

# Differences allowed: whitespace only (Jinja include boundaries add newlines).
# Normalize: strip leading/trailing whitespace per line, collapse blank lines.
# Anything beyond whitespace = behavior change = investigation required.
~~~

This is the structural-verification test. It sits alongside the 4-label test that `test_nav_edition_coverage.py` currently provides (which continues to pass unchanged -- labels must still be present/absent per edition).

## Sequencing

- **Filed:** 2026-11-08
- **Deferred to:** Phase 11.3 (alongside [88] zero-byte template cleanup)
- **Rationale for 11.3:** both are template-level concerns; both benefit from sweep-test tooling; both touch `app/core/templates/`
- **Prerequisite:** none. Independent of [40] / [58] / [90] / [91] / [92] / [93] / [94] / [95]
- **Effort estimate:** 1 session for extract + verify (structural only); +1 session for the sweep test (extends `test_nav_edition_coverage.py`); +1 short session if the sweep reveals un-gated links needing targeted fixes

## Open questions

1. **Sweep test placement.** Replace `test_nav_edition_coverage.py` with `test_sidebar_link_sweep.py` (full coverage), or add alongside (keep 4-label smoke test + new sweep)? Recommendation: replace -- the full sweep subsumes the 4-label assertions.
2. **`{% if/elif %}` vs context processor.** Recommendation: inline `{% if/elif %}` with dev-warning `{% else %}`. Context processor is cleaner in theory but introduces a mechanism the codebase does not currently use for layout dispatch.
3. **Partial file names.** `sidebar_sacco.html` / `sidebar_vsla.html` / `sidebar_moneylender.html`. Alternative: `_sacco.html` / `_vsla.html` / `_moneylender.html` (no "sidebar" prefix, since path already says `components/`). Recommendation: keep `sidebar_` prefix -- file name is the searchable handle; "sidebar_vsla" is more greppable than "_vsla".
4. **Sweep test in CI.** Full suite runs it. Does it need `@pytest.mark.slow`? Each sweep does ~30-80 HTTP GETs (one per sidebar link x 4 editions) = ~200-320 requests. Still fast (< 30s). No marker needed.

## Provenance

- Session: 2026-11-08 (session 21 close / session 22 pre-open)
- Motivation: `53abd40` sidebar gating fix
- Discussion: 2026-11-08 session continuation -- user proposed per-tenant base.html; narrowed to per-edition sidebar partials
- Related: `[88]` (zero-byte templates, shared tooling), `[51]` (cli.py structure, same "extract to modules" pattern, different domain), `53abd40` (motivating commit)
- Handoff entry: pending session 22 opener sweep -- will be added alongside `[94]` PowerShell conventions filing