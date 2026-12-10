# ADR-0026: Share Minimum Enforcement

- **Status:** Accepted, implemented in Phase 3 Part 5
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0023 (member status workflow) — member exit interacts
    with share redemption
  - ADR-0028 (GL posting timing and schema placement) — a
    redemption posts to the ledger via the mechanism defined there
  - `docs/26_phase3_plan.md` section 3 decision 3
  - `docs/21_development_phases.md` — Phase 3 exit criterion 2

---

## Context

In a SACCO, shares are member equity. A member buys shares to
become a member, holds them for the duration of their
membership, and typically redeems them only when they leave. The
shares are not a savings balance that can be drawn down at will;
they are the member's stake in the institution.

Almost every SACCO has a **share minimum**: the smallest holding
a member may have while remaining a member in good standing. It
might be five shares, ten shares, or a hundred; the number is set
by the SACCO's by-laws and varies widely.

The minimum exists for three reasons:

1. **Membership stake.** A member with zero shares has no
   financial stake in the SACCO. They can vote but bear no
   economic risk. The minimum ensures that every member has at
   least a small amount of skin in the game.

2. **Regulatory.** UMRA expects a SACCO's members to hold shares.
   The exact minimum is the SACCO's decision, but some minimum
   is expected.

3. **Operational stability.** Shares are part of the SACCO's
   capital base. If members could freely redeem to zero, the
   SACCO's equity would fluctuate wildly and its capital
   adequacy would be unpredictable.

The question is: what happens when a member tries to redeem
shares, transfer shares, or withdraw savings in a way that would
drop them below the minimum?

Three design questions must be settled before migration
`0019_shares`:

1. **What is the minimum relative to?** A fixed number of shares
   per product? A fixed UGX value? A percentage of the member's
   savings balance?

2. **Which operations enforce it?** Share redemption only? Also
   share transfer? Also savings withdrawal?

3. **What is the failure mode?** Refuse the operation outright?
   Warn and require a manager's confirmation? Silently allow and
   suspend the member's voting rights?

### Ugandan SACCO practice

- **The minimum is usually a fixed number of shares.** Five is
  common for small SACCOs; ten or twenty for larger ones. The
  par value of each share is also usually fixed (e.g., 10,000
  UGX per share). Five shares × 10,000 UGX = 50,000 UGX minimum.
