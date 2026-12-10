"""Egress wrapper (ADR-0055 D3, D5, D6, D7, D11).

Every outbound HTTP/HTTPS call from app/ goes through one of the five
methods here. The wrapper records a single egress_events row per call
with D6 redaction applied at write:

  URL     — host and path only; query string stripped
  headers — auth_present bool only; values never stored
  body    — SHA-256 hash only; raw bytes never stored
  response— status_code + Content-Length header only

Fail-open (D7): if logging raises, the outbound call proceeds. An
outage in the detection control must not become a business outage.

Context required (D5): no tenant → EgressContextMissing. Bootstrap
paths use unscoped() with a reserved sentinel tenant — today unused.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from contextlib import contextmanager
from urllib.parse import urlparse

import requests

from ...extensions import db
from .context import (
    SENTINEL_TENANT_ID,
    EgressContext,
    EgressContextMissing,
    resolve_context,
)
from .schema import EgressEvent

logger = logging.getLogger(__name__)


def _is_enabled() -> bool:
    """EGRESS_ENABLED per D11; default off in FLASK_ENV=test."""
    raw = os.getenv("EGRESS_ENABLED")
    if raw is None:
        return os.getenv("FLASK_ENV") != "test"
    return raw.strip().lower() in ("1", "true", "yes", "on")


_unscoped_depth = 0


@contextmanager
def unscoped():
    """Allow egress capture despite missing tenant context (D5).

    Reserved for bootstrap paths (first-tenant provisioning). Uses
    SENTINEL_TENANT_ID so rows are still written and can be flagged by
    a future egress.unscoped_call rule.
    """
    global _unscoped_depth
    _unscoped_depth += 1
    try:
        yield
    finally:
        _unscoped_depth -= 1


def _sha256_hex(body) -> str | None:
    if body is None:
        return None
    if isinstance(body, str):
        body = body.encode("utf-8")
    elif not isinstance(body, bytes | bytearray):
        try:
            body = str(body).encode("utf-8")
        except Exception:
            return None
    return hashlib.sha256(body).hexdigest()


def _body_length(body) -> int | None:
    if body is None:
        return None
    if isinstance(body, bytes | bytearray):
        return len(body)
    if isinstance(body, str):
        return len(body.encode("utf-8"))
    try:
        return len(str(body).encode("utf-8"))
    except Exception:
        return None


def _capture(
    method: str,
    url: str,
    *,
    headers: dict | None,
    data,
    response,
    duration_ms: int,
    error_class: str | None,
    ctx: EgressContext,
) -> None:
    """Write one egress_events row (called inside fail-open try/except)."""
    parsed = urlparse(url)
    host = parsed.netloc
    path = parsed.path or "/"

    auth_present = False
    if headers:
        auth_present = any(k.lower() == "authorization" for k in headers)

    status_code = None
    bytes_received = None
    if response is not None:
        status_code = getattr(response, "status_code", None)
        # Content-Length header only — never read response.content here,
        # which would force full body into memory and break stream=True
        # callers. Absent header → NULL, which is acceptable for
        # chunked responses.
        cl = getattr(response, "headers", {}).get("Content-Length")
        if cl is not None:
            try:
                bytes_received = int(cl)
            except (ValueError, TypeError):
                bytes_received = None

    row = EgressEvent(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        task_id=ctx.task_id,
        request_id=ctx.request_id,
        method=method.upper(),
        host=host,
        path=path,
        status_code=status_code,
        duration_ms=duration_ms,
        bytes_sent=_body_length(data),
        bytes_received=bytes_received,
        body_sha256=_sha256_hex(data),
        auth_present=auth_present,
        error_class=error_class,
    )
    db.session.add(row)
    db.session.commit()


def request(method: str, url: str, **kwargs):
    """Recorded outbound HTTP request. Mirrors requests.request."""
    if not _is_enabled():
        return requests.request(method, url, **kwargs)

    try:
        ctx = resolve_context()
    except EgressContextMissing:
        if _unscoped_depth > 0:
            ctx = EgressContext(
                tenant_id=SENTINEL_TENANT_ID,
                user_id=None,
                task_id=None,
                request_id=None,
            )
        else:
            raise

    headers = kwargs.get("headers")
    data = kwargs.get("data")
    if data is None:
        data = kwargs.get("json")

    start = time.monotonic()
    response = None
    error_class = None
    try:
        response = requests.request(method, url, **kwargs)
        return response
    except Exception as exc:
        error_class = type(exc).__name__
        raise
    finally:
        duration_ms = int((time.monotonic() - start) * 1000)
        try:
            _capture(
                method=method,
                url=url,
                headers=headers,
                data=data,
                response=response,
                duration_ms=duration_ms,
                error_class=error_class,
                ctx=ctx,
            )
        except Exception:
            # D7 fail-open: log, swallow, do not interrupt the business path.
            logger.warning("egress: capture failed (fail-open per D7)", exc_info=True)


def get(url: str, **kwargs):
    return request("GET", url, **kwargs)


def post(url: str, **kwargs):
    return request("POST", url, **kwargs)


def put(url: str, **kwargs):
    return request("PUT", url, **kwargs)


def delete(url: str, **kwargs):
    return request("DELETE", url, **kwargs)
