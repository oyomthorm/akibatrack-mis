"""
Role-based access control.

Every user has exactly one role. Every role maps to a set of
permission strings. Routes declare the permission they require via
`@require_permission(...)`. `rbac.py` is the single source of truth
for the mapping.

Permission strings use `<resource>.<action>`, e.g. `savings.deposit`.
Two wildcard forms are supported:
  - Trailing wildcard: `savings.*` matches any `savings.<action>`.
  - Leading wildcard:  `*.read` matches any tenant resource's read
                       action, but NOT platform-scoped resources
                       (`platform.*`, `plans.*`, `billing.*`).

The `*.read` restriction exists because a tenant-scoped auditor
holds `*.read` to see every tenant module, but should never see the
platform's commercial data. Platform reads are always explicit
(`plans.read`, `billing.read`, `platform.tenants.read`). See
ADR-0017 §D4.

Deny-by-default: a user with no role, or with an unknown role, has no
permissions. A user whose `role` attribute is `None` is treated as
`member`.

See ADR-0017 for the platform_admin vs tenant_admin split.
"""

from functools import wraps

from flask import abort
from flask_login import current_user

# ===========================================================================
# Role → permissions map
# ===========================================================================

#: Resources that a `*.read` wildcard must never match. Platform
#: reads are granted explicitly on the platform_admin role.
_PLATFORM_ONLY_RESOURCES = frozenset({"platform", "plans", "billing"})


ROLE_PERMISSIONS: dict[str, list[str]] = {
    # --- Platform staff ---------------------------------------------------
    "platform_admin": [
        "platform.admin",
        "platform.tenants.read",
        "platform.tenants.write",
        "platform.users.read",
        "platform.users.write",
        "platform.impersonate",
        "plans.read",
        "plans.write",
        "billing.read",
        "billing.write",
        # No `*.read`. Platform staff reach tenant data through
        # impersonation (audited, consented, session-scoped), not by
        # browsing the tenant UI. Granting read on every resource
        # silently widens the platform admin's effective scope and
        # bypasses the consent gate that ADR-0017 §D5 relies on.
    ],
    # --- Tenant roles -----------------------------------------------------
    "tenant_admin": [
        "tenant.*",
        "user.write",
        "user.session.revoke",
        "branches.read",
        "branches.write",
        "features.read",
        "features.write",
        "audit.read",
        "audit.verify",
        "report.*",
        "features.read",
        "features.write",
        "members.read",
        "members.write",
        "members.delete",
        "members.import",
        "members.pii.read",
    ],
    "manager": [
        "member.*",
        "savings.*",
        "loan.*",
        "report.*",
        "user.read",
        "branches.read",
        "branches.write",
        "audit.read",
        "features.read",
        "members.read",
        "members.write",
        "members.delete",
        "members.import",
        "members.pii.read",
    ],
    "accountant": [
        "accounting.*",
        "report.*",
        "branches.read",
        "audit.read",
        "members.read",
        "members.pii.read",
    ],
    "loan_officer": [
        "member.read",
        "savings.read",
        "loan.read",
        "loan.apply",
        "members.read",
        # members.write is granted so a loan officer can create a
        # member on the spot during an application. members.import is
        # deliberately withheld: bulk import is a data-quality-sensitive
        # operation that belongs to manager-and-above. See ADR-0020 for
        # the numbering contract a bulk import must satisfy.
        "members.write",
    ],
    "teller": [
        "member.read",
        "savings.deposit",
        "savings.withdraw",
        "loan.repay",
        "members.read",
    ],
    # The auditor holds `*.read` — read on every tenant resource. The
    # wildcard is deliberately restricted by `has_permission` so it
    # does NOT grant `plans.read`, `billing.read`, or any other
    # platform-scoped read. See `_PLATFORM_ONLY_RESOURCES`.
    "auditor": [
        "*.read",
        "audit.verify",
    ],
    "member": [
        "self.read",
    ],
    # --- Group Edition roles ---------------------------------------------
    "group_chair": [
        "group.*",
        "member.read",
        # Staff permission for the /members/ list route (MEMBERS_READ in
        # app/tenants/members/permissions.py). `member.read` (singular)
        # is the self-service permission for reading own record; the
        # plural form gates every route on the members blueprint. Both
        # are needed for a group officer to see the Members list.
        "members.read",
    ],
    "group_secretary": [
        "group.transact",
        "group.read",
        "member.read",
        "members.read",
    ],
    "group_treasurer": [
        "group.transact",
        "group.cashbox",
        "group.read",
        "member.read",
        "members.read",
    ],
}


#: The system roles, in a stable order, for seeding and UI.
SYSTEM_ROLES: tuple[str, ...] = (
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
)


