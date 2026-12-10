# ADR-0025: Maker-Checker Thresholds and Approval Flow

- **Status:** Accepted, implemented in Phase 3 Part 3
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0026 (share minimum enforcement) — a related gate on
    redemptions
  - ADR-0027 (cash session variance) — uses the same
    two-person rule for large variances
  - ADR-0028 (GL posting timing and schema placement) — decides
    when a transaction's journal entry is written; this ADR
    decides when a transaction is *permitted* to post
  - `docs/26_phase3_plan.md` section 3 decision 2
  - `docs/21_development_phases.md` — Phase 3 exit criterion 3

---

## Context

In a small SACCO, the teller is often the only person at the
counter. They take deposits, process withdrawals, buy shares for
members, and handle small cash adjustments throughout the day.
That is normal, and the volumes are small enough that one person
can be trusted with them.

But above a certain amount, a single person handling the
transaction is a risk. Not because the teller is untrustworthy —
because any cash-handling system that lets one person move large
sums without a second pair of eyes is one that is easy to abuse,
hard to audit, and outside regulatory expectations for a
financial institution.

The mitigation is **maker-checker**: the person who initiates a
transaction (the *maker*) and the person who approves it (the
*checker*) are different people. This is a well-established
control in banking and accounting. UMRA's supervisory guidance
expects it. It is also, frankly, good practice.

Phase 3 is where the first withdrawable money movements arrive:
savings withdrawals and share redemptions. Both can be large. The
question is:

1. **Which operations require maker-checker?**
2. **What is "large"?** A single threshold? A per-role threshold?
   A per-tenant threshold?
3. **What does the approval flow look like?** A second signature
   on the same form (inline)? A separate "pending approvals" queue
   a manager clears?
4. **What happens to the transaction while it awaits approval?**
   Is it visible to the member? Does it hold a reservation on the
   account? Is it posted to the ledger?
5. **What are the audit and reversal semantics?**

### Ugandan SACCO practice

- **Cash out above a threshold requires the manager's approval.**
  Withdrawals. Share redemptions. Both.
- **Cash in (deposits) does not.** The SACCO is receiving money;
  approving an incoming payment is not the same as approving an
  outgoing one. A large deposit is sometimes a *concern* (money
  laundering, unexplained source), but it is not a maker-checker
  problem.
- **The threshold is per SACCO and set by the committee.** A
  small SACCO might have a 200,000 UGX threshold. A larger one
  might have 1,000,000 UGX. There is no standard number.
- **The manager signs on the same counter.** In a small SACCO,
  the manager is in the same building. The teller walks over,
  the manager enters a signature (or in modern systems, their
  credentials on the terminal), and the withdrawal is processed
  while the member waits.
- **A queued model is not how small SACCOs work.** A manager is
  not monitoring a dashboard waiting for pending approvals. The
  member is not willing to leave and come back tomorrow because
  a signature is pending. The approval is immediate or the
  transaction waits for the manager's return.
- **Large withdrawals happen at month-end.** Rent payments,
  school fees, business inventory. The threshold is crossed
  often enough that the flow must be smooth.

### What the exit criteria say

Phase 3's exit criteria do not name maker-checker directly. But
they name:

> **Concurrent deposits safe (row locks).**
> **Trial balance balances after every test.**

A pending transaction (unapproved) is not a deposit or a
withdrawal — it is a request. The first criterion applies to the
approved transactions. The second criterion applies to whatever
is posted.

The interaction with ADR-0028 (GL posting timing) is the crux:
immediate posting says every money movement posts in its own
transaction. A pending approval is *not yet a money movement*. It
posts when approved. This ADR formalises that boundary.

---

## Decision

### D1 — A per-tenant threshold, single UGX amount

The threshold is stored per tenant:

    TenantConfig.settings.maker_checker_threshold  (integer, UGX)

Default: **500,000 UGX**. Configurable by a `tenant_admin` from
a settings page (deferred to Phase 5; the default applies in
Phase 3).

The threshold is a single value, not per-role and not per-product.
The reasoning: a SACCO's risk tolerance is about the amount of
money leaving the drawer, not about who is initiating it. A
teller and a loan officer are both subject to the same threshold.
Simplicity makes the rule explainable to a new staff member and
auditable by a supervisor.

