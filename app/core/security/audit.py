"""
Automatic hash-chained audit log.

Every INSERT/UPDATE/DELETE on audited tables is captured with:
- actor (current_user if any), tenant, IP, UA, request_id
- before/after JSON (secrets scrubbed)
- prev_hash + row_hash for tamper evidence

The hash chain is GLOBAL, not per-tenant. Every audit row chains to
the previous audit row, regardless of which tenant produced it. This
is what makes the log tamper-evident — deleting or modifying any row
breaks the chain from that point forward.

Written synchronously on the same transaction so the log is consistent
with the change (no lost audit even if a later step fails).

--------------------------------------------------------------------------
Two-phase capture (IMPORTANT)
--------------------------------------------------------------------------
SQLAlchemy fires `before_flush` with `session.new`, `session.dirty`, and
`session.deleted` populated. Those collections are **emptied** once the
flush completes, so by the time `after_flush` runs, they are all empty.

We therefore use the standard two-phase pattern:

  1. `before_flush` — capture the objects and their before-state into
     `session.info[_AUDIT_PENDING]`. New objects do not yet have `id`
     values, which is fine: we don't need the id to build the audit
     row, we only need it for the `entity_id` column, which we read
     in phase 2.

  2. `after_flush` — the objects are persisted and now have `id`
     values. Build the `AuditLog` rows, add them to the session, and
     let SQLAlchemy flush them **in the same transaction** as the
     original change.

A recursion guard (`session.info[_AUDIT_SKIP]`) prevents the audit
rows themselves from being audited on the second flush.

--------------------------------------------------------------------------
RLS and the chain (IMPORTANT)
--------------------------------------------------------------------------
`audit_log` is NOT RLS-protected. Migration `0024_audit_log_no_rls`
dropped the policy, because the hash chain is global by design — every
row chains to the previous row regardless of tenant — and RLS is a
per-tenant boundary. The two were structurally at odds: any
cross-tenant read of the chain required bypassing the policy, and the
bypass leaked into every reader (the writer here, the verifier test,
any future compliance export).

Removing RLS makes the chain's global read a plain query. The
`tenant_id` column stays on every row; tenant-scoped views of the
audit log add an explicit `WHERE tenant_id = ?`. The authorisation
boundary for who may see the log is the `audit.read` permission,
enforced at the route.

--------------------------------------------------------------------------
Impersonation context (reserved key)
--------------------------------------------------------------------------
When a platform admin is impersonating a tenant, every audited write
during that session carries an extra key in the `new_value` JSON:

    "_impersonation": {
        "impersonated_by": <platform_admin user id>,
        "session_id": <impersonation_sessions.id>,
        "reason": "<str>",
    }

The key is not part of the hash (the hash covers the row's own fields),
so tampering with `new_value` in a later tooling pass would be
detectable via the separate `impersonation_sessions` audit row.
"""

import hashlib
import json

from flask import g, has_request_context, request
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session

from ..tenancy.context import get_tenant_id

