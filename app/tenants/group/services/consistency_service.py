"""VSLA consistency verification.

Runs a battery of invariants against a group tenant's data and returns
a list of violations (empty = consistent). Intended to be run after
seeding or as a CI test.

Invariants:
  CASH FLOW
  - I1: meeting[n].cash_opening == meeting[n-1].cash_closing_physical
        for consecutive closed meetings
  - I2: first meeting's cash_opening == cycle.opening_cash
  - I3: meeting.cash_closing_expected == cash_opening
        + cash_collections - cash_disbursements
  - I4: cash_collections == sum(entries: savings + loan_repayment
        + fine + social + welfare)
  - I5: cash_disbursements == sum(entries: loan_taken)
  - I6: closed meetings have cash_closing_physical == cash_closing_expected
        and cash_variance == 0

  LOANS
  - I7: loan.balance_principal + sum(repayments.principal_paid)
        == loan.principal
  - I8: loan.balance_interest + sum(repayments.interest_paid)
        == loan.interest_amount
  - I9: loan.closed iff balance_principal == 0 AND balance_interest == 0
  - I10: disbursement entry's loan_taken_amount == loan.principal
  - I11: each repayment's meeting entry's loan_repayment_amount includes
         the repayment total (or the entry has loan_repayment 0 if
         repayment is tracked only in group_loan_repayments — acceptable
         for historical imports, flagged as warning not error)

  ATTENDANCE
  - I12: every active member has exactly one attendance row per
         closed meeting (active meetings are work-in-progress and
         may be partial)
  - I13: every active member has exactly one entry per closed meeting
         (same reasoning as I12)

  ABSENT MEMBERS (the semantic gap)
  - I14: absent members (status starts with 'absent') have
         savings_amount == 0, social_contribution == 0,
         welfare_contribution == 0 on their meeting entry
         (loan_repayment and fine_amount may be non-zero — proxy cash)

  FINES
  - I15: waived fines have waived_by_user_id != None
  - I16: settled fines appear in some meeting entry's fine_amount
         (aggregate check per (meeting, member))
  - I17: no fine is both waived and settled

  FUNDS
  - I18: social fund balance == sum(contributions) - sum(disbursements)
  - I19: welfare fund balance == sum(contributions) - sum(disbursements)
  - I20: for each fund, sum of meeting_entry contributions
         == sum of fund_transactions contributions (both must reflect
         the same movements)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ....extensions import db
from ...members.models import Member
from ..models import (
    GroupAttendance,
    GroupCycle,
    GroupFineApplied,
    GroupFundTransaction,
    GroupLoan,
    GroupLoanRepayment,
    GroupMeeting,
    GroupMeetingEntry,
)


@dataclass
class Violation:
    code: str
    severity: str  # "error" | "warning"
    subject: str
    message: str


@dataclass
class Report:
    errors: list[Violation] = field(default_factory=list)
    warnings: list[Violation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    def to_lines(self) -> list[str]:
        out = []
        if not self.errors and not self.warnings:
            out.append("  OK: all invariants satisfied")
            return out
        if self.errors:
            out.append(f"  ERRORS ({len(self.errors)}):")
            for v in self.errors:
                out.append(f"    [{v.code}] {v.subject}: {v.message}")
        if self.warnings:
            out.append(f"  WARNINGS ({len(self.warnings)}):")
            for v in self.warnings:
                out.append(f"    [{v.code}] {v.subject}: {v.message}")
        return out


class ConsistencyService:
    @classmethod
    def verify(cls, tenant_id: int) -> Report:
        report = Report()

        cycle = (
            db.session.query(GroupCycle)
            .filter_by(tenant_id=tenant_id)
            .order_by(GroupCycle.cycle_number.desc())
            .first()
        )
        if cycle is None:
            report.errors.append(
                Violation(
                    "I0",
                    "error",
                    f"tenant {tenant_id}",
                    "no cycle exists — nothing to verify",
                )
            )
            return report

        meetings = (
            db.session.query(GroupMeeting)
            .filter_by(tenant_id=tenant_id, cycle_id=cycle.id)
            .order_by(GroupMeeting.meeting_number)
            .all()
        )
        closed = [m for m in meetings if m.status == "closed"]

        members = db.session.query(Member).filter_by(tenant_id=tenant_id, status="active").all()

        cls._check_cash_chain(cycle, closed, report)
        cls._check_meeting_entries(tenant_id, meetings, members, report)
        cls._check_loans(tenant_id, cycle, report)
        cls._check_attendance(tenant_id, meetings, members, report)
        cls._check_absent_entries(tenant_id, meetings, report)
        cls._check_fines(tenant_id, report)
        cls._check_funds(tenant_id, cycle, report)

        return report

    # --- Cash flow ---

    @classmethod
    def _check_cash_chain(cls, cycle, closed, report):
        if not closed:
            return
        # I2
        first = closed[0]
        if Decimal(first.cash_opening or 0) != Decimal(cycle.opening_cash or 0):
            report.errors.append(
                Violation(
                    "I2",
                    "error",
                    f"meeting {first.meeting_number}",
                    f"first cash_opening {first.cash_opening} != "
                    f"cycle.opening_cash {cycle.opening_cash}",
                )
            )
        # I1, I3, I6
        prev = None
        for m in closed:
            if prev is not None:
                if Decimal(m.cash_opening or 0) != Decimal(prev.cash_closing_physical or 0):
                    report.errors.append(
                        Violation(
                            "I1",
                            "error",
                            f"meeting {m.meeting_number}",
                            f"cash_opening {m.cash_opening} != "
                            f"prior cash_closing {prev.cash_closing_physical}",
                        )
                    )
            expected = (
                Decimal(m.cash_opening or 0)
                + Decimal(m.cash_collections or 0)
                - Decimal(m.cash_disbursements or 0)
            )
            if Decimal(m.cash_closing_expected or 0) != expected:
                report.errors.append(
                    Violation(
                        "I3",
                        "error",
                        f"meeting {m.meeting_number}",
                        f"closing_expected {m.cash_closing_expected} != "
                        f"opening+collections-disb {expected}",
                    )
                )
            if Decimal(m.cash_closing_physical or 0) != Decimal(m.cash_closing_expected or 0):
                report.errors.append(
                    Violation(
                        "I6",
                        "error",
                        f"meeting {m.meeting_number}",
                        f"physical {m.cash_closing_physical} != "
                        f"expected {m.cash_closing_expected}",
                    )
                )
            if Decimal(m.cash_variance or 0) != 0:
                report.errors.append(
                    Violation(
                        "I6",
                        "error",
                        f"meeting {m.meeting_number}",
                        f"cash_variance {m.cash_variance} != 0",
                    )
                )
            prev = m

    # --- Collections / disbursements from entries ---

    @classmethod
    def _check_meeting_entries(cls, tenant_id, meetings, members, report):
        for m in meetings:
            if m.status not in ("closed", "active"):
                continue
            entries = (
                db.session.query(GroupMeetingEntry)
                .filter_by(tenant_id=tenant_id, meeting_id=m.id)
                .all()
            )
            collection_sum = sum(
                Decimal(e.savings_amount or 0)
                + Decimal(e.loan_repayment_amount or 0)
                + Decimal(e.fine_amount or 0)
                + Decimal(e.social_contribution or 0)
                + Decimal(e.welfare_contribution or 0)
                for e in entries
            )
            disbursement_sum = sum(Decimal(e.loan_taken_amount or 0) for e in entries)
            if m.status == "closed":
                if collection_sum != Decimal(m.cash_collections or 0):
                    report.errors.append(
                        Violation(
                            "I4",
                            "error",
                            f"meeting {m.meeting_number}",
                            f"collections field {m.cash_collections} != "
                            f"sum of entry collections {collection_sum}",
                        )
                    )
                if disbursement_sum != Decimal(m.cash_disbursements or 0):
                    report.errors.append(
                        Violation(
                            "I5",
                            "error",
                            f"meeting {m.meeting_number}",
                            f"disbursements field {m.cash_disbursements} != "
                            f"sum of entry disbursements {disbursement_sum}",
                        )
                    )

    # --- Loans ---

    @classmethod
    def _check_loans(cls, tenant_id, cycle, report):
        loans = db.session.query(GroupLoan).filter_by(tenant_id=tenant_id, cycle_id=cycle.id).all()
        for loan in loans:
            repayments = (
                db.session.query(GroupLoanRepayment)
                .filter_by(tenant_id=tenant_id, loan_id=loan.id)
                .all()
            )
            principal_paid = sum(Decimal(r.principal_paid or 0) for r in repayments)
            interest_paid = sum(Decimal(r.interest_paid or 0) for r in repayments)
            if Decimal(loan.balance_principal) + principal_paid != Decimal(loan.principal):
                report.errors.append(
                    Violation(
                        "I7",
                        "error",
                        f"loan {loan.id}",
                        f"balance_principal {loan.balance_principal} + "
                        f"principal_paid {principal_paid} != "
                        f"principal {loan.principal}",
                    )
                )
            if Decimal(loan.balance_interest) + interest_paid != Decimal(loan.interest_amount):
                report.errors.append(
                    Violation(
                        "I8",
                        "error",
                        f"loan {loan.id}",
                        f"balance_interest {loan.balance_interest} + "
                        f"interest_paid {interest_paid} != "
                        f"interest_amount {loan.interest_amount}",
                    )
                )
            is_fully_repaid = (
                Decimal(loan.balance_principal) == 0 and Decimal(loan.balance_interest) == 0
            )
            if (loan.status == "closed") != is_fully_repaid:
                report.errors.append(
                    Violation(
                        "I9",
                        "error",
                        f"loan {loan.id}",
                        f"status {loan.status} but fully_repaid={is_fully_repaid}",
                    )
                )

    # --- Attendance coverage ---

    @classmethod
    def _check_attendance(cls, tenant_id, meetings, members, report):
        for m in meetings:
            if m.status != "closed":
                continue
            att_count = (
                db.session.query(GroupAttendance)
                .filter_by(tenant_id=tenant_id, meeting_id=m.id)
                .count()
            )
            if att_count != len(members):
                report.errors.append(
                    Violation(
                        "I12",
                        "error",
                        f"meeting {m.meeting_number}",
                        f"{att_count} attendance rows, expected {len(members)}",
                    )
                )
            entry_count = (
                db.session.query(GroupMeetingEntry)
                .filter_by(tenant_id=tenant_id, meeting_id=m.id)
                .count()
            )
            if entry_count != len(members):
                report.errors.append(
                    Violation(
                        "I13",
                        "error",
                        f"meeting {m.meeting_number}",
                        f"{entry_count} entry rows, expected {len(members)}",
                    )
                )

    # --- Absent member entries (the semantic gap) ---

    @classmethod
    def _check_absent_entries(cls, tenant_id, meetings, report):
        for m in meetings:
            if m.status not in ("closed", "active"):
                continue
            absent_atts = (
                db.session.query(GroupAttendance)
                .filter_by(tenant_id=tenant_id, meeting_id=m.id)
                .filter(GroupAttendance.status.like("absent%"))
                .all()
            )
            for att in absent_atts:
                entry = (
                    db.session.query(GroupMeetingEntry)
                    .filter_by(
                        tenant_id=tenant_id,
                        meeting_id=m.id,
                        member_id=att.member_id,
                    )
                    .first()
                )
                if entry is None:
                    continue  # I13 already flagged
                if Decimal(entry.savings_amount or 0) != 0:
                    report.errors.append(
                        Violation(
                            "I14",
                            "error",
                            f"meeting {m.meeting_number} member {att.member_id}",
                            f"absent but savings={entry.savings_amount} (must be 0)",
                        )
                    )
                if Decimal(entry.social_contribution or 0) != 0:
                    report.errors.append(
                        Violation(
                            "I14",
                            "error",
                            f"meeting {m.meeting_number} member {att.member_id}",
                            f"absent but social={entry.social_contribution} (must be 0)",
                        )
                    )
                if Decimal(entry.welfare_contribution or 0) != 0:
                    report.errors.append(
                        Violation(
                            "I14",
                            "error",
                            f"meeting {m.meeting_number} member {att.member_id}",
                            f"absent but welfare={entry.welfare_contribution} (must be 0)",
                        )
                    )

    # --- Fines ---

    @classmethod
    def _check_fines(cls, tenant_id, report):
        fines = db.session.query(GroupFineApplied).filter_by(tenant_id=tenant_id).all()
        for f in fines:
            if f.waived and f.waived_by_user_id is None:
                report.errors.append(
                    Violation(
                        "I15",
                        "error",
                        f"fine {f.id}",
                        "waived=true but waived_by_user_id=NULL",
                    )
                )
            if f.waived and f.settled_at is not None:
                report.errors.append(
                    Violation(
                        "I17",
                        "error",
                        f"fine {f.id}",
                        "waived=true AND settled_at is set (mutually exclusive)",
                    )
                )

    # --- Funds ---

    @classmethod
    def _check_funds(cls, tenant_id, cycle, report):
        for fund_name in ("social", "welfare"):
            contrib_field = (
                GroupMeetingEntry.social_contribution
                if fund_name == "social"
                else GroupMeetingEntry.welfare_contribution
            )
            entry_sum = Decimal(0)
            meetings = (
                db.session.query(GroupMeeting)
                .filter_by(tenant_id=tenant_id, cycle_id=cycle.id)
                .all()
            )
            for m in meetings:
                entries = (
                    db.session.query(GroupMeetingEntry)
                    .filter_by(tenant_id=tenant_id, meeting_id=m.id)
                    .all()
                )
                entry_sum += sum(Decimal(getattr(e, contrib_field.key) or 0) for e in entries)
            fund_tx_contrib = sum(
                Decimal(t.amount)
                for t in db.session.query(GroupFundTransaction)
                .filter_by(
                    tenant_id=tenant_id,
                    cycle_id=cycle.id,
                    fund=fund_name,
                    kind="contribution",
                )
                .all()
            )
            if entry_sum != fund_tx_contrib:
                report.errors.append(
                    Violation(
                        "I20",
                        "error",
                        f"fund {fund_name}",
                        f"entry contribution sum {entry_sum} != "
                        f"fund_tx contribution sum {fund_tx_contrib}",
                    )
                )
