"""Governance permission constants (ADR-0057 D8, Phase 10.3a).

Position-to-permission mapping per D8 is SUPERSEDED by role-based
governance access in app/core/security/rbac.py::_PHASE10_GOVERNANCE_PERMISSIONS.
POSITION_DEFAULT_PERMISSIONS below is retained as design reference only;
it is not imported by any module and does not gate any route. See [53]
closure in docs/23_handoff.md section 8.
"""

from __future__ import annotations

GOVERNANCE_READ = "governance.read"
GOVERNANCE_MANAGE = "governance.manage"
GOVERNANCE_OVERRIDE_SOD = "governance.override_sod"

ALL_GOVERNANCE_PERMISSIONS = frozenset(
    {
        GOVERNANCE_READ,
        GOVERNANCE_MANAGE,
        GOVERNANCE_OVERRIDE_SOD,
    }
)

# D8 defaults - informational for v1. Enforcement lands in Session 2.
POSITION_DEFAULT_PERMISSIONS: dict[str, frozenset[str]] = {
    "CHAIR": frozenset({GOVERNANCE_READ, GOVERNANCE_MANAGE}),
    "VICE_CHAIR": frozenset({GOVERNANCE_READ}),
    "TREASURER": frozenset({GOVERNANCE_READ}),
    "SECRETARY": frozenset({GOVERNANCE_READ}),
    "MEMBER": frozenset({GOVERNANCE_READ}),
}
