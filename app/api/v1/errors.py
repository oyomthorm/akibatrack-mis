"""JSON error envelope for /api/* routes (ADR-0050 R8.4).

Existing HTML error handlers live in app/__init__.py:_register_errors.
Each of those now branches: API paths get the envelope from this module,
HTML paths keep rendering the template. The envelope shape matches
openapi.yaml components.schemas.Error.

`request_id` is sourced from `g.request_id` (set by the before_request
hook in app/__init__.py from the X-Request-ID header or a fresh UUID).
"""

from flask import g, jsonify, request

_STATUS_TO_CODE = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "server_error",
}

_STATUS_TO_MESSAGE = {
    400: "Malformed request.",
    401: "Missing or invalid token.",
    403: "Authenticated but not permitted.",
    404: "Resource does not exist.",
    405: "Method not allowed for this endpoint.",
    409: "Conflict.",
    415: "Unsupported media type.",
    422: "Request body failed validation.",
    429: "Too many requests.",
    500: "An internal error occurred.",
}


def is_api_request() -> bool:
    """True when the current request path is under /api/.

    Used by the shared error handlers in app/__init__.py to pick the
    JSON or HTML response branch.
    """
    return request.path.startswith("/api/")


def api_error(
    status: int,
    *,
    code: str | None = None,
    message: str | None = None,
    details: list | None = None,
):
    """Return (jsonified body, status) in the standard error envelope."""
    error: dict = {
        "code": code or _STATUS_TO_CODE.get(status, "error"),
        "message": message or _STATUS_TO_MESSAGE.get(status, "Error."),
        "request_id": getattr(g, "request_id", ""),
    }
    if details is not None:
        error["details"] = details
    return jsonify({"error": error}), status
