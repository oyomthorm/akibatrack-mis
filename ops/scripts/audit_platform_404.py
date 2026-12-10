"""Why do /platform/{billing,plans,tenants}/ return 404 to platform_admin?

Reports, per blueprint: subdomain, url_prefix, before_request hooks.
Reports, per route: resolved endpoint and any declared permission on
the view (walks the wrapper chain).
Reports, for the padmin user: which platform.* permissions it holds.

    python ops/scripts/audit_platform_404.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app import create_app

app = create_app("dev")

PATHS = [
    "/platform/admin/",
    "/platform/admin/tenants/",
    "/platform/admin/users/",
    "/platform/billing/",
    "/platform/plans/",
    "/platform/plans/new",
    "/platform/tenants/",
    "/platform/tenants/new",
]

PERM_ATTRS = (
    "required_permission", "_required_permission",
    "permission", "_permission",
    "required_perms", "_required_perms",
    "permissions", "_permissions",
)


print("=== Blueprints ===")
for name, bp in sorted(app.blueprints.items()):
    print(
        f"  {name:<24} subdomain={bp.subdomain!r:<10} "
        f"url_prefix={bp.url_prefix!r}"
    )
print()

print("=== before_request hooks ===")
for name, hooks in sorted(app.before_request_funcs.items()):
    label = name if name is not None else "<app>"
    names = [getattr(h, "__name__", repr(h)) for h in hooks]
    print(f"  {label:<24} {names}")
print()

print("=== Route resolution from host 'localhost' ===")
adapter = app.url_map.bind("localhost")
for path in PATHS:
    try:
        endpoint, _args = adapter.match(path)
    except Exception as exc:
        print(f"  {path:<35} MATCH ERROR: {exc}")
        continue
    view = app.view_functions[endpoint]
    found = []
    seen = set()
    cur = view
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        for attr in PERM_ATTRS:
            v = getattr(cur, attr, None)
            if v is not None:
                found.append((attr, v))
        cur = getattr(cur, "__wrapped__", None)
    print(f"  {path:<35} -> {endpoint}")
    print(f"      perms: {found or '(none found on wrapper chain)'}")
print()

print("=== padmin platform.* permissions ===")
try:
    from app.core.security.rbac import has_permission
except ImportError:
    has_permission = None
    print("  WARN: has_permission not importable from app.core.security.rbac")

with app.app_context():
    from app.tenants.identity.models import User
    u = User.query.filter_by(username="padmin", tenant_id=None).first()
    if u is None:
        print("  no padmin user; run `flask seed-platform` against sacco_dev")
    else:
        print(f"  user: {u.username}, role: {u.role.name}")
        if has_permission:
            for p in [
                "platform.admin.read", "platform.admin.manage",
                "platform.billing.read", "platform.billing.manage",
                "platform.plans.read", "platform.plans.manage",
                "platform.tenants.read", "platform.tenants.manage",
                "platform.users.read", "platform.users.manage",
                "platform.impersonate",
            ]:
                try:
                    result = has_permission(u, p)
                except Exception as exc:
                    result = f"ERR: {exc}"
                print(f"    {p:<32} {result}")