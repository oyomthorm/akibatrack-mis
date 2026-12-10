"""Rule registry for anomaly detection (ADR-0052 D2).

Rules are plain functions decorated with @register_rule. The decorator
records metadata + function in a module-level dict. Duplicate IDs raise
at import time -- a duplicate is a bug caught at module load, not at
first fire.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from .types import Rule

_RULES: dict[str, Rule] = {}


def register_rule(
    id: str,
    category: str,
    severity: str,
    trigger: str,
) -> Callable:
    """Decorator: register a function as an anomaly rule."""
    if id in _RULES:
        raise ValueError(f"duplicate anomaly rule id: {id!r}")
    if category not in ("transaction", "access", "data", "system", "egress"):
        raise ValueError(f"invalid category: {category!r}")
    if severity not in ("P1", "P2", "P3"):
        raise ValueError(f"invalid severity: {severity!r}")
    if trigger not in ("event", "batch"):
        raise ValueError(f"invalid trigger: {trigger!r}")

    def decorator(fn: Callable) -> Callable:
        _RULES[id] = Rule(
            id=id,
            category=category,
            severity=severity,
            trigger=trigger,
            fn=fn,
        )
        return fn

    return decorator


def iter_rules(
    *,
    trigger: str | None = None,
    category: str | None = None,
) -> Iterator[Rule]:
    """Iterate registered rules, optionally filtered."""
    for rule in _RULES.values():
        if trigger is not None and rule.trigger != trigger:
            continue
        if category is not None and rule.category != category:
            continue
        yield rule


def get_rule(rule_id: str) -> Rule:
    """Return the rule for the given id, or raise KeyError."""
    return _RULES[rule_id]