AUDITED_TABLES = {
    # Governance catalogues (Phase 10.3a, ADR-0057). Config data; low
    # volume; chained per convention. GovernanceMember is
    # deliberately absent (D15): operational state, per egress_events
    # precedent. Semantic events deferred (debt at 10.3a close).
    "position_catalogue",
    "body_catalogue",
    # Platform
    "tenants",
    "tenant_configs",
    "tenant_signups",
    # Identity
    "users",
    "roles",
    "user_sessions",
    # Organisation
    "branches",
    # Members (Phase 2)
    "members",
    "next_of_kin",
    "beneficiaries",
    "member_documents",
    "member_dsr_requests",
    "member_pii_escrow",
    # Plans & billing
    "invoices",
    "invoice_lines",
    "payments",
    # Platform admin
    "impersonation_sessions",
    # Accounting
    "gl_accounts",
    "bank_accounts",
    "journal_entries",
    "journal_lines",
    # Bank reconciliation (Phase 5 Part 2)
    "bank_statement_imports",
    "bank_statement_lines",
    "bank_reconciliations",
    # Manual journal adjustments (Phase 5 Part 3)
    "journal_adjustments",
    # Accounting periods (Phase 5 Part 4)
    "accounting_periods",
    # Group lifecycle (Phase 6). Corrected in s99 [104]: prior entries
    # were misspelled as groups_* which silently no-oped the session
    # listeners (audit.py:415/420/436); writes to the real tables went
    # un-audited. Operational group tables (attendance, entries, fines,
    # loans, payouts, fund transactions) are intentionally un-audited
    # -- high-volume per governance_members (ADR-0057 D15) precedent.
    "group_cycles",
    "group_meetings",
    "group_shareout_runs",
    # Savings (Phase 3)
    "savings_products",
    "savings_product_rates",
    "savings_accounts",
    "savings_transactions",
    # Shares (Phase 3)
    "share_products",
    "share_accounts",
    "share_transactions",
    # Cash (Phase 3)
    "cash_sessions",
    "cash_movements",
    # Dividends (Phase 3)
    "dividend_declarations",
    "dividend_allocations",
    # Loans (Phase 4)
    "loan_products",
    "loan_product_rates",
    "loan_product_fees",
    "loan_applications",
    "loan_guarantors",
    "loan_schedule",
    "loan_transactions",
    "loan_provisions",
    # Phase 10.1 -- shared loans-module collateral register (ADR-0053 D7)
    "loan_collaterals",
    # Anomaly detection (Phase 9.2a, ADR-0052)
    "anomaly_alerts",
    "anomaly_alert_events",
}

# Columns that must never appear in an audit snapshot. Any value here
# is replaced with "***" in `_serialize`.
#
# password_hash and totp_secret  — credentials.
# nin_enc, nin_hash              — NIN is sensitive PII (ADR-0006);
#                                  the hash is a keyed digest but is
#                                  still treated as PII for safety.
# phone_enc, phone_hash          — same reasoning.
SKIP_FIELDS = {
    "password_hash",
    "totp_secret",
    "nin_enc",
    "nin_hash",
    "phone_enc",
    "phone_hash",
}

# Keys used in `session.info` for the two-phase capture.
_AUDIT_PENDING = "_audit_pending"
_AUDIT_LAST_HASH = "_audit_last_hash"
_AUDIT_SKIP = "_audit_skip"


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


def _serialize(obj):
    if obj is None:
        return None
    insp = inspect(obj)
    out = {}
    for col in insp.mapper.column_attrs:
        key = col.key
        if key in SKIP_FIELDS:
            out[key] = "***"
            continue
        try:
            v = getattr(obj, key)
            if hasattr(v, "isoformat"):
                out[key] = v.isoformat()
            elif isinstance(v, bytes | bytearray):
                out[key] = "<binary>"
            else:
                out[key] = v if isinstance(v, int | float | bool | type(None)) else str(v)
        except Exception:
            out[key] = "<unserializable>"
    return out


def _serialize_attr(obj, key):
    """Serialize a single attribute. Used for the 'before' snapshot."""
    try:
        v = getattr(obj, key)
        if hasattr(v, "isoformat"):
            return v.isoformat()
        if isinstance(v, bytes | bytearray):
            return "<binary>"
        if isinstance(v, int | float | bool | type(None)):
            return v
        return str(v)
    except Exception:
        return "<unserializable>"


def _current_user_id():
    try:
        from flask_login import current_user

        if current_user and current_user.is_authenticated:
            return current_user.id
    except Exception:
        pass
    return None


def _impersonation_context() -> dict:
    """Return the impersonation context for the current write, if any.

    When a platform admin is impersonating a tenant, every audited
    write during that session is annotated with the impersonation
    fields. When not impersonating, this returns ``{}`` and no
    annotation is added.

    Never raises. Any failure to read the impersonation state returns
    ``{}`` — the audit row is still written, just without the context.
    """
    try:
        from ...platform.admin.services.impersonation_service import (
            ImpersonationService,
        )

        row = ImpersonationService.current()
    except Exception:
        return {}
    if row is None:
        return {}
    return {
        "_impersonation": {
            "impersonated_by": row.platform_admin_id,
            "session_id": row.id,
            "reason": row.reason,
        }
    }