If a SACCO has a reason to differentiate, the mechanism can
extend later (a `role_thresholds` dict in `TenantConfig.settings`).
Phase 3 does not implement this.

### D2 — Maker-checker applies to withdrawals and share redemptions only

Two operations require approval when the amount exceeds the
threshold:

- **Savings withdrawal** — money leaves the SACCO's cash drawer.
- **Share redemption** — money leaves the SACCO's cash drawer.

Two operations do **not**:

- **Savings deposit** — money enters the drawer. The SACCO gains
  the member's cash. There is no risk of the SACCO losing money
  by mistake or theft.
- **Share purchase** — same reasoning.
- **Share transfer** — money does not leave the drawer. Shares
  are reallocated between two members. The share minimum rule
  (ADR-0026) governs this case.
- **Interest posting** — automatic, no human initiates it.
- **Cash session variance** — governed by ADR-0027.

This list is deliberately narrow. The maker-checker control
exists to protect cash leaving the SACCO. Applying it elsewhere
adds friction without reducing risk.

### D3 — The threshold compares against the transaction amount

For a withdrawal of 800,000 UGX against a 500,000 UGX threshold,
approval is required. For a withdrawal of 500,000 UGX exactly,
approval is **not** required. The comparison is strictly greater
than (`>`), not greater-or-equal.

The reason for the strict-greater convention: a threshold of
500,000 means "amounts at or below 500,000 do not need approval."
A member withdrawing exactly the threshold amount is at the
boundary; the threshold's purpose is to catch amounts that
exceed the boundary, not to catch boundary cases.

This choice is documented because both conventions exist in
practice. A SACCO that wants "at or above" can set the threshold
one shilling lower.

### D4 — The approver must be a different person from the maker

The maker (the teller who initiates) cannot approve their own
transaction. The approver's user id must differ from the
initiator's user id.

This is the whole point of the control. A manager who is also a
teller cannot approve their own withdrawal. A SACCO with one
staff member and no second person is a SACCO that has not yet
hired a second staff member; the correct response is a higher
threshold or a business process that brings in a committee
member to witness the transaction, not a bypass.

The self-approval refusal is enforced at the service layer.
If the approver's credentials match the initiator's user id,
`MakerCheckerError("self_approval_refused")` is raised.

### D5 — The approver holds a dedicated permission

A new permission, `transactions.approve`, is introduced in
Phase 3. It is held by:

- `tenant_admin`
- `manager`

The teller does not hold it. A loan officer does not hold it. An
accountant does not hold it. The permission is narrow on purpose:
approval authority is a distinct responsibility from transaction
authority.

The permission check happens twice:

1. **UI:** the approval form is only rendered to users who hold
   the permission. A user without it sees the transaction refused
   with a clear message.
2. **Service:** `MakerCheckerService.approve()` re-checks the
   permission, so that a hand-crafted form submission cannot
   bypass the UI check.

### D6 — Approval is inline, in the same request, not queued

The approval flow is synchronous. There is no `pending_approvals`
table. There is no manager dashboard queue.

The flow:

1. The teller fills the withdrawal form with amount, account,
   and notes.
2. The teller submits.
3. The system computes whether approval is required (D1).
4. If **not required** — the withdrawal is created and posted
   immediately. Same as a small withdrawal.
5. If **required** — the response re-renders the form with an
   additional "Approver credentials" section. A banner explains
   that the amount exceeds the threshold and requires approval.
6. The manager types their username and password. The teller
   submits again.
7. The system validates the credentials (D7), validates that the
   approver is not the teller (D4), and validates the permission
   (D5).
8. If **valid** — the withdrawal is created and posted.
9. If **invalid** — the form re-renders with an error. Nothing
   is created.

The transaction row is created **once**, at step 8. There is no
intermediate state where the row exists but is not posted.

### D7 — The approver authenticates with username and password

The approver enters their username and password. Both are
verified against the `users` table, with the same Argon2id
verification used at login. A wrong password is a validation
error, not an exception.

Two additional checks:

- The approver must be `active` (not locked, not soft-deleted).
- The approver must be in the same tenant as the withdrawal.

The approval does not create a session for the approver. It is a
one-time credential check, not a login. This is deliberate: a
manager in the same building does not want to log out of their
own session, walk to the teller's terminal, and log in again.
They authenticate once, in the context of the transaction, and
return to their own work.

