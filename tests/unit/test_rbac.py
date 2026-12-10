"""Unit tests for app.core.security.rbac."""

import pytest

from app.core.security.rbac import (
    ROLE_PERMISSIONS,
    _expand,
    has_permission,
    user_permissions,
)


class _FakeRole:
    def __init__(self, name):
        self.name = name


class _FakeUser:
    def __init__(self, role_name):
        self.role = _FakeRole(role_name) if role_name else None


# ---------------------------------------------------------------------------
# _expand
# ---------------------------------------------------------------------------


def test_expand_wildcard():
    assert _expand(["*"]) == {"*"}


def test_expand_prefix_wildcard():
    result = _expand(["savings.*"])
    assert "savings.*" in result
    assert "savings" in result


def test_expand_plain_permission():
    assert _expand(["savings.deposit"]) == {"savings.deposit"}


def test_expand_empty():
    assert _expand([]) == set()


# ---------------------------------------------------------------------------
# platform_admin — ADR-0017 role split
# ---------------------------------------------------------------------------


def test_platform_admin_has_explicit_platform_permissions():
    user = _FakeUser("platform_admin")
    perms = user_permissions(user)

    # The explicit platform permissions are held.
    assert "platform.admin" in perms
    assert "platform.tenants.read" in perms
    assert "platform.tenants.write" in perms
    assert "platform.impersonate" in perms
    assert "plans.read" in perms
    assert "billing.read" in perms

    # `*.read` is deliberately NOT held. Platform staff reach tenant
    # data through impersonation (audited, consented, session-scoped),
    # not by browsing. See ADR-0017 §D4 and the RBAC module docstring.
    assert "*.read" not in perms


def test_platform_admin_has_no_universal_wildcard():
    """ADR-0017: the platform_admin role does NOT hold the universal wildcard.

    The wildcard is unauditable. Platform staff get an explicit list so
    that least-privilege refinements are possible and so that the
    "no routine read of tenant data" principle (ADR-0017 D5) is enforced.
    """
    user = _FakeUser("platform_admin")
    perms = user_permissions(user)
    assert "*" not in perms


def test_platform_admin_is_scoped_to_platform_resources():
    """Platform admins do NOT have read access to tenant resources.

    The `*.read` wildcard was removed from the platform_admin role
    because it silently widened the platform staff's scope into
    tenant data and bypassed the consent gate that ADR-0017 §D5
    relies on. Platform staff reach tenant data through the audited
    impersonation flow instead.
    """
    user = _FakeUser("platform_admin")

    # Platform-side capabilities — granted explicitly.
    assert has_permission(user, "platform.admin")
    assert has_permission(user, "platform.tenants.read")
    assert has_permission(user, "platform.tenants.write")
    assert has_permission(user, "platform.impersonate")
    assert has_permission(user, "plans.read")
    assert has_permission(user, "plans.write")
    assert has_permission(user, "billing.read")
    assert has_permission(user, "billing.write")

    # Tenant read — NOT granted.
    assert not has_permission(user, "savings.read")
    assert not has_permission(user, "shares.read")
    assert not has_permission(user, "members.read")
    assert not has_permission(user, "loans.read")
    assert not has_permission(user, "accounting.read")
    assert not has_permission(user, "audit.read")
    assert not has_permission(user, "cash.read")

    # No write access to tenant data (also not granted).
    assert not has_permission(user, "savings.deposit")
    assert not has_permission(user, "loans.disburse")

    # No access to arbitrary non-existent permissions.
    assert not has_permission(user, "anything.at.all")


# ---------------------------------------------------------------------------
# tenant_admin — ADR-0017 removed plans.* and billing.*
# ---------------------------------------------------------------------------


def test_tenant_admin_owns_tenant_scoped_resources():
    user = _FakeUser("tenant_admin")
    perms = user_permissions(user)
    assert "tenant.*" in perms
    assert "tenant" in perms
    assert "user.write" in perms
    assert "branches.write" in perms


def test_tenant_admin_no_longer_owns_plans_and_billing():
    """ADR-0017 moved plans.* and billing.* to platform_admin."""
    user = _FakeUser("tenant_admin")
    perms = user_permissions(user)
    assert "plans.read" not in perms
    assert "plans.write" not in perms
    assert "billing.read" not in perms
    assert "billing.write" not in perms


def test_tenant_admin_has_no_platform_permissions():
    """ADR-0017: tenant admins cannot access platform resources."""
    user = _FakeUser("tenant_admin")
    assert not has_permission(user, "platform.admin")
    assert not has_permission(user, "platform.tenants.write")
    assert not has_permission(user, "platform.users.write")
    assert not has_permission(user, "platform.impersonate")


