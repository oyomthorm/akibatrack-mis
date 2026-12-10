# ADR-0059: Editions Dispatcher Seam

- **Status:** Accepted (Phase B close, s84 - 2026-11-24)
- **Date:** 2026-11-24 (session close)
- **Deciders:** Architect
- **Related:**
  - ADR-0002 (multi-tenancy via RLS) - unchanged
  - ADR-0047 (Group Edition) - edition-specific sidebar moved to app/editions/sidebars/
  - ADR-0053 (Moneylender Edition) - D10 edition_in() guard stays; the data those guards read now lives at app/editions/
  - (planned) ADR-0060 (Phase C: sacco-mis-core pip package) - this ADR prepares the boundary

---

#

# Context

ADR-0053 D10 established: shared code uses edition_in(), never tenant.edition comparisons. Making edition conditionals grep-auditable was the win. What D10 did not tackle: where the per-edition defaults live.

At s79 close, per-edition data lived in 4 scattered sites:

- Feature flags: app/tenants/features/registry.py::FLAG_DEFAULTS_BY_EDITION
- Member labels: app/core/utils/member_labels.py::_DEFAULTS
- Sidebars: app/core/templates/components/sidebar_*.html + 4-branch include in layouts/base.html
- Reader: app/core/editions.py::current_edition / edition_in

Scattered edition data blocks Phase C. Extracting sacco-mis-core requires a directory you can point at and say "this stays with each fork"; scattered data makes that boundary hand-maintained, not directory-shaped.

#

# Decision

B.1 (s80): app/editions/__init__.py becomes the seam. get_flags(edition), get_label_defaults(edition), current_edition / edition_in re-exported. _ALIASES = hybrid to sacco folds hybrid into the dispatcher per Decision A1.

B.2 (s81): FLAG_DEFAULTS_BY_EDITION moves to app/editions/flags.py. registry.py re-exports via redundant alias (F401-clean). feature_service.py:233 switches to get_flags(edition).

B.3 (s82): member_labels._DEFAULTS moves to app/editions/labels.py. Four internal sites in member_labels.py delegate to get_label_defaults(). tenant_member_label(t) continues to read t.edition, not current_edition() - the semantics of target-tenant inspection demand it.

B.4 (s83): 4 sidebars move to app/editions/sidebars/. sidebar_hybrid.html deleted; hybrid branch includes sidebar_sacco.html directly. sidebar_vsla.html renamed sidebar_group.html to match edition_in(group). ChoiceLoader in app/__init__.py gains app/editions search root. Blueprints stay unconditional (recon confirmed no gating needed; B.5 skipped).

#

# Consequences

Wins:
- Phase C boundary is now app/editions/ vs the rest of app/. Directory-shaped, not file-listed.
- Phase D forks share sacco-mis-core, each carrying their own app/editions/. git filter-repo slices cleanly.
- Hybrid is one line in _ALIASES; no separate file, no drift.

Stays the same:
- Tenant.edition CHECK constraint still admits 4 editions.
- current_edition / edition_in stay in app/core/editions.py - they are context readers, not default holders. Moving them would invert the dependency direction.
- All existing callers work: registry.py re-exports for back-compat; member_labels.py keeps its public signatures.

Accepted costs:
- One level of indirection (get_flags(edition) is a function, not a dict lookup). Function is a one-liner; cost is measurable only in a profiler.
- app/editions/ is a package with no __main__, no blueprint. It is data + tiny dispatch. It should stay small; growth signals scope creep.

#

# Alternatives not chosen

- Everything in core/editions.py: mutual dependency risk invites a cycle; the boundary blur is worse than the two-file split.
- One file per edition: N-way file copies are a maintenance tax; a dict keyed by edition is grep-equivalent and compact.
- Defer to Phase C: Phase C correctness depends on the boundary existing today. Doing B first is cheaper than post-facto enumeration.

---

*End of ADR-0059.*
