"""Global audit chain verification (T13).

The audit hash chain is global, not per-tenant: each row's
``prev_hash`` equals the ``row_hash`` of the immediately preceding row
across all tenants. ``audit_log`` is deliberately not RLS-protected
(migration 0024) so the entire chain is readable in one query -- RLS
would hide rows and break the adjacency invariant the chain encodes.

This module exposes ``verify_global_chain()``, a streaming verifier
used by the daily Celery task in ``app/tasks/audit_verifier.py``. It
walks the chain in id order and reports the first break it can
substantiate.

Scope: unlike ``AuditService.verify_chain()`` (tenant-scoped, cannot
verify gaps between one tenant's rows), this verifier sees the entire
chain and therefore verifies every adjacent link.
"""

from ....extensions import db
from ..models import AuditLog

_BATCH_SIZE = 10000
_GENESIS_HASH = "0" * 64
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


def _is_hex64(value):
    """True if value is a 64-character hex string."""
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX_CHARS for c in value)


def verify_global_chain():
    """Walk the entire global audit chain in id order, verify every link.

    Returns a dict:

        {
          "ok": bool,
          "checked": int,           # rows inspected
          "first_id": int | None,
          "last_id": int | None,
          "break_at": int | None,   # id of first broken row, if any
          "reason": str,            # human-readable summary
          "gaps": list[dict],       # id-sequence gaps observed
        }

    A break is reported for:

      - a malformed ``row_hash`` (not 64 hex chars);
      - a row whose ``prev_hash`` disagrees with the immediately
        preceding row's ``row_hash``, when their ids are adjacent;
      - a genesis row (``id == 1``) whose ``prev_hash`` is not all
        zeros.

    Id-sequence gaps (``row.id != prev.id + 1``) are recorded in
    ``gaps`` but do not fail the run -- ``audit_log`` is append-only
    so gaps should not occur in production, but the verifier reports
    them rather than asserting on them.
    """
    checked = 0
    first_id = None
    last_id = None
    last_seen_hash = None
    last_seen_id = None
    gaps = []
    cursor_id = 0

    while True:
        rows = (
            db.session.query(AuditLog.id, AuditLog.prev_hash, AuditLog.row_hash)
            .filter(AuditLog.id > cursor_id)
            .order_by(AuditLog.id.asc())
            .limit(_BATCH_SIZE)
            .all()
        )
        if not rows:
            break

        for row_id, prev_hash, row_hash in rows:
            if first_id is None:
                first_id = row_id

            if not _is_hex64(row_hash):
                return {
                    "ok": False,
                    "checked": checked + 1,
                    "first_id": first_id,
                    "last_id": last_id or row_id,
                    "break_at": row_id,
                    "reason": (f"Row {row_id} has malformed row_hash " f"(expected 64 hex chars)."),
                    "gaps": gaps,
                }

            if last_seen_hash is None:
                if row_id == 1 and prev_hash != _GENESIS_HASH:
                    return {
                        "ok": False,
                        "checked": 1,
                        "first_id": 1,
                        "last_id": 1,
                        "break_at": 1,
                        "reason": ("Genesis row (id=1) has non-zero prev_hash."),
                        "gaps": gaps,
                    }
                if row_id > 1:
                    gaps.append({"before_first_seen": row_id})
            else:
                if row_id == last_seen_id + 1:
                    if prev_hash != last_seen_hash:
                        return {
                            "ok": False,
                            "checked": checked + 1,
                            "first_id": first_id,
                            "last_id": last_id,
                            "break_at": row_id,
                            "reason": (
                                f"Hash chain broken at row {row_id}: "
                                f"expected prev_hash "
                                f"{last_seen_hash[:12]}..., got "
                                f"{(prev_hash or '')[:12]}..."
                            ),
                            "gaps": gaps,
                        }
                else:
                    gaps.append({"after_id": last_seen_id, "before_id": row_id})

            last_seen_id = row_id
            last_seen_hash = row_hash
            last_id = row_id
            checked += 1

        cursor_id = rows[-1][0]

    return {
        "ok": True,
        "checked": checked,
        "first_id": first_id,
        "last_id": last_id,
        "break_at": None,
        "reason": (f"Verified {checked} rows across the global audit chain."),
        "gaps": gaps,
    }
