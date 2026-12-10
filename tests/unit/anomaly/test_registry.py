"""Unit tests for the anomaly rule registry (ADR-0052 D2)."""

import pytest

from app.core.anomaly.registry import (
    _RULES,
    get_rule,
    iter_rules,
    register_rule,
)
from app.core.anomaly.types import AlertContext, AlertDraft


def test_register_and_iterate():
    @register_rule("test.rule_a", "system", "P3", "batch")
    def rule_a(ctx):
        return None

    @register_rule("test.rule_b", "transaction", "P2", "event")
    def rule_b(ctx):
        return None

    try:
        assert "test.rule_a" in _RULES
        assert "test.rule_b" in _RULES

        batch_rules = list(iter_rules(trigger="batch"))
        event_rules = list(iter_rules(trigger="event"))
        assert any(r.id == "test.rule_a" for r in batch_rules)
        assert any(r.id == "test.rule_b" for r in event_rules)
        assert not any(r.id == "test.rule_a" for r in event_rules)
        assert not any(r.id == "test.rule_b" for r in batch_rules)

        system_rules = list(iter_rules(category="system"))
        assert any(r.id == "test.rule_a" for r in system_rules)
        assert not any(r.id == "test.rule_b" for r in system_rules)

        assert get_rule("test.rule_a").severity == "P3"
        assert get_rule("test.rule_b").category == "transaction"
    finally:
        _RULES.pop("test.rule_a", None)
        _RULES.pop("test.rule_b", None)


def test_duplicate_rule_id_raises():
    @register_rule("test.dup", "system", "P3", "batch")
    def rule_dup(ctx):
        return None

    try:
        with pytest.raises(ValueError, match="test.dup"):

            @register_rule("test.dup", "system", "P3", "batch")
            def rule_dup2(ctx):
                return None
    finally:
        _RULES.pop("test.dup", None)


def test_invalid_category_raises():
    with pytest.raises(ValueError, match="invalid category"):

        @register_rule("test.bad_cat", "nonsense", "P1", "event")
        def rule_bad(ctx):
            return None


def test_invalid_severity_raises():
    with pytest.raises(ValueError, match="invalid severity"):

        @register_rule("test.bad_sev", "system", "P9", "event")
        def rule_bad(ctx):
            return None


def test_invalid_trigger_raises():
    with pytest.raises(ValueError, match="invalid trigger"):

        @register_rule("test.bad_trig", "system", "P1", "manual")
        def rule_bad(ctx):
            return None


def test_alert_context_and_draft_shapes():
    ctx = AlertContext(tenant_id=1, payload={"key": "value"})
    assert ctx.tenant_id == 1
    assert ctx.payload == {"key": "value"}

    draft = AlertDraft(
        rule_id="test.r",
        tenant_id=1,
        category="system",
        severity="P2",
        summary="Test",
        detail={"x": 1},
        dedupe_key="dk",
    )
    assert draft.rule_id == "test.r"
    assert draft.entity_type is None
    assert draft.entity_id is None