- **The minimum is per member, not per product.** A SACCO usually
  offers one share product. Even when it offers two ("ordinary
  shares" and "founder shares"), a member's minimum applies to
  the total, not to each product separately.
- **Redemption below the minimum is refused.** A member cannot
  "cash out" five shares to buy a motorbike and still be a
  member. The SACCO refuses the redemption.
- **An exit is exempt.** When a member exits the SACCO, they
  redeem all their shares. The minimum does not apply during an
  exit; the minimum is the reason the member cannot stay in the
  SACCO with fewer shares, not a rule that traps them in it.
- **The minimum is not applied to savings.** Savings and shares
  are separate pools. A member with the minimum shares who
  withdraws their entire savings balance remains a member. They
  are poor, but they are a member. This is a deliberate
  distinction and SACCOs hold it firmly.
- **Manager override is rare.** Some SACCOs allow a manager to
  approve a below-minimum redemption as a one-off, on the
  understanding that the member will top up. This is not
  universal, and it is a source of disputes. It is worth
  supporting if it is off by default.

The exit criterion for Phase 3 names two things that interact
with this decision:

> **Concurrent deposits safe (row locks).**
> **Trial balance balances after every test.**

Neither depends directly on share minimums. But a share
redemption is a money movement, and the enforcement of the
minimum must not break the second criterion — a refused
redemption must not leave a partial transaction in the ledger.

---

## Decision

### D1 — The minimum is per product, as a number of shares

`share_products.minimum_shares` holds a non-negative integer.
This is the smallest holding a member may have in that product
while remaining a member in good standing.

Example:

    share_products:
      code: ORDINARY
      par_value: 10000.00
      minimum_shares: 5

A member holding fewer than five ordinary shares is below the
minimum.

Different products can have different minimums. A SACCO that
offers a single product sets one. A SACCO that offers ordinary
and founder shares sets one per product, and the enforcement
applies to each product independently.

The alternative — a per-member minimum across all products — is
rejected because it complicates the arithmetic (which product is
the minimum held in?) and because real SACCOs set minimums per
product when they have more than one.

### D2 — The minimum is enforced on redemption and transfer

Two operations reduce a member's share holding:

1. **Redemption** — the member exchanges shares for cash.
2. **Transfer** — the member transfers shares to another member.

Both are refused if the operation would leave the member with
fewer than the minimum shares for that product.

A third operation is explicitly **not** subject to the minimum:

3. **Savings withdrawal** — a member withdrawing from their
   savings account does not affect their shares. The two pools
   are separate. A member with the minimum shares and zero
   savings is a member. A member with zero shares and a million
   shillings in savings is not.

This is a deliberate distinction. The minimum is about share
ownership, not about the member's overall financial position.

### D3 — The failure is a hard refusal, with a specific error code

A redemption or transfer that would drop a member below the
minimum raises `SharesError("below_share_minimum")`. The
transaction rolls back. No partial update. The member's share
count is unchanged.

The UI displays the error with a specific message:

> This redemption would leave you with 3 ordinary shares. The
> minimum holding is 5. To redeem all your shares, exit the
> SACCO.

The message names the numbers (current, requested, minimum) so
the member understands exactly why the operation was refused.

### D4 — Exit is exempt from the minimum

When a member exits the SACCO (ADR-0023 §D2, the `active →
exited` transition), all their shares are redeemed. The minimum
does not block this.

The mechanics:

1. The member's status is set to `exited`.
2. `SharesService.redeem_all_for_exit(member_id)` is called.
3. The function bypasses the minimum check.
4. Redemption proceeds against the SACCO's cash or bank account.

The member receives par value for each share. Whether to pay a
premium for accumulated retained earnings is a Phase 3 concern
that depends on dividends (Part 6 of the plan); for Phase 3, the
initial exit assumes par value only.

The exemption is not a "bypass" in the code; it is a separate
method that calls an internal `_redeem_unsafe()` helper. The
public `redeem()` method enforces the minimum; the exit-specific
method does not.

### D5 — A manager override is available and off by default

A SACCO can allow a tenant administrator to approve a
below-minimum redemption as a one-off. The override is
controlled by a tenant-configuration flag and by the
`shares.override_minimum` permission, which is held by
`tenant_admin` only. ("Manager" in this ADR's early drafts was
loose prose; the permission list in `rbac.py` is authoritative.)

    TenantConfig.settings.allow_below_minimum_redemption_with_override

Default: **false**.

When false (the recommended default):

- `SharesService.redeem()` refuses any redemption below the
  minimum.
- The UI shows the refusal message from D3.

When true:

- The redemption form displays a "Manager approval" section.
- The manager enters their username and password.
- The approver must hold `shares.override_minimum`. Only
  `tenant_admin` is granted this permission by default; a tenant
  that wants managers to hold it is a by-laws decision for a
  later ADR.
- The override is recorded on the `share_transactions` row:
  `overridden_by_user_id` and `override_reason`.
- The audit log records the same information.

The override is off by default because it is a source of
disputes. A SACCO that uses it is doing so deliberately.

The override does not apply to transfers. Transfers are refused
outright; only redemptions can be overridden. The reasoning: a
transfer that puts a member below the minimum is unusual (why
would a member voluntarily give away the shares that make them a
member?). If it happens and is legitimate, the correct path is
to have the SACCO handle it as an exit and re-entry, not as a
transfer.

### D6 — The minimum is enforced at the SQL level as a CHECK
where possible

For a redemption:

    new_shares = account.shares_held - shares_being_redeemed
    if new_shares < 0:
        raise SharesError("insufficient_shares")
    if new_shares < product.minimum_shares and not override:
        raise SharesError("below_share_minimum")

The service enforces both. A CHECK constraint on `share_accounts`
enforces the non-negative case:

    CHECK (shares_held >= 0)

The below-minimum case cannot be a column-level CHECK because
the minimum depends on the product, which is a join. A row-level
CHECK cannot read another table.

A trigger would be overkill. The service is the enforcement
point; the CHECK is the safety net.

### D7 — Purchases are not constrained by the minimum

A member may buy any number of shares. There is no maximum and
no requirement to buy the minimum on every purchase. The
minimum only matters when shares are being *removed*.

A member with two shares who buys three more has five. A member
with two shares who buys one has three — still below the
minimum, still a member, still able to buy more. The minimum is
a floor on how far down a redemption or transfer can go, not a
floor on every state the member may pass through.

This is important. A member who has never purchased the minimum
is not "in violation" of anything. They simply cannot reduce
their shares. When they buy up to the minimum, the redemption
path opens.

The alternative — refusing a purchase that does not bring the
member to the minimum — is unfriendly and rejects legitimate
incremental purchases. Rejected.

### D8 — The below-minimum state is visible to staff

A member with `shares_held < minimum_shares` on any product is
shown on the member detail page with a warning badge:

> Below minimum holding (2 / 5 ordinary shares)

This is informational, not a block. The member can still save,
borrow (if eligible under other rules), and attend meetings.
Their voting rights are a Phase 6 concern (Group Edition) and
not part of Phase 3.

The warning is useful because it tells staff why a redemption
attempt might fail. A teller seeing the badge knows that a
redemption of three shares will be refused.

### D9 — Transfers are same-tenant, member-to-member

A transfer moves shares from one member to another, within the
same tenant. It does not touch the SACCO's cash; it moves
ownership.

The destination member must:

- Be in `active` status.
- Be in the same tenant (trivially true under RLS).

The source member's holding is reduced by the transferred count;
the destination member's holding is increased. Two `share_accounts`
rows are updated, two `share_transactions` rows are inserted
(one `transfer_out` for the source, one `transfer_in` for the
destination), and one journal entry is posted (no net change to
the SACCO's equity — the transfer is a reallocation within the
Member Shares liability account).

The transaction is atomic. If either update fails, both roll
back.

The source's minimum is enforced (D2). The destination's
minimum is not — receiving shares can only bring the
destination closer to the minimum.

### D10 — The minimum is checked against the product's current
definition, not a historical snapshot

`share_products.minimum_shares` is a live value. If the SACCO
changes its minimum from 5 to 10, all subsequent redemptions are
checked against 10.

Existing members with 5 shares are not retroactively pushed below
the minimum; they simply cannot redeem any shares (any redemption
would drop them below 10). They can still buy up to 10 and
restore their redemption ability.

The alternative — snapshotting the minimum per member at the
time of their first purchase — is confusing and hard to explain.
A minimum is a rule, not a contract.

### D11 — The minimum is not enforced on provisioning or migration

A member imported from a legacy system with zero shares is not
refused at import time. They are imported with zero shares and
shown the below-minimum warning (D8). The SACCO can choose to
enforce a minimum at purchase time via by-laws, but the platform
does not.

This is consistent with D7 (purchases are not constrained).
Importing a member with zero shares and requiring them to buy
five before they can transact would turn a data migration into a
business-rule enforcement problem. That is not the platform's
job.

### D12 — A share certificate is only issued for holdings above
the minimum

Part 6 of the Phase 3 plan introduces share certificates. A
certificate is a formal document witnessing ownership.

A certificate is only issued if the member's holding is at or
above the minimum for that product. A member with two out of
five shares does not receive a certificate, even if they
request one. The reason: a certificate implies a right to
redeem, and the member does not have the right to redeem.

The rule is enforced at certificate generation time. If the
member's holding drops below the minimum later (which D2 makes
unlikely for a redemption, but possible for a transfer), the
certificate is not revoked — a certificate reflects a past
state, not a current one.

