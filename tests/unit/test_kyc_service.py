"""Pure unit tests for ``KycService``.

No app context, no database, no HTTP. The whole file runs in
milliseconds.
"""

from types import SimpleNamespace

import pytest

from app.tenants.members.services.kyc_service import (
    DEFAULT_KYC_POLICY,
    KycError,
    KycService,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _obj(**kw):
    return SimpleNamespace(**kw)


def _member(
    nin_enc=None,
    documents=None,
    next_of_kin=None,
    beneficiaries=None,
):
    return _obj(
        nin_enc=nin_enc,
        documents=documents or [],
        next_of_kin=next_of_kin or [],
        beneficiaries=beneficiaries or [],
    )


# ---------------------------------------------------------------------------
# NIN format — acceptance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "nin",
    [
        "CM1234567890AB",
        "CF1234567890AB",
        "cm1234567890ab",
        "  CM1234567890AB  ",
        "CM 1234 5678 90AB",
    ],
)
def test_verify_nin_accepts(nin):
    ok, reason = KycService.verify_nin(nin)
    assert ok is True
    assert reason is None


# ---------------------------------------------------------------------------
# NIN format — rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "nin,expected_reason",
    [
        (None, "nin_missing"),
        ("", "nin_missing"),
        ("XX1234567890AB", "invalid_format"),
        ("CM1234567890", "invalid_format"),
        ("CM1234567890ABC", "invalid_format"),
        ("CM1234567890!B", "invalid_format"),
        ("CM-1234-5678-90AB", "invalid_format"),
    ],
)
def test_verify_nin_rejects(nin, expected_reason):
    ok, reason = KycService.verify_nin(nin)
    assert ok is False
    assert reason == expected_reason


# ---------------------------------------------------------------------------
# normalize_nin
# ---------------------------------------------------------------------------


def test_normalize_nin_uppercases_and_strips_spaces():
    assert KycService.normalize_nin("cm 1234 5678 90ab") == "CM1234567890AB"


def test_normalize_nin_returns_none_for_empty():
    assert KycService.normalize_nin(None) is None
    assert KycService.normalize_nin("") is None


# ---------------------------------------------------------------------------
# default_policy returns a fresh copy
# ---------------------------------------------------------------------------


def test_default_policy_is_a_copy():
    p1 = KycService.default_policy()
    p1["nin_required"] = False
    p2 = KycService.default_policy()
    assert p2["nin_required"] is True
    assert DEFAULT_KYC_POLICY["nin_required"] is True


# ---------------------------------------------------------------------------
# Policy gate
# ---------------------------------------------------------------------------


def test_policy_all_satisfied():
    policy = {
        "nin_required": True,
        "photo_required": True,
        "next_of_kin_required": True,
        "beneficiary_required": False,
    }
    member = _member(
        nin_enc=b"cipher",
        documents=[_obj(kind="photo", deleted_at=None)],
        next_of_kin=[_obj(deleted_at=None)],
    )
    # No exception
    KycService.assert_kyc_satisfied(member, policy)


def test_policy_nin_missing():
    policy = {"nin_required": True}
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(_member(nin_enc=None), policy)
    assert exc.value.code == "kyc_nin_missing"


def test_policy_photo_missing():
    policy = {"photo_required": True}
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(_member(documents=[]), policy)
    assert exc.value.code == "kyc_photo_missing"


def test_policy_photo_soft_deleted_does_not_count():
    policy = {"photo_required": True}
    member = _member(
        documents=[_obj(kind="photo", deleted_at="2026-01-01")],
    )
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(member, policy)
    assert exc.value.code == "kyc_photo_missing"


def test_policy_wrong_kind_does_not_satisfy_photo():
    policy = {"photo_required": True}
    member = _member(
        documents=[_obj(kind="nin_card", deleted_at=None)],
    )
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(member, policy)
    assert exc.value.code == "kyc_photo_missing"


def test_policy_kin_missing():
    policy = {"next_of_kin_required": True}
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(_member(), policy)
    assert exc.value.code == "kyc_next_of_kin_missing"


def test_policy_kin_soft_deleted_does_not_count():
    policy = {"next_of_kin_required": True}
    member = _member(next_of_kin=[_obj(deleted_at="2026-01-01")])
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(member, policy)
    assert exc.value.code == "kyc_next_of_kin_missing"


def test_policy_beneficiary_required_but_none():
    policy = {"beneficiary_required": True}
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(_member(), policy)
    assert exc.value.code == "kyc_beneficiary_missing"


def test_policy_beneficiary_sum_not_100():
    policy = {"beneficiary_required": True}
    member = _member(
        beneficiaries=[
            _obj(deleted_at=None, share_percent=60),
            _obj(deleted_at=None, share_percent=30),
        ]
    )
    with pytest.raises(KycError) as exc:
        KycService.assert_kyc_satisfied(member, policy)
    assert exc.value.code == "kyc_beneficiary_share_sum"


def test_policy_beneficiary_sum_is_100():
    policy = {"beneficiary_required": True}
    member = _member(
        beneficiaries=[
            _obj(deleted_at=None, share_percent=70),
            _obj(deleted_at=None, share_percent=30),
        ]
    )
    KycService.assert_kyc_satisfied(member, policy)


def test_policy_beneficiary_soft_deleted_ignored():
    policy = {"beneficiary_required": True}
    member = _member(
        beneficiaries=[
            _obj(deleted_at=None, share_percent=100),
            _obj(deleted_at="2026-01-01", share_percent=50),
        ]
    )
    KycService.assert_kyc_satisfied(member, policy)


def test_empty_policy_always_passes():
    KycService.assert_kyc_satisfied(_member(), {})
