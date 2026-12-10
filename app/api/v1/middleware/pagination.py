"""Page-based pagination for /api/v1 list endpoints (ADR-0050 R9.1).

Matches `openapi.yaml:133-157` (Pagination schema) and README pagination
section (L271-321). Cursor pagination is deferred per R9.1 -- README
L317-319 reserves it for high-volume endpoints in a future iteration.

Usage in a view:

    return jsonify(paginate(Member.query.filter(...)))

The helper reads `page` and `per_page` from `request.args`, clamps them
per the README contract, and returns a dict ready to jsonify:

    {"items": [...], "pagination": {page, per_page, total, pages, next, prev}}

`next` and `prev` are relative URLs preserving the current request path
and every other query parameter. They are `None` at the first/last page.

Requires a request context. Callers outside HTTP (tasks, CLI) should not
use this helper -- pass `page`/`per_page` explicitly instead.
"""

from urllib.parse import urlencode

from flask import request

DEFAULT_PER_PAGE = 25
MAX_PER_PAGE = 200


def _parse_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _build_page_url(target_page: int) -> str:
    """Build a relative URL for `target_page`, preserving other params."""
    args = request.args.to_dict(flat=True)
    args["page"] = target_page
    return f"{request.path}?{urlencode(args)}"


def paginate(
    query,
    *,
    default_per_page: int = DEFAULT_PER_PAGE,
    max_per_page: int = MAX_PER_PAGE,
) -> dict:
    """Paginate a SQLAlchemy `Query` against the current request args.

    The query must expose `.count()`, `.offset(n)`, `.limit(n)`, `.all()`.
    Both legacy `Model.query` and `db.session.query(Model)` satisfy this.
    """
    page = max(1, _parse_int(request.args.get("page", 1), 1))
    per_page = _parse_int(request.args.get("per_page", default_per_page), default_per_page)
    per_page = max(1, min(max_per_page, per_page))

    total = query.count()
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(page, pages)

    items = query.offset((page - 1) * per_page).limit(per_page).all()

    return {
        "items": items,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": pages,
            "next": _build_page_url(page + 1) if page < pages else None,
            "prev": _build_page_url(page - 1) if page > 1 else None,
        },
    }
