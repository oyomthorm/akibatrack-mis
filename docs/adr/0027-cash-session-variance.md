# ADR-0027: Cash Session Variance Handling

- **Status:** Accepted, implemented in Phase 3 Part 7
- **Date:** Phase 3 planning
- **Deciders:** Architect, Tech Lead, Product Owner, Operations Lead
- **Related:**
  - ADR-0002 (multi-tenancy via shared DB and RLS)
  - ADR-0028 (GL posting timing and schema placement) — the
    variance posts to the ledger via the mechanism defined there
  - `docs/26_phase3_plan.md` section 3 decision 4
  - `docs/21_development_phases.md` — Phase 3 exit criterion 4

---

## Context

A SACCO teller opens a cash drawer at the start of the day with a
known amount of physical cash. During the day, they take deposits
(increasing the drawer) and pay out withdrawals (decreasing it).
At the end of the day, they count the cash in the drawer. The
counted amount is compared to an expected amount:

    expected = opening + deposits_received - withdrawals_paid
    actual   = sum of counted denominations
    variance = actual - expected

If the drawer has 500,000 UGX at open and takes 200,000 in
deposits and pays 150,000 in withdrawals, the expected closing is
550,000. If the teller counts 549,500, the drawer is short 500
UGX. If they count 551,000, the drawer is over 1,000 UGX.

Every SACCO has some tolerance for these differences. Cash
handling is not perfectly exact — a teller makes a miscount, a
member's deposit is off by a note, a coin gets dropped. What
matters is:

1. **The variance is detected.** A drawer that closes "balanced"
   every day without ever being short or over is not being
   counted carefully.
2. **The variance is recorded.** The GL must reflect reality; the
   SACCO's Cash on Hand account must equal the actual cash in the
   drawer, not the theoretical amount.
3. **Recurring variances are visible.** A teller who is short 500
   UGX one day is a miscount. A teller short 500 UGX every day is
   a pattern. A teller short 50,000 UGX is an incident.

Three questions must be settled before migration `0020_cash` is
written:

1. **Is a non-zero variance a hard block or a recorded event?**
2. **If a variance is permitted, what does the teller need to
   provide?** Just a closing count? A reason? A manager's
   signature?
3. **How does the variance post to the general ledger?** If the
   cash drawer is 500 UGX short, the SACCO's Cash on Hand account
   must be 500 UGX less than the transaction ledger would suggest.
   Where does the other side of that entry go?

### Ugandan SACCO practice

- **Drawers are counted daily.** A teller who does not count is
  not doing their job. The close-of-day count is the teller's
  most important ritual.
- **Small variances are normal, large ones are not.** A SACCO
  committee typically sets a tolerance — 1,000, 5,000, or 10,000
  UGX depending on the size of the SACCO. Below the tolerance,
  the teller records the variance and moves on. Above it, a
  manager is involved.
- **Variances repeat and escalate.** A teller who is short 5,000
  UGX once may be making a mistake. A teller who is short 5,000
  UGX every Friday is doing something else.
- **Cash over is treated differently from cash short.** A drawer
  with extra cash suggests an unrecorded deposit or a miscount
  in the SACCO's favor. A drawer missing cash suggests an
  unrecorded withdrawal or theft. Neither is good, but the
  operational response differs.
- **The GL must match the drawer.** When the teller counts the
  physical cash and finds 549,500, that is what the SACCO's Cash
  on Hand actually is. The GL must reflect 549,500, not 550,000.

The third point is the crux. A variance that is not posted to the
GL leaves the books wrong. A variance that is posted but not
recorded leaves an unaccountable difference in the books.

---

## Decision

### D1 — Variance is a recorded event, not a hard block

A cash session can close with a non-zero variance. The close
succeeds. The variance is recorded on the session, the closing
journal entry is written, and the difference is captured.

The teller is not blocked from closing a drawer that does not
balance. This is a deliberate choice: a hard block would push the
teller to "make the drawer match" by fabricating a deposit or
skipping a withdrawal. The system would produce a false balance
in the book and a hidden variance in reality. That is worse than
an honest variance.

