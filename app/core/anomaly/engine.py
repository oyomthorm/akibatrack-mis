"""Anomaly engine -- dispatch and dedupe (ADR-0052 D3, D5, H).

Two entry points:
  - queue_anomaly_event() -- called from domain code (GL post, login
    handler, DSR route). Events queue on the session; they are
    dispatched only after the transaction commits (H). A rollback
    discards the queue -- no phantom alerts.
  - AnomalyEngine.batch_scan() -- called by the nightly Celery task.
    Evaluates batch-trigger rules against the current tenant context.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import event
from sqlalchemy.orm import Session

from ...core.tenancy.context import get_tenant_id
from .registry import iter_rules
from .types import AlertContext

logger = logging.getLogger(__name__)

_EVENTS_KEY = "_anomaly_events"

# ADR-0052 R12: every event_type dispatches to EXACTLY ONE rule.
# Prior implementation iterated every event-trigger rule for every
# event, causing cross-firing (e.g. data.dsr_burst querying during a
# login POST). The map is the dispatch contract.
_EVENT_TO_RULE = {
    "access.login_failed": "access.login_failure_burst",
    "data.dsr_erasure": "data.dsr_burst",
    "data.escrow_read": "data.dsr_escrow_read_burst",
    "system.celery_tenant_mismatch": "system.celery_tenant_mismatch",
    "system.audit_chain_break": "system.audit_chain_break",
}


def queue_anomaly_event(event_type: str, payload: dict, session=None) -> None:
    """Queue an event for post-commit evaluation (D3, H)."""
    from ...extensions import db as _db

    sess = session or _db.session
    sess.info.setdefault(_EVENTS_KEY, []).append((event_type, payload))


@event.listens_for(Session, "after_commit")
def _post_commit_scan(session) -> None:
    """Drain the anomaly event queue and dispatch each event.

    Fires after every commit, but returns early unless events were
    queued on this session. Writes performed by the dispatched rules
    are committed in a fresh transaction; the resulting second
    commit re-fires this hook, but the queue is already popped so it
    returns early (no recursion).
    """
    events = session.info.pop(_EVENTS_KEY, None)
    if not events:
        return
    # A fresh session is required here. During after_commit, the
    # originating session is in SQLAlchemy's intermediate "committed"
    # state and cannot emit SQL until its next begin(). Any write from
    # this hook to the scoped session raises:
    #   InvalidRequestError: This session is in 'committed' state.
    # Open a sibling session on the same bind; the RLS listener
    # (before_cursor_execute) applies to it identically.
    from sqlalchemy.orm import Session as SASession

    from ...extensions import db as _db

    bind = _db.engine
    fresh = SASession(bind=bind)
    try:
        for event_type, payload in events:
            try:
                AnomalyEngine.on_event(event_type, payload, session=fresh)
            except Exception:
                fresh.rollback()
                logger.exception("anomaly: dispatch failed for event_type=%s", event_type)
    finally:
        fresh.close()


@event.listens_for(Session, "after_rollback")
def _discard_anomaly_queue_on_rollback(session) -> None:
    """Discard queued anomaly events on rollback (ADR-0052 H).

    A transaction that rolled back must not produce phantom alerts.
    Without this, the next unrelated commit would drain a queue left
    over from a rolled-back request.
    """
    session.info.pop(_EVENTS_KEY, None)


class AnomalyEngine:
    @classmethod
    def on_event(cls, event_type: str, payload: dict, session=None) -> None:
        """Dispatch the ONE rule bound to this event_type (ADR-0052 R12).

        The prior implementation iterated all event rules for every
        event, so a login POST also ran data.dsr_burst (which queried
        the bad-state session and threw). The dispatch contract is:
        one event_type -> one rule_id via _EVENT_TO_RULE.

        ``session`` is required for the after_commit dispatch path (a
        fresh session, since the originating one cannot emit SQL).
        Tests and direct callers pass ``None`` and use the scoped
        session.
        """
        from ...extensions import db as _db
        from ...tenants.anomalies.models import (
            AnomalyAlert,
            AnomalyAlertEvent,
        )
        from .registry import get_rule

        rule_id = _EVENT_TO_RULE.get(event_type)
        if rule_id is None:
            logger.warning("anomaly: no rule mapped for event_type=%s", event_type)
            return

        rule = get_rule(rule_id)
        sess = session if session is not None else _db.session
        ctx = AlertContext(tenant_id=get_tenant_id(), payload=payload, session=sess)
        try:
            draft = rule.fn(ctx)
        except Exception:
            logger.exception("anomaly: rule %s raised", rule_id)
            return
        if draft is None:
            return
        _upsert_alert(sess, draft, AnomalyAlert, AnomalyAlertEvent)
        sess.commit()

    @classmethod
    def batch_scan(cls, category: str | None = None, session=None) -> None:
        """Evaluate every batch-trigger rule against the current tenant.

        See ``on_event`` for the ``session`` semantics.
        """
        from ...extensions import db as _db
        from ...tenants.anomalies.models import (
            AnomalyAlert,
            AnomalyAlertEvent,
        )

        sess = session if session is not None else _db.session
        ctx = AlertContext(tenant_id=get_tenant_id(), payload={})
        for rule in iter_rules(trigger="batch", category=category):
            try:
                draft = rule.fn(ctx)
            except Exception:
                logger.exception("anomaly: rule %s raised", rule.id)
                continue
            if draft is None:
                continue
            _upsert_alert(sess, draft, AnomalyAlert, AnomalyAlertEvent)
        sess.commit()


def _upsert_alert(session, draft, Alert, AlertEvent):
    """Insert a new alert or bump the existing one for the same dedupe key.

    Tenant-scope dedup per D5: find the existing 'new' alert with the
    same (tenant_id, dedupe_key). If found, bump occurrence_count and
    last_seen_at; update detail to the latest firing (the original
    firing's detail would be less useful than the most recent). If
    not found, insert a new alert plus a 'created' event.

    Platform-scope alerts (tenant_id IS NULL) do not dedupe (R4) --
    the lookup is skipped.
    """
    if draft.tenant_id is not None:
        existing = (
            session.query(Alert)
            .filter_by(
                tenant_id=draft.tenant_id,
                dedupe_key=draft.dedupe_key,
                state="new",
            )
            .first()
        )
        if existing is not None:
            existing.occurrence_count += 1
            existing.last_seen_at = datetime.now(UTC)
            existing.detail = draft.detail
            session.add(existing)
            return existing

    now = datetime.now(UTC)
    alert = Alert(
        tenant_id=draft.tenant_id,
        rule_id=draft.rule_id,
        category=draft.category,
        severity=draft.severity,
        triggered_at=now,
        dedupe_key=draft.dedupe_key,
        occurrence_count=1,
        first_seen_at=now,
        last_seen_at=now,
        state="new",
        summary=draft.summary,
        detail=draft.detail,
        entity_type=draft.entity_type,
        entity_id=draft.entity_id,
    )
    session.add(alert)
    session.flush()

    session.add(
        AlertEvent(
            tenant_id=draft.tenant_id,
            alert_id=alert.id,
            event_kind="created",
            actor_user_id=None,
            event_at=now,
        )
    )
    return alert
