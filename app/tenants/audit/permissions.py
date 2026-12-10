"""
Permission strings for the audit module.

Blueprints declare their permissions here; the central mapping lives
in `app/core/security/rbac.py`. Never hard-code role names in routes.
"""

AUDIT_READ = "audit.read"
AUDIT_VERIFY = "audit.verify"
