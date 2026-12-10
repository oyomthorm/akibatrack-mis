"""Unit tests for app.core.utils.pagination."""

from app.core.utils.pagination import paginate


class _FakeQuery:
    """Minimal stub matching the interface paginate() relies on."""

    def __init__(self, items):
        self._items = items
        self._limit = None
        self._offset = 0

    def count(self):
        return len(self._items)

    def limit(self, n):
        self._limit = n
        return self

    def offset(self, n):
        self._offset = n
        return self

    def all(self):
        return self._items[self._offset : self._offset + self._limit]


# ---------------------------------------------------------------------------
# Basic pagination
# ---------------------------------------------------------------------------


def test_first_page():
    q = _FakeQuery(list(range(100)))
    result = paginate(q, page=1, per_page=25)
    assert result["page"] == 1
    assert result["per_page"] == 25
    assert result["total"] == 100
    assert result["pages"] == 4
    assert result["has_prev"] is False
    assert result["has_next"] is True
    assert result["items"] == list(range(25))


def test_last_page():
    q = _FakeQuery(list(range(100)))
    result = paginate(q, page=4, per_page=25)
    assert result["page"] == 4
    assert result["has_prev"] is True
    assert result["has_next"] is False
    assert len(result["items"]) == 25


def test_partial_last_page():
    q = _FakeQuery(list(range(30)))
    result = paginate(q, page=2, per_page=25)
    assert result["pages"] == 2
    assert result["items"] == list(range(25, 30))


def test_middle_page():
    q = _FakeQuery(list(range(100)))
    result = paginate(q, page=2, per_page=25)
    assert result["has_prev"] is True
    assert result["has_next"] is True
    assert result["items"] == list(range(25, 50))


# ---------------------------------------------------------------------------
# Clamping
# ---------------------------------------------------------------------------


def test_page_below_one_clamped():
    q = _FakeQuery(list(range(30)))
    result = paginate(q, page=0, per_page=25)
    assert result["page"] == 1


def test_page_negative_clamped():
    q = _FakeQuery(list(range(30)))
    result = paginate(q, page=-5, per_page=25)
    assert result["page"] == 1


def test_per_page_above_200_clamped():
    q = _FakeQuery(list(range(500)))
    result = paginate(q, page=1, per_page=500)
    assert result["per_page"] == 200


def test_per_page_zero_falls_back_to_default():
    """
    per_page=0 is treated as "not provided" and falls back to 25.
    This matches the `int(per_page or 25)` pattern in paginate().
    """
    q = _FakeQuery(list(range(30)))
    result = paginate(q, page=1, per_page=0)
    assert result["per_page"] == 25


def test_per_page_negative_clamped_to_one():
    """
    A negative per_page is truthy, so it passes the `or 25` shortcut,
    then gets clamped to 1 by `max(..., 1)`.
    """
    q = _FakeQuery(list(range(30)))
    result = paginate(q, page=1, per_page=-1)
    assert result["per_page"] == 1


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_empty_query():
    q = _FakeQuery([])
    result = paginate(q, page=1, per_page=25)
    assert result["total"] == 0
    assert result["pages"] == 1
    assert result["items"] == []
    assert result["has_prev"] is False
    assert result["has_next"] is False


def test_single_item():
    q = _FakeQuery([42])
    result = paginate(q, page=1, per_page=25)
    assert result["total"] == 1
    assert result["pages"] == 1
    assert result["items"] == [42]
    assert result["has_next"] is False
