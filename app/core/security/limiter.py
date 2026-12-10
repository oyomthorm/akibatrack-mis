"""Compatibility shim. key_func moved to sacco_mis_core.security.limiter (s141).

flask_limiter imports key_func from this module at extensions load time.
The limiter singleton remains a __getattr__ lazy proxy.
"""

from sacco_mis_core.security.limiter import key_func


def __getattr__(name):
    """Lazily resolve limiter from app.extensions."""
    if name == "limiter":
        from app.extensions import limiter as _limiter

        return _limiter
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["key_func"]
