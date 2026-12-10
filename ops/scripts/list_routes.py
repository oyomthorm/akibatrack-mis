"""List routes with methods and endpoint, optionally filtered by path.

    python ops/scripts/list_routes.py            # all routes
    python ops/scripts/list_routes.py platform   # only paths containing 'platform'

Also prints the declared permission for each view if it can be found.
The introspection is best-effort: it looks for attributes set by the
@require_permission decorator, then for __wrapped__ chains. A route
that shows `perm=?` is a route whose permission could not be resolved
statically — the audit matrix must verify it by hand.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app import create_app

_PERM_ATTRS = ("required_permission", "_required_permission",
               "permission", "_permission", "required_perms")


def _find_permission(view):
    seen = set()
    current = view
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for attr in _PERM_ATTRS:
            if hasattr(current, attr):
                return getattr(current, attr)
        current = getattr(current, "__wrapped__", None)
    return None


def main():
    needle = sys.argv[1] if len(sys.argv) > 1 else None
    app = create_app("dev")

    rows = []
    for rule in app.url_map.iter_rules():
        path = str(rule)
        if needle and needle not in path:
            continue
        methods = sorted(rule.methods - {"HEAD", "OPTIONS"})
        view = app.view_functions.get(rule.endpoint)
        perm = _find_permission(view) if view else None
        rows.append((
            "/".join(methods),
            path,
            rule.endpoint,
            perm if perm is not None else "?",
        ))

    width_perm = max(len(r[3]) for r in rows) if rows else 1
    for methods, path, endpoint, perm in sorted(rows, key=lambda r: r[1]):
        print(f"{perm:<{width_perm}}  {methods:<10}  {path:<45}  {endpoint}")


if __name__ == "__main__":
    main()