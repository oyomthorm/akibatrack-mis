"""Diagnose why platform console routes 404 for platform_admin.

For each route, print:
  - the view's declared permission (if discoverable);
  - whether the platform_admin role holds it;
  - whether a before_request hook is registered on the blueprint;
  - the blueprint's url_prefix and subdomain.

    python ops/scripts/audit_platform_perms.py

Read-only. Safe to run against sacco_dev.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app import create_app
from app.core.security.rbac import has_permission  # adjust if different name

ROUTES = [
    "/platform/admin/",
    "/platform/billing/",
    "/platform/plans/",
    "/platform/plans/new",
    "/platform/tenants/",
    "/platform/tenants/new",
]

_PERM_ATTRS = ("required_permission", "_required_permission",
               "permission", "_permission", "required_perms",
               "permissions", "_permissions")


def find_permission(view):
    seen = set()
    cur = view
    found = []
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        for attr in _PERM_ATTRS:
            if hasattr(cur, attr):
                found.append((attr, getattr(cur, attr)))
        cur = getattr(cur, "__wrapped__", None)
    return found


def main():
    app = create_app("dev")

    # Ensure there is a platform_admin user to test against.
    with app.app_context():
        from app.tenants.identity.models import User
        user = (
            User.query
            .filter_by(username="padmin", tenant_id=None)
            .first()
        )
        if user is None:
            print("WARN: no 'padmin' platform_admin user in sacco_dev; "
                  "run `flask seed-platform` first")
            return

        # Show what role and permissions the user has.
        print(f"User: padmin  role={user.role.name}  "
              f"tenant_id={user.tenant_id}")
        for perm in [
            "platform.admin.read",
            "platform.billing.read", "platform.billing.manage",
            "platform.plans.read", "platform.plans.manage",
            "platform.tenants.read", "platform.tenants.manage",
            "platform.users.read", "platform.users.manage",
            "platform.impersonate",
        ]:
            try:
                ok = has_permission(user, perm)
            except Exception as exc:
                ok = f"ERR:{exc}"
            print(f"  {perm:<32} {ok}")
        print()

        # Walk the routes.
        for path in ROUTES:
            rule = next(
                (r for r in app.url_map.iter_rules()
                 if str(r) == path),
                None,
            )
            if rule is None:
                print(f"{path}: NOT IN URL_MAP")
                continue
            view = app.view_functions.get(rule.endpoint)
            if view is None:
                print(f"{path}: NO VIEW FUNCTION for {rule.endpoint}")
                continue
            perms = find_permission(view)
            endpoint = rule.endpoint
            bp_name = endpoint.split(".")[0] if "." in endpoint else None
            bp = app.blueprints.get(bp_name) if bp_name else None

            before_hooks = (
                app.before_request_funcs.get(bp_name, [])
                if bp_name else []
            )

            print(f"{path}")
            print(f"  endpoint:      {endpoint}")
            print(f"  permission:    {perms or '?'}")
            if bp is not None:
                print(f"  blueprint:     {bp_name}")
                print(f"  url_prefix:    {bp.url_prefix!r}")
                print(f"  subdomain:     {bp.subdomain!r}")
            print(f"  before_req:    "
                  f"{[getattr(h, '__name__', repr(h)) for h in before_hooks]}")
            print()


if __name__ == "__main__":
    main()