"""Notification permission constants (Phase 7.4c).

Two permissions cover the three admin UI pages:

  - notification.view_log: delivery log viewer + usage dashboard
    (both read-only). Granted to tenant_admin, manager, group_chair,
    group_secretary, group_treasurer.
  - notification.manage_opt_in: per-member preferences editor.
    Granted to tenant_admin, manager, group_chair (officers who can
    change a member's notification state on their behalf).

Critical events (loan_approved, fine_applied, shareout_computed) are
non-opt-outable per ADR-0049 Decision 1; only meeting_reminder is
user-editable through the preferences page.
"""

NOTIFICATION_VIEW_LOG = "notification.view_log"
NOTIFICATION_MANAGE_OPT_IN = "notification.manage_opt_in"

ALL = (
    NOTIFICATION_VIEW_LOG,
    NOTIFICATION_MANAGE_OPT_IN,
)
