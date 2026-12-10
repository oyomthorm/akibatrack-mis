# tests/architecture/test_route_authz_coverage.py
"""Every route must be protected by one of the four authz mechanisms
this codebase uses, or be on the exemption allowlist.

Threat model reference: `docs/13_threat_model.md` T8 -- authorization
bypass on a route. This test is what makes T8 code-verified for
coverage.

## The four mechanisms

1. **Permission decorator** -- `@require_permission("x")` or
   `@api_require_permission("x")`. Most routes.

2. **Blueprint-level gate** -- a file containing `@bp.before_request`
   that checks `has_permission(...)`. All routes in the file inherit
   the gate. Example: `app/tenants/bank/routes.py` gates every route
   on `BANK_RECONCILE`.

3. **Inline permission check** -- a `has_permission(current_user, X)`
   call inside the route body, typically followed by `abort(403)`.
   Example: `app/tenants/regulatory/routes.py`.

4. **Member authentication** -- `@portal_login_required` for portal
   member routes. Portal members are not tenant users; per-member
   data access is enforced by ORM filters plus RLS, not by a
   permission name.

`@login_required` alone does not count -- a logged-in user without
the required permission must still be rejected. `@require_feature`
does not count -- it gates tenants on feature flags, not users on
permissions. `@csrf.exempt` is CSRF, not authz.

The check is static (AST), not runtime, so it runs in <100ms with no
DB and no create_app(). The invariant is "the protection is present,"
not "the route was registered."

The exemption allowlist is per-(file, function) so diffs touching it
are reviewable. Each entry carries a reason in the comment block
above it.

## What this test does NOT verify

- Whether the *declared* permission matches route *intent*. A route
  with `@require_permission("members.read")` on a write path would
  pass. Route-to-permission correctness is deferred.
- Whether the route actually works under the permission. Only
  presence is checked.
"""

import ast
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Exemption allowlist
#
# A route that has none of the four authz mechanisms above must be
# listed here. Every entry is a place where protection comes from
# somewhere else (dev-only, pre-auth, token-based, or test-only) or
# where the route is intentionally public.
# ---------------------------------------------------------------------------

