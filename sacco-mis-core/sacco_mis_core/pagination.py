from math import ceil


def paginate(query, page: int = 1, per_page: int = 25):
    page = max(int(page or 1), 1)
    per_page = min(max(int(per_page or 25), 1), 200)
    total = query.count()
    items = query.limit(per_page).offset((page - 1) * per_page).all()
    return {
        "items": items,
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": max(ceil(total / per_page), 1),
        "has_prev": page > 1,
        "has_next": page * per_page < total,
    }