The password is not stored, logged, or retained. It is used for
verification and discarded.

### D8 — The transaction records the approver's identity and reason

The `savings_transactions` and `share_transactions` tables gain
two columns:

| Column | Type | Notes |
|---|---|---|
| `approved_by_user_id` | `BIGINT FK NULL` | The approver's user id; NULL for below-threshold transactions |
| `approval_reason` | `VARCHAR(200) NULL` | Optional free-text note from the approver |

The `approval_reason` is optional. It is a mechanism for the
approver to record why the withdrawal was allowed, not a
requirement. A manager approving a large withdrawal for a known
member can leave it blank. A manager approving an unusual one
writes a note.

The audit log also records both columns as part of the
transaction insert. The audit row carries the approver's user id
in the same `new_value` JSON, with a distinct key
`_approval: {approved_by: <id>, reason: <str>}` so it is visible
without scanning the transaction.

### D9 — A rejected or abandoned approval leaves nothing behind

Step 5 above re-renders the form. If the teller closes the
browser at that point, nothing has happened. No `savings_transactions`
row exists. No `journal_entries` row exists. No audit row was
written for the transaction because the transaction did not
happen.

This is a deliberate design choice, not an oversight. An approval
queue would require a pending state, a timeout, and a
cleanup mechanism. The inline flow avoids all three. If a manager
is unavailable, the transaction does not occur. The member
returns another day or calls the manager.

The absence of a pending state also means the trial balance
never includes a phantom transaction. Every row in the ledger is
real.

### D10 — Corrections go through reversal, not deletion

A posted withdrawal can be reversed. The reversal mechanism is
defined in ADR-0028 §D4: a new entry that swaps debits and
credits, plus a reference from the original to the reversal.

The reversal also requires `transactions.approve` and follows
the same two-person rule: a user cannot reverse their own posted
transaction. A teller who realises a mistake immediately walks
to the manager, and the manager reverses it.

The reversal records its own `approved_by_user_id`. If the
original withdrawal was above-threshold and had an approver,
the reversal has an approver too. The two are typically the same
manager, but not required to be.

### D11 — Below-threshold transactions have no approver

A withdrawal of 400,000 UGX against a 500,000 UGX threshold
creates a `savings_transactions` row with
`approved_by_user_id = NULL`. This is normal. The absence of an
approver is not a gap; it is the correct value for a transaction
that did not require approval.

Reports that count "unapproved withdrawals" must not
interpret `approved_by_user_id IS NULL` as "something is wrong."
The correct filter is `amount > <threshold> AND
approved_by_user_id IS NULL` — a query that should never return
rows, but is worth expressing as an invariant test.

### D12 — The threshold is not applied retroactively

If a SACCO raises its threshold from 500,000 to 1,000,000, past
withdrawals between 500,000 and 1,000,000 remain recorded with
their approvers. The old threshold is not retroactively applied.

The threshold lives in `TenantConfig.settings`; the config change
is audited. Reports that need the historical threshold read the
audit log. This is a Phase 5 reporting concern.

### D13 — The approval flow is identical for savings and shares

The `savings.transaction_service.withdraw()` and
`shares.transaction_service.redeem()` methods both call a shared
`MakerCheckerService.require_approval()` helper when the amount
exceeds the threshold.

The helper:

1. Reads the tenant's threshold.
2. Compares to the amount.
3. If approval is required and credentials are absent or
   invalid, raises `MakerCheckerError("approval_required")`.
4. If approval is provided, verifies it and returns the
   approver's user id (or `None` if approval was not required).

The calling service attaches `approved_by_user_id` to the
transaction row and proceeds. One helper, two callers, three
eventually (cash adjustments in Phase 7, once live payments
arrive).

### D14 — The approval flow does not apply to deposits

A very large deposit — say 10,000,000 UGX in cash — is not
subject to maker-checker. The SACCO gains cash. There is no
risk of loss.

Two caveats, both deferred:

- **Anti-money-laundering (AML) reporting** is a Phase 9
  compliance concern. A large deposit will need a reporting
  hook. That is separate from maker-checker.
- **Counterfeit detection** is an operational concern, not a
  platform concern. The teller verifies notes before accepting.

Neither changes the maker-checker scope.

### D15 — The approval flow does not apply to the member portal (Phase 8)