EXEMPT_ROUTES: set[tuple[str, str]] = {
    # ---- Pre-authentication (login, verify, reset, OTP) --------------
    # User is not yet authenticated. Authz is either N/A (the route
    # IS the login flow) or enforced by OTP/token inside the handler.
    ("app/api/v1/routes/auth.py", "login"),
    ("app/api/v1/routes/auth.py", "refresh"),
    ("app/api/v1/routes/auth.py", "logout"),
    ("app/tenants/identity/routes.py", "login"),
    ("app/tenants/identity/routes.py", "logout"),
    ("app/tenants/identity/routes.py", "forgot_password"),
    ("app/tenants/identity/routes.py", "reset_password"),
    ("app/tenants/identity/routes.py", "two_factor"),
    ("app/tenants/identity/routes.py", "two_factor_setup"),
    ("app/tenants/identity/routes.py", "two_factor_required"),
    ("app/tenants/identity/routes.py", "two_factor_enroll"),
    ("app/tenants/identity/routes.py", "two_factor_recovery_codes"),
    ("app/tenants/identity/routes.py", "two_factor_regenerate_codes"),
    ("app/tenants/identity/routes.py", "two_factor_disable"),
    ("app/tenants/identity/routes.py", "two_factor_recovery"),
    ("app/tenants/portal/routes.py", "login"),
    ("app/tenants/portal/routes.py", "verify"),
    ("app/tenants/portal/routes.py", "logout"),
    ("app/tenants/portal/api.py", "api_login"),
    ("app/tenants/portal/api.py", "api_verify"),
    # api_logout resolves via portal_api_login_required if the decorator
    # is present; the entry is harmless if it resolves.
    ("app/tenants/portal/api.py", "api_logout"),
    # ---- Health probes and static assets ------------------------------
    ("app/api/v1/routes/ping.py", "ping"),
    ("app/health/routes.py", "live"),
    ("app/health/routes.py", "ready"),
    ("app/platform/status/routes.py", "public"),
    ("app/tenants/portal/pwa.py", "manifest"),
    ("app/tenants/portal/pwa.py", "service_worker"),
    ("app/tenants/portal/pwa.py", "pwa_script"),
    ("app/tenants/portal/pwa.py", "icon_192"),
    ("app/tenants/portal/pwa.py", "icon_512"),
    # ---- Tenant signup and onboarding (no account yet) ----------------
    ("app/platform/tenants/routes.py", "signup"),
    ("app/platform/tenants/routes.py", "signup_verify"),
    ("app/platform/tenants/routes.py", "signup_verify_sent"),
    ("app/platform/tenants/routes.py", "signup_resend"),
    ("app/platform/tenants/routes.py", "signup_check_slug"),
    ("app/tenants/onboarding/routes.py", "landing"),
    ("app/tenants/onboarding/routes.py", "step1"),
    ("app/tenants/onboarding/routes.py", "step2"),
    ("app/tenants/onboarding/routes.py", "step3"),
    ("app/tenants/onboarding/routes.py", "verify_sent"),
    ("app/tenants/onboarding/routes.py", "verify"),
    ("app/tenants/onboarding/routes.py", "done"),
    # ---- Self-service (own account only, no cross-tenant exposure) ----
    ("app/tenants/identity/routes.py", "profile"),
    ("app/tenants/identity/routes.py", "logout_all"),
    # ---- Token- or OTP-gated (no session; token in URL) ---------------
    ("app/tenants/portal/routes.py", "guarantor_consent_view"),
    ("app/tenants/portal/routes.py", "guarantor_consent_accept"),
    ("app/tenants/portal/routes.py", "guarantor_consent_decline"),
    ("app/tenants/ussd/handler.py", "handler"),
    # ---- Dev- and test-only ------------------------------------------
    ("app/core/storage/__init__.py", "_dev_put"),
    ("app/core/storage/__init__.py", "_dev_get"),
    ("app/tenants/features/routes.py", "_test_feature_gated"),
    ("app/tenants/features/routes.py", "_test_feature_unknown"),
    # ---- Authenticated landing (no specific permission) ---------------
    ("app/tenants/dashboard/routes.py", "index"),
    # ---- Platform-admin only via inline tenant_id check ---------------
    # Gated by `if current_user.tenant_id is not None: abort(403)` in
    # the route body. Role gate, not a permission gate.
    ("app/tenants/regulatory/routes.py", "admin_dashboard"),
}


# Decorators that count as "route carries an authz decorator."
AUTHZ_DECORATORS = {
    "require_permission",  # app/core/security/rbac.py
    "api_require_permission",  # app/api/v1/middleware/rbac.py
    "portal_login_required",  # app/tenants/portal/decorators.py (HTML)
    "portal_api_login_required",  # app/tenants/portal/decorators.py (JSON)
}

# Flask route-registering decorators.
ROUTE_DECORATOR_NAMES = {"route", "get", "post", "put", "patch", "delete"}


# ---------------------------------------------------------------------------
# AST helpers
# ---------------------------------------------------------------------------


def _decorator_name(node: ast.AST) -> str | None:
    """Return the final name of a decorator.

    - @bp.route(...)           -> 'route'
    - @require_permission(...) -> 'require_permission'
    - @portal_login_required   -> 'portal_login_required'
    """
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _file_has_before_request(tree: ast.Module) -> bool:
    """True if the module contains any `@X.before_request` decorator.

    Approximation: it does not verify the before_request body actually
    checks a permission, only that a gate is present. In this codebase
    the only before_request that touches authz is bank/routes.py, which
    does check BANK_RECONCILE. If a future blueprint adds a
    before_request that does *not* check authz, this heuristic would
    produce a false negative -- add such routes to EXEMPT_ROUTES or
    extend the detection.
    """
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            if _decorator_name(dec) == "before_request":
                return True
    return False


def _function_has_inline_permission(node: ast.AST) -> bool:
    """True if the function body calls `has_permission(...)` directly.

    Detects both `has_permission(user, X)` and `rbac.has_permission(user, X)`.
    Does not verify the call guards an abort -- a bare call that
    discards the result would still match. Acceptable heuristic: the
    presence of the call is a strong signal that the author intended
    to gate the route.
    """
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name) and sub.func.id == "has_permission":
                return True
            if isinstance(sub.func, ast.Attribute) and sub.func.attr == "has_permission":
                return True
    return False