#: Roles a tenant administrator may assign to a user in their own tenant.
#:
#: `platform_admin` is excluded — no tenant can create a platform admin.
ASSIGNABLE_ROLES: tuple[str, ...] = tuple(r for r in SYSTEM_ROLES if r != "platform_admin")


#: Roles that must use 2FA. Members and group roles do not.
# Derived from ROLE_PERMISSIONS -- do not hardcode. [107-b] s100.
# Named grant check only (no wildcard expansion). See [107] s98 for
# the divergence failure class this eliminates.
ROLES_WITH_PII_READ: frozenset[str] = frozenset(
    role for role, perms in ROLE_PERMISSIONS.items() if "members.pii.read" in perms
)


PRIVILEGED_ROLES: frozenset[str] = frozenset(
    {
        "tenant_admin",
        "manager",
        "accountant",
        "platform_admin",
    }
)


# ===========================================================================
# Permission expansion
# ===========================================================================


def _expand(entries: list[str]) -> set[str]:
    """Turn a role's permission list into an effective permission set.

    Wildcard entries are expanded: `savings.*` also grants the bare
    `savings` permission; `*.read` grants `resource.read` for any
    resource. The wildcard string itself stays in the set so that
    `has_permission` can match it against specific requests.
    """
    out: set[str] = set()
    for entry in entries:
        if not isinstance(entry, str):
            # Defensive: reject anything that isn't a string. This
            # prevents the Ellipsis-style placeholder bug from
            # silently poisoning the permission set.
            continue
        out.add(entry)
        if entry.endswith(".*"):
            out.add(entry[:-2])  # "savings.*" also grants "savings"
    return out


def user_permissions(user) -> set[str]:
    """Compute the effective permission set for a user.

    A user with no role, or with an unknown role, gets no permissions.
    A user whose `role` attribute is `None` is treated as `member`.
    """
    if user is None:
        return set()

    role = getattr(user, "role", None)
    role_name = getattr(role, "name", None) if role is not None else None

    # A user with no role is treated as a plain member.
    if role_name is None:
        role_name = "member"

    perms = ROLE_PERMISSIONS.get(role_name)
    if perms is None:
        # Unknown role → deny by default.
        return set()

    return _expand(perms)


# --- Phase 6: Group Edition (VSLA) permissions ---
#
# ADR-0047 Permissions. Phase 0 (SYSTEM_ROLES block above) seeded
# group_chair/group_secretary/group_treasurer with either a group.*
# wildcard (chair) or explicit but sparse grants (secretary, treasurer
# each had "group.transact" and one other). The effective matrix from
# ADR-0047 needs secretary and treasurer to have their operational
# permissions. This block appends the ADR matrix onto the existing
# (list-typed) ROLE_PERMISSIONS values. No accounting.* or report.*
# grant — group tenants have no GL and the cashbox is the book of
# record (OQ-7).

_PHASE6_GROUP_PERMISSIONS = {
    "group_chair": [
        "group.read",
        "member.create",
        "member.edit",
        "group.cycle.manage",
        "group.cycle.start",
        "group.cycle.shareout",
        "group.meeting.schedule",
        "group.meeting.close",
        "group.meeting.minutes",
        "group.loan.approve",
        "group.loan.disburse",
        "group.fine.manage",
        "group.fine.waive",
        "group.fund.manage",
        "group.position.manage",
        "group.shareout.execute",
    ],
    "group_secretary": [
        "group.read",
        "member.create",
        "member.edit",
        "group.cycle.manage",
        "group.cycle.shareout",
        "group.meeting.schedule",
        "group.meeting.conduct",
        "group.meeting.close",
        "group.meeting.minutes",
        "group.loan.approve",
        "group.loan.disburse",
        "group.fine.waive",
        "group.shareout.execute",
    ],
    "group_treasurer": [
        "group.read",
        "group.cycle.shareout",
        "group.meeting.close",
        "group.cashbox.manage",
        "group.loan.disburse",
        "group.fund.manage",
        "group.shareout.execute",
    ],
}

for _g_role, _g_perms in _PHASE6_GROUP_PERMISSIONS.items():
    if _g_role not in ROLE_PERMISSIONS:
        ROLE_PERMISSIONS[_g_role] = list(_g_perms)
        continue
    _current = ROLE_PERMISSIONS[_g_role]
    if not isinstance(_current, list):
        _current = list(_current)
        ROLE_PERMISSIONS[_g_role] = _current
    _seen = set(_current)
    for _p in _g_perms:
        if _p not in _seen:
            _current.append(_p)
            _seen.add(_p)