A member initiating a withdrawal through the member portal
(Phase 8) is not a "maker" in the maker-checker sense. A member
withdrawing their own money is making a self-service request.
The control is different: the member portal has its own
authentication (a separate login, its own OTP), and the
withdrawal is subject to its own limits.

If a Phase 8 member-portal withdrawal is above the threshold,
the teller who fulfils it at the counter applies the
maker-checker rule at fulfilment time. The member's request is
not itself subject to approval; the counter transaction that
fulfils it is.

This is a Phase 8 concern. It is documented here so the
boundary is clear.

---

## Consequences

### Positive

- **The control is meaningful.** A large withdrawal requires
  two people. Not two logins by the same person, not a checkbox,
  not a signature on a piece of paper. Two real users, one of
  whom holds a permission the other does not, authenticating
  independently.
- **The operational flow matches SACCO practice.** The manager
  walks over, types credentials, the withdrawal proceeds. No
  queue, no dashboard, no waiting.
- **No pending state in the database.** Nothing to clean up,
  nothing to time out, nothing to reconcile. A transaction either
  exists and is posted, or does not exist.
- **The audit trail is complete.** Every above-threshold
  withdrawal carries the approver's user id in both the
  transaction row and the audit row. A supervisor investigating
  a withdrawal knows who authorised it.
- **The threshold is configurable and documented.** A SACCO with
  a risk appetite of 2,000,000 UGX sets that. A conservative one
  sets 100,000 UGX.
- **The rule is uniform across savings and shares.** One helper,
  one threshold, one behaviour. A teller and a manager learn one
  rule.

### Negative

- **A manager must be physically present.** This is the whole
  point, but it is also a friction point. A member who arrives
  at 4:55 PM wanting to withdraw 800,000 UGX when the manager
  has already left cannot be served. The SACCO must accept this
  as the cost of the control.
- **A single-staff SACCO cannot exceed the threshold.** If a
  SACCO has one employee and no committee member available
  during business hours, above-threshold withdrawals cannot
  happen. The mitigation is a higher threshold. The correct
  interpretation: a SACCO with one employee handling 800,000
  UGX withdrawals alone has a governance problem, not a
  software problem.
- **The approver's password transits the wire twice.** Once for
  login (their own session) and once per approval. TLS protects
  it, but the password is on the network more often. Mitigation:
  this is standard for inline approvals across the industry; the
  alternative (a separate approval terminal) is over-engineering
  for a small SACCO.
- **No queue means no asynchronous workflow.** A SACCO that
  wants a manager to approve requests from their office, hours
  later, cannot. Phase 3 does not support that. If a Phase 5
  tenant requires it, an async queue is a new ADR.
- **The approver's password is verified against Argon2id on
  every approval.** A large approval is a ~100ms Argon2id
  verification. Acceptable, but worth knowing: the withdrawal
  form's response time includes an Argon2id round trip.
- **The threshold is not applied to a loan disbursement.**
  Phase 4 will introduce loan disbursements, which are also
  cash leaving the SACCO. The same control should apply. The
  Phase 4 ADRs will revisit this decision.

### Neutral

- **The threshold is in the tenant's settings JSONB.** A
  structured column would be cleaner for queries; the JSONB key
  is adequate for a single value. If a Phase 5 settings UI
  introduces a form, it can migrate the value to a dedicated
  column at that time.
- **The approval flow is one extra round trip.** The teller
  submits, gets the second-step form, the manager types, the
  teller submits again. Three interactions, one transaction.
  Acceptable.
- **The `approval_reason` is free text.** No dropdown. The
  manager writes what they want, or nothing. A structured reason
  code is a Phase 5 refinement.

---

## Alternatives rejected

### A — No maker-checker

Any teller can process any withdrawal. The audit log records
who did it.

**Rejected.** The audit log records, it does not prevent. For a
regulated financial institution, a single person moving
unlimited cash is a control gap. UMRA guidance expects
maker-checker; the platform should provide it.

### B — A queued approval model

The teller creates the transaction; it enters a `pending` state.
A manager reviews pending transactions from a dashboard and
approves or rejects. The teller notifies the member when the
withdrawal is ready.

**Rejected for Phase 3** because it does not match SACCO
operations. Members wait at the counter. Managers are in the
same building. A queued model would add:
- A `pending_approvals` table (or a `status = 'pending'` state on
  every money table).
