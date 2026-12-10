"""Read-side queries for the regulatory index page (Part 1e skeleton)."""

from app.tenants.regulatory.models import Return, ReturnDefinition


def list_definitions(tenant_id):
    """Active system-level return definitions applicable to the current
    tenant's edition.

    Edition gating (ADR-0053 D8): a moneylender tenant sees only its
    own returns plus 'both'; a SACCO tenant sees sacco + both; group
    tenants currently see only 'both' (no group or vsla rows exist
    yet -- intentional per ADR-0053 D8's "group tenants currently see
    nothing"). Tenant-specific rows (tenant_id NOT NULL) remain
    unseeded; the filter is here so adding them later is a one-line
    change.

    See ADR-0053 R6 for the current_edition vs applies_to naming
    nuance ('group' vs 'vsla')."""
    from app.core.editions import current_edition

    ed = current_edition()
    return (
        ReturnDefinition.query.filter(
            ReturnDefinition.active.is_(True),
            ReturnDefinition.tenant_id.is_(None),
            ReturnDefinition.applies_to.in_((ed, "both")),
        )
        .order_by(ReturnDefinition.code, ReturnDefinition.version.desc())
        .all()
    )


def list_returns(tenant_id):
    """All Return rows for the tenant, newest first."""
    return (
        Return.query.filter_by(tenant_id=tenant_id)
        .order_by(Return.period_end.desc(), Return.definition_id)
        .all()
    )


# ---------------------------------------------------------------------------
# Deadline computation (Part 1e)
# ---------------------------------------------------------------------------


def compute_deadlines(tenant_id, *, horizon_days=30, lookback_days=180):
    """Return per-definition deadline rows for the current period cycle.

    Each row: dict with definition, period_end, due_date, days_until_due,
    filed_return (or None), status, is_overdue.

    Status values:
      - "filed":       a Return exists with status in (submitted, acknowledged)
      - "in_progress": a Return exists in any other status (draft, etc.)
      - "due":         no Return exists, due_date is in the future
      - "overdue":     no Return exists, due_date is in the past

    Filters:
      - Skip rows whose due_date is more than `horizon_days` in the future
        (too far out to be useful on the dashboard)
      - Skip rows whose period_end is more than `lookback_days` in the past
        (ancient unfiled periods are a data problem, not a dashboard item)

    Pure read. No writes.
    """
    from datetime import date, timedelta

    from app.tenants.regulatory.models import Return
    from app.tenants.regulatory.services.period_service import (
        most_recent_period_end,
    )

    today = date.today()
    definitions = list_definitions(tenant_id)
    rows = []
    for d in definitions:
        pe = most_recent_period_end(d.cadence, today)
        if (today - pe).days > lookback_days:
            continue
        due = pe + timedelta(days=d.filing_window_days)
        days_until = (due - today).days
        if days_until > horizon_days:
            continue
        existing = (
            Return.query.filter_by(
                tenant_id=tenant_id,
                definition_id=d.id,
                period_end=pe,
            )
            .order_by(Return.revision.desc())
            .first()
        )
        if existing is None:
            status = "overdue" if days_until < 0 else "due"
        elif existing.status in ("submitted", "acknowledged"):
            status = "filed"
        else:
            status = "in_progress"
        rows.append(
            {
                "definition": d,
                "period_end": pe,
                "due_date": due,
                "days_until_due": days_until,
                "filed_return": existing,
                "status": status,
                "is_overdue": status == "overdue",
            }
        )
    rows.sort(key=lambda r: (r["due_date"], r["definition"].code))
    return rows


def compute_admin_summary(*, horizon_days=30):
    """Cross-tenant deadline summary for the platform admin dashboard.

    Caller MUST have set the platform_admin contextvar before calling --
    the query iterates tenants and each tenant's deadlines need RLS
    bypass. Returns one row per active tenant, sorted by overdue count
    descending.
    """
    from app.platform.tenants.models import Tenant

    tenants = Tenant.query.filter_by(status="active").order_by(Tenant.slug).all()
    summary = []
    for t in tenants:
        deadlines = compute_deadlines(t.id, horizon_days=horizon_days)
        overdue = [d for d in deadlines if d["is_overdue"]]
        due = [d for d in deadlines if d["status"] == "due"]
        filed = [d for d in deadlines if d["status"] == "filed"]
        in_progress = [d for d in deadlines if d["status"] == "in_progress"]
        summary.append(
            {
                "tenant": t,
                "overdue_count": len(overdue),
                "due_count": len(due),
                "filed_count": len(filed),
                "in_progress_count": len(in_progress),
                "total_definitions": len(deadlines),
                "next_due_date": min(
                    (d["due_date"] for d in deadlines if d["status"] in ("due", "in_progress")),
                    default=None,
                ),
            }
        )
    summary.sort(key=lambda r: (-r["overdue_count"], r["tenant"].slug))
    return summary