# Phase 7.4c: notification admin UI permissions. The view_log permission
# (delivery log + usage dashboard) goes to every officer who can see
# SMS in their domain; manage_opt_in (preferences editor) goes to the
# top officer role of each edition.
_NOTIFICATION_PERMISSIONS = {
    "tenant_admin": [
        "notification.view_log",
        "notification.manage_opt_in",
    ],
    "manager": [
        "notification.view_log",
        "notification.manage_opt_in",
    ],
    "group_chair": [
        "notification.view_log",
        "notification.manage_opt_in",
    ],
    "group_secretary": [
        "notification.view_log",
    ],
    "group_treasurer": [
        "notification.view_log",
    ],
}

for _n_role, _n_perms in _NOTIFICATION_PERMISSIONS.items():
    if _n_role not in ROLE_PERMISSIONS:
        ROLE_PERMISSIONS[_n_role] = list(_n_perms)
        continue
    _current = ROLE_PERMISSIONS[_n_role]
    if not isinstance(_current, list):
        _current = list(_current)
        ROLE_PERMISSIONS[_n_role] = _current
    _seen = set(_current)
    for _p in _n_perms:
        if _p not in _seen:
            _current.append(_p)
            _seen.add(_p)


def has_permission(user, permission: str) -> bool:
    """True if `user` has `permission`.

    Matches three forms:
      - exact match: `"savings.deposit"` in the set
      - resource wildcard: `"savings.*"` in the set matches any
        `"savings.<action>"`
      - action wildcard: `"*.read"` in the set matches any
        `"<resource>.read"` **except** platform-scoped resources
        (`platform.*`, `plans.*`, `billing.*`).
    """
    perms = user_permissions(user)
    if permission in perms:
        return True

    if "." in permission:
        resource, action = permission.split(".", 1)

        # Trailing wildcard: `savings.*` grants `savings.<anything>`.
        if f"{resource}.*" in perms:
            return True

        # Leading wildcard: `*.read` is a tenant-scoped read wildcard.
        # It grants read on every tenant resource — savings, shares,
        # cash, members, accounting, audit, reports — but not on the
        # platform namespace. Platform reads are always explicit on
        # the platform_admin role. See ADR-0017 §D4.
        if f"*.{action}" in perms:
            return resource not in _PLATFORM_ONLY_RESOURCES

    return False


# ===========================================================================
# Route decorator
# ===========================================================================


def require_permission(permission: str):
    """Decorator: abort 403 unless the current user has `permission`.

    Usage:

        @bp.route("/new")
        @login_required
        @require_permission("members.write")
        def create():
            ...
    """

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not has_permission(current_user, permission):
                abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# Phase 3 — Accounting permissions
# ---------------------------------------------------------------------------

_PHASE3_ACCOUNTING_PERMISSIONS = {
    "tenant_admin": ["accounting.read"],
    "manager": ["accounting.read"],
}

for _role, _perms in _PHASE3_ACCOUNTING_PERMISSIONS.items():
    if _role not in ROLE_PERMISSIONS:
        continue
    _existing = ROLE_PERMISSIONS[_role]
    if isinstance(_existing, set):
        _existing.update(_perms)
    else:
        for _p in _perms:
            if _p not in _existing:
                _existing.append(_p)

del _role, _perms, _existing, _p

# ---------------------------------------------------------------------------
# Phase 3 — Savings permissions (Part 2a)
# ---------------------------------------------------------------------------
#
# The three permissions declared in
# ``app/tenants/savings/permissions.py``, granted to the roles named
# in ``docs/26_phase3_plan.md`` §9.
#
# Notes:
#   * ``manager`` already holds ``savings.*``, which subsumes all
#     three via ``has_permission``'s resource-wildcard branch. The
#     entries below are explicit intent, not new grants.
#   * ``teller`` currently carries the Phase 0 placeholders
#     ``savings.deposit`` / ``savings.withdraw``. Those stay;
#     ``savings.transact`` is added alongside because Part 3's
#     transaction routes will check the newer name.
#   * ``auditor`` already holds ``*.read``, so ``savings.read`` is
#     already effective. It is not listed below.
#   * ``platform_admin`` does not hold ``*.read``; it is deliberately
#     absent — plan §9 does not grant it savings write access. See
#     ADR-0018 for cross-tenant reads via impersonation.

_PHASE3_SAVINGS_PERMISSIONS = {
    "tenant_admin": [
        "savings.read",
        "savings.transact",
        "savings.product.manage",
    ],
    "manager": [
        "savings.read",
        "savings.transact",
        "savings.product.manage",
    ],
    "teller": [
        "savings.read",
        "savings.transact",
    ],
    "accountant": [
        "savings.read",
    ],
}

