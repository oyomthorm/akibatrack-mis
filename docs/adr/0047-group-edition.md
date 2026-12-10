# ADR-0047: Group Edition

- **Status:** Accepted (implemented Phase 6, tagged v0.15.7-group-edition)
- **Date:** Phase 6 kickoff (2026-10-21)
- **Deciders:** Architect, Tech Lead, Product Owner, VSLA field consultant
- **Related:**
  - ADR-0002 (multi-tenancy model) — the `tenants` row is the tenant boundary; D1 leans on it
  - ADR-0028 (GL posting timing and schema placement) — the immutability principle D6's share-out relies on when it locks numbers at approval
  - ADR-0038 (tenant hierarchy and multicountry) — reserved columns
    `entity_type` and `parent_tenant_id` on `tenants` (see R1.2, R1.3)
  - ADR-0045 (bank account GL codes) — the service-class pattern (`*Error` base class, validate-before-write, module-level validators) that every Group Edition service follows; the pre-flight discipline this ADR inherits as R1
  - `app/core/security/rbac.py` — `group_chair`, `group_secretary`, `group_treasurer` already seeded (Phase 0); `_PHASE6_GROUP_PERMISSIONS` is added by this ADR
  - `app/tenants/group/` — the scaffolded 0-byte service/template/test tree this ADR fills
  - `docs/05_functional_spec_group.md` — the functional spec this ADR formalises (all [PROPOSED] defaults accepted)

---

## Context

Group Edition is the second product line on the same platform. Where SACCO
Edition models formal savings-and-credit cooperatives — structured membership,
GL-based accrual accounting, period close, published financial statements —
Group Edition models Village Savings and Loan Associations (VSLAs). The
operational shapes are genuinely different:

| Dimension | SACCO | VSLA |
|---|---|---|
| Membership | Formal, registered, KYC | Informal, roster-based |
| Books of record | General Ledger | Physical cashbox |
| Meeting cadence | Periodic board meetings | Weekly, mandatory attendance |
| Time horizon | Continuous | Cycle-based (typically 9 months) |
| Product set | Loans, savings, shares, dividends | Savings, small loans, fines, social/welfare funds, annual share-out |
| Reporting | Published statements | Share-out at cycle end |
| Roles | Admin, manager, accountant, auditor, loan officer, ... | Chair, secretary, treasurer |

A VSLA at cycle end does one thing a SACCO never does: it **dissolves the
books**. Every member's savings are returned pro-rata, the cashbox is
emptied, and a new cycle begins with fresh opening cash rolled over from
the social and welfare funds. The share-out is the defining artefact; the
rest of the system exists to compute it correctly.

VSLAs also routinely do not run double-entry accounting. The cashbox — a
physical lockbox, counted at every meeting by the treasurer — is the source
of truth. OQ-7 formalises this: **no GL in v1.** The decision has
consequences for every other choice in this ADR.

### Why a separate product line, not a SACCO module

Three concrete forces drove the split:

1. **Permission shape.** A SACCO `manager` oversees reconciliation, approves
   journals, closes periods. A VSLA `group_secretary` conducts meetings and
   enters attendance. There is no role overlap that makes a shared permission
   matrix coherent; forcing VSLA roles into the SACCO matrix produces a
   role set where the `manager` is the only one who can do anything, which
   is not how VSLAs operate.

2. **The share-out is not a SACCO operation.** SACCO equity is permanent
   capital. VSLA savings are returned at cycle end. Modelling share-out as
   a SACCO dividend distributes the wrong thing to the wrong base using the
   wrong formula. ADR-0028's dividend workflow exists and is correct for
   SACCOs; it is not the share-out.

3. **No GL means no accounting module.** If the cashbox is the book of
   record, the group edition does not need `journal_entries`,
   `gl_accounts`, `reconciliations`, `accounting_periods`, or any of the
   Phase 3–5 accounting machinery. That is a substantial simplification
   which the SACCO product line would lose if the two shared a database
   shape. A separate module keeps the VSLA path straightforward and the
   SACCO path unchanged.

### What ships in Phase 6

Twelve new tenant-scoped tables across three migrations (0044, 0045, 0046),
nine service classes following the ADR-0045 class pattern, one blueprint
with about 25 templates, and the phase exit criterion: **a group completes
a full cycle in staging — meetings held, loans issued and repaid, share-out
approved, distributed, and closed, with `sum(payouts) = closing_cash` — and
meeting close is blocked when the physical cashbox disagrees with expected.**

### What this ADR does not decide

- **GL integration.** Deferred to Phase 8+ (OQ-7). The intended chart is
  noted in `docs/05_functional_spec_group.md` §7 for a future ADR; this ADR
  does not create accounts.
- **Group federation.** Multiple groups coordinating is out of v1 scope.
- **Member portal.** Phase 8.
- **SMS notifications.** Phase 7.
- **Offline-first.** Out of scope; VSLA treasurers enter data post-meeting.
- **Print templates.** Scaffolded in `app/tenants/group/templates/group/`
  but land after exit criteria are green. The primary workflow is on-screen
  during the meeting.

