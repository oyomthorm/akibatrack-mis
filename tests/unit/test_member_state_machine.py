"""Pure unit tests for the member status state machine (ADR-0023).

No app context, no database. The state machine is data; the tests
enumerate every cell of the 6×6 transition matrix.
"""

import pytest

from app.tenants.members.services.member_service import (
    MemberError,
    MemberService,
)

ALL_STATUSES = (
    "draft",
    "pending_kyc",
    "active",
    "suspended",
    "exited",
    "deceased",
)

ALLOWED = (
    ("draft", "pending_kyc"),
    ("draft", "active"),
    ("draft", "deceased"),
    ("pending_kyc", "active"),
    ("pending_kyc", "draft"),
    ("pending_kyc", "deceased"),
    ("active", "suspended"),
    ("active", "exited"),
    ("active", "deceased"),
    ("suspended", "active"),
    ("suspended", "exited"),
    ("suspended", "deceased"),
    ("exited", "active"),
    ("exited", "deceased"),
)


# ---------------------------------------------------------------------------
# Permitted transitions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("from_s,to_s", ALLOWED)
def test_permitted_transition_passes(from_s, to_s):
    MemberService.assert_transition(from_s, to_s)


# ---------------------------------------------------------------------------
# Refused transitions
# ---------------------------------------------------------------------------


def test_refused_transitions_raise():
    allowed = set(ALLOWED)
    for from_s in ALL_STATUSES:
        for to_s in ALL_STATUSES:
            if from_s == to_s:
                continue
            if (from_s, to_s) in allowed:
                continue
            with pytest.raises(MemberError) as exc:
                MemberService.assert_transition(from_s, to_s)
            assert exc.value.code.startswith(
                "transition_not_allowed:"
            ), f"{from_s}->{to_s} raised {exc.value.code!r}"


@pytest.mark.parametrize("status", ALL_STATUSES)
def test_self_transition_is_no_op_error(status):
    with pytest.raises(MemberError) as exc:
        MemberService.assert_transition(status, status)
    assert exc.value.code == "no_op_transition"


def test_deceased_is_terminal():
    for to_s in ALL_STATUSES:
        if to_s == "deceased":
            continue
        with pytest.raises(MemberError):
            MemberService.assert_transition("deceased", to_s)


# ---------------------------------------------------------------------------
# The static tables
# ---------------------------------------------------------------------------


def test_allowed_table_matches_reference():
    """Guard against accidental additions to ALLOWED_TRANSITIONS."""
    for from_s, targets in MemberService.ALLOWED_TRANSITIONS.items():
        for to_s in targets:
            assert (from_s, to_s) in set(ALLOWED), (
                f"ALLOWED_TRANSITIONS contains ({from_s}, {to_s}) "
                "but the reference list does not"
            )


def test_reason_required_table():
    required = MemberService.REASON_REQUIRED
    assert ("active", "suspended") in required
    assert ("active", "exited") in required
    assert ("suspended", "active") in required
    assert ("suspended", "exited") in required
    assert ("exited", "active") in required
    assert ("pending_kyc", "draft") in required

    # Routine transitions do not need a reason.
    assert ("draft", "pending_kyc") not in required
    assert ("pending_kyc", "active") not in required
    assert ("draft", "active") not in required


def test_allowed_from_returns_a_set():
    assert MemberService.allowed_from("draft") == {
        "pending_kyc",
        "active",
        "deceased",
    }
    assert MemberService.allowed_from("active") == {
        "suspended",
        "exited",
        "deceased",
    }
    assert MemberService.allowed_from("deceased") == set()
    assert MemberService.allowed_from("nonsense") == set()
