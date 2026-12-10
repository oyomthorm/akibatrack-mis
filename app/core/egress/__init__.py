"""Egress wrapper (ADR-0055).

Public API:

    from app.core.egress import get, post, put, delete, request
    from app.core.egress import unscoped  # bootstrap paths only
"""

from .wrapper import delete, get, post, put, request, unscoped

__all__ = ["delete", "get", "post", "put", "request", "unscoped"]
