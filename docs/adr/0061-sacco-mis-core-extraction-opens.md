# ADR-0061: sacco-mis-core Extraction Un-deferred (Phase C opens)

- **Status:** Accepted (s134)
- **Date:** 2026-12-10
- **Supersedes:** ADR-0060 revisit trigger for Phase C only
- **Related:** ADR-0001 (modular monolith), ADR-0053 D15, ADR-0059, ADR-0060

---

## Context

ADR-0060 (s85) deferred sacco-mis-core pip extraction pending four
conjunctive business conditions (a)-(d). At s134 recon:

  (a) >= 2 paying moneylender pilot tenants        -- UNMET
  (b) mobile workflow demand from those tenants    -- UNMET
  (c) that mobile work funded (committed budget)   -- UNMET
  (d) SACCO compliance-shippable (ADR-0051 +
      ADR-0052 both accepted and shipped)          -- MET

(d) evidence at HEAD 744992f:

  ADR-0051 (DSR): app/tenants/members/services/dsr_service.py
                  16785 bytes; app/tasks/dsr_tasks.py 4256 bytes;
                  tests/integration/test_dsr.py 57 test hits.

  ADR-0052 (anomaly): 19 production files (5 rule modules ~38KB
                  combined, engine.py 7.8KB, dashboards on tenant
                  and platform surfaces, task runner); test surface
                  across 7 files, 209 total test hits. SAR stub per
                  ADR-0052 D10 is documented v1 scope.

Conditions (a)-(c) are customer events, not engineering events. They
are the correct gate for Phase D (git filter-repo fork x 3) -- a fork
is irreversible maintenance cost, so pilots must exist first. They are
the WRONG gate for Phase C (pip extraction inside the monorepo) --
extraction reduces future per-tenant deployment cost, which is the
exact opposite direction of the tradeoff pilots are trying to make.

ADR-0060 Consequences L102-105 acknowledged this tradeoff: the
capacity Phase C would have consumed was reallocated to (d). That
reallocation shipped. The premise for deferral has been addressed.

## Decision

**Phase C (pip extraction) opens at s134. Phase D (git filter-repo
x 3 fork) remains deferred per ADR-0060 -- the (a)-(c) gate is the
correct gate for irreversible fork, not for reversible extraction.**

Phase C structure: sacco-mis-core/ as a peer subproject inside the
monorepo, installed editable during development (pip install -e
sacco-mis-core/). When Phase D fires later, sacco-mis-core/ is the
git-filter-repo extraction boundary.

Extraction order -- one module per session, lowest-coupling first:

  s134 (this ADR): logging.py, signals.py
  s135: redis_client.py (after tenancy-context coupling inversion),
        core/editions.py
  s136+: app/core/{tenancy, forms, models, repositories, services,
        storage} per ADR-0060 Path A (~35 files total)

## Consequences

Positive:

- Engineering velocity restored: one module per session, real code,
  no trap registers required to fill sessions.
- Phase D becomes mechanical git-filter-repo once extraction reaches
  the ADR-0060 Path A boundary.
- (a)-(c) still govern Phase D. If a pilot materializes, Phase D is
  roughly one session of filter-repo work from a finished boundary.

Negative:

- Dev and CI need pip install -e sacco-mis-core/ before pip install
  -e . -- one line added to CI + one line to dev setup docs.
- During extraction window app.<module> paths are shims that re-export
  from sacco_mis_core.<module>. Removal of shims completes extraction.

## Alternatives rejected

A. Wait for pilot, keep deferring Phase C. Rejected: no pilot exists,
   no signal will arrive from continuing to file trap registers, and
   extraction is cheaper now than after a pilot lands.
B. Also un-defer Phase D. Rejected: fork IS irreversible cost; the
   (a)-(c) gate is correct for Phase D.
C. Extract outside the monorepo. Rejected: splits history, complicates
   test collection, no functional benefit.

---

*End of ADR-0061.*
