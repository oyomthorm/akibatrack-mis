"""Permission constants for the Members module.

These string constants are declared here so that routes and services
reference them by name. They are mapped to roles in
`app/core/security/rbac.py`. See docs/04_functional_spec_sacco.md
section 12.
"""

MEMBERS_READ = "members.read"
MEMBERS_WRITE = "members.write"
MEMBERS_DELETE = "members.delete"
MEMBERS_IMPORT = "members.import"
MEMBERS_PII_READ = "members.pii.read"
MEMBERS_PII_EXPORT = "members.pii.export"
MEMBERS_PII_ERASE = "members.pii.erase"
MEMBERS_PII_ESCROW_READ = "members.pii.escrow.read"


ALL = (
    MEMBERS_READ,
    MEMBERS_WRITE,
    MEMBERS_DELETE,
    MEMBERS_IMPORT,
    MEMBERS_PII_READ,
    MEMBERS_PII_EXPORT,
    MEMBERS_PII_ERASE,
    MEMBERS_PII_ESCROW_READ,
)