# ---------------------------------------------------------------------------
# Hash chain
# ---------------------------------------------------------------------------


def _last_row_hash(session) -> str:
    """Return the row_hash of the most recent committed audit entry.

    The audit log is not RLS-protected (migration 0024), so the read
    is a plain query. The in-session cache is checked first because
    rows flushed but not yet committed are visible only through it.
    """
    cached = session.info.get(_AUDIT_LAST_HASH)
    if cached is not None:
        return cached

    row = session.execute(text("SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1")).first()
    return row[0] if row else ("0" * 64)


def _count_audit_rows(conninfo):
    import psycopg

    with psycopg.connect(conninfo, autocommit=True) as c:
        with c.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM audit_log")
            return cur.fetchone()[0]


def _hash(prev_hash: str, payload: dict) -> str:
    h = hashlib.sha256()
    h.update((prev_hash or "").encode())
    h.update(json.dumps(payload, sort_keys=True, default=str).encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Manual audit write (semantic events)
# ---------------------------------------------------------------------------


def emit_audit_event(
    *,
    action: str,
    entity: str,
    entity_id: int | None,
    new_value: dict | None = None,
    old_value: dict | None = None,
    tenant_id: int | None = None,
    actor_user_id: int | None = None,
) -> None:
    """Write one AuditLog row directly, preserving hash-chain continuity.

    For semantic events that don't correspond to a table write -- e.g.
    ``sod.mode_changed`` (state lives in a JSON dict), ``sod.critical_path_approved``
    (an action, not a row mutation). The automatic after_flush listener
    covers table-level mutations; this covers everything else.

    The hash payload mirrors the listener's shape: ``{action, entity,
    entity_id, before, after}``. Consecutive manual writes chain
    correctly because we update the in-session ``_AUDIT_LAST_HASH``
    cache to our own row_hash before returning.

    Does NOT commit -- the row flushes with whatever the caller commits
    next. AuditLog is not in ``AUDITED_TABLES`` (migration 0024), so no
    recursion guard is required: the automatic listener will ignore
    the row we just added.

    Idempotency is the caller's responsibility -- each call emits one
    row.
    """
    from flask import g, has_request_context, request

    from ...extensions import db
    from ...tenants.audit.models import AuditLog

    session = db.session

    prev_hash = _last_row_hash(session)

    after_payload: dict = dict(new_value) if new_value else {}
    imp_ctx = _impersonation_context()
    if imp_ctx:
        after_payload.update(imp_ctx)

    hash_payload = {
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "before": old_value,
        "after": after_payload,
    }
    row_hash = _hash(prev_hash, hash_payload)

    resolved_tenant_id = tenant_id
    if resolved_tenant_id is None:
        try:
            resolved_tenant_id = get_tenant_id()
        except Exception:
            resolved_tenant_id = None

    entry = AuditLog(
        tenant_id=resolved_tenant_id,
        user_id=(actor_user_id if actor_user_id is not None else _current_user_id()),
        action=action,
        entity=entity,
        entity_id=entity_id,
        old_value=(json.dumps(old_value, sort_keys=True, default=str) if old_value else None),
        new_value=json.dumps(after_payload, sort_keys=True, default=str),
        ip_address=(request.remote_addr if has_request_context() else None),
        user_agent=(request.headers.get("User-Agent", "")[:250] if has_request_context() else None),
        request_id=(getattr(g, "request_id", None) if has_request_context() else None),
        prev_hash=prev_hash,
        row_hash=row_hash,
    )
    session.add(entry)
    session.flush()

    # Cache so the NEXT row (manual or automatic) chains to ours.
    session.info[_AUDIT_LAST_HASH] = row_hash


# ---------------------------------------------------------------------------
# Phase 1: capture in before_flush
# ---------------------------------------------------------------------------


@event.listens_for(Session, "before_flush", propagate=True)
def _audit_before_flush(session, flush_context, instances):
    """
    Capture the objects that are about to be flushed.

    For each object we store `(action, obj, before_dict)`. `before_dict`
    is the serialized prior state for updates/deletes (the field values
    that changed), or None for inserts.

    Nothing is written here. New objects don't have `id` values yet.
    """
    if session.info.get(_AUDIT_SKIP):
        return

    pending = []

    # Inserts
    for obj in session.new:
        if getattr(obj, "__tablename__", None) in AUDITED_TABLES:
            pending.append(("insert", obj, None))

    # Updates — capture the old values of changed attributes.
    for obj in session.dirty:
        if getattr(obj, "__tablename__", None) not in AUDITED_TABLES:
            continue
        insp = inspect(obj)
        if not insp.modified:
            continue
        before = {}
        for attr in insp.mapper.column_attrs:
            history = insp.attrs[attr.key].history
            if history.has_changes() and history.deleted:
                before[attr.key] = _serialize_attr(obj, attr.key)
        # Only store the update if at least one column actually changed.
        if before:
            pending.append(("update", obj, before))

    # Deletes
    for obj in session.deleted:
        if getattr(obj, "__tablename__", None) in AUDITED_TABLES:
            pending.append(("delete", obj, _serialize(obj)))

    session.info[_AUDIT_PENDING] = pending


# ---------------------------------------------------------------------------
# Cross-tenant write attempt detection (ADR-0052 D8, T10 write-side)
#
# A write with an EXPLICIT tenant_id that disagrees with the contextvar is
# a security signal: either a buggy Celery task forgot to set the right
# tenant, or an attacker is trying to cross the tenant boundary. RLS will
# block the write and roll back the transaction. But we want the alert to
# survive the rollback -- otherwise the attempted attack erases its own
# trail. Dispatch on BOTH after_flush (success) and after_rollback (block).
# ---------------------------------------------------------------------------

_TENANT_MISMATCH_KEY = "_audit_tenant_mismatch"


@event.listens_for(Session, "before_flush", propagate=True)
def _collect_tenant_mismatches(session, flush_context, instances):
    """Collect (not dispatch) writes whose explicit tenant_id != contextvar."""
    try:
        from ..models.base import TenantMixin
        from ..tenancy.context import get_tenant_id
    except Exception:
        return
    ctx_tid = get_tenant_id()
    if ctx_tid is None:
        return
    payloads = []
    for obj in list(session.new):
        if not isinstance(obj, TenantMixin):
            continue
        # Only consider objects whose tenant_id was EXPLICITLY set.
        if "tenant_id" not in obj.__dict__:
            continue
        explicit = obj.__dict__["tenant_id"]
        if explicit is None or explicit == ctx_tid:
            continue
        payloads.append(
            {
                "expected_tenant_id": ctx_tid,
                "actual_tenant_id": explicit,
                "table": getattr(obj, "__tablename__", None),
            }
        )
    if payloads:
        session.info[_TENANT_MISMATCH_KEY] = payloads


def _dispatch_tenant_mismatches(session):
    """Dispatch pending mismatch alerts on a fresh session (idempotent)."""
    payloads = session.info.pop(_TENANT_MISMATCH_KEY, None)
    if not payloads:
        return
    try:
        from sqlalchemy.orm import Session as SASession

        from ...extensions import db as _db
        from ..anomaly import AnomalyEngine
    except Exception:
        return
    try:
        fresh = SASession(bind=_db.engine)
    except Exception:
        return
    try:
        for payload in payloads:
            try:
                AnomalyEngine.on_event(
                    "system.celery_tenant_mismatch",
                    payload,
                    session=fresh,
                )
            except Exception:
                fresh.rollback()
    finally:
        fresh.close()


@event.listens_for(Session, "after_flush", propagate=True)
def _dispatch_tenant_mismatches_after_flush(session, flush_context):
    _dispatch_tenant_mismatches(session)


@event.listens_for(Session, "after_rollback", propagate=True)
def _dispatch_tenant_mismatches_after_rollback(session):
    _dispatch_tenant_mismatches(session)


# ---------------------------------------------------------------------------
# Phase 2: write in after_flush
# ---------------------------------------------------------------------------


@event.listens_for(Session, "after_flush", propagate=True)
def _audit_after_flush(session, flush_context):
    """
    Write the audit rows for everything captured in before_flush.

    At this point the objects are persisted and have `id` values. We
    build `AuditLog` rows, add them to the session, and set the
    recursion guard so the audit writes themselves are not audited.

    The rows are flushed in the same transaction as the change.
    """
    if session.info.get(_AUDIT_SKIP):
        return

    pending = session.info.pop(_AUDIT_PENDING, None)
    if not pending:
        return

    from ...tenants.audit.models import AuditLog

    # Set the recursion guard. The audit rows we add below will trigger
    # another flush; the guard makes before_flush/after_flush skip that
    # one.
    session.info[_AUDIT_SKIP] = True
    try:
        # Read the impersonation context once for this flush — every
        # audit row produced by this flush shares the same context.
        imp_ctx = _impersonation_context()

        for action, obj, before in pending:
            after = _serialize(obj)

            # Build the new_value payload. Impersonation context, if
            # any, is added under the reserved `_impersonation` key.
            after_payload: dict = dict(after) if after else {}
            if imp_ctx:
                after_payload.update(imp_ctx)

            # The hash covers the row's actual content, NOT the
            # impersonation context. The context is auditable via the
            # `impersonation_sessions` row (also audited).
            hash_payload = {
                "action": action,
                "entity": obj.__tablename__,
                "entity_id": getattr(obj, "id", None),
                "before": before,
                "after": after,
            }
            prev = _last_row_hash(session)
            row_hash = _hash(prev, hash_payload)

            # Advance the cached head **before** adding the row, so the
            # next iteration chains to this one.
            session.info[_AUDIT_LAST_HASH] = row_hash

            entry = AuditLog(
                tenant_id=getattr(obj, "tenant_id", None) or get_tenant_id(),
                user_id=_current_user_id(),
                action=action,
                entity=obj.__tablename__,
                entity_id=getattr(obj, "id", None),
                old_value=json.dumps(before) if before else None,
                new_value=json.dumps(after_payload),
                ip_address=(request.remote_addr if has_request_context() else None),
                user_agent=(
                    request.headers.get("User-Agent", "")[:250] if has_request_context() else None
                ),
                request_id=(getattr(g, "request_id", None) if has_request_context() else None),
                prev_hash=prev,
                row_hash=row_hash,
            )
            session.add(entry)
    finally:
        # Drop the guard. The next *real* flush is audited again.
        session.info.pop(_AUDIT_SKIP, None)


# ---------------------------------------------------------------------------
# Cache invalidation
# ---------------------------------------------------------------------------


@event.listens_for(Session, "after_rollback", propagate=True)
def _audit_clear_cache_on_rollback(session):
    """Drop the cached chain head after a rollback.

    ``_AUDIT_LAST_HASH`` is stored on ``session.info``, which survives
    ``rollback()``. Without this listener, a transaction that flushes
    an audit row and then rolls back leaves the cache pointing at a
    row that no longer exists. The next commit reads that stale hash
    and writes a row whose ``prev_hash`` refers to a ghost — breaking
    the chain from that point forward.

    Clearing on rollback forces the next write to query the DB for the
    true last committed row.
    """
    session.info.pop(_AUDIT_LAST_HASH, None)


@event.listens_for(Session, "after_soft_rollback", propagate=True)
def _audit_clear_cache_on_soft_rollback(session, previous_transaction):
    """Same as the hard rollback listener, for savepoint rollbacks.

    ``after_rollback`` fires only when the outer transaction rolls
    back. A savepoint rollback (``with db.session.begin_nested():``
    that fails) discards its work but leaves the outer transaction
    intact — and leaves ``_AUDIT_LAST_HASH`` pointing at a row that
    no longer exists. This listener clears the cache for that case.
    """
    session.info.pop(_AUDIT_LAST_HASH, None)