The exit criterion says "cash session closes with zero variance
on the happy path." It does not say "closes with a hard block on
non-zero variance." The happy path is the well-behaved case; the
system records, does not obstruct, the other cases.

### D2 — Every non-zero variance requires a reason

If `variance != 0`, the close form requires a free-text reason
(max 500 characters). The reason is stored on the session and in
the audit log.

"Count error" is a valid reason. "Note torn at deposit" is
valid. "Member paid by mistake and left before we noticed" is
valid. The point is not to catch the teller in a lie — the point
is to have a contemporaneous record that an auditor can read six
months later.

A blank reason is refused. The teller cannot close with a
variance without saying something.

### D3 — Tolerance is a per-tenant configuration

The `TenantConfig.settings.cash_variance_tolerance` holds an
integer in UGX. Default: **1,000**.

Interpretation:

- `|variance| <= tolerance` — the close succeeds without a
  manager's approval. The reason is still required (D2).
- `|variance| > tolerance` — the close requires a manager's
  approval, in addition to the reason. The manager's user id is
  recorded on the session.

The tolerance is a whole-shilling integer. `0` means "every
variance needs approval." A very large number (e.g., 10_000_000)
means "approval is never required" — useful for a dev or demo
tenant.

The manager approval is a form field on the close page:
"Approver username" plus "Approver password." The approver must
hold `cash.variance.override` (a new permission, held by
`tenant_admin` and `manager`). The approval is validated at close
time; the approver's id and the timestamp are recorded on the
session.

The approver cannot be the same user as the teller. A manager who
also serves as a teller cannot approve their own variance. This
is a deliberate anti-fraud control. It means small SACCOs where
one person does both jobs will need a second staff member present
for closes with material variances — which is the correct
operational practice anyway.

### D4 — "Over" and "short" post to different GL accounts

The GL effect of a variance depends on its sign.

**Short (variance < 0).** The drawer has less than expected. The
SACCO's Cash on Hand is reduced. The balancing entry is an
expense — the cash is gone:

    Debit  5050 Cash Short                    500.00
    Credit 1000 Cash on Hand                  500.00

**Over (variance > 0).** The drawer has more than expected. Cash
on Hand increases. The balancing entry is income — the cash
appeared:

    Debit  1000 Cash on Hand                  1,000.00
    Credit 4030 Cash Over                     1,000.00

Two separate GL accounts are used, not one. A single account that
nets overages and shortages would hide the frequency of each.
Repeated shortfalls in a SACCO are a different operational
concern than repeated overages, and the two should be separable
in reports.

The two accounts are added to the default chart of accounts as
part of Phase 3:

| Code | Name | Type |
|---|---|---|
| 4030 | Cash Over | Income |
| 5050 | Cash Short | Expense |

The `chart of accounts` seeded at provisioning gains these two
rows. A SACCO with a custom chart maps them via the same
mechanism as other GL account selections (ADR-0028 §D7).

### D5 — The closing journal entry captures all three effects

The close operation is a single transaction with up to two
journal entries:

1. **The transaction-ledger balancing entry.** If the session
   received 200,000 in deposits and paid 150,000 in withdrawals,
   the session's net effect on the drawer from the day's
   transactions is +50,000. The GL for those transactions was
   already posted, entry by entry, as each deposit and withdrawal
   happened (ADR-0028 §D1). The close does not re-post them.

2. **The variance entry.** If the actual closing count differs
   from expected by some amount, the variance entry is posted.
   One entry. Two lines. Debit or credit Cash on Hand, matching
   credit or debit to the appropriate over/short account.

The transaction-ledger entries and the variance entry are
separate. This is deliberate: the variance is not part of any
member transaction, it is a correction between the SACCO's books
and its physical cash. It is a distinct financial event and
deserves a distinct journal entry.

### D6 — The opening count is also captured

