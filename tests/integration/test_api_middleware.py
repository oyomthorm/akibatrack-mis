"""Tests for app/api/v1/middleware (Phase 8.3 commit 5).

Only `paginate()` is tested here. `tenant.py` and `idempotency.py` are
0-byte stubs per ADR-0050 R9.2 (the former covered by request hooks,
the latter deferred to commit 6).
"""

from app.api.v1.middleware import paginate


class _FakeQuery:
    """Minimal Query stand-in: count/offset/limit/all in the shapes used."""

    def __init__(self, rows, offset=0, limit=None):
        self._rows = rows
        self._offset = offset
        self._limit = limit

    def count(self):
        return len(self._rows)

    def offset(self, n):
        return _FakeQuery(self._rows, n, self._limit)

    def limit(self, n):
        return _FakeQuery(self._rows, self._offset, n)

    def all(self):
        end = None if self._limit is None else self._offset + self._limit
        return self._rows[self._offset : end]


def _rows(n):
    return [{"id": i} for i in range(1, n + 1)]


def test_paginate_basic(app):
    with app.test_request_context("/api/v1/members?page=2&per_page=10"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["page"] == 2
    assert out["pagination"]["per_page"] == 10
    assert out["pagination"]["total"] == 35
    assert out["pagination"]["pages"] == 4
    assert len(out["items"]) == 10
    assert out["items"][0]["id"] == 11
    assert out["items"][-1]["id"] == 20


def test_paginate_clamps(app):
    # per_page above max is clamped to 200.
    with app.test_request_context("/api/v1/members?per_page=500"):
        out = paginate(_FakeQuery(_rows(500)))
    assert out["pagination"]["per_page"] == 200

    # page=0 -> 1.
    with app.test_request_context("/api/v1/members?page=0"):
        out = paginate(_FakeQuery(_rows(10)))
    assert out["pagination"]["page"] == 1

    # per_page=0 -> clamped to 1 by max(1, ...).
    with app.test_request_context("/api/v1/members?per_page=0"):
        out = paginate(_FakeQuery(_rows(10)))
    assert out["pagination"]["per_page"] == 1

    # Garbage args -> defaults.
    with app.test_request_context("/api/v1/members?page=abc&per_page=xyz"):
        out = paginate(_FakeQuery(_rows(10)))
    assert out["pagination"]["page"] == 1
    assert out["pagination"]["per_page"] == 25


def test_paginate_last_page(app):
    # 35 rows, per_page=10, page=4 -> 5 items.
    with app.test_request_context("/api/v1/members?page=4&per_page=10"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["page"] == 4
    assert len(out["items"]) == 5

    # page beyond last is clamped to last.
    with app.test_request_context("/api/v1/members?page=99&per_page=10"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["page"] == 4


def test_paginate_next_prev_urls(app):
    # Middle page -> both present, other params preserved.
    with app.test_request_context("/api/v1/members?page=2&per_page=10&status=active"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["next"] is not None
    assert out["pagination"]["prev"] is not None
    assert "page=3" in out["pagination"]["next"]
    assert "page=1" in out["pagination"]["prev"]
    assert "per_page=10" in out["pagination"]["next"]
    assert "status=active" in out["pagination"]["next"]

    # First page -> no prev.
    with app.test_request_context("/api/v1/members?page=1&per_page=10"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["prev"] is None
    assert out["pagination"]["next"] is not None

    # Last page -> no next.
    with app.test_request_context("/api/v1/members?page=4&per_page=10"):
        out = paginate(_FakeQuery(_rows(35)))
    assert out["pagination"]["next"] is None
    assert out["pagination"]["prev"] is not None


def test_paginate_empty_query(app):
    with app.test_request_context("/api/v1/members"):
        out = paginate(_FakeQuery([]))
    assert out["pagination"]["total"] == 0
    assert out["pagination"]["pages"] == 1
    assert out["items"] == []
    assert out["pagination"]["next"] is None
    assert out["pagination"]["prev"] is None
