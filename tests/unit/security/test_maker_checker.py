"""Unit tests for app.core.security.maker_checker.validate_approver.

Covers the four ADR-0025 §D4-D7 refusal paths plus the happy path.
Cross-tenant approver is deferred to integration tests (same code path
as "user not found" from _verify_credentials' perspective).
"""

from contextlib import contextmanager

import pytest

from app.core.security.maker_checker import ApproverError, validate_approver
from app.core.tenancy.context import clear_tenant, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.identity.models import Role, User


@contextmanager
def _in_tenant(app, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        try:
            yield
        finally:
            clear_tenant()


def _make_user(app, tenant, *, username, role_name, password="test-password-1"):
    with _in_tenant(app, tenant):
        role = Role.query.filter_by(name=role_name, tenant_id=None).first()
        assert role is not None, f"missing role: {role_name}"
        u = User.query.filter_by(tenant_id=tenant["id"], username=username).first()
        if u is None:
            u = User(
                tenant_id=tenant["id"],
                username=username,
                email=f"{username}@acme.ug",
                role_id=role.id,
                active=True,
            )
            u.set_password(password)
            db.session.add(u)
        else:
            u.active = True
            u.deleted_at = None
            u.failed_logins = 0
            u.locked_until = None
            u.role_id = role.id
            u.set_password(password)
        db.session.commit()
        return u.id


# Approver needs "transactions.approve". Per rbac.py
# _PHASE3_TRANSACTIONS_PERMISSIONS, that's tenant_admin + manager.
PERM = "transactions.approve"


def test_no_credentials_raises_approval_required(app, tenant):
    with _in_tenant(app, tenant):
        with pytest.raises(ApproverError) as exc:
            validate_approver(
                tenant_id=tenant["id"],
                originator_user_id=999,
                required_permission=PERM,
                approver_username=None,
                approver_password=None,
            )
        assert exc.value.code == "approval_required"


def test_wrong_password_raises_invalid_credentials(app, tenant):
    _ = _make_user(app, tenant, username="mc_app1", role_name="manager")
    with _in_tenant(app, tenant):
        with pytest.raises(ApproverError) as exc:
            validate_approver(
                tenant_id=tenant["id"],
                originator_user_id=999,
                required_permission=PERM,
                approver_username="mc_app1",
                approver_password="wrong-password",
            )
        assert exc.value.code == "approval_invalid_credentials"


def test_nonexistent_user_raises_invalid_credentials(app, tenant):
    with _in_tenant(app, tenant):
        with pytest.raises(ApproverError) as exc:
            validate_approver(
                tenant_id=tenant["id"],
                originator_user_id=999,
                required_permission=PERM,
                approver_username="does_not_exist",
                approver_password="test-password-1",
            )
        assert exc.value.code == "approval_invalid_credentials"


def test_self_approval_raises_refused(app, tenant):
    approver_id = _make_user(app, tenant, username="mc_self", role_name="manager")
    with _in_tenant(app, tenant):
        with pytest.raises(ApproverError) as exc:
            validate_approver(
                tenant_id=tenant["id"],
                originator_user_id=approver_id,
                required_permission=PERM,
                approver_username="mc_self",
                approver_password="test-password-1",
            )
        assert exc.value.code == "self_approval_refused"


def test_without_permission_raises_lacks_permission(app, tenant):
    # teller doesn't hold transactions.approve
    _make_user(app, tenant, username="mc_teller", role_name="teller")
    with _in_tenant(app, tenant):
        with pytest.raises(ApproverError) as exc:
            validate_approver(
                tenant_id=tenant["id"],
                originator_user_id=999,
                required_permission=PERM,
                approver_username="mc_teller",
                approver_password="test-password-1",
            )
        assert exc.value.code == "approver_lacks_permission"


def test_valid_approver_returns_id(app, tenant):
    approver_id = _make_user(app, tenant, username="mc_mgr", role_name="manager")
    with _in_tenant(app, tenant):
        result = validate_approver(
            tenant_id=tenant["id"],
            originator_user_id=999,  # different from approver
            required_permission=PERM,
            approver_username="mc_mgr",
            approver_password="test-password-1",
        )
    assert result == approver_id
