"""Reserve-only idempotency for POST endpoints (Phase 8.3 commit 6).

Contract per ADR-0050 section 6.4: 201 on create, 409 on replay with the
same Idempotency-Key. The client fetches the canonical response itself
(typically via GET on the resource). This matches what the PWA sync
protocol expects (ADR section 6.4: "409 (duplicate key -> treat as
success, fetch canonical response)").

READER DIVERGENCE: README section Idempotency says "return the same
response body and status code" -- that requires response caching, which
is out of scope for v1. Deferred to Phase 9 (per R10 at docs-close).

Implementation notes:
  - Uses the existing app/core/utils/idempotency.py primitive
    reserve_key(), which does SET NX EX 7d.
  - Namespace = f"api:{tenant_id}:{request.endpoint}" so each endpoint
    has its own key-space (a key reused on a different endpoint is
    independent -- matches Stripe/standard practice).
  - Reserve-then-delete-on-error: on 4xx/5xx the reservation is
    released so the client can retry. reserve_key() alone leaves a
    stale lock on any transient failure.
  - The Idempotency-Key header is required (400 otherwise). README
    section Idempotency says "accepts an Idempotency-Key header"; for
    POSTs on /api/v1 it is treated as required to keep the contract
    unambiguous for clients. If a future endpoint wants it optional,
    the decorator takes `required=False`.
"""

from functools import wraps

from flask import g, request

from ....core.utils.idempotency import reserve_key
from ....redis_client import redis_client
from ..errors import api_error


def idempotent(*, required: bool = True):
    """Decorator: enforce Idempotency-Key uniqueness on this endpoint."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            key = (request.headers.get("Idempotency-Key") or "").strip()
            if not key:
                if not required:
                    return view(*args, **kwargs)
                return api_error(
                    400,
                    code="idempotency_key_required",
                    message="Idempotency-Key header is required for this endpoint.",
                )

            tid = getattr(getattr(g, "tenant", None), "id", None)
            endpoint = request.endpoint or "unknown"
            namespace = f"api:{tid}:{endpoint}"

            if not reserve_key(namespace, key):
                return api_error(
                    409,
                    code="idempotency_conflict",
                    message=(
                        "A request with this Idempotency-Key has already "
                        "been processed. Retry with a fresh key, or fetch "
                        "the resource to see the result."
                    ),
                )

            response = view(*args, **kwargs)

            if isinstance(response, tuple):
                status = response[1] if len(response) >= 2 else 200
            else:
                status = getattr(response, "status_code", 200)

            if status >= 400:
                redis_client.raw().delete(f"idem:{namespace}:{key}")

            return response

        return wrapper

    return decorator
