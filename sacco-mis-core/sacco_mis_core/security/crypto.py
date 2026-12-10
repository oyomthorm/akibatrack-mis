"""pgcrypto SQL expression helpers (Phase C extraction, s141).

Encryption key supplied by the caller via current_setting('app.enc_key')
(set by the RLS session listener). blind_index -- reads ENCRYPTION_KEY
from current_app.config -- stays in the monorepo shim.
"""

from sqlalchemy import func, text


def encrypt_sql(value: str):
    """Return a SQL expression that encrypts ``value``."""
    return text("pgp_sym_encrypt(:v, current_setting('app.enc_key'))").bindparams(v=value)


def decrypt_sql(expr):
    return func.pgp_sym_decrypt(expr, text("current_setting('app.enc_key')"))


__all__ = ["decrypt_sql", "encrypt_sql"]