---

## Consequences

### Positive

- **The distinction between shares and savings is preserved.**
  A SACCO's capital is not exposed to member withdrawals from
  savings. The two pools behave differently and the platform
  respects the difference.
- **Redemptions cannot quietly erode the SACCO's capital.** Every
  redemption that would drop a member below the minimum is
  refused. The SACCO's share capital is protected.
- **The exit path is clean.** A member can always leave. The
  exemption for exit is explicit and tested.
- **The override is available but off.** A SACCO that wants the
  flexibility has it. A SACCO that does not is protected by
  default.
- **The below-minimum warning is honest.** Staff can see when a
  member's holding is below the minimum, and the redemption
  failure message explains exactly what is wrong.
- **The enforcement is at one place.** `SharesService.redeem()`
  holds the check. No route or template can bypass it.

### Negative

- **A member with two shares cannot redeem them.** They cannot
  get the UGX 20,000 out of the SACCO until they either buy
  three more or exit. This is by design, but it may surprise a
  member who did not read the by-laws.
- **The transfer path is a corner case that must be tested.**
  Two-account atomic update, minimum check on the source, GL
  entry on both legs. More surface area than a redemption.
- **The override is a possible dispute vector.** A manager
  approving a below-minimum redemption for a friend is exactly
  the kind of thing a supervisory committee asks about. The
  audit log records it, but the override is on by default off
  precisely because it invites abuse.
