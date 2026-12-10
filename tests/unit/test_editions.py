"""Phase B.1 dispatcher seam tests."""

from app.editions import get_flags, get_label_defaults
from app.editions.labels import _DEFAULTS
from app.tenants.features.registry import FLAG_DEFAULTS_BY_EDITION


def _flatten(obj):
    """Walk a nested mapping/list and yield all leaf values."""
    if isinstance(obj, dict):
        for value in obj.values():
            yield from _flatten(value)
    elif isinstance(obj, list | tuple | set):
        for value in obj:
            yield from _flatten(value)
    else:
        yield obj


def test_get_flags_sacco_matches_registry():
    """Sacco flags come straight from the registry dict."""
    assert get_flags("sacco") == FLAG_DEFAULTS_BY_EDITION["sacco"]


def test_get_label_defaults_moneylender_matches_source():
    """Moneylender labels come straight from the source dict."""
    labels = get_label_defaults("moneylender")
    assert labels == _DEFAULTS["moneylender"]
    leaves = set(_flatten(labels))
    assert "Customer" in leaves
    assert "Customers" in leaves


def test_hybrid_aliases_to_sacco_for_both_getters():
    """Hybrid edition resolves to sacco for both getters."""
    assert get_flags("hybrid") == get_flags("sacco")
    assert get_label_defaults("hybrid") == get_label_defaults("sacco")
