# ADR-0060: sacco-mis-core Extraction Deferred

- **Status:** Deferred (pursuant to ADR-0053 D15, s85)
- **Date:** 2026-11-24 (session close s85)
- **Deciders:** Architect
- **Related:**
  - ADR-0001 (modular monolith) - "extract later" doctrine
  - ADR-0003 (blueprint template ownership) - "moving a module is a single-folder move"
  - ADR-0053 (Moneylender Edition) - D15 is the parent deferral; this ADR executes on it
  - ADR-0059 (Editions Dispatcher Seam) - Phase B was the prerequisite work

---


## Context

The original roadmap (s80 opening brief) sequenced Phase C as an
immediate follow-on to Phase B, with Phase D as git-filter-repo fork
of the monorepo into three independent repos, both landing around
session 90.

Phase B shipped (s80-s84, commits b454b44 through 76d2eb4) and
accomplished its goal: edition-specific data (flags, labels,
sidebars) is centralised in app/editions/, and every caller
dispatches via editions.get_flags / get_label_defaults /
current_edition. Phase B was and remains useful in its own right,
independent of any fork.

Before starting Phase C, recon (s85, sessions 85.5, 85.6) surfaced:

1. app/core/ is cleaner than expected. 24/60 files are tenant-free
   with zero refactor. The 12 core->tenant couplings concentrate in
   3 resolvable sites: anomaly/rules (10 statements in 4 files),
   security/session_guard.py (1), utils/formatters.py (1).

2. app/api/ and app/integrations/ have ZERO tenant coupling.
   app/tasks/ has only 4 imports across 2 files.

3. ADR-0053 D15 explicitly deferred the packaging decision with an
   operational trigger, not a session trigger. Re-reading the text,
   extraction is gated on a moneylender market signal that has not
   fired.

4. SACCO edition is not yet compliance-shippable (DSR ADR-0051
   and AML/CFT ADR-0052 both open). The first market is not ready
   to release independently. There is no funding pressure.


## Decision

**Formally defer sacco-mis-core pip extraction and git-filter-repo
fork, pursuant to ADR-0053 D15.**

Extraction is not abandoned. The structural rules ADR-0053 D15 set
out to keep extraction viable remain satisfied at s84 HEAD:

  Rule 1: edition-specific code is physically separated.
          Satisfied by app/editions/ (Phase B).

  Rule 2: no edition == comparisons inside shared services.
          Satisfied since ADR-0053 D10; grep-auditable test
          tests/integration/test_nav_edition_coverage.py proves
          it per edition.

  Rule 3: ADRs 0051 and 0052 apply to both editions unchanged.
          Satisfied by ADR inheritance; no edition-specific ADR
          forks exist.

The deferral is *pursuant* to ADR-0053 D15, not an override of it.
The two ADRs form a chain: D15 set the conditions for un-deferral,
ADR-0060 says those conditions remain unmet at s85.


## Revisit trigger

Restated verbatim from ADR-0053 D15:

> If the moneylender edition needs a field-agent mobile workflow
> (GPS-tagged visits, offline sync, on-site receipt printing), the
> daily-operator work...

Concretely, ALL of the following must be true to un-defer:

  (a) Moneylender edition has >= 2 paying pilot tenants
  (b) Those tenants demand a mobile workflow that would substantially
      fork the SACCO UI (not a small addition)
  (c) That mobile work is funded (a committed budget line, not a
      roadmap intent)
  (d) SACCO edition is compliance-shippable (ADR-0051 and ADR-0052
      both accepted and shipped)

Until (a)-(d) are all true, extraction cost (3-4 sessions minimum)
exceeds its benefit (avoiding maintenance of a single codebase that
already handles all four editions via app/editions/).


## Consequences


### Positive

- Three to four engineering sessions that Phase C would have
  consumed are reallocated to higher-value work: [112] fixture
  closure, [113] exception paths, [114] F841 cleanup, or the SACCO
  compliance work (ADR-0051 / ADR-0052) that unlocks (d) above.

- Monorepo maintenance stays cheap. One CI chain. One set of security
  fixes. One deployment. ADR-0053 D15's "no fork" reasoning
  continues to apply.

- The editions dispatcher (ADR-0059) is still the right shape and
  remains available. If extraction fires later, app/editions/ is
  already the boundary.

- This ADR closes the "Phase C" and "Phase D" rows in the roadmap,
  removing the false "next session" pressure.


### Negative

- A future extraction (if triggered) is a surprise 3-4 session lift
  starting from zero. Mitigation: recon is done (this ADR + Phase C
  recon sessions 85.5/85.6), the three couplings (anomaly, session
  guard, formatters) are identified, and the extraction path is
  sketched in the Alternatives section below. An engineer meeting
  the trigger can read this ADR and start at C.1 working backward.

- The "when do we fork" question has no calendar answer, only a
  business answer. Stakeholders asking for a date will not get one.
  Mitigation: the trigger list is explicit and measurable; the plan
  is "when (a)-(d) all true, extraction begins; assume 4 sessions
  to fork".


### Neutral

- Phase B work is unchanged. app/editions/ (flags, labels, sidebars,
  __init__.py) remains as-is. ADR-0059 stays Accepted.

- Migration chain (74 versions through 0074_loan_repayment_requests)
  is unaffected. No further migrations are added by this ADR.


## Alternatives considered


### Path A - Extract "narrow core" now

sacco-mis-core = app/core/{tenancy, egress, forms, models,
repositories, services, storage} + app/core/editions.py +
app/extensions.py + app/config.py + app/logging.py +
app/redis_client.py + app/signals.py + app/editions/.
Approximately 35 files. Requires inverting 3 couplings:
anomaly/rules (10 statements), security/session_guard.py (1),
utils/formatters.py (1). Estimated 3 sessions.

Rejected for calendar reasons: no fork needs to exist; no business
trigger fired; existing monorepo already serves the use case.


### Path B - Extract "everything reusable" now

sacco-mis-core = Path A plus app/api/ (16 files, 0 couplings) plus
app/integrations/ (7 files, 0 couplings) plus app/tasks/ (11 files,
4 couplings needs lazy import). Estimated 4 sessions.

Rejected for the same calendar reason as Path A, plus the wider
scope would need to move every tenant module to per-fork repos,
which is Phase D work happening before Phase D is warranted.


### Path C - Fork the repository × 3 without a shared pip core

Rejected. ADR-0053 D15's "Do not fork the repo. Fork is
categorically wrong -- it doubles maintenance of RLS, audit chain,
GL postings, and every future security fix, forever" still applies.
An intermediate "fork with shared pip core" (ADR-0053 D15 option b)
is what Phase D would implement if the trigger fires.


### Path D - Defer (recommended)

This ADR. Extraction and fork both deferred, gated on the trigger.
Cost: zero now. Cost if triggered: 3-4 sessions from a documented
starting point.


## Footnote - what has changed since ADR-0053 D15

ADR-0053 D15 was written 2026-11-03 at session close. Since then:

- Phase B shipped (s80-s84), centralising edition data under
  app/editions/. This *strengthens* D15's structural rules.
- Phase A closed (s79), removing 41 lint residuals. Test count
  grew 2634 -> 2676 via Phase B.1's editions tests.
- CI ruff gates went from continue-on-error to enforced (s79,
  [111e] at c685055).
- No moneylender tenants exist. No pilots have run. Funding line
  for moneylender mobile is not committed.
- SACCO compliance (ADR-0051, ADR-0052) remains open.

None of these change the trigger. ADR-0060 records that observation.

---

*End of ADR-0060.*