for _sav_role, _sav_perms in _PHASE3_SAVINGS_PERMISSIONS.items():
    if _sav_role not in ROLE_PERMISSIONS:
        continue
    _sav_bucket = ROLE_PERMISSIONS[_sav_role]
    if isinstance(_sav_bucket, set):
        _sav_bucket.update(_sav_perms)
    else:
        for _sav_perm in _sav_perms:
            if _sav_perm not in _sav_bucket:
                _sav_bucket.append(_sav_perm)

del _sav_role, _sav_perms, _sav_bucket, _sav_perm

# ---------------------------------------------------------------------------
# Phase 3 — Maker-checker approval permission (ADR-0025 §D5)
# ---------------------------------------------------------------------------
#
# ``transactions.approve`` is the second-person approval permission.
# Held by tenant_admin and manager, deliberately not by teller,
# loan_officer, or accountant. The narrow scope is the whole point of
# the control — see ADR-0025 §D5.

_PHASE3_TRANSACTIONS_PERMISSIONS = {
    "tenant_admin": ["transactions.approve"],
    "manager": ["transactions.approve"],
}

for _txn_role, _txn_perms in _PHASE3_TRANSACTIONS_PERMISSIONS.items():
    if _txn_role not in ROLE_PERMISSIONS:
        continue
    _txn_bucket = ROLE_PERMISSIONS[_txn_role]
    if isinstance(_txn_bucket, set):
        _txn_bucket.update(_txn_perms)
    else:
        for _txn_perm in _txn_perms:
            if _txn_perm not in _txn_bucket:
                _txn_bucket.append(_txn_perm)

del _txn_role, _txn_perms, _txn_bucket, _txn_perm


# ``regulatory.approve`` is the second-person approval permission for
# UMRA regulatory returns (ADR-0046 D3). Distinct from
# ``transactions.approve`` (savings) so a future tightening of one does
# not silently break the other. Same role scope as transactions.approve:
# tenant_admin and manager.
_PHASE9_REGULATORY_PERMISSIONS = {
    "tenant_admin": ["regulatory.approve", "regulatory.read"],
    "manager": ["regulatory.approve", "regulatory.read"],
    "accountant": ["regulatory.read"],
    "auditor": ["regulatory.read"],
}

for _reg_role, _reg_perms in _PHASE9_REGULATORY_PERMISSIONS.items():
    if _reg_role not in ROLE_PERMISSIONS:
        continue
    _reg_bucket = ROLE_PERMISSIONS[_reg_role]
    if isinstance(_reg_bucket, set):
        _reg_bucket.update(_reg_perms)
    else:
        for _reg_perm in _reg_perms:
            if _reg_perm not in _reg_bucket:
                _reg_bucket.append(_reg_perm)

del _reg_role, _reg_perms, _reg_bucket, _reg_perm


# ---------------------------------------------------------------------------
# Phase 3 — Shares permissions (Part 5)
# ---------------------------------------------------------------------------
#
# ``shares.override_minimum`` is deliberately held by tenant_admin only.
# ADR-0026 §D5 refers to the approver as "the manager" in its prose, but
# the permission list is authoritative: the below-minimum override is a
# by-law exception, and the SACCO's administrative head holds it. A
# tenant that wants managers to hold it can be granted the permission in
# a later ADR; the default is the narrowest scope.
#
# ``_PHASE3_SHARES_PERMISSIONS`` does not grant ``shares.dividend.*`` —
# those land in the dividend block below.

_PHASE3_SHARES_PERMISSIONS = {
    "tenant_admin": [
        "shares.read",
        "shares.transact",
        "shares.product.manage",
        "shares.override_minimum",
    ],
    "manager": [
        "shares.read",
        "shares.transact",
        "shares.product.manage",
    ],
    "teller": [
        "shares.read",
        "shares.transact",
    ],
    "accountant": [
        "shares.read",
    ],
}

for _sh_role, _sh_perms in _PHASE3_SHARES_PERMISSIONS.items():
    if _sh_role not in ROLE_PERMISSIONS:
        continue
    _sh_bucket = ROLE_PERMISSIONS[_sh_role]
    if isinstance(_sh_bucket, set):
        _sh_bucket.update(_sh_perms)
    else:
        for _sh_perm in _sh_perms:
            if _sh_perm not in _sh_bucket:
                _sh_bucket.append(_sh_perm)

del _sh_role, _sh_perms, _sh_bucket, _sh_perm

# ---------------------------------------------------------------------------
# Phase 3 — Cash permissions (Part 7, ADR-0027)
# ---------------------------------------------------------------------------

