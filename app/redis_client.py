"""Compatibility shim. Moved to sacco_mis_core.redis_client in Phase C (s135)."""

import os

import redis
from sacco_mis_core.redis_client import NamespacedRedis

from .core.tenancy.context import get_tenant_id

_pool = redis.ConnectionPool.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    max_connections=200,
    decode_responses=True,
)


def _tenant_key_namer(key: str) -> str:
    tid = get_tenant_id()
    return ("t:" + str(tid) + ":" + key) if tid else ("g:" + key)


redis_client = NamespacedRedis(_pool, key_namer=_tenant_key_namer)

__all__ = ["NamespacedRedis", "redis_client"]
