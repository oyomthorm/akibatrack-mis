"""Bank module permissions (Phase 5 Part 2, ADR-0042 §D11 interim).

ADR-0042 §D11 says Part 5 will split `bank.accounts.manage` off from
`bank.reconcile`. Until then, the single constant below gates the
whole module: bank-account CRUD, CSV import, matching, finalise.

`_PHASE5_BANK_PERMISSIONS` in `app/core/security/rbac.py` grants this
to tenant_admin, manager, and accountant. The contract is encoded in
`tests/integration/test_role_smoke.py` — if that matrix and this
constant diverge, the matrix is the source of truth.
"""

BANK_RECONCILE = "bank.reconcile"

# ADR-0045 D7 / R1.10: bank-account CRUD is a distinct permission
# from reconciliation. Setting up accounts is accounting work;
# reconciling them is operational. The split landed in Part 5.
BANK_ACCOUNTS_MANAGE = "bank.accounts.manage"