_PHASE3_CASH_PERMISSIONS = {
    "tenant_admin": [
        "cash.read",
        "cash.session.open",
        "cash.session.close",
        "cash.variance.override",
    ],
    "manager": [
        "cash.read",
        "cash.session.open",
        "cash.session.close",
        "cash.variance.override",
    ],
    "teller": [
        "cash.read",
        "cash.session.open",
        "cash.session.close",
    ],
    "accountant": [
        "cash.read",
    ],
    "auditor": [
        "cash.read",
    ],
}

for _cash_role, _cash_perms in _PHASE3_CASH_PERMISSIONS.items():
    if _cash_role not in ROLE_PERMISSIONS:
        continue
    _cash_bucket = ROLE_PERMISSIONS[_cash_role]
    if isinstance(_cash_bucket, set):
        _cash_bucket.update(_cash_perms)
    else:
        for _cash_perm in _cash_perms:
            if _cash_perm not in _cash_bucket:
                _cash_bucket.append(_cash_perm)

del _cash_role, _cash_perms, _cash_bucket, _cash_perm


# ---------------------------------------------------------------------------
# Phase 3 — Dividend permissions (Part 6a, ADR-0029 §D10)
# ---------------------------------------------------------------------------
#
# ``shares.dividend.declare`` is the board-only permission. Only
# tenant_admin holds it. There is no override: a dividend is a board
# resolution, not a transaction subject to a manager check.
#
# ``shares.dividend.read`` is a separate gate from ``shares.read`` so
# a SACCO can show the dividend register to managers, accountants,
# and auditors without granting declare. ``auditor`` already holds
# ``*.read`` which subsumes it; listing it explicitly documents
# intent, matching the shares and cash blocks above.

_PHASE3_DIVIDEND_PERMISSIONS = {
    "tenant_admin": [
        "shares.dividend.declare",
        "shares.dividend.read",
    ],
    "manager": [
        "shares.dividend.read",
    ],
    "accountant": [
        "shares.dividend.read",
    ],
    "auditor": [
        "shares.dividend.read",
    ],
}

for _div_role, _div_perms in _PHASE3_DIVIDEND_PERMISSIONS.items():
    if _div_role not in ROLE_PERMISSIONS:
        continue
    _div_bucket = ROLE_PERMISSIONS[_div_role]
    if isinstance(_div_bucket, set):
        _div_bucket.update(_div_perms)
    else:
        for _div_perm in _div_perms:
            if _div_perm not in _div_bucket:
                _div_bucket.append(_div_perm)

del _div_role, _div_perms, _div_bucket, _div_perm

# ---------------------------------------------------------------------------
# Phase 4 — Loans
# ---------------------------------------------------------------------------
#
# Per ADR-0032: loans.approve is tiered by amount. loans.restructure is
# separate from loans.writeoff — the two controls have different
# consequences and different audit meaning.
#
# Note on ``loan.*`` vs ``loans.*`` — ``manager`` carries the singular
# ``loan.*`` from the pre-Phase-4 catalogue, which matches
# ``loan.<action>`` but NOT ``loans.<action>``. The Phase 4 block below
# is the effective grant for ``loans.*`` — without it, no role holds
# ``loans.read`` and the Loans sidebar section is hidden for everyone
# except ``auditor`` (via the ``*.read`` wildcard).
#
# The same plural/singular mismatch applies to ``teller``: the Phase 0
# placeholder is ``loan.repay`` (singular), which does not match the
# Part 5 route's ``require_permission("loans.repay")``. The teller's
# ``loans.repay`` grant below is what makes the repayment route
# reachable; the singular placeholder is left in place (harmless, no
# route checks it) for historical continuity.
#
# Values are lists (not sets) to match the six Phase 3 blocks above.
# The walker's inner ``for _loan_perm in _loan_perms`` iterates each
# list, so ``_loan_perm`` is guaranteed to be bound by the ``del`` at
# the bottom — every list below is non-empty. If a future role needs
# an empty list, either place it after a non-empty role (so
# ``_loan_perm`` is bound from a prior iteration) or bind
# ``_loan_perm = None`` before the loop.

