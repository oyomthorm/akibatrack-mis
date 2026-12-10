"""Journal-adjustment permissions (Phase 5 Part 3, ADR-0043 §D11).

Three separate permissions implement the maker-checker split:

  JOURNAL_READ      anyone who reviews or audits GL activity
  JOURNAL_PREPARE   the preparer — can create and submit a draft
  JOURNAL_APPROVE   the approver — can post or reject a submission

Granted in `app/core/security/rbac.py::_PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS`.

Self-approval is refused at the service layer even if a single user
holds both `.prepare` and `.approve` — the maker-checker invariant is
enforced by `adjustment_service.approve()` on top of the RBAC check.
RBAC says "this role may approve"; the service says "this specific
user may approve THIS adjustment".
"""

JOURNAL_READ = "journal.adjustment.read"
JOURNAL_PREPARE = "journal.adjustment.prepare"
JOURNAL_APPROVE = "journal.adjustment.approve"