# ---------------------------------------------------------------------------
# Other roles
# ---------------------------------------------------------------------------


def test_manager_can_manage_savings():
    user = _FakeUser("manager")
    perms = user_permissions(user)
    assert "savings.*" in perms
    assert "loan.*" in perms


def test_teller_has_narrow_permissions():
    user = _FakeUser("teller")
    perms = user_permissions(user)
    assert "savings.deposit" in perms
    assert "savings.withdraw" in perms
    assert "loan.repay" in perms
    # Tellers cannot approve loans
    assert "loan.approve" not in perms


def test_auditor_read_only():
    user = _FakeUser("auditor")
    perms = user_permissions(user)
    assert "*.read" in perms
    # Auditor has no write permissions
    assert "savings.deposit" not in perms


def test_unknown_role_has_no_permissions():
    """
    An unknown role name gets no permissions (deny-by-default).
    This is safer than falling back to a default role.
    """
    user = _FakeUser("bogus_role")
    perms = user_permissions(user)
    assert perms == set()


def test_user_without_role_defaults_to_member():
    """
    A user with role=None is treated as a 'member' and gets that
    role's permissions. An *unknown* role name (e.g. "bogus") gets
    an empty set — see test_unknown_role_has_no_permissions.
    """
    user = _FakeUser(None)
    perms = user_permissions(user)
    assert perms == {"self.read"}


# ---------------------------------------------------------------------------
# has_permission — exact match
# ---------------------------------------------------------------------------


def test_teller_can_deposit():
    user = _FakeUser("teller")
    assert has_permission(user, "savings.deposit")


def test_teller_cannot_approve_loan():
    user = _FakeUser("teller")
    assert not has_permission(user, "loan.approve")


def test_member_can_only_read_self():
    user = _FakeUser("member")
    assert has_permission(user, "self.read")
    assert not has_permission(user, "savings.deposit")


# ---------------------------------------------------------------------------
# has_permission — wildcard matching
# ---------------------------------------------------------------------------


def test_manager_can_approve_loan():
    """
    Manager has "loan.*", which grants any "loan.<action>" permission
    via same-resource wildcard matching.
    """
    user = _FakeUser("manager")
    assert has_permission(user, "loan.approve")
    assert has_permission(user, "loan.disburse")
    assert has_permission(user, "loan.write_off")


def test_savings_wildcard_grants_specific():
    user = _FakeUser("manager")
    assert has_permission(user, "savings.deposit")
    assert has_permission(user, "savings.withdraw")
    assert has_permission(user, "savings.interest.post")


def test_member_wildcard_grants_specific():
    user = _FakeUser("manager")
    assert has_permission(user, "member.read")
    assert has_permission(user, "member.write")


def test_auditor_read_wildcard_grants_any_read():
    """
    Auditor has "*.read", which grants "<resource>.read" for any
    *tenant* resource.
    """
    user = _FakeUser("auditor")
    assert has_permission(user, "savings.read")
    assert has_permission(user, "loan.read")
    assert has_permission(user, "member.read")
    assert has_permission(user, "report.read")


def test_auditor_read_wildcard_does_not_grant_platform_reads():
    """The `*.read` wildcard is tenant-scoped.

    Platform resources — `platform.*`, `plans.*`, `billing.*` — are
    never granted by the wildcard. See ADR-0017 §D4 and the RBAC
    module docstring.
    """
    user = _FakeUser("auditor")
    assert not has_permission(user, "platform.tenants.read")
    assert not has_permission(user, "platform.users.read")
    assert not has_permission(user, "plans.read")
    assert not has_permission(user, "billing.read")


def test_auditor_cannot_write():
    user = _FakeUser("auditor")
    assert not has_permission(user, "savings.deposit")
    assert not has_permission(user, "loan.approve")
    assert not has_permission(user, "member.write")


# ---------------------------------------------------------------------------
# Group Edition roles
# ---------------------------------------------------------------------------


def test_group_secretary_can_transact():
    user = _FakeUser("group_secretary")
    assert has_permission(user, "group.transact")
    assert has_permission(user, "group.read")
    assert has_permission(user, "member.read")


def test_group_secretary_cannot_touch_cashbox():
    """The cashbox is the treasurer's job."""
    user = _FakeUser("group_secretary")
    assert not has_permission(user, "group.cashbox")


def test_group_treasurer_can_touch_cashbox():
    user = _FakeUser("group_treasurer")
    assert has_permission(user, "group.cashbox")


