# Group Edition - Functional Specification

**Status:** Shipped as v0.15.7-group-edition (2026-10-22). This document is the pre-implementation design spec, preserved for historical record. The authoritative post-implementation design is ADR-0047 (R1: 7 corrections; R2: 2 corrections + RLS verified pass).
**Created:** 2026-10-21 (Phase 5.5 close).
**Shipped:** 2026-10-22.
**Roadmap:** Phase 6 (complete).

---

## 0. Purpose

Group Edition is the second product line: Village Savings and Loan
Associations (VSLAs). Shares the platform with SACCO Edition. Different
operational shape: informal membership, physical cashbox, weekly
meetings, cycle-based, simpler loans.

---

## 1. Terminology

VSLA "share" is platform "contribution" (avoid collision with SACCO
member equity). "Group loan" distinguishes from SACCO formal loan.
Own role set: group_chair, group_secretary, group_treasurer (already
seeded in Phase 0).

---

## 2. Open decisions

D1 [PROPOSED] One group = one tenant. No groups table. tenants row IS
the group. Existing members table holds group members.

D2 [PROPOSED] Cycle cadence: per-group configurable via explicit
start_date/end_date. Default 9 months. cycle_number sequential. One
active cycle per tenant via partial unique index.

D3 [PROPOSED] Meeting cadence: weekly, pre-scheduled at cycle start.
Cancelled meetings don't count against attendance.

D4 [PROPOSED] Collection order: savings then loan repayment then
fines then social fund then welfare fund. Enforced priority for
shortfall.

D5 [PROPOSED] Cashbox variance: hard-block. Meeting cannot close
until physical equals expected. Matches roadmap exit criterion
"Meeting close blocked on variance".

D6 [PROPOSED] Share-out math: pro-rata by cumulative savings
contributions across cycle. Formula: member_payout = (member_savings
/ total_savings) * total_pool, where total_pool = cash_at_shareout
plus sum(outstanding_loans_principal + interest) minus sum(unpaid_fines)
minus sum(expenses). Social and welfare funds roll forward to next cycle.

OQ-1 [PROPOSED] Loan interest rate: per-cycle default, per-loan
override allowed.
OQ-2 [PROPOSED] One concurrent loan per member.
OQ-3 [PROPOSED] 1-3 meetings term, single-bullet repayment.
OQ-4 [PROPOSED] Auto-fine on attendance absent/late.
OQ-5 [PROPOSED] One physical count per meeting (at close).
OQ-6 [PROPOSED] Single chair approval; treasurer attests at
distribution.
OQ-7 [PROPOSED] No GL in v1; cashbox is source of truth.
accounting.* and reports.* denied for group roles.
OQ-8 [PROPOSED] GroupError(Exception) standalone base class.

---

## 3. Entities (all strict RLS, tenant_id FK)

group_cycles: id, tenant_id, cycle_number, label, start_date,
end_date, status (draft/active/closing/closed/cancelled), share_price,
opening_cash, created_by_user_id, timestamps. Unique (tenant_id,
cycle_number). Partial unique (tenant_id) WHERE status=active.

group_meetings: id, tenant_id, cycle_id, meeting_number, scheduled_at,
held_at, status (scheduled/active/closed/cancelled),
conducted_by_user_id, closed_by_user_id, closed_at, cash_opening,
cash_collections, cash_disbursements, cash_closing_expected,
cash_closing_physical, cash_variance, minutes_text, notes. Unique
(cycle_id, meeting_number).

group_attendance: id, tenant_id, meeting_id, member_id, status
(present/late/absent_with_apology/absent_no_apology), signed, notes.
Unique (meeting_id, member_id).

group_meeting_entries: id, tenant_id, meeting_id, member_id,
savings_amount, loan_repayment_amount, fine_amount,
social_contribution, welfare_contribution, loan_taken_amount, notes,
posted_at, posted_by_user_id. Unique (meeting_id, member_id). All
amounts >= 0.

group_fines_catalog: id, tenant_id, code, name, amount, reason_type,
active. Unique (tenant_id, code).

group_fines_applied: id, tenant_id, meeting_id, member_id, catalog_id,
amount, waived, waived_by_user_id, waiver_reason, settled_at.

group_loans: id, tenant_id, member_id, cycle_id, principal,
interest_rate, interest_amount, term_meetings, purpose_text, status
(pending/active/closed/written_off), approved_at, approved_by_user_id,
disbursed_meeting_id, disbursed_at, maturity_meeting_id,
balance_principal, balance_interest, written_off_at,
written_off_reason.

group_loan_repayments: id, tenant_id, loan_id, meeting_id, amount,
interest_paid, principal_paid, posted_at, posted_by_user_id.

group_fund_transactions: id, tenant_id, cycle_id, meeting_id, fund
(social/welfare), kind (contribution/disbursement/refund/rollforward),
member_id, amount, reason, posted_at, posted_by_user_id.

group_shareout_runs: id, tenant_id, cycle_id (unique), status
(draft/reviewed/approved/distributed/closed), total_pool, interest_pool,
social_fund_rollforward, welfare_fund_rollforward, approved_at,
approved_by_user_id, distributed_at, distributed_by_user_id, notes.

group_shareout_payouts: id, tenant_id, shareout_run_id, member_id,
shares_held, payout_amount, outstanding_loan_offset, net_payout,
paid_at, paid_by_user_id, signature_ref. Unique (shareout_run_id,
member_id).