- A dashboard UI for managers.
- A notification mechanism when approval is granted.
- A timeout and cleanup mechanism.
- A more complex transaction lifecycle.

None of this is needed for a small SACCO. If a Phase 5 tenant
requires async approval, an ADR will revisit this decision.

### C — A second signature on a paper slip

The teller processes the withdrawal after a manager signs a
physical slip. The slip is filed.

**Rejected** because it defeats the platform's purpose. If the
SACCO keeps paper for this, it keeps paper for everything. The
approval must be in the system, auditable, and reconstructable
from the database alone.

### D — Approver can be any user with `savings.transact`

Any teller can approve another teller's withdrawal.

**Rejected.** The permission must be narrower than the
transaction permission, otherwise the control collapses. If
Teller A and Teller B can both transact and both approve, then
they can approve each other's withdrawals — which is one step
away from self-approval with an extra layer of paperwork.

The approver permission is a distinct responsibility, held by a
smaller group.

### E — Self-approval permitted

A manager who is also a teller can approve their own withdrawal.

**Rejected** as a fraud control. The whole point is that the
maker and the checker are different people. If they can be the
same person, there is no control.

### F — Threshold per role

A teller has one threshold; a manager another; a loan officer a
third.

**Considered.** Has the appeal of matching authority to
responsibility. But it triples the rule's complexity: which
threshold applies to a withdrawal initiated by a manager who is
acting as a teller? By a teller on behalf of a manager?

**Rejected for Phase 3.** One threshold per tenant. A SACCO
that needs role-specific thresholds can extend the configuration
later with a `role_thresholds` dict.

### G — Threshold as a percentage of the SACCO's assets

A withdrawal above 1% of the SACCO's total assets requires
approval.

**Rejected** as too clever. A member withdrawing 500,000 UGX
from a large SACCO would trigger no approval; the same amount
from a small SACCO would. The rule is harder to explain, harder
to audit, and the arithmetic is not worth it.

### H — OTP sent to the approver's phone

Instead of a password, the approver receives an OTP by SMS.

**Considered** for convenience. The approver does not have to
type a password on the teller's terminal. But:

- SMS delivery is not instantaneous. A manager waiting for an
  OTP delays the member.
- OTP delivery requires SMS infrastructure, which is Phase 7.
- An OTP is a one-time secret; a wrong OTP is not obvious to the
  manager until they try.
- The TOTP alternative (the approver reads a code from their
  own authenticator app) is more immediate, but requires the
  approver to have 2FA enrolled.

**Rejected for Phase 3.** A password is immediate, familiar, and
already supported. The OTP flow can be revisited when SMS
arrives in Phase 7.

### I — Approval is recorded but not enforced

The teller can process any withdrawal; the system asks for an
approver's credentials but does not require them.

**Rejected** as meaningless. A control that is not enforced is
theatre.

### J — Timeout on the pending form

The second-step form (approver credentials) times out after 60
seconds, rejecting the request.

**Considered.** Would prevent a teller from leaving the
approval form open indefinitely, waiting for a manager who is
not coming.

**Rejected for Phase 3.** The form has no state; a browser
refresh or close discards it. There is nothing to time out.
If Phase 5 introduces an async approval model, this becomes
relevant.

### K — The approver must be the branch manager of the teller's branch

Approval authority is scoped to a branch.

**Rejected for Phase 3.** A branch has one manager; if that
manager is absent, no above-threshold withdrawal can happen in
that branch. A cross-branch policy (any manager in the tenant)
is more operationally realistic. Branch-scoped approval is a
possible Phase 5 refinement if a SACCO requires it.

### L — Approver signs with a hardware token

The manager inserts a USB token; the token signs the approval.

**Rejected** as over-engineered for a small SACCO. Most Ugandan
SACCOs use passwords.

---

## Implementation snapshot

Files that will exist after Phase 3 Part 3:

