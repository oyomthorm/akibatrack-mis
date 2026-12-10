"""Idempotency helpers for provider callbacks (MoMo, Airtel, etc.)."""

import hashlib
import json

from ...redis_client import redis_client


def request_fingerprint(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def reserve_key(namespace: str, key: str, ttl_seconds: int = 60 * 60 * 24 * 7) -> bool:
    """Return True if this is the first time we see `key`; False otherwise."""
    ns_key = f"idem:{namespace}:{key}"
    return bool(redis_client.raw().set(ns_key, "1", nx=True, ex=ttl_seconds))
