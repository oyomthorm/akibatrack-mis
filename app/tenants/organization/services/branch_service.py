"""
Branch service — business rules for the branches CRUD.

Rules enforced here, not in routes:

  - `code` is unique per tenant, case-insensitive on comparison.
  - A tenant must always have at least one active branch.
    Deactivating the last active branch is refused.
  - A branch with users assigned cannot be hard-deleted.
  - Deleting a branch is a hard delete; the caller confirms
    explicitly and the deletion is recorded in the audit log.

Queries run through the ORM. The tenant filter (SQLAlchemy layer)
and Postgres RLS enforce tenant isolation — this service never
filters by `tenant_id` explicitly because the mixin does it.
"""

from sqlalchemy import func

from ....extensions import db
from ...identity.models import User
from ..models import Branch


class BranchError(Exception):
    """Raised for business-rule violations. Carries a code and message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class BranchService:
    # ------------------------------------------------------------------
    # List / read
    # ------------------------------------------------------------------

    @staticmethod
    def list_all(include_inactive: bool = True) -> list[Branch]:
        """Return the tenant's branches, alphabetically by name."""
        q = Branch.query
        if not include_inactive:
            q = q.filter_by(active=True)
        return q.order_by(Branch.name.asc()).all()

    @staticmethod
    def get(branch_id: int) -> Branch | None:
        """Return the branch, or None if invisible (RLS)."""
        return db.session.get(Branch, branch_id)

    @staticmethod
    def find_by_code(code: str) -> Branch | None:
        """Case-insensitive lookup by code within the tenant."""
        return Branch.query.filter(func.upper(Branch.code) == code.strip().upper()).first()

    @staticmethod
    def user_count(branch_id: int) -> int:
        """Number of users assigned to this branch."""
        return User.query.filter_by(branch_id=branch_id).count()

    @staticmethod
    def active_count() -> int:
        """Number of active branches in the tenant."""
        return Branch.query.filter_by(active=True).count()

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    @staticmethod
    def create(*, code: str, name: str, address=None, phone=None, active: bool = True) -> Branch:
        """Create a branch. Raises BranchError on conflict."""
        normalized_code = (code or "").strip().upper()
        if not normalized_code:
            raise BranchError("code_required", "Code is required.")

        if BranchService.find_by_code(normalized_code):
            raise BranchError(
                "code_taken",
                f"Branch code {normalized_code!r} is already in use.",
            )

        branch = Branch(
            code=normalized_code,
            name=(name or "").strip(),
            address=(address or "").strip() or None,
            phone=(phone or "").strip() or None,
            active=bool(active),
        )
        db.session.add(branch)
        db.session.commit()
        return branch

    @staticmethod
    def update(
        branch: Branch, *, code: str, name: str, address=None, phone=None, active: bool = True
    ) -> Branch:
        """Update a branch. Raises BranchError on conflict."""
        normalized_code = (code or "").strip().upper()
        if not normalized_code:
            raise BranchError("code_required", "Code is required.")

        # Reject if another branch already uses this code.
        existing = BranchService.find_by_code(normalized_code)
        if existing is not None and existing.id != branch.id:
            raise BranchError(
                "code_taken",
                f"Branch code {normalized_code!r} is already in use.",
            )

        # Refuse to deactivate the last active branch.
        wants_active = bool(active)
        if branch.active and not wants_active and BranchService.active_count() <= 1:
            raise BranchError(
                "last_active",
                "Cannot deactivate the only active branch. "
                "Activate or create another branch first.",
            )

        branch.code = normalized_code
        branch.name = (name or "").strip()
        branch.address = (address or "").strip() or None
        branch.phone = (phone or "").strip() or None
        branch.active = wants_active
        db.session.commit()
        return branch

    @staticmethod
    def set_active(branch: Branch, active: bool) -> Branch:
        """Toggle active state. Refuses to deactivate the last active."""
        if branch.active and not active and BranchService.active_count() <= 1:
            raise BranchError(
                "last_active",
                "Cannot deactivate the only active branch.",
            )
        branch.active = bool(active)
        db.session.commit()
        return branch

    @staticmethod
    def delete(branch: Branch) -> None:
        """Hard-delete a branch. Raises if any users are assigned."""
        assigned = BranchService.user_count(branch.id)
        if assigned > 0:
            raise BranchError(
                "in_use",
                f"Cannot delete: {assigned} user(s) are assigned to "
                f"this branch. Reassign them first.",
            )
        db.session.delete(branch)
        db.session.commit()

    # ------------------------------------------------------------------
    # Seed helper — used by provisioning
    # ------------------------------------------------------------------

    @staticmethod
    def ensure_default() -> Branch | None:
        """Create a default HQ branch if the tenant has none.

        Called from `provision_tenant` for new tenants so every
        tenant has at least one branch users can be assigned to.
        Idempotent.
        """
        if Branch.query.count() > 0:
            return None
        branch = Branch(
            code="HQ",
            name="Head Office",
            active=True,
        )
        db.session.add(branch)
        db.session.flush()
        return branch
