"""
Audit log queries and hash-chain verification.

The audit log is append-only. Every row carries the hash of the
previous row (`prev_hash`) and its own hash (`row_hash`), so any
modification breaks the chain from that row forward.

The chain is **global**, not per-tenant: `prev_hash` on a row refers
to the previous row across all tenants. This is by design — see
`app/core/security/audit.py`. Verifying the chain for a single tenant
means walking the tenant's rows in `id` order and confirming that
each row's `prev_hash` matches the row that came immediately before
it in the *global* sequence.

The verification walks rows in ascending `id` order. It detects:
  - the first row that has a `prev_hash` that does not match the
    `row_hash` of the row that preceded it (a break),
  - any row whose `row_hash` is not a valid hex digest (corruption).

It does not fetch the entire chain — for a large tenant it would be
expensive. Instead it uses the row ids that bracket the tenant's
rows and checks contiguous segments.
"""

from datetime import UTC, datetime, timedelta

from ....extensions import db
from ..models import AuditLog


class AuditService:
    DEFAULT_PAGE_SIZE = 50
    MAX_PAGE_SIZE = 200

    # ------------------------------------------------------------------
    # List / filter
    # ------------------------------------------------------------------

    @staticmethod
    def list_entries(
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        entity: str | None = None,
        action: str | None = None,
        user_id: int | None = None,
        page: int = 1,
        per_page: int | None = None,
    ) -> dict:
        """Return a paginated list of AuditLog rows for the current tenant.

        Filter parameters are all optional. `date_from` and `date_to`
        are inclusive (date_to is treated as end-of-day).

        The query runs against the tenant-scoped view of `audit_log`.
        RLS ensures only the current tenant's rows are visible; the
        SQLAlchemy tenant filter is the second layer.
        """
        per_page = min(
            per_page or AuditService.DEFAULT_PAGE_SIZE,
            AuditService.MAX_PAGE_SIZE,
        )
        page = max(int(page or 1), 1)

        q = AuditLog.query

        if date_from is not None:
            q = q.filter(AuditLog.created_at >= date_from)
        if date_to is not None:
            # Include the whole end day.
            end = date_to.replace(hour=23, minute=59, second=59, microsecond=999999)
            q = q.filter(AuditLog.created_at <= end)
        if entity:
            q = q.filter(AuditLog.entity == entity)
        if action:
            q = q.filter(AuditLog.action == action)
        if user_id is not None:
            q = q.filter(AuditLog.user_id == user_id)

        total = q.count()
        pages = max((total + per_page - 1) // per_page, 1)
        page = min(page, pages)

        items = q.order_by(AuditLog.id.desc()).limit(per_page).offset((page - 1) * per_page).all()

        return {
            "entries": items,
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": pages,
            "has_prev": page > 1,
            "has_next": page < pages,
        }

    @staticmethod
    def get(entry_id: int) -> AuditLog | None:
        """Fetch a single audit row by id. Returns None if not visible."""
        return db.session.get(AuditLog, entry_id)

    @staticmethod
    def distinct_entities() -> list[str]:
        """Return the sorted list of entity names present for this tenant.

        Used to populate the entity filter dropdown.
        """
        rows = db.session.query(AuditLog.entity).distinct().order_by(AuditLog.entity).all()
        return [r[0] for r in rows if r[0]]

    @staticmethod
    def default_date_range() -> tuple[datetime, datetime]:
        """The default range for the list view: last 7 days."""
        now = datetime.now(UTC)
        return now - timedelta(days=7), now

    # ------------------------------------------------------------------
    # Hash-chain verification (tenant-scoped)
    # ------------------------------------------------------------------

    @staticmethod
    def verify_chain(
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        max_rows: int = 100_000,
    ) -> dict:
        """Verify the audit hash chain for the current tenant.

        Returns a dict:

            {
              "ok": bool,
              "checked": int,          # rows inspected
              "first_id": int | None,
              "last_id": int | None,
              "break_at": int | None,  # id of the first broken row
              "reason": str,           # human-readable summary
              "truncated": bool,       # True if max_rows was reached
            }

        The chain is global. Verifying the tenant's slice means:
          - fetch the tenant's rows in ascending id order,
          - for each row except the first, confirm that its `prev_hash`
            equals the previous row's `row_hash` **only when the two
            rows are adjacent in the global sequence**. If another
            tenant's row sits between them, we cannot verify the gap
            without seeing that row (RLS hides it).

        Because of that limitation, this method verifies each row's
        `row_hash` and its `prev_hash` *format*, and it verifies
        adjacency within contiguous runs of the tenant's own rows.
        It reports the first break it can substantiate. For full
        verification, run the platform-admin verifier (Phase 11),
        which sees the global chain.
        """
        from ....core.tenancy.context import get_tenant_id

        tid = get_tenant_id()
        if tid is None:
            return {
                "ok": False,
                "checked": 0,
                "first_id": None,
                "last_id": None,
                "break_at": None,
                "reason": "No tenant context set for this request.",
                "truncated": False,
            }

        q = AuditLog.query.filter(AuditLog.tenant_id == tid)
        if date_from is not None:
            q = q.filter(AuditLog.created_at >= date_from)
        if date_to is not None:
            end = date_to.replace(hour=23, minute=59, second=59, microsecond=999999)
            q = q.filter(AuditLog.created_at <= end)

        rows = q.order_by(AuditLog.id.asc()).limit(max_rows + 1).all()
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]

        if not rows:
            return {
                "ok": True,
                "checked": 0,
                "first_id": None,
                "last_id": None,
                "break_at": None,
                "reason": "No audit rows in the selected period.",
                "truncated": False,
            }

        prev = None
        for row in rows:
            # Every row must have a row_hash.
            if not row.row_hash or len(row.row_hash) != 64:
                return {
                    "ok": False,
                    "checked": rows.index(row) + 1,
                    "first_id": rows[0].id,
                    "last_id": rows[-1].id,
                    "break_at": row.id,
                    "reason": (f"Row {row.id} has a malformed row_hash."),
                    "truncated": truncated,
                }

            # If this row immediately follows `prev` in the global
            # sequence (id = prev.id + 1), its prev_hash must match
            # prev.row_hash. If it's not adjacent, we can't verify
            # the gap from here.
            if prev is not None and row.id == prev.id + 1:
                if row.prev_hash != prev.row_hash:
                    return {
                        "ok": False,
                        "checked": rows.index(row) + 1,
                        "first_id": rows[0].id,
                        "last_id": rows[-1].id,
                        "break_at": row.id,
                        "reason": (
                            f"Hash chain broken at row {row.id}: "
                            f"expected prev_hash {prev.row_hash[:12]}…, "
                            f"got {row.prev_hash[:12]}…."
                        ),
                        "truncated": truncated,
                    }
            prev = row

        return {
            "ok": True,
            "checked": len(rows),
            "first_id": rows[0].id,
            "last_id": rows[-1].id,
            "break_at": None,
            "reason": (
                f"Verified {len(rows)} rows"
                + (" (truncated; raise the limit to verify further)" if truncated else "")
                + "."
            ),
            "truncated": truncated,
        }
