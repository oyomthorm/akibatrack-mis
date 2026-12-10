"""
Permission strings for the platform admin console.

The mapping to roles lives in ``app/core/security/rbac.py`` — the
``platform_admin`` role. This module declares the string constants so
that routes and tests refer to them by name.

See ADR-0017 for the role split.
"""

# Full access to the platform admin console.
PLATFORM_ADMIN = "platform.admin"

# Tenant lifecycle.
PLATFORM_TENANTS_READ = "platform.tenants.read"
PLATFORM_TENANTS_WRITE = "platform.tenants.write"

# Platform staff management.
PLATFORM_USERS_READ = "platform.users.read"
PLATFORM_USERS_WRITE = "platform.users.write"

# Impersonation.
PLATFORM_IMPERSONATE = "platform.impersonate"


#: Every permission declared by this module. Imported by the RBAC
#: consistency test in ``tests/integration/test_platform_admin.py`` to
#: assert that the strings here and the ``platform_admin`` entry in
#: ``rbac.ROLE_PERMISSIONS`` stay in sync.
ALL_PLATFORM_PERMISSIONS: frozenset[str] = frozenset(
    {
        PLATFORM_ADMIN,
        PLATFORM_TENANTS_READ,
        PLATFORM_TENANTS_WRITE,
        PLATFORM_USERS_READ,
        PLATFORM_USERS_WRITE,
        PLATFORM_IMPERSONATE,
    }
)