- **Hybrid edition.** `tenants.edition` accepts `'hybrid'` ("SACCO with
  group products"). Phase 6 implements `'group'` only. `'hybrid'`
  behaviour — a SACCO that also runs group cycles — is deferred; the
  provisioning branch already treats it as SACCO for GL seeding. Whether
  hybrid should also get group tables is out of scope (see R1.6).

---

## Decision

### D1 — One group = one tenant; the `tenants` row is the group

There is no `groups` table. A VSLA is a tenant. The `tenants` row carries
the group's identity (name, slug), the membership boundary, and — through
RLS — the isolation from every other group.

The existing `members` table (the SACCO one) holds group members. A member
is a `members` row with `tenant_id` pointing at the group's tenant. Nothing
about the `members` schema changes: a VSLA member has a name, a phone
number, an `active` flag, and a `member_number` exactly as a SACCO member
does. The roles that differ (chair, secretary, treasurer) are per-cycle,
recorded in `group_positions` (D2-adjacent), not on the `members` row.

**Why not a `groups` table.** A `groups` table would live *inside* a tenant
(the tenant-is-a-SACCO model) or *outside* one (the tenant-is-a-platform
model). Neither is what a VSLA is. A VSLA is itself the boundary: it has
its own members, its own cash, its own books, and — under RLS — its own
visible row range. Adding a `groups` table inside a SACCO tenant makes a
SACCO the container for multiple VSLAs, which is a federation model that
§11 explicitly defers. Adding a `groups` table outside tenants duplicates
the tenant machinery: a second identity system, a second RLS policy shape,
One row in `tenants` with `edition = 'group'`
(the discriminator already exists — see R1.1) plus RLS is the minimal representation.

**Why reuse `members` not a new `group_members` table.** The columns are
identical (name, member_number, phone, joined_at, active). The FKs to
`users` and `tenants` are identical. The only reason to duplicate would
be if the SACCO member and VSLA member had divergent lifecycles, which
they do not. If they diverge in Phase 7+ (e.g., VSLA members need a
`cycle_status` column SACCOs do not), a new column on `members` is
cheaper than a new table. Members use `SoftDeleteMixin`
(`app/tenants/members/models.py:45`), so a VSLA member who leaves
mid-cycle is soft-deleted, not removed. The share-out (D6) computes
pro-rata over every member with savings entries in the cycle —
including soft-deleted members. A member who contributed for six of
nine months still gets a pro-rata payout at cycle end. Deliberate:
the group returns what was saved (see R2.1).

**Consequence for the members list route.** The group blueprint renders
`/group/members` (list) and `/group/members/new` (create) using the
existing `Member` model. SACCO member routes are unchanged; a group
chairman sees the group-member view because the blueprint is mounted at
`/group/` and the route handler filters by `tenant_id` (automatic under
RLS).

### D2 — Cycles have explicit `start_date`/`end_date`; one active cycle per tenant

A `group_cycles` row models a complete VSLA cycle. `cycle_number` is
sequential per tenant, starting at 1. `start_date` and `end_date` are
user-supplied at creation; the default `end_date` is `start_date + 9
months`, reflecting the common VSLA cadence but not enforcing it. A
partial unique index enforces **at most one active cycle per tenant**:

```sql
CREATE UNIQUE INDEX ux_group_cycles_one_active_per_tenant
    ON group_cycles (tenant_id)
    WHERE status = 'active';
```

The index fires in the database, not the service. Two concurrent "start"
requests race; one wins, the other gets IntegrityError, which
CycleService.start() translates to GroupError("cycle_already_active").
The service also pre-checks for a cleaner error message in the common
case; the constraint is the race backstop.

opening_cash is set at cycle creation from the prior cycle's
cash_closing (or 0 for the first cycle). Social and welfare funds
roll forward separately (see D6) and are not part of opening_cash.

Why explicit dates, not "9 months from creation." VSLAs are scheduled
by their members. A cycle that "ends when it ends" would leave meeting
scheduling ambiguous and the share-out date undefined. Explicit dates also
let the secretary pre-schedule meetings for the whole cycle at creation
time, which D3 requires.

Why partial unique index, not just a service check. The same race
argument as D2 of ADR-0045: the service check is the ergonomic path, the
constraint is the correctness backstop. The two do not conflict; both are
present.

Cancellation. active → cancelled is a legal transition (see §State
machines below). Cancelling an active cycle drops the partial unique
index predicate; a new cycle can then be created. This is the VSLA
equivalent of "we abandoned that cycle and started over." The cancelled
cycle's rows remain — meetings, loans, repayments — as an audit record,
but nothing new can be posted against them (status-gated at the service
layer).

### D3 — Weekly meetings pre-scheduled at cycle start; cancellations do not count against attendance

When a cycle transitions draft → active, MeetingService.schedule_cycle(cycle)
creates one group_meetings row per week between start_date and
end_date, each status = 'scheduled', scheduled_at derived from
start_date plus 7-day increments. meeting_number is sequential within
the cycle.

Meetings can be cancelled (scheduled → cancelled). A cancelled meeting
does not appear in attendance calculations, does not consume a meeting
number in any subsequent re-sequencing, and does not count toward
"meetings held" in the share-out run's summary stats. The share-out
formula (D6) does not reference meeting count directly — only cumulative
savings — so the cancellation's only effect is on attendance-based fine
calculations (OQ-4).

Why pre-schedule. The secretary who opens /group/meetings/today needs
a row to open. Without pre-scheduling, the "conduct meeting" flow has
nowhere to land. Pre-scheduling also gives the chair a calendar view for
the full cycle at creation time, which is the artefact VSLA members expect
("here are the 36 Saturdays we will meet").

Why cancellations do not count. A meeting that never happened cannot
have attendance. An attendance rate of present / meetings_held is
correct; present / meetings_scheduled would penalise the whole group
for a single cancellation. The attendance service filters
status = 'closed' meetings when computing per-member rates.

Meeting number collisions. If a meeting is cancelled after it was
created, the row keeps its original meeting_number. A new meeting is not
inserted to replace it — the date is simply a gap. This avoids
renumbering existing rows (which would confuse the meeting sheet print
archive) and matches the real-world artefact: the cancelled week is a
blank in the register.

### D4 — Collection order: savings → loan repayment → fines → social fund → welfare fund

When a member arrives at a meeting with less cash than their assessed
amounts, the cash is allocated in a fixed priority:

1. **Savings** — the member's compulsory savings contribution. Never
   skipped: a member who does not save is not a member in good standing
   at share-out, regardless of loan status.

2. **Loan repayment** — the loan's scheduled repayment (or outstanding
   balance for a bullet). Debt is senior to penalties and to the
   discretionary funds.

3. **Fines** — unpaid fines from prior meetings or this meeting's
   attendance fines (OQ-4). Senior to the funds because a fine is a
   penalty against the group, not a voluntary contribution.

4. **Social fund** — contribution to the group's mutual-aid fund. Pays
   out to members on emergencies; voluntary in the sense that it is not
   a loan obligation, but compulsory in the sense that membership
   requires it.

5. **Welfare fund** — contribution to the funeral/support fund. Same
   compulsory-but-lowest-priority treatment as social.