The session opens with a counted opening balance. If the opening
count differs from the expected opening (the closing count of the
previous session for the same teller, or a management-set
starting amount), the difference is a variance too.

In practice, the opening variance is usually zero — the previous
day's close set the drawer's contents, and the teller counts the
same cash. But if cash was added or removed between sessions
(e.g., a manager withdrew change overnight), an opening variance
captures that.

The close cannot proceed if the previous session for the same
teller is still open. The session service enforces this.

### D7 — Denominations are recorded, not just the total

The close form asks for a denomination count:

    2000 × 1000 UGX notes = 2,000,000
    500 × 500 UGX coins = 250,000
    100 × 100 UGX coins = 10,000
    ...
    Total: 2,260,000 UGX

The individual denomination counts are stored as JSONB on the
session row:

    cash_sessions.opening_denominations JSONB
    cash_sessions.closing_denominations JSONB

The total is what enters the GL. The denominations are evidence.
An auditor comparing a closing count to a physical drawer
inspection needs the breakdown, not just the total.

A SACCO's denomination set is fixed in practice (UGX notes:
1,000, 2,000, 5,000, 10,000, 20,000, 50,000; coins: 100, 200,
500, 1,000). The form is generated from a `CashDenomination`
constant in the code, not from tenant configuration. If a future
tenant uses a different set (unlikely in UGX), a configuration
option can be added.

### D8 — Variance history is a first-class report

A per-teller variance history is available from the session list
page. It shows, for each session:

- Date, opening total, closing total, expected closing, variance.
- Whether the variance was within tolerance or required approval.
- The reason text.

Filtered by teller, this is the report a SACCO's supervisory
committee uses to spot patterns. It is not a Phase 3 feature in
the sense of a distinct UI; it is a filter on the existing session
list. A dedicated report is a Phase 5 concern.

### D9 — The session is immutable after close

Once a session is closed, its rows do not change. The closing
denominations, the variance, the reason, the approver's user id —
all frozen. Corrections are made by a new session with its own
opening count, not by editing the closed one.

This matches the audit log's philosophy: history is what happened,
not what someone decided it should have been. An auditor reads a
chain of closed sessions and can see, in chronological order,
what the drawer held, what it should have held, and what the
teller said about the difference.

### D10 — A manager can force-close another teller's session

If a teller leaves for the day without closing their session, or
is unavailable (sick, terminated), a manager can force-close the
session. The force-close:

- Requires the same approval permission as a variance override
  (`cash.variance.override`).
- Records the manager's user id as the actor, and the teller's
  user id as the session's original owner.
- Requires a reason.
- Uses the transaction ledger's expected closing as the actual
  closing (because no physical count was performed), and posts
  the variance as zero unless a manager supplies a counted
  amount.

This is an exceptional operation. Every force-close is a signal
that something went wrong operationally. The audit log records it
and the session list flags it visually.

---

## Consequences

### Positive

- **Variances are recorded, not suppressed.** A SACCO that closes
  drawers with a small variance every day has honest books. A
  SACCO that closes every drawer to zero does not.
- **The GL matches the physical drawer.** After each close, the
  Cash on Hand account balance equals the counted cash. This is
  the invariant that makes daily reconciliation meaningful.
- **The over/short split makes patterns visible.** A manager can
  see "Teller A has been over by more than 5,000 UGX three times
  this month" and "Teller B has been short once." The split
  surfaces the difference.
- **Approval is real.** A manager must physically be present,
  must hold the permission, and must enter their credentials. An
  auditor can reconstruct who approved what, when.
- **The denomination breakdown is evidence.** A closing count of
  "2,260,000" is a number. A count of "2,000,000 in 2000s, 250,000
  in 500s, 10,000 in 100s" is a physical observation that can be
  compared to a video recording, a supervisor's count, or the
  drawer itself.
- **Tolerance is configurable.** A small SACCO with a 500 UGX
  tolerance and a large SACCO with a 10,000 UGX tolerance are
  both expressible.

### Negative

