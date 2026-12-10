"""
Audit viewer routes.

    GET /audit/             — paginated, filterable list
    GET /audit/<id>         — detail with before/after diff
    GET /audit/verify       — hash-chain verification for a period

The list and detail routes are read-only. There are no write routes.
"""

from datetime import datetime

from flask import abort, render_template, request
from flask_login import login_required

from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import AuditFilterForm
from .permissions import AUDIT_READ, AUDIT_VERIFY
from .services.audit_service import AuditService

# ===========================================================================
# Helpers
# ===========================================================================


def _parse_date(value: str | None) -> datetime | None:
    """Parse `YYYY-MM-DD` into a datetime, or return None."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d")
    except (ValueError, AttributeError):
        return None


# ===========================================================================
# List
# ===========================================================================


@bp.route("/")
@login_required
@require_permission(AUDIT_READ)
def index():
    """Paginated list of audit entries for the current tenant."""
    default_from, default_to = AuditService.default_date_range()

    date_from = _parse_date(request.args.get("date_from")) or default_from
    date_to = _parse_date(request.args.get("date_to")) or default_to
    entity = (request.args.get("entity") or "").strip() or None
    action = (request.args.get("action") or "").strip() or None

    user_id_raw = (request.args.get("user_id") or "").strip()
    user_id = int(user_id_raw) if user_id_raw.isdigit() else None

    page = int(request.args.get("page", 1) or 1)
    per_page = int(request.args.get("per_page", 50) or 50)

    result = AuditService.list_entries(
        date_from=date_from,
        date_to=date_to,
        entity=entity,
        action=action,
        user_id=user_id,
        page=page,
        per_page=per_page,
    )

    # Populate the entity dropdown.
    form = AuditFilterForm()
    form.entity.choices = [("", "Any")] + [(e, e) for e in AuditService.distinct_entities()]
    form.entity.data = entity or ""

    return render_template(
        "audit/list.html",
        result=result,
        form=form,
        date_from=date_from,
        date_to=date_to,
        entity=entity,
        action=action,
        user_id=user_id,
    )


# ===========================================================================
# Detail
# ===========================================================================


@bp.route("/<int:entry_id>")
@login_required
@require_permission(AUDIT_READ)
def detail(entry_id: int):
    """Full detail for a single audit row, with before/after diff."""
    row = AuditService.get(entry_id)
    if row is None:
        abort(404)

    return render_template(
        "audit/detail.html",
        row=row,
    )


# ===========================================================================
# Verify
# ===========================================================================


@bp.route("/verify")
@login_required
@require_permission(AUDIT_VERIFY)
def verify():
    """Verify the audit hash chain for a date range.

    Defaults to the last 30 days if no range is provided.
    """
    from datetime import timedelta

    from ...core.utils.dates import utcnow

    default_to = utcnow()
    default_from = default_to - timedelta(days=30)

    date_from = _parse_date(request.args.get("date_from")) or default_from
    date_to = _parse_date(request.args.get("date_to")) or default_to

    result = AuditService.verify_chain(
        date_from=date_from,
        date_to=date_to,
    )

    return render_template(
        "audit/verify.html",
        result=result,
        date_from=date_from,
        date_to=date_to,
    )