| File | Role |
|---|---|
| `app/tenants/savings/services/maker_checker_service.py` | `require_approval()`, `verify_approver()` |
| `app/tenants/savings/services/transaction_service.py` | `withdraw()` calls `require_approval()` |
| `app/tenants/shares/services/transaction_service.py` | `redeem()` calls `require_approval()` |
| `app/tenants/savings/forms.py` | `WithdrawForm` gains `approver_username`, `approver_password`, `approval_reason` |
| `app/tenants/shares/forms.py` | `RedeemForm` gains the same fields |
| `app/tenants/savings/routes.py` | Two-step form handling |
| `app/tenants/shares/routes.py` | Two-step form handling |
| `app/core/security/rbac.py` | `transactions.approve` added to `tenant_admin` and `manager` via a `_PHASE3_TRANSACTIONS_PERMISSIONS` extension block appended at the bottom of the file. The same pattern is used by the accounting, savings, shares, and cash Phase 3 extension blocks. |
| `migrations/versions/0018_savings.py` | `savings_transactions` carries `approved_by_user_id`, `approval_reason` from creation |
| `migrations/versions/0019_shares.py` | `share_transactions` carries the same columns |
| `tests/unit/test_maker_checker.py` | Pure threshold and self-approval logic |
| `tests/integration/test_withdrawal_approval.py` | Below/above threshold, self-approval refusal, wrong credentials |

### `MakerCheckerService`, in outline

```python
class MakerCheckerError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class MakerCheckerService:

    DEFAULT_THRESHOLD = 500_000

    @classmethod
    def threshold(cls, tenant_id: int) -> int:
        """Read the tenant's threshold. Returns the default if unset."""
        from app.platform.tenants.models import TenantConfig
        config = (
            db.session.query(TenantConfig)
            .filter(TenantConfig.tenant_id == tenant_id)
            .one_or_none()
        )
        if config is None:
            return cls.DEFAULT_THRESHOLD
        settings = config.settings or {}
        return int(
            settings.get("maker_checker_threshold",
                         cls.DEFAULT_THRESHOLD)
        )

    @classmethod
    def is_required(cls, tenant_id: int, amount: Decimal) -> bool:
        return amount > Decimal(cls.threshold(tenant_id))

    @classmethod
    def require_approval(
        cls,
        tenant_id: int,
        amount: Decimal,
        maker_user_id: int,
        approver_username: str | None,
        approver_password: str | None,
    ) -> int | None:
        """Return the approver's user id, or None if not required.

        Raises MakerCheckerError if approval is required but not
        provided, or if the credentials are invalid, or if the
        approver is the maker.
        """
        if not cls.is_required(tenant_id, amount):
            return None

        if not approver_username or not approver_password:
            raise MakerCheckerError("approval_required")

        approver = cls._verify_credentials(
            tenant_id, approver_username, approver_password,
        )
        if approver is None:
            raise MakerCheckerError("approval_invalid_credentials")

        if approver.id == maker_user_id:
            raise MakerCheckerError("self_approval_refused")

        if not cls._holds_approval_permission(approver):
            raise MakerCheckerError("approver_lacks_permission")

        return approver.id

    @staticmethod
    def _verify_credentials(
        tenant_id: int, username: str, password: str,
    ):
        from app.tenants.identity.models import User
        from app.core.security.passwords import verify_password

        user = db.session.execute(
            select(User).where(
                User.tenant_id == tenant_id,
                User.username == username,
                User.active.is_(True),
            )
        ).scalar_one_or_none()
        if user is None:
            return None
        # SoftDeleteMixin filters at query time; this is defense in
        # depth for the case where a deleted row is loaded by a
        # different path.
        if getattr(user, "deleted_at", None) is not None:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    @staticmethod
    def _holds_approval_permission(user) -> bool:
        """True when the user has ``transactions.approve``.

        Delegates to the RBAC module. ``has_permission`` handles the
        resource-wildcard (``transactions.*``) and action-wildcard
        (``*.approve``) forms, so this is the full check — not a
        simplified one.
        """
        from app.core.security.rbac import has_permission
        return has_permission(user, "transactions.approve")
```

The service is self-contained. Its only dependencies are the
identity model, the password verifier, and the RBAC catalogue.

### The two-step form, in outline

The route handler for `POST /savings/<id>/withdraw`:

