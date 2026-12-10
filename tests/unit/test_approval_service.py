"""Unit tests for approval_service (ADR-0032 §D1, §D3, §D4, §D5)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.tenants.loans.services import approval_service
from app.tenants.loans.services.approval_service import (
    REJECTION_CODES,
    TIER_LARGE,
    TIER_SMALL,
    ApprovalError,
)


def _app(**overrides):
    base = dict(
        requested_amount=Decimal("100000.00"),
        threshold_at_submission=Decimal("500000.00"),
        status="submitted",
        submitted_by=1,
        tenant_id=1,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _user(role_name, user_id=2):
    return SimpleNamespace(id=user_id, role=SimpleNamespace(name=role_name))


# --- Tier boundaries (§D1, §D9) --------------------------------------


def test_tier_small_below_threshold():
    assert approval_service.tier_for(_app()) == TIER_SMALL


def test_tier_small_at_threshold():
    assert (
        approval_service.tier_for(
            _app(
                requested_amount=Decimal("500000.00"), threshold_at_submission=Decimal("500000.00")
            )
        )
        == TIER_SMALL
    )


def test_tier_large_one_cent_above():
    assert (
        approval_service.tier_for(
            _app(
                requested_amount=Decimal("500000.01"), threshold_at_submission=Decimal("500000.00")
            )
        )
        == TIER_LARGE
    )


def test_tier_uses_snapshot_not_live_value():
    # There is no live product here — the snapshot is authoritative.
    assert (
        approval_service.tier_for(
            _app(requested_amount=Decimal("600000"), threshold_at_submission=Decimal("400000"))
        )
        == TIER_LARGE
    )


def test_tier_missing_snapshot_raises():
    with pytest.raises(ApprovalError) as exc:
        approval_service.tier_for(_app(threshold_at_submission=None))
    assert exc.value.code == "missing_threshold_snapshot"


def test_tier_for_safe_returns_none_on_draft():
    assert approval_service.tier_for_safe(_app(threshold_at_submission=None)) is None


def test_required_permission_for_each_tier():
    assert approval_service.required_approval_permission(TIER_SMALL) == "loans.approve"
    assert approval_service.required_approval_permission(TIER_LARGE) == "loans.approve.large"


# --- assert_can_approve — permissions ---------------------------------


def test_approve_refused_without_permission():
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(_user("teller"), _app())
    assert exc.value.code == "permission_denied"


def test_approve_small_ok_for_loan_officer():
    tier = approval_service.assert_can_approve(_user("loan_officer"), _app())
    assert tier == TIER_SMALL


def test_approve_large_refused_for_loan_officer():
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(
            _user("loan_officer"),
            _app(requested_amount=Decimal("600000"), status="under_review"),
        )
    assert exc.value.code == "permission_denied"


def test_approve_large_ok_for_manager():
    tier = approval_service.assert_can_approve(
        _user("manager"),
        _app(requested_amount=Decimal("600000"), status="under_review"),
    )
    assert tier == TIER_LARGE


# --- §D3 — large loan must pass through under_review ------------------


def test_large_loan_refused_from_submitted():
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(
            _user("manager"),
            _app(requested_amount=Decimal("600000"), status="submitted"),
        )
    assert exc.value.code == "large_loan_requires_review"


# --- §D4 — self-approval ----------------------------------------------


def test_self_approval_refused_manager():
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(
            _user("manager", user_id=1),
            _app(submitted_by=1),
        )
    assert exc.value.code == "self_approval_refused"


def test_self_approval_refused_loan_officer_with_same_id():
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(
            _user("loan_officer", user_id=1),
            _app(submitted_by=1),
        )
    assert exc.value.code == "self_approval_refused"


def test_self_approval_refused_large_even_for_tenant_admin():
    # Large tier is not reachable through the §D4 exception.
    with pytest.raises(ApprovalError) as exc:
        approval_service.assert_can_approve(
            _user("tenant_admin", user_id=1),
            _app(requested_amount=Decimal("600000"), status="under_review", submitted_by=1),
        )
    assert exc.value.code == "self_approval_refused"


# --- §D5 — rejection codes --------------------------------------------


@pytest.mark.parametrize("code", REJECTION_CODES)
def test_validate_rejection_accepts_each_code(code):
    approval_service.validate_rejection(code, "Some reason")


def test_validate_rejection_rejects_unknown_code():
    with pytest.raises(ApprovalError) as exc:
        approval_service.validate_rejection("not_a_code", "reason")
    assert exc.value.code == "invalid_rejection_code"


def test_validate_rejection_requires_reason():
    with pytest.raises(ApprovalError) as exc:
        approval_service.validate_rejection("other", "")
    assert exc.value.code == "rejection_reason_required"


def test_validate_rejection_rejects_whitespace_reason():
    with pytest.raises(ApprovalError) as exc:
        approval_service.validate_rejection("other", "   \n  ")
    assert exc.value.code == "rejection_reason_required"