_PHASE4_LOANS_PERMISSIONS = {
    "tenant_admin": [
        "loans.read",
        # tenant_admin holds the full module permission set, matching
        # the pattern in savings, shares, and cash. Without loans.apply
        # a tenant admin cannot create an application on behalf of a
        # walk-in member, which is a normal SACCO workflow. ADR-0032
        # §D2 names loan_officer and manager as the *minimum* roles for
        # loans.apply; tenant_admin inherits by convention.
        "loans.apply",
        # ADR-0032 §D2 — the four-permission approval set. tenant_admin
        # can approve any size, review, and reject. See the §D2 table
        # correction committed alongside this block.
        "loans.review",
        "loans.approve",
        "loans.approve.large",
        "loans.reject",
        "loans.repay",  # ADR-0033, Phase 4 Part 5
        "loans.product.manage",
        "loans.disburse",
        "loans.writeoff",
        "loans.collateral.manage",  # Phase 10.1 (ADR-0053 D7)
        "loans.restructure",
    ],
    "manager": [
        "loans.read",
        "loans.apply",
        "loans.review",
        "loans.approve",
        "loans.approve.large",  # ADR-0032 §D2
        "loans.reject",  # ADR-0032 §D2
        "loans.repay",  # ADR-0033, Phase 4 Part 5
        "loans.product.manage",
        "loans.disburse",
        "loans.collateral.manage",  # Phase 10.1 (ADR-0053 D7)
        "loans.restructure",
    ],
    "loan_officer": [
        "loans.read",
        "loans.apply",
        "loans.review",
        "loans.approve",  # ADR-0032 §D2 (small loans only — no .large)
        "loans.reject",  # ADR-0032 §D2
        "loans.repay",  # ADR-0033, Phase 4 Part 5
        "loans.collateral.manage",  # Phase 10.1 (ADR-0053 D7)
    ],
    "accountant": [
        "loans.read",
        "loans.provision.run",
    ],
    "auditor": [
        "loans.read",
    ],
    "teller": [
        "loans.repay",  # ADR-0033, Phase 4 Part 5
    ],
}

for _loan_role, _loan_perms in _PHASE4_LOANS_PERMISSIONS.items():
    if _loan_role not in ROLE_PERMISSIONS:
        continue
    _loan_bucket = ROLE_PERMISSIONS[_loan_role]
    if isinstance(_loan_bucket, set):
        _loan_bucket.update(_loan_perms)
    else:
        for _loan_perm in _loan_perms:
            if _loan_perm not in _loan_bucket:
                _loan_bucket.append(_loan_perm)

del _loan_role, _loan_perms, _loan_bucket, _loan_perm


# [102] Fixed: role -> list shape, matching every other Phase 5 block.
# `_PHASE5_BANK_PERMISSIONS` at L833 is the reference pattern.
_PHASE5_REPORTS_PERMISSIONS = {
    "tenant_admin": ["report.view", "report.export"],
    "manager": ["report.view", "report.export"],
    "accountant": ["report.view", "report.export"],
    "auditor": ["report.view", "report.export"],
}

for _rpt_role, _rpt_perms in _PHASE5_REPORTS_PERMISSIONS.items():
    if _rpt_role not in ROLE_PERMISSIONS:
        continue
    _rpt_bucket = ROLE_PERMISSIONS[_rpt_role]
    if isinstance(_rpt_bucket, set):
        _rpt_bucket.update(_rpt_perms)
    else:
        _rpt_seen = set(_rpt_bucket)
        for _rpt_perm in _rpt_perms:
            if _rpt_perm not in _rpt_seen:
                _rpt_bucket.append(_rpt_perm)
                _rpt_seen.add(_rpt_perm)


# ---------------------------------------------------------------------------
# Phase 5 Part 2 — Bank reconciliation permissions (ADR-0042 §D11)
# ---------------------------------------------------------------------------
#
# ADR-0042 §D11 interim: `bank.reconcile` gates the entire bank module
# — bank-account CRUD, CSV import, matching, and finalise. Part 5 will
# split `bank.accounts.manage` off; until then this single permission
# is the whole bank-side RBAC surface.
#
# Granted to the three roles that touch the bank reconciliation
# workflow: tenant_admin (baseline), manager (broad operational), and
# accountant (verification + matching, which is accounting work not
# money movement). Deliberately withheld from:
#
#   * auditor — reads everywhere via `*.read`, but `bank.reconcile`
#     has action `reconcile`, which the `*.read` wildcard doesn't
#     match. Even if it did, matching writes state, and the auditor
#     role is read-only by design.
#   * teller — no GL access (see the teller block above).
#   * loan_officer — narrow scope (see the loan_officer block above).
#
# The `test_role_smoke.py` matrix encodes this contract:
#   200 → tenant_admin, manager, accountant
#   403 → auditor, teller, loan_officer
#
# If any of those statuses drift, either fix `ROLE_PERMISSIONS` here or
# update the matrix in `tests/integration/test_role_smoke.py` — one of
# the two is the source of truth, and the ADR is the tiebreaker.

_PHASE5_BANK_PERMISSIONS = {
    # ADR-0045 D7 / R1.10: bank-account CRUD is split off from
    # reconciliation. tenant_admin and accountant manage accounts;
    # manager only reconciles (it signs off on reconciliation results,
    # it does not configure the chart-of-accounts mapping).
    "tenant_admin": ["bank.reconcile", "bank.accounts.manage"],
    "manager": ["bank.reconcile"],
    "accountant": ["bank.reconcile", "bank.accounts.manage"],
}