- **The over/short split requires two GL accounts.** A SACCO with
  an existing chart of accounts must add two accounts (or map to
  existing ones). This is a Phase 3 provisioning addition; a
  tenant created before Phase 3 will need a small data migration
  to add the accounts. Mitigation: a `flask backfill-cash-gl`
  command, run once.
- **The approver cannot be the teller.** Small SACCOs where one
  person does both jobs will need a second staff member to
  witness material closes. This is friction, but it is the
  correct operational control. Where it is not possible, the
  SACCO sets a high tolerance and accepts that material variances
  are rare.
- **Force-close is a second close path.** Two code paths to test,
  two sets of permissions, two audit signatures. Mitigation: the
  force-close calls the same service method with different
  parameters; the second path is thin.
- **Denomination counts slow the teller.** Counting and recording
  a drawer takes 3–5 minutes. A SACCO that previously just counted
  the total now enters each denomination. The operational
  burden is real. Mitigation: a "quick total" option that skips
  denominations for non-material sessions. The trade-off is
  losing the evidence for those sessions.
- **Variances are visible in reports.** A teller's variance
  history is a personnel matter. The report should be permission-
  gated (a manager sees all; a teller sees only their own).

### Neutral

- **A zero-variance session is the happy path and is common.**
  Most well-run drawers close exactly. The variance machinery is
  dormant most days.
- **The GL entries are small.** A typical variance is under 1,000
  UGX. Over a year, a SACCO might post 100,000 UGX in over/short
  net. That is not a material number, but it must still be
  correct.
- **The denominations JSONB is small.** Ten entries, each with
  a face value and a count. Under 200 bytes. No storage concern.

---

## Alternatives rejected

### A — Hard block on any non-zero variance

A session cannot close until the drawer is exactly balanced. The
teller must record an adjusting transaction to make the totals
match.

**Rejected** as fraud-inducing. A teller 500 UGX short has two
options under this rule: search for the missing coin, or record
a fake 500 UGX deposit from an invented member. The system would
teach tellers to invent transactions. This is a well-known
anti-pattern in cash-handling systems.

### B — No reason required for variance

A teller closes with any variance, no explanation. The variance is
recorded but uncommented.

**Rejected.** A variance without a reason is unaccountable. An
auditor seeing "short 5,000 UGX, no comment" has nothing to work
with. A contemporaneous note — even a vague one — is a starting
point for later investigation.

### C — A single GL account for over/short

One account `5090 Cash Over/Short` holds both overages and
shortages, netting them.

**Rejected.** A SACCO with net 200 UGX over for the month might
have had 20,000 over and 19,800 short. The net number hides both
movements. Over and short are operationally different and must be
reportable separately.

### D — Variance tolerance is per-teller

A specific teller with a good track record gets a larger
tolerance; a new teller a smaller one.

