"""Dataclasses for the anomaly rule system (ADR-0052 D2)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AlertDraft:
    """A rule's output when it decides an alert is warranted."""

    rule_id: str
    tenant_id: int | None
    category: str
    severity: str
    summary: str
    detail: dict
    dedupe_key: str
    entity_type: str | None = None
    entity_id: int | None = None


@dataclass(frozen=True)
class AlertContext:
    """Input passed to every rule invocation.

    ``session`` is the SQLAlchemy Session the rule must use for any
    queries. ``None`` in tests / batch dispatch (falls back to the
    scoped ``db.session``). Populated with a fresh sibling Session in
    the after_commit dispatch path — see engine.on_event and [59].
    """

    tenant_id: int | None
    payload: dict
    session: Any = None


@dataclass(frozen=True)
class Rule:
    """Registered rule metadata + function."""

    id: str
    category: str
    severity: str
    trigger: str
    fn: Callable