def test_group_chair_can_do_anything_in_group():
    user = _FakeUser("group_chair")
    assert has_permission(user, "group.approve")
    assert has_permission(user, "group.shareout")


# ---------------------------------------------------------------------------
# ROLE_PERMISSIONS coverage
# ---------------------------------------------------------------------------


def test_all_system_roles_have_permissions():
    expected_roles = {
        "platform_admin",
        "tenant_admin",
        "manager",
        "accountant",
        "loan_officer",
        "teller",
        "auditor",
        "member",
        "group_chair",
        "group_secretary",
        "group_treasurer",
    }
    assert expected_roles.issubset(set(ROLE_PERMISSIONS.keys()))


@pytest.mark.parametrize(
    "role",
    [
        "platform_admin",
        "tenant_admin",
        "manager",
        "accountant",
        "loan_officer",
        "teller",
        "auditor",
        "member",
        "group_chair",
        "group_secretary",
        "group_treasurer",
    ],
)
def test_every_role_has_at_least_one_permission(role):
    assert len(ROLE_PERMISSIONS[role]) >= 1


# ---------------------------------------------------------------------------
# Cross-role sanity: no role holds the universal wildcard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role",
    [
        "platform_admin",
        "tenant_admin",
        "manager",
        "accountant",
        "loan_officer",
        "teller",
        "auditor",
        "member",
        "group_chair",
        "group_secretary",
        "group_treasurer",
    ],
)
def test_no_role_holds_the_universal_wildcard(role):
    """No role holds `*`.

    Not even platform_admin. Its explicit list is broad but bounded.
    The universal wildcard is unauditable and is not granted to any
    system role.
    """
    user = _FakeUser(role)
    assert "*" not in user_permissions(user)


def test_auditor_denied_members_pii_read():
    """[103] regression: auditor's `*.read` must not match multi-
    segment permissions like `members.pii.read`. `has_permission`
    splits on the first dot, so resource is `"members"` -- the
    wildcard `*.read` cannot match."""
    user = _FakeUser("auditor")
    assert not has_permission(user, "members.pii.read")


def test_manager_can_read_members_pii():
    """Positive counterpart: manager holds `members.pii.read`
    explicitly. Guards against a future tightening of the deny-
    list accidentally removing manager sight."""
    user = _FakeUser("manager")
    assert has_permission(user, "members.pii.read")


def test_accountant_can_read_members_pii():
    """[107] accountant holds `members.pii.read` explicitly.
    Aligns web-route sight with `_PII_READ_ROLES` in
    app/api/v1/routes/members.py:48 and docs/08_security.md:268-269.
    Prior to this grant, accountant was in the API reveal gate but
    not the RBAC role map -- a divergent dual-source-of-truth for
    PII viewing."""
    user = _FakeUser("accountant")
    assert has_permission(user, "members.pii.read")


def test_ROLES_WITH_PII_READ_derived_from_role_permissions():
    """[107-b] structural invariant: ROLES_WITH_PII_READ is computed from
    ROLE_PERMISSIONS named grants. A future hardcode that diverges from the
    RBAC map is caught here -- the [107] silent-divergence failure class."""
    from app.core.security.rbac import ROLE_PERMISSIONS, ROLES_WITH_PII_READ

    expected = frozenset(r for r, perms in ROLE_PERMISSIONS.items() if "members.pii.read" in perms)
    assert expected == ROLES_WITH_PII_READ


def test_ROLES_WITH_PII_READ_matches_documented_policy():
    """[107-b] policy invariant: the derivation yields exactly the three
    roles documented at docs/08_security.md:268-271 (tenant_admin, manager,
    accountant). A drift in ROLE_PERMISSIONS fails here loudly rather than
    silently widening or narrowing the API PII gate."""
    from app.core.security.rbac import ROLES_WITH_PII_READ

    assert frozenset({"tenant_admin", "manager", "accountant"}) == ROLES_WITH_PII_READ


def test_loan_officer_holds_loans_read_plural():
    """[109] regression: loan_officer must hold loans.read (plural).

    The dashboard quick-link gate at dashboard/index.html:97 checks
    has_perm("loans.read"). [109] filed at s54 was based on the
    pre-Phase4 placeholder (singular-only in initial ROLE_PERMISSIONS).
    The _PHASE4_LOANS_PERMISSIONS merge at rbac.py:774-785 grants the
    plural form. If this test ever fails, the quick-link regresses to
    invisible for loan_officers.
    """
    user = _FakeUser("loan_officer")
    assert has_permission(user, "loans.read")