def _iter_route_functions():
    """Yield (relpath, funcname, lineno, coverage) for every route.

    `coverage` is one of: 'decorator', 'before_request', 'inline', None.
    None means the route has no detectable authz mechanism.
    """
    app_root = Path("app")
    for py in sorted(app_root.rglob("*.py")):
        try:
            source = py.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        try:
            tree = ast.parse(source, filename=str(py))
        except SyntaxError:
            continue

        file_has_gate = _file_has_before_request(tree)

        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            has_route = False
            has_decorator_authz = False
            for dec in node.decorator_list:
                name = _decorator_name(dec)
                if name is None:
                    continue
                if name in ROUTE_DECORATOR_NAMES:
                    has_route = True
                if name in AUTHZ_DECORATORS:
                    has_decorator_authz = True
            if not has_route:
                continue

            if has_decorator_authz:
                coverage = "decorator"
            elif file_has_gate:
                coverage = "before_request"
            elif _function_has_inline_permission(node):
                coverage = "inline"
            else:
                coverage = None

            yield py.as_posix(), node.name, node.lineno, coverage


def _collect_violations():
    violations = []
    for relpath, funcname, lineno, coverage in _iter_route_functions():
        if coverage is not None:
            continue
        if (relpath, funcname) in EXEMPT_ROUTES:
            continue
        violations.append((relpath, funcname, lineno))
    return violations


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_diagnostic_route_inventory():
    """Diagnostic-only. Prints the full route inventory, broken down by
    coverage mechanism. Run with:

        pytest tests/architecture/test_route_authz_coverage.py -k diagnostic -v -s

    to see what needs populating in EXEMPT_ROUTES. Refresh whenever a
    new blueprint is added or the decorator surface changes."""
    inventory = list(_iter_route_functions())
    by_coverage = {"decorator": 0, "before_request": 0, "inline": 0, None: 0}
    for _, _, _, cov in inventory:
        by_coverage[cov] = by_coverage.get(cov, 0) + 1

    print(f"\nTotal route handlers: {len(inventory)}")
    print(f"  decorator:      {by_coverage['decorator']}")
    print(f"  before_request: {by_coverage['before_request']}")
    print(f"  inline:         {by_coverage['inline']}")
    print(f"  UNCOVERED:      {by_coverage[None]}")

    print("\nUNCOVERED routes:")
    for relpath, funcname, lineno, cov in inventory:
        if cov is not None:
            continue
        status = "EXEMPT" if (relpath, funcname) in EXEMPT_ROUTES else "GAP"
        print(f"  [{status}] {relpath}:{lineno}  def {funcname}(...)")

    pytest.skip("diagnostic-only; see printed inventory above")


def test_all_routes_have_authz_coverage():
    """Every route must have authz coverage via one of the four
    mechanisms, or be explicitly exempted above."""
    violations = _collect_violations()
    if violations:
        lines = ["Routes without authz coverage and not on EXEMPT_ROUTES:"]
        for relpath, funcname, lineno in violations:
            lines.append(f"  {relpath}:{lineno}  def {funcname}(...)")
        lines.append("")
        lines.append("Add one of:")
        lines.append("  - @require_permission (or @api_require_permission)")
        lines.append("  - a bp.before_request authz gate on the blueprint")
        lines.append("  - an inline has_permission(...) call in the body")
        lines.append("  - @portal_login_required for portal member routes")
        lines.append("or add an entry to EXEMPT_ROUTES above with a reason.")
        pytest.fail("\n".join(lines))


def test_no_programmatic_route_registration():
    """The codebase should not use add_url_rule; all routes go through
    @X.route(...) so the AST scan above can see them."""
    offenders = []
    for py in sorted(Path("app").rglob("*.py")):
        source = py.read_text(encoding="utf-8")
        if "add_url_rule" in source:
            offenders.append(py.as_posix())
    assert offenders == [], (
        "add_url_rule found in: "
        + ", ".join(offenders)
        + ". Route via @X.route(...) so test_route_authz_coverage can see it."
    )