- **Changing the minimum mid-flight is confusing.** A member
  with five shares after a minimum increase from 5 to 10 cannot
  redeem. The member expected their five shares to be
  redeemable. The platform's response ("buy five more, then
  redeem") is correct but not what the member expected.
  Mitigation: the below-minimum warning makes the situation
  visible to staff, who can explain it.
- **The certificate gate is unusual.** Members may expect a
  certificate for any holding. The refusal message must explain
  why.

### Neutral

- **The minimum is set at product creation time.** A SACCO that
  provisions a product with `minimum_shares = 0` has no minimum.
  That is a valid configuration (an "open" product).
- **Multi-product members have multiple minimums.** Each product
  is enforced independently. A member with two ordinary and two
  founder shares, where both products have a minimum of three,
  cannot redeem from either product.
- **The minimum is a rule about the future, not the past.** A
  member who once held zero shares and later held ten is not
  penalised. The rule only applies when the member tries to
  reduce their holding.

---

## Alternatives rejected

### A — No minimum

A SACCO's members can hold any number of shares, including
zero.

**Rejected** as contrary to the SACCO model. A SACCO is a
member-owned cooperative; membership implies ownership. A
zero-share member is a saver who happens to attend meetings,
not an owner.

A SACCO that genuinely wants this behaviour can set
`minimum_shares = 0` and get the same effect. The mechanism is
flexible; the default should not be.

### B — Warn but allow

The redemption proceeds; the member is warned that they are now
below the minimum. A flag is set on the member record. Voting
rights and dividend eligibility may be affected.

**Considered.** Has the advantage of not blocking the member.
But it turns the minimum into a soft rule that SACCOs find
harder to enforce ("but the system allowed it"). It also
complicates the ledger: the SACCO's share capital fluctuates
with member whims.

**Rejected** as the default. A SACCO that wants warn-only
behaviour can approximate it by setting `minimum_shares = 0`
and using a business process to track share counts manually.

### C — Minimum as a percentage of savings

A member must hold shares equal to, say, 10% of their savings
balance. A member with 1,000,000 UGX in savings must hold at
least 100,000 UGX in shares.