group_positions: id, tenant_id, cycle_id, position (chair/secretary/
treasurer), member_id, since_date, until_date. Unique (cycle_id,
position).

---

## 4. State machines

Cycle: draft to active (start). Active to closing (initiate_shareout).
Closing to closed (shareout_complete). Active to cancelled (cancel).
Closing to active (abort_shareout).

Meeting: scheduled to active (start). Active to closed (close).
Scheduled to cancelled (cancel).

Loan: pending to active (approve_and_disburse -- same event in VSLA).
Active to closed (repay). Active to written_off (write_off).

Share-out: draft to reviewed (review). Reviewed to approved (approve).
Approved to distributed (distribute). Distributed to closed (close).
Approved to draft (revert, only before any payout recorded).

Rules: cycle.start requires at least 1 member and all 3 positions
filled. cycle.initiate_shareout requires all loans closed/written_off.
meeting.close requires cash_variance equal to 0. shareout.close requires
sum(payouts) equal to cash_closing.

---

## 5. Permissions (new _PHASE6_GROUP_PERMISSIONS in rbac.py)

group.read: chair, secretary, treasurer
group.cycle.manage: chair, secretary
group.cycle.start: chair
group.cycle.shareout: chair, secretary, treasurer
group.meeting.schedule: chair, secretary
group.meeting.conduct: secretary
group.meeting.close: chair, secretary, treasurer
group.meeting.minutes: chair, secretary
group.cashbox.manage: treasurer
group.loan.approve: chair, secretary
group.loan.disburse: chair, secretary, treasurer
group.fine.manage: chair
group.fine.waive: chair, secretary
group.fund.manage: chair, treasurer
group.position.manage: chair
group.shareout.execute: chair, secretary, treasurer

Design principle (ADR-0045 D7): irreversible ops (cycle.start,
shareout.execute) require chair.

---

## 6. Workflows

New cycle: chair posts form (label, dates, share_price).
CycleService.create validates no active cycle. opening_cash copied
from prior cycle closing.

Cycle start: chair calls start. Validates 3 positions filled. Status
to active. MeetingService.schedule_cycle pre-creates weekly rows.

Conduct meeting: secretary opens /group/meetings/<id>/conduct.
Attendance grid + per-member entry rows. GroupLoanService.create then
approve inline then disburse inline. Close: MeetingService.close
computes expected from entries, compares to physical. Variance refuses
close. Attendance absent/late auto-applies fines.

Share-out: chair initiates from /group/cycles/<id>/shareout.
Wizard: Review (pool + per-member shares + pro-rata payouts) then Approve
(chair signs, numbers lock) then Distribute (physical payout) then Close
(sum equals cash closing).

---

## 7. GL integration deferred

[PROPOSED] No GL in v1. Cashbox is source of truth. accounting.* and
reports.* permissions denied for group roles. Why: VSLAs don't run
accrual accounting. Future GL chart (Phase 8+): 1000 Cash, 1200 Loans
Receivable, 2000 Members Savings, 3000 Group Equity, 4000 Interest
Income, 5000 Admin Expense.

---

## 8. Migration plan

Three migrations:
0044_group_cycles_meetings: cycles, meetings, attendance,
meeting_entries, fines_catalog, fines_applied, positions
0045_group_loans: loans, loan_repayments
0046_group_shareout_funds: shareout_runs, shareout_payouts,
fund_transactions

Down-migrations manual-review-only (like 0027).
Tag target: v0.15.7-group-edition.

---

## 9. Services (mapped to scaffold files)

cycle_service, meeting_service, attendance_service, cashbox_service,
fine_service, loan_service (group), shareout_service,
social_fund_service, welfare_fund_service.

All follow ADR-0045 pattern: module-level validators, GroupError
standalone, validate-before-write, race-safe via unique indexes.

---

## 10. Testing

Unit: test_cycle_service, test_meeting_service, test_attendance_service,
test_cashbox_service, test_fine_service, test_loan_service,
test_shareout_service, test_fund_services.

Integration: test_group_full_cycle (exit criterion),
test_group_http, test_role_smoke_group.

Roadmap exit criteria:
1. Full cycle completes in staging
2. sum(payouts) equals closing cash
3. Meeting close blocked on variance

---

## 11. Out of scope (v1)

Group federation, GL integration, multi-currency, digital signatures,
print templates (scaffolded, land after exit criteria green), SMS
(Phase 7), member portal (Phase 8), offline-first, cycle overlays.

---

## 12. Roadmap alignment

Phase 5 DONE v0.15.5. Phase 5.5 DONE v0.15.6. Phase 6 THIS (v0.15.7
target). Phase 7 NEXT. Phase 8 LATER.

---

## 13. Pre-implementation checklist

**RESOLVED.** All D1-D6 and OQ-1 through OQ-8 were accepted during implementation; ADR-0047 R1 recorded 7 corrections to this draft's assumptions, and R2 recorded 2 more plus an RLS verification pass. Migration 0044 (with 0045-0046) shipped 2026-10-22.

---

## 14. References

docs/21_development_phases.md Phase 6 section. docs/27_lender_edition_
note.md. docs/01_vision_scope.md. ADR-0002. ADR-0028 (deferred for v1
Group). ADR-0045 R1.