for _bank_role, _bank_perms in _PHASE5_BANK_PERMISSIONS.items():
    if _bank_role not in ROLE_PERMISSIONS:
        continue
    _bank_bucket = ROLE_PERMISSIONS[_bank_role]
    if isinstance(_bank_bucket, set):
        _bank_bucket.update(_bank_perms)
    else:
        for _bank_perm in _bank_perms:
            if _bank_perm not in _bank_bucket:
                _bank_bucket.append(_bank_perm)

del _bank_role, _bank_perms, _bank_bucket, _bank_perm

# ---------------------------------------------------------------------------
# Phase 5 Part 3 — Journal adjustment permissions (ADR-0043)
# ---------------------------------------------------------------------------
#
# The maker-checker split is expressed as three separate permissions:
#
#   journal.adjustment.read     — anyone who reviews or audits GL
#   journal.adjustment.prepare  — the preparer
#   journal.adjustment.approve  — the approver
#
# The accountant holds `.read` and `.prepare` but NOT `.approve` — the
# separation of duties is the whole point of maker-checker, and an
# accountant who can also approve is not a maker-checker. The manager
# holds both `.prepare` and `.approve`; the self-approval refusal in
# `adjustment_service.approve()` is what makes that safe (a manager
# who prepares an adjustment cannot approve it, so a second manager
# has to sign off).
#
# The auditor holds `.read` only — they audit the process, they do not
# participate in it.

_PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS = {
    "tenant_admin": [
        "journal.adjustment.read",
        "journal.adjustment.prepare",
        "journal.adjustment.approve",
    ],
    "manager": [
        "journal.adjustment.read",
        "journal.adjustment.prepare",
        "journal.adjustment.approve",
    ],
    "accountant": [
        "journal.adjustment.read",
        "journal.adjustment.prepare",
    ],
    "auditor": [
        "journal.adjustment.read",
    ],
}

for _ja_role, _ja_perms in _PHASE5_JOURNAL_ADJUSTMENTS_PERMISSIONS.items():
    if _ja_role not in ROLE_PERMISSIONS:
        continue
    _ja_bucket = ROLE_PERMISSIONS[_ja_role]
    if isinstance(_ja_bucket, set):
        _ja_bucket.update(_ja_perms)
    else:
        for _ja_perm in _ja_perms:
            if _ja_perm not in _ja_bucket:
                _ja_bucket.append(_ja_perm)


# ---------------------------------------------------------------------------
# Phase 5 Part 4 — accounting periods (ADR-0044 §D11)
# ---------------------------------------------------------------------------
#
# `period.close` is routine bookkeeping; the accountant does it and
# tenant_admin can act as supervisory override. `period.reopen` is
# exceptional — breaking the "no more entries here" guarantee — and
# tenant_admin-only. Auditor sees neither; the close/reopen trail is
# in `audit_log` and visible under `audit.read`.

_PHASE5_PERIOD_PERMISSIONS = {
    "tenant_admin": [
        "period.close",
        "period.reopen",
    ],
    "accountant": [
        "period.close",
    ],
}

for _p_role, _p_perms in _PHASE5_PERIOD_PERMISSIONS.items():
    if _p_role not in ROLE_PERMISSIONS:
        continue
    _p_bucket = ROLE_PERMISSIONS[_p_role]
    if isinstance(_p_bucket, set):
        _p_bucket.update(_p_perms)
    else:
        for _p_perm in _p_perms:
            if _p_perm not in _p_bucket:
                _p_bucket.append(_p_perm)


# ---------------------------------------------------------------------------
# Phase 9.2a: DSR permissions (ADR-0051)
#
# `members.pii.export` and `members.pii.erase` are granted to tenant_admin
# and manager -- matching the operational intent of ADR-0051 D3/D11
# (staff-mediated export, staff-mediated erasure with typed-string confirm).
# The wildcard `member.*` (singular) held by `manager` does NOT match the
# `members.*` resource, so this explicit grant is required.
#
# `members.pii.escrow.read` is deliberately NOT granted to any default role
# -- per ADR-0051 D6, granting it is a platform-level decision per tenant,
# typically to a compliance-officer role if one exists. Silently adding it
# here would defeat the escrow permission's purpose (H -- Alternatives
# Rejected, escrow without permission gate is post-hoc-only).
# ---------------------------------------------------------------------------

_PHASE9_DSR_PERMISSIONS = {
    "tenant_admin": ["members.pii.export", "members.pii.erase"],
    "manager": ["members.pii.export", "members.pii.erase"],
}