```python
@bp.route("/<int:account_id>/withdraw", methods=["GET", "POST"])
@login_required
@require_permission("savings.transact")
def withdraw(account_id: int):
    account = AccountService.get(account_id)
    if account is None or account.deleted_at is not None:
        abort(404)

    form = WithdrawForm()

    if form.validate_on_submit():
        amount = form.amount.data
        approval_required = MakerCheckerService.is_required(
            account.tenant_id, amount,
        )

        if approval_required and not form.approver_username.data:
            # First submit of an above-threshold withdrawal:
            # show the second step.
            form.mark_approval_required()
            return render_template(
                "savings/withdraw.html",
                form=form,
                account=account,
                approval_required=True,
            )

        try:
            approver_id = MakerCheckerService.require_approval(
                tenant_id=account.tenant_id,
                amount=amount,
                maker_user_id=current_user.id,
                approver_username=form.approver_username.data,
                approver_password=form.approver_password.data,
            )
            txn = TransactionService.withdraw(
                account=account,
                amount=amount,
                actor_id=current_user.id,
                approver_id=approver_id,
                approval_reason=form.approval_reason.data,
                notes=form.notes.data,
            )
            flash(f"Withdrawal of {amount} posted.", "success")
            return redirect(
                url_for("savings.detail_account",
                        account_id=account.id)
            )
        except MakerCheckerError as exc:
            flash(f"Approval failed: {exc.code}.", "danger")
            # Re-render with the second-step view still visible.
            return render_template(
                "savings/withdraw.html",
                form=form,
                account=account,
                approval_required=True,
            )

    return render_template(
        "savings/withdraw.html",
        form=form,
        account=account,
        approval_required=False,
    )
```

The template conditionally renders the approver fields based on
`approval_required`. The form object carries the state across the
two submits.

### The test cases to write

| Case | What is asserted |
|---|---|
| Withdrawal below threshold | No approval required; transaction posted; `approved_by_user_id` is NULL |
| Withdrawal exactly at threshold | No approval required (strict-greater rule) |
| Withdrawal above threshold, valid approval | Posted; `approved_by_user_id` set |
| Withdrawal above threshold, no approval | Refused with `approval_required` |
| Withdrawal above threshold, wrong password | Refused with `approval_invalid_credentials` |
| Withdrawal above threshold, self-approval | Refused with `self_approval_refused` |
| Withdrawal above threshold, approver lacks permission | Refused with `approver_lacks_permission` |
| Withdrawal above threshold, approver in another tenant | Refused (RLS hides the approver) |
| Share redemption above threshold, valid approval | Posted; `approved_by_user_id` set |
| Deposit above threshold | No approval required |
| Purchase above threshold | No approval required |
| Reversal of an above-threshold withdrawal | Requires approval; cannot be self-approved |
| Audit log of an above-threshold withdrawal | Contains `_approval` key with approver id |
| Trial balance after an above-threshold withdrawal | Nets to zero |

---

## Revisit criteria

This decision should be revisited if:

- **A tenant requires an async approval queue.** Phase 5 or later.
  A new ADR. The current design is not incompatible; it is
  simply synchronous.
- **SMS-based OTP approval becomes the norm.** Phase 7 (SMS
  infrastructure) makes this possible. A new ADR would settle
  the trade-off between password and OTP.
- **Role-specific thresholds become necessary.** A single
  `TenantConfig.settings.role_thresholds` dict can extend the
  current mechanism without a new ADR.
- **Loan disbursements are introduced (Phase 4).** They are also
  cash leaving the SACCO and should be subject to the same
  control. The Phase 4 ADRs will revisit the applicable scope.
- **The threshold's default of 500,000 UGX proves wrong for
  every tenant.** The default is a seed value. A data migration
  can update existing tenants if a different default is needed.
- **A self-service approval workflow is introduced for member
  portal transactions (Phase 8).** The maker-checker model as
  written does not apply to self-service withdrawals. A new ADR
  would settle the boundaries.

None of these is on the roadmap.

---

## References

- `docs/26_phase3_plan.md` section 3, decision 2
- `docs/21_development_phases.md` — Phase 3 exit criterion 3
- `docs/04_functional_spec_sacco.md` — Phase 3 will extend this
  with section 13 (Savings)
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — teller, manager, approval
  definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0023 — member status workflow (the identity model this
  ADR's approver references)
- ADR-0026 — share minimum enforcement (a companion gate on
  redemptions)
- ADR-0027 — cash session variance (uses the same two-person
  rule for large variances)
- ADR-0028 — GL posting timing and schema placement (defines
  when the approved transaction posts)
- UMRA supervisory guidance on maker-checker (contextual
  reference; not a formal citation)