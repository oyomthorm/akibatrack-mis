"""
Role service.

Provides the idempotent seeding of the system role catalogue. Called
by ``flask seed-platform`` and by the test fixture
``app/conftest.py:_seed_baseline``.

System roles are shared across tenants (``tenant_id = NULL``). They are
defined in ``app/core/security/rbac.py:SYSTEM_ROLES``. The DB row is a
catalogue entry; the permissions attached to each role live in
``rbac.ROLE_PERMISSIONS``, in code, not in the DB. See ADR-0011.
"""

from __future__ import annotations

from ....core.security.rbac import SYSTEM_ROLES
from ....extensions import db
from ..models import Role

#: Short description shown in the UI for each system role.
#: Kept here rather than in the DB because these are copy, not data.
_ROLE_DESCRIPTIONS = {
    "platform_admin": "SaaS operator. Manages tenants, plans, billing, and platform staff.",
    "tenant_admin": "Administers a single tenant: users, branches, and settings.",
    "manager": "SACCO manager. Approves loans, oversees operations, sees reports.",
    "accountant": "Runs the books. Full access to accounting and reports.",
    "loan_officer": "Appraises and follows up loans. Read-only on members and savings.",
    "teller": "Day-to-day cashier. Deposits, withdrawals, and loan repayments.",
    "auditor": "Read-only access to every tenant resource.",
    "member": "Self-service. Sees only their own records.",
    "group_chair": "Chairperson of a savings group.",
    "group_secretary": "Records meetings, contributions, and fines.",
    "group_treasurer": "Holds the cash box. Reconciles at each meeting.",
}


class RoleService:
    """System role catalogue management."""

    @staticmethod
    def ensure_system_roles() -> int:
        """Create any missing system roles. Returns the number created.

        Idempotent. Safe to call from migrations, CLI, and the test
        fixture. Updates the description if a role already exists but
        the description has changed in code (helps when copy is
        refined between releases).
        """
        created = 0
        for name in SYSTEM_ROLES:
            row = db.session.query(Role).filter(Role.name == name, Role.tenant_id.is_(None)).first()
            if row is None:
                row = Role(
                    name=name,
                    tenant_id=None,
                    description=_ROLE_DESCRIPTIONS.get(name),
                )
                db.session.add(row)
                created += 1
            else:
                # Keep descriptions in sync with the code.
                desired = _ROLE_DESCRIPTIONS.get(name)
                if desired and row.description != desired:
                    row.description = desired

        if created:
            db.session.commit()
        else:
            db.session.commit()

        return created

    @staticmethod
    def list_system_roles() -> list[Role]:
        """All system roles, ordered by name."""
        return list(
            db.session.query(Role).filter(Role.tenant_id.is_(None)).order_by(Role.name).all()
        )