for _dsr_role, _dsr_perms in _PHASE9_DSR_PERMISSIONS.items():
    if _dsr_role not in ROLE_PERMISSIONS:
        continue
    _dsr_bucket = ROLE_PERMISSIONS[_dsr_role]
    if isinstance(_dsr_bucket, set):
        _dsr_bucket.update(_dsr_perms)
    else:
        for _p in _dsr_perms:
            if _p not in _dsr_bucket:
                _dsr_bucket.append(_p)

# ---------------------------------------------------------------------------
# Phase 9.2a: anomaly detection permissions (ADR-0052 D9)
#
# The digest task filters recipients by has_permission(u, "anomaly.read").
# Without these grants, no user qualifies and the digest is silent. The
# dashboard / workflow routes in Turns 11-12 will gate on the same
# permissions, so the grant is also required for the UI to function.
#
# Split per D9:
#   anomaly.read / .manage       -- tenant-scoped, for tenant users
#   platform.anomaly.read/.manage -- platform-scoped, for platform admins
#
# auditor gets anomaly.read (audit independence: can see, cannot manage).
# teller / loan_officer get nothing (no member-PII visibility by role design).
# ---------------------------------------------------------------------------

_PHASE9_ANOMALY_PERMISSIONS = {
    "tenant_admin": ["anomaly.read", "anomaly.manage"],
    "manager": ["anomaly.read", "anomaly.manage"],
    "accountant": ["anomaly.read"],
    "auditor": ["anomaly.read"],
}

for _anom_role, _anom_perms in _PHASE9_ANOMALY_PERMISSIONS.items():
    if _anom_role not in ROLE_PERMISSIONS:
        continue
    _anom_bucket = ROLE_PERMISSIONS[_anom_role]
    if isinstance(_anom_bucket, set):
        _anom_bucket.update(_anom_perms)
    else:
        for _p in _anom_perms:
            if _p not in _anom_bucket:
                _anom_bucket.append(_p)

# ---------------------------------------------------------------------------
# Phase 9.2a: platform-scoped anomaly permissions (ADR-0052 D9)
#
# Tenant roles get anomaly.read / anomaly.manage (see
# _PHASE9_ANOMALY_PERMISSIONS above). Platform-scoped anomaly grants go to
# platform_admin only -- the platform dashboard is cross-tenant and must
# not be reachable by tenant users.
# ---------------------------------------------------------------------------

_PHASE9_PLATFORM_ANOMALY_PERMISSIONS = {
    "platform_admin": [
        "platform.anomaly.read",
        "platform.anomaly.manage",
    ],
}

for _pla_role, _pla_perms in _PHASE9_PLATFORM_ANOMALY_PERMISSIONS.items():
    if _pla_role not in ROLE_PERMISSIONS:
        continue
    _pla_bucket = ROLE_PERMISSIONS[_pla_role]
    if isinstance(_pla_bucket, set):
        _pla_bucket.update(_pla_perms)
    else:
        for _p in _pla_perms:
            if _p not in _pla_bucket:
                _pla_bucket.append(_p)

# ---------------------------------------------------------------------------
# Phase 10.3a -- governance structure permissions (ADR-0057 D14)
# ---------------------------------------------------------------------------
#
# Three permissions declared in app/tenants/governance/permissions.py:
#   governance.read           -- roster, expiry report, history
#   governance.manage         -- appoint, remove
#   governance.override_sod   -- dismiss flagged conflicts
#
# auditor already holds *.read which subsumes governance.read; explicitly
# not listed below (same convention as _PHASE3_SAVINGS_PERMISSIONS).
# teller and loan_officer get nothing -- no governance visibility by role
# design.
#
# D8's position_permissions table (per-tenant customization) is deferred;
# v1 hardcodes this block (debt at 10.3a close).

_PHASE10_GOVERNANCE_PERMISSIONS = {
    "tenant_admin": [
        "governance.read",
        "governance.manage",
        "governance.override_sod",
    ],
    "manager": [
        "governance.read",
    ],
    "accountant": [
        "governance.read",
    ],
}

for _gov_role, _gov_perms in _PHASE10_GOVERNANCE_PERMISSIONS.items():
    if _gov_role not in ROLE_PERMISSIONS:
        continue
    _gov_bucket = ROLE_PERMISSIONS[_gov_role]
    if isinstance(_gov_bucket, set):
        _gov_bucket.update(_gov_perms)
    else:
        for _gov_perm in _gov_perms:
            if _gov_perm not in _gov_bucket:
                _gov_bucket.append(_gov_perm)

del _gov_role, _gov_perms, _gov_bucket, _gov_perm
