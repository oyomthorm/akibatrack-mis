"""Group Edition permission string constants + permission decorator.

The strings here are the ones declared in ADR-0047 §Permissions. They
are the source of truth for what `_PHASE6_GROUP_PERMISSIONS` in rbac.py
grants.

`require_permission(perm)` decorates a route to abort(403) when the
current user lacks the permission. It is a thin wrapper around
`app.core.security.rbac.has_permission(user, perm)` — the codebase
has no decorator there, only the function, and this module owns the
decorator for group routes.
"""

from functools import wraps

from flask import abort
from flask_login import current_user

GROUP_READ = "group.read"

GROUP_CYCLE_MANAGE = "group.cycle.manage"
GROUP_CYCLE_START = "group.cycle.start"
GROUP_CYCLE_SHAREOUT = "group.cycle.shareout"

GROUP_MEETING_SCHEDULE = "group.meeting.schedule"
GROUP_MEETING_CONDUCT = "group.meeting.conduct"
GROUP_MEETING_CLOSE = "group.meeting.close"
GROUP_MEETING_MINUTES = "group.meeting.minutes"

GROUP_CASHBOX_MANAGE = "group.cashbox.manage"

GROUP_LOAN_APPROVE = "group.loan.approve"
GROUP_LOAN_DISBURSE = "group.loan.disburse"

GROUP_FINE_MANAGE = "group.fine.manage"
GROUP_FINE_WAIVE = "group.fine.waive"

GROUP_FUND_MANAGE = "group.fund.manage"

GROUP_POSITION_MANAGE = "group.position.manage"

GROUP_SHAREOUT_EXECUTE = "group.shareout.execute"


ALL = (
    GROUP_READ,
    GROUP_CYCLE_MANAGE,
    GROUP_CYCLE_START,
    GROUP_CYCLE_SHAREOUT,
    GROUP_MEETING_SCHEDULE,
    GROUP_MEETING_CONDUCT,
    GROUP_MEETING_CLOSE,
    GROUP_MEETING_MINUTES,
    GROUP_CASHBOX_MANAGE,
    GROUP_LOAN_APPROVE,
    GROUP_LOAN_DISBURSE,
    GROUP_FINE_MANAGE,
    GROUP_FINE_WAIVE,
    GROUP_FUND_MANAGE,
    GROUP_POSITION_MANAGE,
    GROUP_SHAREOUT_EXECUTE,
)


def require_permission(perm: str):
    """Abort 403 if the current user lacks `perm`.

    Precondition: `@login_required` runs first (outer decorator). If it
    does not, unauthenticated requests hit `abort(401)` — which Flask
    routes to `login_manager.unauthorized()`, so the effect is the same
    as `@login_required`'s redirect.
    """

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            from app.core.security.rbac import has_permission

            if not current_user.is_authenticated:
                abort(401)
            if not has_permission(current_user, perm):
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