MeetingService.close() computes the expected cash from the entries and
checks that physical equals expected (D5). The service does not
enforce the collection order: the order is a prioritisation rule for
the shortfall case, which the UI surfaces as a pre-close warning ("this
member paid 50,000, allocated: savings 20,000, loan 25,000, fine 5,000,
social 0, welfare 0 — carry forward 0"). The service records the final
amounts as entered. A member's entry row can have any combination of
amounts, as long as each is non-negative.

Why enforce priority at the UI, not the service. A VSLA meeting is a
negotiation. The chair and member may agree, mid-meeting, to postpone a
fine or pay welfare instead of social. If the service refused, the chair
would simply enter the amounts they wanted anyway by manipulating the
form. Making the priority an advisory constraint matches how the
meeting actually runs and keeps the service's job — record what happened —
honest. The meeting sheet displays the priority so the chair allocates
deliberately.

Why this order. It matches the conventional VSLA order codified in
CARE and Plan International training materials. It puts membership
integrity (savings) ahead of debt recovery, which matters at share-out
(payout is pro-rata by savings; a member with no savings gets no
payout regardless of loan status). It puts debt ahead of penalties
(fines are the group's loss, not a member's) and both ahead of the funds
(funds roll forward across cycles; they are not at risk from a single
member's shortfall).

### D5 — Cashbox variance hard-blocks meeting close

A meeting transitions active → closed only when
cash_closing_physical == cash_closing_expected. The service computes:
```text

cash_opening                 = prior meeting's cash_closing_physical (or cycle.opening_cash for meeting 1)
cash_collections             = sum(entries.savings + entries.loan_repayment + entries.fine + entries.social + entries.welfare)
cash_disbursements           = sum(entries.loan_taken)
cash_closing_expected        = cash_opening + cash_collections - cash_disbursements
cash_variance                = cash_closing_physical - cash_closing_expected

```

The count is recorded once, at close (OQ-5). cash_variance is stored
for audit. Any non-zero value (positive or negative) blocks the close:
```python

if physical != expected:
    raise GroupError(
        "cashbox_variance",
        f"Physical {physical} does not match expected {expected} "
        f"(variance {physical - expected}). Resolve before closing.",
    )

```

The meeting stays active until the treasurer recounts and re-enters. In
practice the discrepancy resolves mid-meeting — a mis-counted note, a
member's arrears posted to the wrong row — and the recount succeeds. A
genuine theft or loss is recorded by entering the correct figure and
posting a loss via the fund's disbursement kind (which itself needs
group.fund.manage, held by the chair and treasurer, not the secretary).

Why hard-block, not warn-and-record. The roadmap exit criterion is
explicit: "Meeting close blocked on variance." A VSLA's cashbox is
physically counted at the end of every meeting by the treasurer in front
of the members. Allowing a close with a variance would make the count
theatre; the block makes it load-bearing. If the physical and expected
disagree, something real has happened that the group needs to resolve
before moving on.

Why record cash_variance at all if it is always zero. Because the
column is populated before the check fires. A meeting attempt that
fails to close has already stored the variance value; a follow-up
recount either confirms it was zero (most common) or records the
correct physical. The stored value is the diagnosis trail for a group
whose meetings are habitually under-reported.

Cycle end interaction. A cycle cannot transition active → closing
(D6's share-out initiation) while any meeting is still active or
scheduled. All meetings must be closed (physical counted) or
cancelled (skipped). The share-out cannot run over a half-counted
cashbox.

### D6 — Share-out is pro-rata by cumulative savings; funds roll forward

At cycle end, the total pool is computed and distributed to members
pro-rata by their cumulative savings contributions across the cycle:
```text

total_savings          = sum(group_meeting_entries.savings)
                        for member's entries where meeting_id belongs to the cycle
total_pool             = cash_closing_at_shareout
                       + sum(outstanding_loans_principal + interest)
                       - sum(unpaid_fines)
                       - sum(expenses)
member_payout          = (member_savings / total_savings) * total_pool
member_net_payout      = member_payout - outstanding_loan_offset

```

Social and welfare funds are not part of total_pool. They are
rolled forward into the next cycle's opening balances (via
group_fund_transactions rows of kind = 'rollforward' created when the
share-out run transitions distributed → closed).

group_shareout_runs stores the computed total_pool, interest_pool,
social_fund_rollforward, welfare_fund_rollforward. group_shareout_payouts
stores per-member shares_held, payout_amount,
outstanding_loan_offset, net_payout. The (shareout_run_id, member_id) pair is unique — one payout row per member per run.

Why pro-rata by savings, not by shares held or by equal split.
Cumulative savings is the only recorded quantity that reflects each
member's contribution over the full cycle. Equal split ignores that
members save different amounts. Shares held is a SACCO concept that
would require tracking a per-member share count the group does not
naturally maintain. Pro-rata savings is what every VSLA constitution
specifies.

Why interest is added to the pool but not separately distributed.
The loan interest is group income; it accrues to the pool. If interest
were distributed separately (e.g., only to lenders) the accounting would
require tracking who funded which loan, which a cashbox does not do. The
pool-and-pro-rata approach is the practical simplification every VSLA
makes.

Why funds roll forward rather than pay out. Social and welfare funds
exist to cover emergencies and funerals. If paid out at cycle end, the
new cycle would start with zero cover, defeating the purpose. Every VSLA
training manual says to roll these forward. The rollforward entry on
distributed → closed is what makes the new cycle's opening balances
include them, without a separate "carry forward" step at next-cycle
creation.

Why outstanding_loan_offset reduces the payout rather than requiring
pre-payment. At cycle end, a member who still owes a loan must have that
loan settled for the pool to balance (D6's sum(outstanding_loans_*) in total_pool term assumes it will be collected). Deducting the
outstanding balance from the payout is how every VSLA does it — the
member's savings collateralise the loan at liquidation. The payout is
paid net of the offset; if offset >= payout, the member receives 0 and
still owes the difference (recorded in net_payout as a negative number,
which the run's approval step flags for chair attention).

Why approved → draft revert is allowed only before any payout.
Once a single payout is recorded, the numbers are physically committed to
members (money has moved). Reverting to draft would orphan that payment.
If a mistake is found after one payout, the run's approved numbers
stand; a post-run correction is a new group_fund_transactions row of
kind = 'adjustment' (once the fund model supports it in Phase 7) or a
next-cycle adjustment. The service enforces:
ShareoutService.revert_to_draft(run) raises
GroupError("payouts_recorded") if any payout has paid_at IS NOT NULL.

### OQ-1 — Loan interest: per-cycle default, per-loan override

Each group_cycles row carries a default_interest_rate set by the
chair at cycle creation. Each group_loans row carries its own
interest_rate; on creation, GroupLoanService.create() defaults the
loan's rate to the cycle's rate, but the chair or secretary can override
it in the form. Override is logged in the loan's audit trail (via
created_by_user_id — the loan row does not carry a per-field audit;
docs/05_functional_spec_group.md §6 is the flow, and §4's state machine
governs approvals).

Why per-cycle default. Most groups use one rate for the whole cycle.
Asking per loan is friction with no information. The default gives the
expected value; the override covers the loan that came up mid-cycle with
a different term.

Why allow override at all. A VSLA may lend at 10% for one-meeting
emergency loans and 5% for longer terms, within the same cycle. A
fixed cycle rate would force the group to record the emergency loan at
the wrong rate.

### OQ-2 — One concurrent loan per member

A member can hold at most one group_loans row with status in
('pending', 'active') at a time. GroupLoanService.create() enforces:
```python

existing = GroupLoan.query.filter(
    GroupLoan.tenant_id == tenant_id,
    GroupLoan.member_id == member_id,
    GroupLoan.status.in_(("pending", "active")),
).first()
if existing is not None:
    raise GroupError(
        "concurrent_loan",
        f"{member.display_name} already has an open loan (#{existing.id}). "
        f"Close or write off before issuing another.",
    )

```

No database-level unique index — the constraint is a partial unique over
(tenant_id, member_id) WHERE status IN (...), which Postgres supports
via a partial index, and adding it is defensible. §OQ-2 in the functional
spec says "One concurrent loan per member" as a policy; the policy is
enforced at the service layer in v1. If real tenants push back (a
legitimate "top-up" case), a Phase 7 ADR loosens the constraint.

Why one. A VSLA lends at its meetings, in small amounts, with
short terms (OQ-3: 1–3 meetings, bullet repayment). The whole point is
fast turnaround. A member who cannot repay one loan before taking
another is exactly the member the group should stop lending to. The
constraint is a safety mechanism the group's social pressure reinforces.

### OQ-3 — Loan term 1–3 meetings, bullet repayment

group_loans.term_meetings is an integer in {1, 2, 3}.
interest_amount is computed at creation as
principal * interest_rate * (term_meetings / 52) — i.e., the rate is
annualised, the term is in weeks. The single-bullet repayment means
group_loan_repayments normally has one row per loan (at maturity), with
interest_paid and principal_paid computed from the amounts. A partial
prepayment is allowed (the amount field is free-form) but the
repayment row records how much went to interest vs principal via the
interest_paid and principal_paid columns, both of which must sum to
amount.

Why bullet, not amortised. Amortised repayment over 3 meetings
requires a per-meeting schedule the VSLA does not maintain. The group
collects the full amount at maturity; the member knows the number from
the loan sheet. Bullet is what VSLAs do.

Why 1–3, not open-ended. Longer terms exceed the cycle length in
most cases and interfere with share-out. A loan whose maturity is past
cycle.end_date cannot be settled at share-out cleanly; the offset
becomes a fraction of the payout. Capping at 3 meetings keeps every loan
inside the cycle it was issued in.

### OQ-4 — Attendance fines: automatic on absent and late

AttendanceService.mark() writes the row and, if the catalog contains
active absence and lateness fine codes, creates group_fines_applied
rows referencing the catalog entry. Waiving requires group.fine.waive
(chair or secretary) and records waived_by_user_id and
waiver_reason on the fines_applied row. The fine is recorded at
attendance time but collected through the meeting entry's
fine_amount field at close.

Why automatic. A manual fine process depends on the secretary
remembering, which fails. Automatic fines are the norm: the attendance
register is the trigger; the fine is the consequence. The chair can
still waive in the meeting if the absence was excused
(absent_with_apology is its own status — OQ-4's fine default fires
only on absent_no_apology and late; absent_with_apology does not
auto-fine).

Why separate applied vs catalog. The catalog (group_fines_catalog)
holds the schedule: late = 5,000 UGX, absent = 10,000 UGX, both
configurable per tenant. The applied table holds the incidents. A
catalog update (e.g., raising the late fine mid-cycle) affects only
future incidents; past applied fines keep their amount at time of
application. This is the same
catalog/applied pattern accounting uses for GL accounts vs journal
lines.

Why waived as a flag, not a delete. A waived fine is a real
decision by a named officer; deleting it loses the audit trail. The
waived boolean plus waived_by_user_id plus waiver_reason (which
should be populated, though the service warns if empty rather than
refusing) records who waived what and why.

### OQ-5 — One physical count per meeting, at close

group_meetings.cash_closing_physical is set exactly once, in
MeetingService.close(). No intermediate counts are recorded. The
column can be updated only while status = 'active' and the meeting is
not yet closed; once closed, the column is frozen.

Why once. Every additional count is an opportunity for confusion
("which count is real?"). The meeting's cash is counted at the end, by
the treasurer, in front of the members. One count is the operational
reality and the data model matches it.

Why at close, not at open. The open is a handoff (previous meeting's
closing count is the opening balance), not a count. Only the closing
count resolves the meeting's cash flow. Recording an open count would
duplicate the prior meeting's close and create a second number that
might disagree.

### OQ-6 — Single chair approval; treasurer attests at distribution

group.loan.approve is held by chair and secretary (per §5 permissions);
group.loan.disburse is held by chair, secretary, and treasurer. The
approval is recorded on the loan (approved_by_user_id, approved_at);
the disbursement is recorded on the meeting entry (loan_taken_amount)
with posted_by_user_id pointing at whoever entered it.

At share-out distribution, the treasurer attests each payout by setting
paid_by_user_id on the group_shareout_payouts row. The chair's
approval is implicit in the run's approved_by_user_id. There is no
two-signature requirement on individual loans; the group's social
cohesion is the second signature in practice.

Why single approval. VSLAs approve loans at the meeting, in front of
the group. There is no separate approval layer to model. A chair +
secretary requirement would block the secretary's own emergency loan
(the secretary can approve it themselves, since the permission is held by
both). This is acceptable: the group sees every loan, and abuse is
corrected at the next meeting, not by a software signature.

Why treasurer attests distribution. The treasurer holds the cashbox.
The share-out distribution is the single event that empties it. A
per-payout attestation ("treasurer handed this envelope to this member")
is the minimum audit trail; a per-payout approval would imply the
treasurer might refuse, which is not how distribution runs.

### OQ-7 — No GL in v1; cashbox is the source of truth

No journal_entries, no gl_accounts, no accounting_periods for
group tenants. The cashbox is maintained directly: group_meetings
records cash_opening, cash_collections, cash_disbursements,
cash_closing_expected, cash_closing_physical; D5's reconciliation is
the whole accounting.

The group role set (group_chair, group_secretary, group_treasurer)
is denied every accounting.* and report.* permission at the RBAC
layer. A group user who somehow visits /accounting/ gets a 403 from the
permission check, not an empty page.

Why no GL. A VSLA does not run double-entry accounting. Forcing one
would require teaching every secretary debits and credits and would
introduce a month of learning where a two-day training suffices. The
cashbox is real; it is counted; it is what the members trust. Building
a GL on top of it would be a loss of faith in the primary record.

Why deny accounting and reports. These permissions gate routes that
assume GL data. A group tenant has none. Denying them uniformly gives a
clean 403 rather than a broken dashboard. The list is enumerated in
_PHASE6_GROUP_PERMISSIONS as a _DENIED set for readability; the
implementation is a subtraction from the tenant role's permission set in
rbac.py's role construction, not a per-route check.

Consequence for Phase 8. If a group tenant wants consolidated
reports across a SACCO subsidiary, the group's cashbox becomes a data
source for a translator that posts a summary entry into a parent GL.
The translation is a Phase 8 concern; the group's book stays the
cashbox.

### OQ-8 — GroupError is a standalone base class
```python

class GroupError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {message}" if message else code)

```

All group services raise GroupError (or a subclass). The blueprint's
error handler catches GroupError and flashes its message. There is no
shared base with BankError / AccountingError / ReconciliationError —
the platform has no cross-module error base today, and inventing one in
Phase 6 would touch every Phase 3–5 service for no immediate gain.

Why standalone. ADR-0045's BankAccountError subclasses BankError,
which subclasses Exception directly. The pattern is per-module error
hierarchy, one root per bounded context. GroupError is the group
context's root. A future ADR that introduces a platform-wide base can
refactor all roots consistently; adding the base to every module today
would be premature.

Why code-plus-message, not message-only. Routes and tests need to
distinguish failure modes programmatically. GroupError("cycle_already_active")
is checkable; GroupError("A cycle is already active") is not. Every
service raises a stable code; the message is for humans.

## State machines

Four state machines govern entity lifecycle. All transitions are
enforced at the service layer; no DB CHECK constraints on status
because the transition graph (which prior status can go to which
next) is not expressible as a CHECK — it is a graph, not a domain.

Cycle (group_cycles.status)
```text

draft ──start──▶ active ──initiate_shareout──▶ closing ──shareout_complete──▶ closed
                   │                              │
                   └──cancel──▶ cancelled         └──abort_shareout──▶ active

```

Guards:

    start requires at least one member and all three positions
    (chair, secretary, treasurer) filled in group_positions for
    this cycle.

    initiate_shareout requires every loan in the cycle to be closed or
    written_off, and every meeting in the cycle to be closed or
    cancelled.

    shareout_complete requires the share-out run to be closed (D6).

Meeting (group_meetings.status)
```text

scheduled ──start──▶ active ──close──▶ closed
     │
     └──cancel──▶ cancelled

```

Guards:

    start requires held_at to be populated (the actual start time,
    recorded by the secretary when the meeting is opened).

    close requires cash_variance = 0 (D5).

Loan (group_loans.status)
```text

pending ──approve_and_disburse──▶ active ──repay──▶ closed
                                       │
                                       └──write_off──▶ written_off

approve_and_disburse is a single event: the VSLA approves and hands
the cash in the same meeting moment. Two states (approved then
disbursed) would model a delay that does not happen. The
disbursed_meeting_id and disbursed_at on the row record which
meeting and when.

write_off records written_off_at and written_off_reason; the
amount is treated as an expense of the cycle for D6's total_pool
calculation. A written-off loan still appears in the member's loan
history but does not reduce the share-out pool beyond the unrecoverable
interest already accounted for.

```

Share-out (group_shareout_runs.status)
```text

draft ──review──▶ reviewed ──approve──▶ approved ──distribute──▶ distributed ──close──▶ closed
                                             │
                                             └──revert──▶ draft   (only if no payout recorded)

```

Guards:

    approve requires sum(payouts.payout_amount) = total_pool and
    locks the run's numbers (they cannot be recomputed after approve).

    distribute requires every payout's paid_at to eventually be
    populated; the transition does not wait for all payouts, but close
    requires all of them (sum(payouts.net_payout) = cash_closing).

    close requires every payout to have paid_at IS NOT NULL and the
    sum check above, and creates the rollforward fund transactions for
    social and welfare (D6).

## Entity schemas

Twelve new tables. All tenant-scoped (carry tenant_id), all under
strict RLS from the migration that creates them. Abbreviated column
lists below; full DDL in the migration files.

Migration 0044 — group_cycles_meetings (7 tables):

    group_cycles: id, tenant_id, cycle_number, label,
    start_date, end_date, status, share_price, opening_cash,
    default_interest_rate, created_by_user_id, timestamps.
    Unique (tenant_id, cycle_number). Partial unique (tenant_id) WHERE status = 'active'.

    group_meetings: id, tenant_id, cycle_id, meeting_number,
    scheduled_at, held_at, status, conducted_by_user_id,
    closed_by_user_id, closed_at, cash_opening, cash_collections,
    cash_disbursements, cash_closing_expected, cash_closing_physical,
    cash_variance, minutes_text, notes.
    Unique (cycle_id, meeting_number).

    group_attendance: id, tenant_id, meeting_id, member_id,
    status (present / late / absent_with_apology /
    absent_no_apology), signed, notes. Unique (meeting_id, member_id).

    group_meeting_entries: id, tenant_id, meeting_id, member_id,
    savings_amount, loan_repayment_amount, fine_amount,
    social_contribution, welfare_contribution, loan_taken_amount,
    notes, posted_at, posted_by_user_id. Unique (meeting_id, member_id). CHECK all amounts >= 0.

    group_fines_catalog: id, tenant_id, code, name, amount,
    reason_type, active. Unique (tenant_id, code).

    group_fines_applied: id, tenant_id, meeting_id, member_id,
    catalog_id, amount, waived, waived_by_user_id,
    waiver_reason, settled_at.

    group_positions: id, tenant_id, cycle_id, position
    (chair / secretary / treasurer), member_id, since_date,
    until_date. Unique (cycle_id, position).

Migration 0045 — group_loans (2 tables):

    group_loans: id, tenant_id, member_id, cycle_id,
    principal, interest_rate, interest_amount, term_meetings,
    purpose_text, status, approved_at, approved_by_user_id,
    disbursed_meeting_id, disbursed_at, maturity_meeting_id,
    balance_principal, balance_interest, written_off_at,
    written_off_reason.

    group_loan_repayments: id, tenant_id, loan_id, meeting_id,
    amount, interest_paid, principal_paid, posted_at,
    posted_by_user_id.

Migration 0046 — group_shareout_funds (3 tables):

    group_shareout_runs: id, tenant_id, cycle_id (unique),
    status, total_pool, interest_pool,
    social_fund_rollforward, welfare_fund_rollforward, approved_at,
    approved_by_user_id, distributed_at, distributed_by_user_id,
    notes.

    group_shareout_payouts: id, tenant_id, shareout_run_id,
    member_id, shares_held, payout_amount,
    outstanding_loan_offset, net_payout, paid_at,
    paid_by_user_id, signature_ref. Unique (shareout_run_id, member_id).

    group_fund_transactions: id, tenant_id, cycle_id,
    meeting_id, fund (social / welfare), kind
    (contribution / disbursement / refund / rollforward), member_id,
    amount, reason, posted_at, posted_by_user_id.

Every table's migration includes the strict RLS policy pattern from
docs/phase4_complete.md §17: ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY, POLICY tenant_isolation USING (tenant_id = current_setting('app.current_tenant')::int). No table is exempt.

## Permissions

New constant set _PHASE6_GROUP_PERMISSIONS in rbac.py, granted to
the three group roles per the matrix below. All other tenants' roles
(SACCO) do not gain these; group tenants' roles do not gain SACCO
permissions.
| Permission | chair | secretary | treasurer |
|---|---|---|---|
| group.read | ✓ | ✓ | ✓ |
| group.cycle.manage | ✓ | ✓ |  |
| group.cycle.start | ✓ |  |  |
| group.cycle.shareout | ✓ | ✓ | ✓ |
| group.meeting.schedule | ✓ | ✓ |  |
| group.meeting.conduct | ✓ |  |  |
| group.meeting.close | ✓ | ✓ | ✓ |
| group.meeting.minutes | ✓ | ✓ |  |
| group.cashbox.manage | ✓ |  |  |
| group.loan.approve | ✓ | ✓ |  |
| group.loan.disburse | ✓ | ✓ | ✓ |
| group.fine.manage | ✓ |  |  |
| group.fine.waive | ✓ | ✓ |  |
| group.fund.manage | ✓ | ✓ |  |
| group.position.manage | ✓ |  |  |
| group.shareout.execute | ✓ | ✓ | ✓ |

Design principle (inherited from ADR-0045 D7): irreversible operations
(cycle.start, shareout.execute) require chair, or chair plus the
other officers. The chair is the group's accountable officer; where an
action cannot be undone without member impact, the chair's presence is
the safeguard.

Denied. The three group roles are subtracted from
accounting.* and report.* in the role construction. Enumerated as
_DENIED_FROM_GROUP_ROLES in rbac.py for readability (a frozenset
listing every permission in those namespaces). The implementation is
GROUP_ROLE_PERMISSIONS - _DENIED_FROM_GROUP_ROLES at construction
time, so adding a new accounting.* permission in a future phase
automatically denies it to group roles — the denied set is
forward-compatible by design.

## Services

Nine services in app/tenants/group/services/, following the
ADR-0045 class pattern (*Service class with @classmethod methods,
validate-before-write, GroupError for every failure mode,
get_tenant_id() for tenant context).
| Service | File | Responsibilities |
|---|---|---|
| CycleService | cycle_service.py | Create, start, initiate_shareout, complete_shareout, cancel; guards D2 |
MeetingService	meeting_service.py	schedule_cycle, start, close (D5), cancel; computes cash expected
AttendanceService	attendance_service.py	mark, waiver; auto-fires fines (OQ-4)
CashboxService	cashbox_service.py	record_physical_count, compute_variance; the D5 primitive used by MeetingService.close
FineService	fine_service.py	Catalog CRUD, apply, waive, settle
GroupLoanService	loan_service.py	Create, approve_and_disburse, repay, write_off; OQ-1/2/3
ShareoutService	shareout_service.py	create_run, review, approve, distribute, close, revert_to_draft; D6, share-out state machine
SocialFundService	social_fund_service.py	contribute, disburse, refund, rollforward for fund = 'social'
WelfareFundService	welfare_fund_service.py	Same for fund = 'welfare'

The fund services share an internal _FundService base (module-level
private) with the fund discriminator as a parameter. Two public classes
keep the call sites named explicitly (SocialFundService.disburse(...)
rather than FundService.disburse('social', ...)) because the two funds
have different approval policies in practice (social disbursements are
often rubber-stamped; welfare disbursements follow a bereavement event).

GroupError is defined in app/tenants/group/classification.py (the
module the bank context uses for its error base) alongside the group's
enumerations (CycleStatus, MeetingStatus, LoanStatus,
ShareoutStatus, AttendanceStatus, FundKind, FundTransactionKind,
PositionKind). Enum values are the string literals listed in the
schemas; the classes are enum.StrEnum subclasses, matching the Phase 5
convention.

## Exit criterion

Phase 6 is complete when the following test passes end-to-end in the
test suite and once manually in staging:

tests/integration/test_group_full_cycle.py::test_full_cycle_shareout_balances:

    Provision a group tenant with one cycle (opening_cash = 0).

    Add 5 members; assign chair, secretary, treasurer to three of them.

    Start the cycle → 36 weekly meetings scheduled.

    Conduct meetings for 4 weeks. At each:

        Mark attendance (one member absent no apology at week 3 → fine).

        Enter savings for each present member.

        Issue one loan (chair approval) at week 1, disbursed same meeting.

        Collect loan repayment at week 4.

        Count cashbox; assert variance 0; close.

    Assert meeting close is blocked when physical ≠ expected:
    open week 5, enter entries, set physical to a wrong value,
    MeetingService.close() raises GroupError("cashbox_variance").
    Correct the physical; close succeeds.

    Cancel weeks 6–36 as "cycle ended early" (scheduled → cancelled).

    CycleService.initiate_shareout() → status closing;
    ShareoutService.create_run() computes total_pool from D6.

    Review → approve → distribute (record each payout's paid_at) →
    close.

    Assert sum(group_shareout_payouts.net_payout) equals
    cash_closing of the last meeting (plus the closing meeting's
    implied close, if any). The number must balance to the shilling.

    Assert the cycle is closed; assert social and welfare rollforward
    rows exist on group_fund_transactions with
    kind = 'rollforward'; assert the totals equal the sum of the
    respective fund contributions minus disbursements across the cycle.

A second test, test_meeting_close_blocked_on_variance, is the
narrower version of step 5 and is the direct roadmap exit criterion.
A third, test_shareout_revert_after_payout_rejected, verifies D6's
approved → draft guard.

## Consequences

### Positive

    One product line, one platform. Group tenants share the
    provisioning, RLS, member model, user model, and login flow with
    SACCO tenants. The cost is twelve new tables and nine services, not a
    parallel application.

    Share-out is the primary artefact. Every service in the group
    context exists to compute a correct share-out. The exit criterion
    tests the whole chain, not individual services in isolation.

    Cashbox integrity is enforced. D5 makes the physical count
    load-bearing; a meeting cannot close if the count disagrees. This is
    the single most-tested behaviour in the integration suite.

    No GL means no accounting prerequisites. A group tenant
    onboards in minutes; there is no chart-of-accounts setup, no opening
    balance import, no period-close step before the first meeting.

    Roles are already seeded. group_chair, group_secretary,
    group_treasurer exist from Phase 0. _PHASE6_GROUP_PERMISSIONS is
    a grant set, not a schema change.

    The service pattern is uniform. All nine services follow
    ADR-0045's shape. A developer who has read BankAccountService can
    read any group service.

### Negative

    Twelve tables, nine services, ~25 templates, five test files.
    The estimate is 15–20 commits across 3–4 sessions; Phase 6 is the
    largest single phase since Phase 3. The scope is real.

    Share-out math is subtle. D6's total_pool involves five
    terms. An off-by-one in unpaid_fines or expenses moves every
    member's payout. The exit test balances to the shilling; the unit
    tests use worked examples that cover each term. The risk is
    real but bounded by the test.

    No GL means no financial statements for group tenants. A
    regulator asking for a group's balance sheet gets the cashbox
    report, not a P&L. This is a deferral (OQ-7) with a stated Phase 8+
    path.

- **Two tenant discriminator columns overlap.** `tenants.edition`
  (`sacco`/`group`/`hybrid`, business-level) and `tenants.entity_type`
  (`sacco`/`group`/`union`/`platform`, ADR-0038 reserved, structural) both
  distinguish group tenants. Phase 6 provisioning sets both to `'group'`;
  no code yet reads `entity_type` (ADR-0038 reserves it for a v1.5
  hierarchy feature). The overlap is documented but not resolved — a
  future ADR could collapse one into the other (see R1.2).

    OQ-2 (one loan per member) is a policy, not a constraint. A
    direct SQL insert bypasses the service check. Mitigation: the
    blueprint is the only write path; direct SQL is an unmonitored
    escalation.

    Rollforward is a one-shot at close. If the share-out close
    fails partway (some payouts recorded, some not), the rollforward
    transactions are not created. Recovering requires a manual
    group_fund_transactions insert. Acceptable for v1 (the
    share-out close is the last step in a slow, human-paced flow); a
    Phase 7 ADR can make it atomic if needed.

### Neutral

    Meeting cancellation is a blank, not a renumber. The register has
    gaps. This is correct for the artefact and wrong for anyone expecting
    an unbroken sequence. Documented in D3.

    share_price is recorded on the cycle but not used in the
    share-out formula. It is available for future use (e.g., a
    "shares held" calculation that gives each member an initial weight),
    and for the meeting sheet to display. D6's pro-rata by savings does
    not need it.

    The signature_ref column on group_shareout_payouts is a
    string, not a file FK. It records a reference to a physical
    signature on a paper register, not a digital signature. Digital
    signatures are Phase 9.

    Fine catalog codes are user-supplied, not fixed. A tenant can
    name its absence fine ABSENT or A or FINE_ABSENCE. The service
    uses the reason_type column to distinguish for OQ-4's auto-apply,
    not the code.

    The two fund services are near-duplicates. They share a private
    base; the public classes are thin. A future ADR could unify them, but
    the current split makes the call sites clearer and the tests
    per-fund meaningful.

## Alternatives rejected

### A — A groups table inside a SACCO tenant (multi-group-per-tenant)

A SACCO could host multiple VSLAs under its tenant, each a groups row.

Rejected. This is the federation model §11 explicitly defers. It
also breaks the RLS boundary: two VSLAs under one SACCO tenant would
be visible to each other under the tenant-isolation policy, requiring a
second RLS dimension (current_group) that the platform does not have.
The tenant boundary is the group boundary; a SACCO that wants to host
a VSLA opens a second tenant for the VSLA. (The schema is already
prepared for a future federation feature — `tenants.parent_tenant_id`
is a self-FK reserved by ADR-0038. Phase 6 does not use it; see R1.3.)

### B — A shared members table with a kind column

Add kind to members ('sacco' | 'group') so one table serves both
product lines.

Rejected. The members schema is identical for both; adding a
kind column would be denormalised information (the member's kind is
the tenant's kind) and would invite queries to filter on it, which is
exactly what RLS already does. If members ever needs a column that
only group members use, add the column (nullable) rather than the
discriminator.

### C — An amortised loan schedule

Model each loan as N scheduled repayments, one per meeting, computed at
creation.

Rejected. VSLAs lend bullet-style at 1–3 meeting terms. An amortised
schedule would be unused by the groups and would obscure the single
repayment that actually happens. OQ-3's bullet model matches the
operational reality.

### D — Share-out by shares held, with a shares table

Introduce a group_shares table (member, cycle, count) and compute
payout as shares_held * share_price * (pool / total_shares).

Rejected. A VSLA does not maintain a share count separate from
savings. Adding a shares table would require an extra workflow (record
shares at each meeting) with no operational match. The share_price
column is recorded for future flexibility; the payout formula uses
savings (D6) because that is the quantity members actually track.

### E — Soft-block variance (warn and record)

Allow meeting close with a non-zero variance, recording the difference.

Rejected. D5's reasoning applies. The roadmap exit criterion is
explicit; a warn-and-record model would fail it. A group that cannot
balance its cashbox at a meeting has a real problem that the software
should force the group to resolve.

### F — Two-signature approval on loans

Require chair + secretary to approve every loan.

Rejected. OQ-6's reasoning applies. VSLA loans are approved in
front of the group; the group is the second signature. A software
two-signature would block the secretary's own emergency loan (since
they hold the permission) or require a fourth role to break the
deadlock.

### G — GL integration in v1

Create the accounts listed in spec §7 (1000 Cash, 1200 Loans Receivable, ...) and post each cashbox movement to a journal.

Rejected. This is OQ-7's decision inverted. The complexity of
maintaining a GL alongside a cashbox doubles the data entry the
secretary performs, with no value the members see. The cashbox is what
they trust. A future ADR (Phase 8+) can translate a closed cycle's
cashbox movements into a summary journal for a parent entity; the
group's book stays the cashbox.

### H — Migrations in one file

Ship all twelve tables in a single 0044_group_edition migration.

Rejected. Three migrations (0044, 0045, 0046) match the service
groupings: cycles/meetings (no loans, no funds), then loans, then
share-out and funds. The split lets the migration files be reviewed
independently, lets a partial rollout (if one service is delayed) leave
the DB in a coherent state, and matches the pattern Phase 3–5 used for
multi-table features.

### I — A separate group_blueprint with its own URL prefix

Mount the group routes at /group/ (this is what is chosen) versus
overloading existing /members/, /meetings/ routes with tenant-kind
dispatch.

Chosen: separate prefix. The routes differ in shape (a group meeting
has attendance and a cashbox; a SACCO meeting has minutes only), and
the templates differ substantially. A /group/ prefix keeps the
blueprint boundary clean and prevents an accidental group-context
request from hitting a SACCO template.

## Migration numbering

Three migrations, landing in order:
| # | File | Tables |
|---|---|---|
| 0044 | 0044_group_cycles_meetings.py | group_cycles, group_meetings, group_attendance, group_meeting_entries, group_fines_catalog, group_fines_applied, group_positions |
| 0045 | 0045_group_loans.py | group_loans, group_loan_repayments |
| 0046 | 0046_group_shareout_funds.py | group_shareout_runs, group_shareout_payouts, group_fund_transactions |

All three migrations follow 0021_cash_gl_accounts's RLS pattern:
disable RLS, create/alter table, enable RLS, create policy, re-enable
force-RLS. Down-migrations are manual-review-only (docstring
requires a human check before downgrading), matching 0027's
discipline. Down-migrations drop the tables in reverse order; no data
preservation is attempted because the tables are new in Phase 6 and a
downgrade implies abandoning group data — a deliberate human decision,
not an automatic one.

Round-trip verification before commit (per the commit discipline):
flask db upgrade to 0046, then flask db downgrade 0043_bank_gl_codes
(explicit revision, not -1 — Flask-Migrate's -1 does not work, per
the operational convention), then flask db upgrade back to 0046.
flask db current must report 0046_group_shareout_funds at both
ends.

Numbering. Migration numbers are allocated by landing order, not by
ADR sequence (per ADR-0028's precedent, cited in ADR-0045's migration
numbering). The reservation is 0044–0046; if the deferred
0038_partitions migration (ADR-0028 / ADR-0041) lands first, the
three group migrations shift to 0045–0047 and this ADR's numbering
section is revised by an R-block. No partition migration is on the
Phase 6 roadmap.

## Planning notes

    Scaffold state. app/tenants/group/ was seeded in Phase 0 with
    0-byte files: nine services, models.py, forms.py, routes.py,
    blueprint.py, permissions.py, __init__.py, README.md, ~25
    templates, two static files, five test files. Every file is named
    for its eventual content. Trust the names; deviate only with
    reason. The scaffold is the plan made visible.

    Roles already seeded. group_chair, group_secretary,
    group_treasurer are in rbac.py from Phase 0. Phase 6 adds
    permissions, not roles.

- **Provisioning is partially edition-aware.** `provision_tenant(edition=...)`
  already skips GL seeding for non-SACCO editions
  (`if edition in ("sacco", "hybrid")`). But it seeds SACCO-shaped
  savings products, share products, and loan products unconditionally —
  a group tenant created today would inherit SACCO product rows it does
  not need. Phase 6 gates those seeds on `edition in ("sacco",
  "hybrid")` and adds Group-specific defaults (fines catalog, fund rows,
  meeting-schedule template). See R1.4.

- **CLI hardcodes `edition="sacco"`.** `app/cli.py` at two call sites
  (`cli.py:184`, `cli.py:2326`) creates tenants with `edition="sacco"`
  hardcoded. Phase 6 adds an `--edition` flag (or a separate
  `flask create-group` command) so group tenants can be created from the
  CLI without a web form. See R1.5.

    ADR-0028 (deferred). docs/01_vision_scope.md §"Lender Edition"
    is a separate, later product line; ADR-0047 does not touch it.

    Pre-flight required before 0044. Run the 6-grep drift check
    against shipped code (does this ADR reference models, columns,
    permissions, templates, and routes that actually exist in the
    codebase today?). Phase 5's ADR-0045 required 16 revisions
    (R1.1–R1.16) — every one caught a real drift. The pre-flight is the
    highest-value discipline in the repository. The R1 block (if any)
    lands as a separate commit before the first line of
    implementation code.

    Estimated effort. 15–20 commits across 3–4 sessions:

        This ADR (1 commit) + pre-flight R1 if drift (1 commit)

        Migration 0044 (1 commit) + round-trip verification

        CycleService (1) + tests (1)

        MeetingService + AttendanceService + CashboxService (1) +
        tests (1)

        FineService (1) + tests (1)

        Migration 0045 (1) + GroupLoanService (1) + tests (1)

        Migration 0046 (1) + ShareoutService + fund services (1) +
        tests (1)

        Routes + forms + blueprint (1) + templates (~25 files, 1
        commit) + HTTP tests (1)

        Exit-criterion integration test (1) + docs sweep (1) + tag
        v0.15.7-group-edition (1)

    Roughly 16–18 commits. The templates commit is the only one that
    touches many files at once; it is cohesive (every template serves
    the blueprint's views) and the diff is small per file.

    Tag target. v0.15.7-group-edition. The current tags end at
    v0.15.6-ui-polish (Phase 5.5). Phase 6 is the next minor.

## Revisit criteria

This decision should be revisited if:

    A real tenant needs a multi-group-per-SACCO federation. The
    groups table rejected as Alternative A becomes required. A future
    ADR introduces the table and a current_group RLS dimension. The
    current model is compatible with adding a group dimension later
    (every group-scoped table already carries tenant_id; adding
    group_id is a column add, not a redesign).

    The share-out formula proves wrong for a subclass of VSLAs.
    Some VSLAs weight the pool by attendance or by loan repayment
    history, not strictly by savings. A future ADR introduces a
    shareout_formula column on the cycle (enum: pro_rata_savings
    default, other variants) and a strategy interface in
    ShareoutService. The current formula is the default and the
    documented one; adding alternatives is additive.

    The cashbox variance block causes operational pain. A group
    that habitually cannot balance finds the meeting cannot close and
    the secretary stops using the system. If this happens (real
    tenant feedback, not speculation), a Phase 7 ADR introduces a
    "record variance with officer attestation" path — but that weakens
    the exit criterion, so it is a deliberate ADR, not a code change.

    The _DENIED_FROM_GROUP_ROLES subtraction becomes a maintenance
    burden. Every new accounting.* or report.* permission must
    be added to the denied set. The current design is a frozenset
    listed explicitly; if the list grows past ~30 entries, a prefix-
    based check (perm.startswith('accounting.')) becomes clearer.
    Not a Phase 6 concern.

- **`edition` and `entity_type` are consolidated.** The two
  discriminator columns (R1.2) overlap; a future ADR may collapse one
  into the other. Phase 6 reads `edition`; it does not read
  `entity_type`. Consolidation is a schema-cleanup concern, not a
  Phase 6 one.

    GL integration is added (Phase 8+). OQ-7's no-GL decision
    becomes a translation layer: closed cycles are translated to
    summary journals for a parent GL. The current tables are sufficient
    data (every cashbox movement is recorded); the translation is
    the new work, not a schema change to group tables.

    Group federation lands. groups table inside a SACCO tenant,
    group_id on every group-scoped table, second RLS dimension. The
    current tables are additive-compatible (add column, backfill with
    the tenant's single group id).

None of these is on the Phase 6 roadmap.

## References

    docs/05_functional_spec_group.md — the functional spec this ADR
    formalises; §2 decisions and OQ-1–OQ-8, §3 entities, §4 state
    machines, §5 permissions, §6 workflows, §7 GL deferral, §8
    migration plan, §9 services, §10 testing, §11 out of scope

    docs/21_development_phases.md — Phase 6 section (the roadmap this
    ADR serves)

    docs/01_vision_scope.md — the product vision; the "two product
    lines" framing

    docs/27_lender_edition_note.md — the deferred third product line
    (ADR-0028's territory); not touched by this ADR

    ADR-0002 — multi-tenancy model (the tenants row as boundary; D1)

    ADR-0028 — GL posting timing and schema placement (immutability,
    migration numbering convention); deferred for v1 Group (OQ-7)

    ADR-0045 — Bank account GL codes (service class pattern, *Error
    base class, validate-before-write, pre-flight discipline); the
    template this ADR follows

    app/core/security/rbac.py — group_chair, group_secretary,
    group_treasurer (Phase 0); _PHASE6_GROUP_PERMISSIONS is added
    here

    app/tenants/members/models.py — the Member model D1 reuses
    (line 45; SoftDeleteMixin noted in R2.1)

    app/tenants/bank/services/bank_account_service.py — the class
    pattern every group service follows

    app/tenants/accounting/services/period_close_service.py — the
    class pattern's close / reopen shape; the meeting-close guard
    (D5) follows the same validate-then-write structure

    app/tenants/reports/classification.py — the CASH_FLOW_CATEGORY
    constant group tenants are denied (OQ-7)

    docs/phase4_complete.md §17 — the RLS policy test discipline
    every new group table follows

    docs/phase3_state.md §4.2 — the RLS-disable-for-migration pattern
    the three migrations use

## Pre-implementation checklist

Before the first line of implementation:

    Run the 6-grep pre-flight. Verify against the current HEAD
    (9bd60b5 or later):

        grep -r "group_chair\|group_secretary\|group_treasurer" app/core/security/rbac.py — confirm the three roles exist and are seeded (Phase 0).

        grep -r "class Member" app/tenants/members/models.py — confirm the member model this ADR reuses, and that tenant_id, member_number, display_name, active are columns.

        grep -r "_PHASE6_GROUP_PERMISSIONS" app/core/security/rbac.py — should return 0 hits (this ADR adds it).

        grep -r "app/tenants/group/" app/ --include="*.py" -l — confirm every scaffolded service/route/template file exists at 0 bytes; any file that has been touched since the scaffold needs its drift noted.

        grep -r "flask db downgrade -1" ops/ docs/ — if any doc shows -1 (broken in Flask-Migrate), this ADR's explicit-revision guidance is a correction; note in R1.

        grep -r "strict RLS\|FORCE ROW LEVEL SECURITY" migrations/versions/ | tail -5 — confirm the last five migrations use the same policy boilerplate; the three group migrations mirror it.

    If any check fails: write an R1 block (following ADR-0045's R1 section shape: one ### R1.N — Title per drift, with the correction inline and the affected §-references called out), commit it as docs(adr): add ADR-0047 R1 pre-flight revisions, then begin implementation.

    If all checks pass: no R1 block is needed; proceed to migration 0044.

The pre-flight is 10 minutes. Every Phase 5 ADR needed at least one
revision; the codebase drifts from ADR text in small, load-bearing
ways. Catching drift before writing code saves hours.

---

## Revision R1 — Pre-flight drift check against shipped chain

Seven corrections against the shipped chain (`app/platform/tenants/models.py`,
`app/core/tenancy/provisioning.py`, `app/platform/tenants/forms.py`,
`app/cli.py`). The entity count is confirmed at twelve (spec §3); the
`kind`-column assumption in the ADR text is replaced by the existing
`edition` column.

### R1.1 — `tenants.edition` is the discriminator, not `kind`

`app/platform/tenants/models.py:38`:

    edition = db.Column(db.String(20), nullable=False, default="sacco")

`app/platform/tenants/forms.py:65` choices: `'sacco'`, `'group'`,
`'hybrid'`. `provision_tenant(edition=...)` accepts the value as a
parameter. The discriminator exists, is NOT NULL, defaults to
`'sacco'`, and already has a `'group'` choice.

§D1's parenthetical — "with `kind = 'group'` (if such a column is ever
added)" — is wrong. §D1 now reads "with `edition = 'group'` (the
discriminator already exists — see R1.1)". A new paragraph after "Why
not a `groups` table" states the `edition` design explicitly. The
Consequences Negative bullet about the tenant "doing double duty" via
the permission set is replaced (see R1.2). No schema change is required
for Phase 6 to distinguish a group tenant from a SACCO tenant.

### R1.2 — `tenants.entity_type` is a separate, reserved column

`app/platform/tenants/models.py:61` defines `entity_type` with a CHECK
constraint `IN ('sacco', 'group', 'union', 'platform')` — a structural
column reserved by ADR-0038 for a future v1.5 hierarchy feature. No
code reads it today (the schema-drift test is the only toucher).

Phase 6 provisioning sets both `edition='group'` and `entity_type='group'`
for a new VSLA tenant, but only `edition` gates behaviour. The
Consequences Negative bullet "The `tenants` row is doing double duty"
is replaced with "Two tenant discriminator columns overlap", naming
both columns and stating that consolidation is a future ADR concern.

### R1.3 — `tenants.parent_tenant_id` is a self-FK reserved for federation

`app/platform/tenants/models.py:78`:

    parent_tenant_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tenants.id", ondelete="SET NULL",
                      name="fk_tenants_parent_tenant"),
        nullable=True,
        index=True,
    )

This is the schema expression of the federation feature that
Alternative A rejects for v1. The rejection remains correct — Phase 6
does not build federation, does not read `parent_tenant_id`, and does
not add a `group_id` dimension to any table. The rejection's final
sentence is amended to acknowledge that the schema is *prepared* for
it: the future federation ADR builds on `parent_tenant_id`, not on a
new table.

### R1.4 — Provisioning is edition-aware; the Group branch seeds SACCO products

`app/core/tenancy/provisioning.py:227`:

    if edition in ("sacco", "hybrid"):
        ...seed DEFAULT_GL_ACCOUNTS...

The GL skip for group tenants is correct (OQ-7). But three subsequent
seeds run unconditionally for every edition:

- `_seed_default_savings_products(tenant.id)` — SACCO savings products
- `_seed_default_shares_products(tenant.id)` — SACCO share products
- `_seed_default_loan_products(tenant.id)` — SACCO loan products

A group tenant created today inherits all three seed sets. That is
wrong for a VSLA: SACCO savings/share/loan product rows are dead data
that the group blueprint never reads.

Phase 6 gates all three on `edition in ("sacco", "hybrid")` and adds
Group-specific defaults in the `else` branch: a default fines catalog
(absence and lateness fine codes), an initial social fund and welfare
fund ledger, and — critically for D3 — the meeting schedule template
that `MeetingService.schedule_cycle()` will instantiate. This is a new
scope item not mentioned in the ADR text; Planning notes gains a bullet
naming it.

### R1.5 — CLI hardcodes `edition="sacco"`

`app/cli.py:184` and `app/cli.py:2326` both call
`provision_tenant(..., edition="sacco", ...)` hardcoded. There is no
CLI path to create a group tenant today — the only route is the web
signup form (`app/platform/tenants/routes.py:258`, which reads
`form.edition.data`).

Phase 6 adds an `--edition` flag to the provisioning CLI command, or a
separate `flask create-group` command. Either way, group tenants must
be creatable from a script so test fixtures and staging setups do not
depend on a browser. Planning notes gains a bullet.

### R1.6 — `hybrid` edition exists; out of scope for Phase 6

The `edition` enum includes `'hybrid'` ("SACCO with group products").
The ADR text's binary framing (SACCO vs VSLA) does not cover it.

Phase 6 does not implement hybrid behaviour. `edition='hybrid'` is
treated as SACCO for provisioning (GL seeds run) and treated as SACCO
for blueprint routing (no `/group/` routes gated on hybrid). A future
ADR that adds group-cycle support to a SACCO tenant is a different
feature — the `hybrid` value is the placeholder for it.

§"What this ADR does not decide" gains a bullet naming the deferral.
No implementation change.

### R1.7 — Twelve tables confirmed; no thirteenth

`docs/05_functional_spec_group.md` §3 enumerates twelve `group_*`
tables (grep `^group_` returns twelve matches; the pre-flight note
"13 entity schemas" was a stale count). "Twelve" is correct in
§What ships in Phase 6, §Entity schemas, §Migration numbering, and
the commit estimate.


---

## Revision R2 — Second pre-flight pass

Three checks run against the shipped chain after R1 landed. Two
drifts found (R2.1, R2.2), one verified pass (RLS boilerplate). All
four remaining pre-flight checks from R1's closing list are now
resolved.

### R2.1 — `Member` lives in `app/tenants/members/models.py`, not `accounting/`

`app/tenants/members/models.py:45`:

    class Member(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
        __tablename__ = "members"

`accounting/models.py` does not define `Member` — `grep -r "^class Member"`
in that file returns zero hits. The References entry
"`app/tenants/accounting/models.py` — the `Member` model D1 reuses" is
corrected to `app/tenants/members/models.py:45`. The
Pre-implementation checklist's first grep line is corrected likewise.

`Member` also carries `SoftDeleteMixin` — an inheritance the ADR text
did not account for. Phase 6 does not change this behaviour, but D1's
"Why reuse `members`" paragraph gains a sentence naming the
consequence:

> Members use `SoftDeleteMixin`, so a VSLA member who leaves mid-cycle
> is soft-deleted, not removed. The share-out (D6) computes pro-rata
> over every member with savings entries in the cycle — including
> soft-deleted members. A member who contributed for six of nine
> months still gets a pro-rata payout at cycle end. Deliberate: the
> group returns what was saved.

No implementation change. The soft-delete path is inherited from the
members module; the group module neither overrides nor bypasses it.

### R2.2 — `flask db downgrade -1` appears in two live docs

`docs/14_runbook.md:214` and `docs/18_blueprint_conventions.md:423`
both taught `flask db downgrade -1`. The pattern is broken in
Flask-Migrate — the `-1` shorthand does not target the immediately
previous revision; the explicit revision name is required
(e.g. `flask db downgrade 0042_period_close`).

Two historical docs also carry the string:

- `docs/24_phase3_closure.md:199`
- `docs/phase4_complete.md:1106`

Both were correct when written (the shorthand worked under a previous
Flask-Migrate version) and are **not** touched. Historical docs are
frozen; the docs-sweep discipline records that they were correct in
their era.

`docs/00_resume_here.md:215` already documents the fix, so the resume
is a reference, not drift.

The two live docs were corrected before this R2 block landed:

- `bfab65b` — `docs(runbook): correct flask db downgrade -1 guidance`
- `240e841` — `docs(conventions): correct flask db downgrade -1 guidance`

### RLS boilerplate — verified pass

The last five migrations:

| Migration | RLS boilerplate |
|---|---|
| 0039_bank_reconciliation | ENABLE + FORCE |
| 0040_journal_adjustments | ENABLE + FORCE |
| 0041_journal_adjustment_lines | none (column-add only) |
| 0042_period_close | ENABLE + FORCE |
| 0043_bank_gl_codes | ENABLE + FORCE |

0041 adds a JSONB column to an existing table
(`journal_adjustments.lines`) — no new table, no RLS to enable. Every
migration that *creates* a tenant-scoped table uses the
`op.execute('ALTER TABLE "{}" ENABLE ROW LEVEL SECURITY')` /
`FORCE ROW LEVEL SECURITY` pattern. The three group migrations
(0044/0045/0046) create seven, two, and three new tables respectively
and will mirror this pattern exactly.

### Pre-flight status: complete

All six original checklist items and all four follow-ups are now
verified:

| Check | Result |
|---|---|
| Roles seeded (`group_chair`/`group_secretary`/`group_treasurer`) | ✅ Phase 0 |
| `_PHASE6_GROUP_PERMISSIONS` absent | ✅ zero hits |
| `Member` model exists and is reusable | ✅ R2.1 |
| `downgrade -1` in live docs | ✅ R2.2 — both docs corrected (bfab65b, 240e841) |
| RLS boilerplate pattern | ✅ verified in 4/5; 0041 legitimately exempt |
| `edition` discriminator | ✅ R1.1 |
| `entity_type` reserved column | ✅ R1.2 |
| `parent_tenant_id` self-FK | ✅ R1.3 |
| Provisioning edition-aware | ✅ R1.4 (with scope addition) |
| CLI `edition` hardcoded | ✅ R1.5 (scope addition) |
| `hybrid` edition | ✅ R1.6 (deferred) |
| Twelve tables confirmed | ✅ R1.7 |

No further pre-flight revisions are pending. Migration 0044 is next.

