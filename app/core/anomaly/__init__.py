"""Anomaly detection package (ADR-0052)."""

from .engine import AnomalyEngine, queue_anomaly_event
from .registry import get_rule, iter_rules, register_rule
from .types import AlertContext, AlertDraft, Rule

__all__ = [
    "AnomalyEngine",
    "queue_anomaly_event",
    "get_rule",
    "iter_rules",
    "register_rule",
    "AlertContext",
    "AlertDraft",
    "Rule",
]