**Considered.** Would reward good behaviour and add friction for
new staff. But it creates a per-user configuration table and a
change-management question ("when does a teller's tolerance
change?"). Over-engineering for Phase 3.

Rejected for now. Revisit if a real SACCO asks.

### E — No opening count

The drawer contents at open are assumed to be the previous
session's closing count. The teller does not physically count.

**Rejected** because the physical count is the whole point. If
the previous session was wrong (or if cash was moved between
sessions), the assumption of continuity hides the discrepancy.
The opening count is a cheap check that prevents a class of
errors.

### F — Approval via a second manager's signature on paper

The teller closes with a variance; a manager signs a physical
form; the form is filed.

**Rejected** because the platform's entire purpose is to replace
paper. If the SACCO keeps paper for this, it keeps paper for
everything. The approval must be in the system.

### G — Force-close is not permitted

A teller's open session remains open until the teller themselves
closes it. A manager cannot force-close.

**Rejected.** The operational reality is that a teller leaves
sick, goes on leave, or is terminated. The drawer must be closed.
Without force-close, the session sits open indefinitely, blocking
the next day's operations for that teller. The force-close is an
escape hatch that is audited and flagged.

### H — Approver can be the same user as the teller

A manager who is also a teller can approve their own variance.

**Rejected** as a fraud control. The whole point of maker-checker
is that the maker and the checker are different people. A
manager-teller who approves their own variance is a single point
of failure for cash handling. If a SACCO has no way to have a
second person present, that SACCO is not ready for
maker-checker; the correct response is to set a high tolerance
and acknowledge the risk, not to bypass the control.

### I — Denomination count optional

The teller enters a total; denominations are optional.

**Rejected for material sessions.** A total is not evidence. If
the teller's count is 2,260,000 and the expected is 2,260,500, a
supervisor resolving the discrepancy needs to know *how* the
count was performed. Denominations are cheap (ten fields) and
give the count credibility.

For non-material sessions (variance = 0, or within a very small
tolerance), the "quick total" option mentioned in the Negatives
can be allowed. That is a Phase 3 configuration choice, not a
default.

---

## Implementation snapshot

Files that will exist after Phase 3 Part 7:

| File | Role |
|---|---|
| `app/tenants/cash/models.py` | `CashSession`, `CashMovement`, `SESSION_STATUSES`, `MOVEMENT_KINDS`, `CASH_DENOMINATIONS` |
| `app/tenants/cash/permissions.py` | `cash.read`, `cash.session.open`, `cash.session.close`, `cash.variance.override` |
| `app/tenants/cash/services/session_service.py` | `open_session()`, `close_session()`, `force_close_session()`, `get_session()`, `list_sessions()`; pure helpers `compute_expected()`, `compute_variance()`, `denominations_total()`, `validate_denominations()`, `is_within_tolerance()`, `get_tolerance()` |
| `app/tenants/cash/services/movement_service.py` | `record_in()`, `record_out()`, `movements_total()` |
| `app/tenants/cash/forms.py` | `OpenSessionForm`, `CloseSessionForm`, `ForceCloseForm`, `MovementForm`; the open and close forms share a `_DenominationsMixin` exposing nine `d_*` fields and a `denominations()` helper |
| `app/tenants/cash/routes.py` | Session list, detail, open, close, force-close, movement |
| `migrations/versions/0020_cash.py` | `cash_sessions`, `cash_movements`, indexes, RLS |
| `migrations/versions/0021_cash_gl_accounts.py` | Backfill `4030 Cash Over`, `5050 Cash Short` for pre-Phase-3 tenants |
| `migrations/versions/0022_cash_variance_check.py` | Relax the variance-reason CHECK to allow zero-variance closes without a reason |
| `tests/unit/test_variance_arithmetic.py` | 30 cases: `compute_expected`, `compute_variance`, tolerance, denomination parsing |
| `tests/integration/test_cash_session.py` | 17 tests covering §D1–§D10, including the exit criterion |
| `tests/integration/test_cash_http.py` | 8 HTTP tests for the routes |

### `CashSession` — the interesting columns

| Column | Type | Notes |
|---|---|---|
| `id` | `BIGSERIAL PK` | |
| `tenant_id` | `BIGINT FK` | |
| `teller_id` | `BIGINT FK` | → `users.id` |
| `branch_id` | `BIGINT FK` | → `branches.id` |
| `opened_at` | `TIMESTAMPTZ` | |
| `opening_amount` | `NUMERIC(18, 2)` | Counted |
| `opening_denominations` | `JSONB` | `{"20000": 10, "10000": 50, ...}` |
| `closed_at` | `TIMESTAMPTZ` | Null while open |
| `closing_amount` | `NUMERIC(18, 2)` | Counted |
| `closing_denominations` | `JSONB` | |
| `expected_amount` | `NUMERIC(18, 2)` | Computed at close |
| `variance` | `NUMERIC(18, 2)` | `closing_amount - expected_amount` |
| `variance_reason` | `VARCHAR(500)` | Required if `variance != 0` |
| `variance_approved_by` | `BIGINT FK NULL` | → `users.id`; required if `abs(variance) > tolerance` |
| `variance_approved_at` | `TIMESTAMPTZ NULL` | |
| `status` | `VARCHAR(20)` | `open` / `closed` / `force_closed` |
| `force_close_reason` | `VARCHAR(500)` | Required if `status = 'force_closed'` |

CHECK: `status IN ('open', 'closed', 'force_closed')`.

CHECK: `(variance IS NULL) OR (variance = 0) OR
(variance_reason IS NOT NULL)`. The reason is required only when
the variance is non-zero; the happy path (§D1) closes with no
reason. An earlier version of this constraint required the reason
whenever `variance` was non-NULL and rejected the happy path;
`0022_cash_variance_check` relaxes it to the current form.

CHECK: `(status = 'open') OR (closed_at IS NOT NULL)`. Any session
that is not open — closed or force-closed — must record its close
timestamp.

CHECK: `(status <> 'force_closed') OR (force_close_reason IS NOT NULL)`.

**Not a DB constraint — service-side gate:** the tolerance
threshold (`abs(variance) <= cash_variance_tolerance`) is read
from `TenantConfig.settings` at close time and enforced by the
service. A row-level CHECK cannot read another table. The
column constraints on `cash_sessions` record that a reason was
supplied and (when needed) that an approver was recorded; they do
not enforce the threshold that determined whether an approver was
required.

### `close_session()`, in outline

The shipped service is a set of module-level functions with
keyword-only arguments, not classmethods on a service class. The
sketch below shows the shape of the logic — the reason gate, the
tolerance gate, the approver check, the GL posting — in that
form.

```python
def close_session(
    *,
    session_id: int,
    closing_amount: object,
    closing_denominations: Optional[dict] = None,
    variance_reason: Optional[str] = None,
    approver_username: Optional[str] = None,
    approver_password: Optional[str] = None,
    actor_id: Optional[int] = None,
) -> CashSession:
    session = _lock_session(session_id)
    _require_open(session)

    amount = _validate_amount(closing_amount)   # quantize to cent
    denoms = dict(closing_denominations or {})
    validate_denominations(denoms)
    if denoms and denominations_total(denoms) != amount:
        raise CashError("denomination_total_mismatch")

    total_in = _sum_movements(session.id, "in")
    total_out = _sum_movements(session.id, "out")
    expected = compute_expected(
        opening_amount=session.opening_amount,
        total_in=total_in,
        total_out=total_out,
    )
    variance = compute_variance(
        closing_amount=amount, expected=expected,
    )

    # Reason gate (§D2).
    reason = (variance_reason or "").strip() or None
    if variance != 0 and not reason:
        raise CashError("variance_reason_required")

    # Tolerance gate (§D3).
    tolerance = get_tolerance(session.tenant_id)
    approved_by: Optional[int] = None
    approved_at: Optional[datetime] = None
    if not is_within_tolerance(variance, tolerance):
        if not approver_username or not approver_password:
            raise CashError("approver_required")
        approver_id = _verify_approver(
            tenant_id=session.tenant_id,
            username=approver_username,
            password=approver_password,
        )
        if approver_id is None:
            raise CashError("approver_invalid_credentials")
        if approver_id == session.teller_id:
            raise CashError("approver_cannot_be_teller")
        approved_by = approver_id
        approved_at = datetime.now(timezone.utc)

    # Apply.
    now = datetime.now(timezone.utc)
    session.closed_at = now
    session.closing_amount = amount
    session.closing_denominations = denoms
    session.expected_amount = expected
    session.variance = variance
    session.variance_reason = reason
    session.variance_approved_by = approved_by
    session.variance_approved_at = approved_at
    session.status = "closed"
    db.session.flush()

    # Post the variance (§D4/D5).
    if variance != 0:
        _post_variance(
            session=session, variance=variance,
            posting_date=now.date(),
        )

    return session


def _post_variance(*, session, variance, posting_date) -> None:
    """Short debits 5050 / credits 1000.
    Over debits 1000 / credits 4030. (ADR-0027 §D4.)"""
    magnitude = abs(variance).quantize(Decimal("0.01"))
    if variance < 0:
        source_kind = "cash.session.close.variance.short"
        lines = [
            {"code": "5050", "debit": magnitude},   # Cash Short
            {"code": "1000", "credit": magnitude},  # Cash on Hand
        ]
    else:
        source_kind = "cash.session.close.variance.over"
        lines = [
            {"code": "1000", "debit": magnitude},   # Cash on Hand
            {"code": "4030", "credit": magnitude},  # Cash Over
        ]
    GLService.post(
        source_kind=source_kind,
        source_id=session.id,
        posting_date=posting_date,
        lines=lines,
        tenant_id=session.tenant_id,
    )
```

The transaction-ledger entries for the day's deposits and
withdrawals were posted as they happened. The close does not
re-post them.

### The happy-path test

```python
def test_session_closes_with_zero_variance(
    app, tenant_model, teller,
):
    """ADR-0027's exit-criterion test: a happy-path session that
    balances exactly. Two deposits, one withdrawal, closing count
    matches expected, no reason required, no approval required.
    """
    with tenant_context(tenant_model):
        branch_id = _ensure_branch(tenant_model)
        s = session_service.open_session(
            teller_id=teller["id"],
            branch_id=branch_id,
            opening_amount="500000.00",
            opening_denominations={"50000": 10},
        )
        movement_service.record_in(
            session_id=s.id, amount="200000.00",
            actor_id=teller["id"],
        )
        movement_service.record_in(
            session_id=s.id, amount="100000.00",
            actor_id=teller["id"],
        )
        movement_service.record_out(
            session_id=s.id, amount="150000.00",
            actor_id=teller["id"],
        )

        # Expected closing = 500,000 + 300,000 - 150,000 = 650,000
        closed = session_service.close_session(
            session_id=s.id,
            closing_amount="650000.00",
            closing_denominations={"50000": 13},
            actor_id=teller["id"],
        )
        assert closed.variance == Decimal("0.00")
        assert closed.status == "closed"
        assert closed.expected_amount == Decimal("650000.00")
        assert closed.variance_reason is None
        assert closed.variance_approved_by is None

        # No variance journal entry was posted.
        entries = db.session.query(JournalEntry).filter(
            JournalEntry.source_kind.like("cash.session.close%"),
        ).all()
        assert entries == []
```

The variance test is the same shape with a non-zero
`closing_amount`, and asserts that a
`cash.session.close.variance.short` or
`cash.session.close.variance.over` journal entry exists.

---

## Revisit criteria

This decision should be revisited if:

- **A tenant requires a specific approver for all sessions, not
  just non-tolerance variances.** A tenant-level configuration
  item. A small extension, not a new ADR.
- **A regulator mandates a fixed tolerance.** UMRA has not
  published one. If it does, the change is a constant in the
  session service.
- **The denomination form proves too slow for daily use.** The
  "quick total" option is the mitigation. If a tenant requests
  it and accepts the loss of evidence, it becomes a
  configuration item.
- **A SACCO runs without a second manager present for variances
  above tolerance.** The tolerance is set high. This is an
  operational decision, not a system change.
- **Cash sessions move to a shared-drawer model** (multiple
  tellers on one drawer, each with their own session). The
  current design assumes one drawer per teller. Shared-drawer
  sessions are a different schema and a different ADR.

None of these is on the roadmap.

---

## References

- `docs/26_phase3_plan.md` section 3, decision 4
- `docs/21_development_phases.md` — Phase 3 exit criterion 4
- `docs/04_functional_spec_sacco.md` — Phase 3 will extend this
  with section 14 (Teller cash)
- `docs/06_data_model.md` — schema reference
- `docs/03_domain_glossary.md` — teller, cash session, variance
  definitions
- ADR-0002 — multi-tenancy via shared DB and RLS
- ADR-0024 — savings interest accrual (a companion Phase 3
  decision)
- ADR-0028 — GL posting timing and schema placement (the
  mechanism a variance posts through)
- `docs/adr/` — other Phase 3 ADRs (0025, 0026)