**Considered.** Has the interesting property of scaling with the
member's economic stake. But it makes redemption checks depend
on the savings balance, which itself changes with every deposit
and withdrawal. The interaction is complex and the failure mode
is unclear ("you cannot redeem shares because your savings
increased last week").

**Rejected** for Phase 3. A SACCO that wants this behaviour can
enforce it via by-laws and monitoring, not via the platform.

### D — Minimum enforced on savings withdrawal

A member whose savings would drop below a threshold (or whose
shares would drop below the minimum because of a savings
withdrawal) is refused.

**Rejected** as conflating two pools. Savings are the member's
money; shares are the member's stake. A member who saved for a
year to buy a bicycle is entitled to withdraw their savings
and buy the bicycle, even if this leaves their savings at zero.
Their shares are untouched. The SACCO retains the member's
equity; the member retains their dignity.

### E — Minimum stored per-member, not per-product

Each member has their own `minimum_shares` value, set at
onboarding.

**Rejected.** A minimum is a rule that applies uniformly to a
class of members (those holding a product), not a personal
attribute. The per-product model is simpler and matches how
SACCOs think about minimums.

### F — Minimum enforced on every transaction, not just reductions

A purchase of one share by a member holding two is refused
because it does not bring them to the minimum.

**Rejected.** A member buying shares is becoming *more* of an
owner, not less. Blocking a partial purchase is hostile and
pointless. The member will reach the minimum eventually, or
they will not, and either is fine until they try to redeem.

### G — Automatic top-up on below-minimum redemption

If a redemption would put a member below the minimum, the
platform automatically purchases the difference from the
member's savings.

**Rejected** as surprising. A member requesting a 20,000 UGX
redemption would find their savings 30,000 UGX lighter with no
explanation. The platform does not move money between a
member's pools without explicit instruction.

### H — Certificate issued for any holding

Every shareholding gets a certificate, even two shares.

**Rejected.** The certificate implies the member can redeem the
shares it witnesses. If the member cannot redeem (because of
the minimum), the certificate is misleading.

---

## Implementation snapshot

Files delivered in Phase 3 Part 5:

| File | Role |
|---|---|
| `app/tenants/shares/models.py` | `ShareProduct`, `ShareAccount`, `ShareTransaction` |
| `app/tenants/shares/services/product_service.py` | CRUD for products, including `minimum_shares`; `par_value` immutable |
| `app/tenants/shares/services/account_service.py` | Get-or-create, list, `below_minimum(account)` |
| `app/tenants/shares/services/transaction_service.py` | `purchase()`, `redeem()`, `transfer()`, `redeem_all_for_exit()`, `verify_override()` |
| `app/tenants/shares/permissions.py` | `shares.read`, `shares.transact`, `shares.product.manage`, `shares.override_minimum` |
| `app/tenants/shares/routes.py` | Products list/new/edit/activate/deactivate; accounts list/detail; purchase, redeem, transfer; register |
| `app/tenants/shares/forms.py` | `ShareProductForm`, `PurchaseForm`, `RedeemForm`, `TransferForm` |
| `migrations/versions/0019_shares.py` | Three tables, indexes, RLS |
| `tests/unit/test_shares_product_service.py` | Pure validation of the product service (21 tests) |
| `tests/integration/test_shares_products_accounts.py` | Products CRUD and account get-or-create (14 tests) |
| `tests/integration/test_shares_transactions.py` | Purchase, redeem, transfer, minimum, override, exit (19 tests) |
| `tests/integration/test_shares_http.py` | HTTP-level tests for products and account pages (9 tests) |

**Certificate generation is deferred to Part 6.** The ADR's §D12
gates certificate issuance on the minimum; the certificate
*service* itself is not delivered in Part 5. The rule is enforced
at the gate when the service lands.

### `transaction_service.redeem()`, in outline

The shipped service is a set of module-level functions with
keyword-only arguments, not classmethods on a service class. The
sketch below shows the shape of the logic — the four refusal
codes, the override gate, the GL posting — in a classmethod form
because that reads more cleanly in an ADR. The logic, the codes,
and the order of checks are what shipped; the packaging is
different.

```python
class SharesError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@classmethod
def redeem(
    cls,
    account: ShareAccount,
    shares: int,
    actor_id: int,
    override_username: str | None = None,
    override_password: str | None = None,
    override_reason: str | None = None,
) -> ShareTransaction:

    if shares <= 0:
        raise SharesError("invalid_count")
    if account.shares_held < shares:
        raise SharesError("insufficient_shares")

    product = account.product  # loaded via relationship
    remaining = account.shares_held - shares

    override_applied = False
    overridden_by = None

    if remaining < product.minimum_shares:
        # Override path?
        allowed = cls._tenant_allows_override(account.tenant_id)
        if allowed and override_username and override_password:
            approver = cls._verify_override(
                override_username, override_password,
                account.tenant_id,
            )
            if approver is None:
                raise SharesError("override_invalid_credentials")
            if approver.id == actor_id:
                raise SharesError("override_cannot_be_self")
            if not (override_reason or "").strip():
                raise SharesError("override_reason_required")
            override_applied = True
            overridden_by = approver.id
        else:
            raise SharesError("below_share_minimum")

    # Compute amount and post.
    amount = product.par_value * shares

    account.shares_held = remaining
    db.session.add(account)

    txn = ShareTransaction(
        tenant_id=account.tenant_id,
        account_id=account.id,
        kind="redeem",
        shares=shares,
        amount=amount,
        posted_at=datetime.now(UTC),
        overridden_by_user_id=overridden_by,
        override_reason=override_reason if override_applied else None,
    )
    db.session.add(txn)
    db.session.flush()

    GLService.post(
        source_kind="shares.redemption",
        source_id=txn.id,
        posting_date=txn.posted_at.date(),
        lines=[
            {"code": "2010", "debit": amount},   # Member Shares
            {"code": "1000", "credit": amount},  # Cash on Hand
        ],
        tenant_id=account.tenant_id,
    )

    # Caller owns the transaction boundary — this uses flush, not
    # commit.
    db.session.flush()
    return txn
```

`redeem_all_for_exit()` is its own function. It locks the
account, sets the holding to zero, writes a single `redeem`
transaction for the full count, and posts the GL entry — without
calling the public `redeem()` and without consulting the minimum.
The public `redeem()` never skips the check.

### Test cases delivered

All cases below have a matching test in
`tests/integration/test_shares_transactions.py`.

| Case | What is asserted | Test |
|---|---|---|
| Purchase of any count | Succeeds; `shares_held` increases; GL 1000→2010 | `test_purchase_increments_holding_and_posts_journal` |
| Purchase accumulates across calls | Two purchases sum | `test_purchase_accumulates_across_calls` |
| Purchase rejects zero or negative | `invalid_count` | `test_purchase_rejects_zero_or_negative` |
| Purchase rejects inactive product | `product_inactive` | `test_purchase_rejects_inactive_product` |
| Redeem to exactly the minimum | Succeeds; GL 2010→1000 | `test_redeem_to_exactly_minimum_succeeds` |
| Redeem with product minimum of zero allows going to zero | Succeeds | `test_redeem_when_minimum_zero_allows_zero` |
| Redeem below the minimum, no override | Refused with `below_share_minimum`; nothing changed | `test_redeem_below_minimum_refused_without_override` |
| Redeem below the minimum, policy off | Refused regardless of credentials | `test_redeem_below_minimum_refused_when_policy_off` |
| Redeem below the minimum, policy on, valid override | Succeeds; `overridden_by_user_id` and `override_reason` set | `test_redeem_below_minimum_with_override_succeeds` |
| Redeem below the minimum, wrong password | `override_invalid_credentials`; nothing changed | `test_redeem_below_minimum_with_override_wrong_password` |
| Redeem below the minimum, self-approval | `override_cannot_be_self` | `test_redeem_below_minimum_override_self_refused` |
| Redeem below the minimum, no reason | `override_reason_required` | `test_redeem_below_minimum_no_reason_refused` |
| Redeem more than held | `insufficient_shares` | `test_redeem_insufficient_shares` |
| Redeem all for exit | Succeeds regardless of minimum; holding goes to zero | `test_redeem_all_for_exit_bypasses_minimum` |
| Redeem all for exit at zero | No-op; returns `None` | `test_redeem_all_for_exit_no_op_at_zero` |
| Transfer moves shares | Source reduced; destination increased; one balanced GL entry with both legs on 2010 | `test_transfer_moves_shares_and_posts_journal` |
| Transfer that drops source below minimum | `below_share_minimum`; source unchanged | `test_transfer_that_drops_source_below_minimum_refused` |
| Transfer that leaves source at minimum | Succeeds | `test_transfer_leaves_source_exactly_at_minimum` |
| Transfer to a non-active member | `destination_member_not_active` | `test_transfer_to_inactive_member_refused` |

**Cases deferred.** Two classes are covered by future tests:

- **Certificate gating** (ADR-0026 §D12). The certificate service
  is Part 6; the two certificate tests land with it.
- **Live minimum change.** The ADR §D10 says the minimum is a
  live value; a test that raises the minimum from 5 to 10 while a
  member holds 5 would exercise the rule. The behavior is
  straightforward (the check reads the current product row), but
  the test is not yet written. Add it when the route that edits a
  product's minimum is exercised end-to-end.

---

## Revisit criteria

This decision should be revisited if:

- **A SACCO requires a percentage-of-savings minimum.** The
  enforcement changes from a product constant to a per-member
  computed value. A new ADR if a real tenant requires it.
- **A regulator mandates a specific minimum across all SACCOs.**
  UMRA has not published one. If it does, the change is a
  default value in the product seed and a data migration for
  existing products.
- **Transfer behaviour proves too restrictive.** If real SACCOs
  allow transfers that drop below the minimum with
  authorization, the override can be extended to transfers.
- **The certificate gate is contested.** A SACCO that wants to
  issue certificates for any holding gets a per-tenant flag.
- **A member disputes a refusal and the by-laws support them.**
  The refusal mechanism is correct; the by-laws need updating.
  Not a platform change.

None of these is on the roadmap.

---

## References

- `docs/26_phase3_plan.md` section 3, decision 3
- `docs/21_development_phases.md` — Phase 3 exit criterion 2
- `docs/04_functional_spec_sacco.md` — Phase 3 will extend this
  with section 13 (Savings, shares)
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — share, share product, minimum
  definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0023 — member status workflow (the exit transition this
  ADR exempts)
- ADR-0024 — savings interest accrual
- ADR-0027 — cash session variance
- ADR-0028 — GL posting timing and schema placement
- `docs/adr/` — other Phase 3 ADRs (0025)