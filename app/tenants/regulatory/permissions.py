"""Permission constants for the regulatory module (ADR-0046).

Regulatory returns are legal-liability artifacts; view access is a
subset of submit access. Submission still uses `regulatory.approve`
(see rbac.py Phase 9 block). Read is granted to the four audit-capable
roles matching `report.view` (Phase 5 Part 1 precedent).
"""

REGULATORY_READ = "regulatory.read"
REGULATORY_APPROVE = "regulatory.approve"

PERMISSIONS = (REGULATORY_READ, REGULATORY_APPROVE)
