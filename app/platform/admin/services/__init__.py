"""
Services for the platform admin console.

- ``admin_service`` — tenant list, metrics, suspend, exit, plan change.
- ``impersonation_service`` — start/stop impersonation with audit.
- ``platform_user_service`` — CRUD for platform staff accounts.

Each service is a thin coordinator over the existing services in
``app.platform.tenants``, ``app.platform.plans``, and
``app.tenants.identity``. No business logic duplication: this package
orchestrates cross-module operations and writes audit rows.
"""
