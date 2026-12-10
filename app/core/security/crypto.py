"""Compatibility shim. SQL expressions moved to sacco_mis_core.security.crypto (s141).

blind_index stays here -- it reads ENCRYPTION_KEY from current_app.
"""

import hashlib
import hmac

from flask import current_app
from sacco_mis_core.security.crypto import decrypt_sql, encrypt_sql


def _app_key() -> str:
    return current_app.config["ENCRYPTION_KEY"]


def _tenant_key(tenant_id) -> bytes:
    base = _app_key().encode()
    return hmac.new(base, str(tenant_id).encode(), hashlib.sha256).digest()


def blind_index(value: str, tenant_id) -> str:
    if value is None:
        return None
    v = value.strip().upper().encode()
    return hmac.new(_tenant_key(tenant_id), v, hashlib.sha256).hexdigest()


__all__ = ["blind_index", "decrypt_sql", "encrypt_sql"]
