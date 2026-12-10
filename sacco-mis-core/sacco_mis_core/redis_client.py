"""Namespaced Redis client. Key prefixing is injectable."""

from __future__ import annotations

from collections.abc import Callable

import redis


def _default_key_namer(key: str) -> str:
    """Global-namespace default. Override to add tenant scoping."""
    return "g:" + key


class NamespacedRedis:
    """Thin wrapper around redis.Redis that prefixes every key.

    ``key_namer`` is called with the caller-supplied key and must return
    the fully-prefixed key. Default is global ("g:<key>"); callers with
    tenant context pass a namer that emits "t:<tid>:<key>".
    """

    def __init__(self, pool, key_namer: Callable[[str], str] | None = None):
        self._r = redis.Redis(connection_pool=pool)
        self._key_namer = key_namer or _default_key_namer

    def _ns(self, key: str) -> str:
        return self._key_namer(key)

    def get(self, k):
        return self._r.get(self._ns(k))

    def set(self, k, v, ex=None):
        return self._r.set(self._ns(k), v, ex=ex)

    def setex(self, k, ttl, v):
        return self._r.setex(self._ns(k), ttl, v)

    def delete(self, *keys):
        return self._r.delete(*[self._ns(k) for k in keys])

    def exists(self, k):
        return self._r.exists(self._ns(k))

    def incr(self, k):
        return self._r.incr(self._ns(k))

    def expire(self, k, ttl):
        return self._r.expire(self._ns(k), ttl)

    def ttl(self, k):
        return self._r.ttl(self._ns(k))

    def scan_iter(self, pattern):
        return self._r.scan_iter(self._ns(pattern))

    def raw(self) -> redis.Redis:
        """Non-namespaced access for system-wide keys (JWTs, rate limits)."""
        return self._r
