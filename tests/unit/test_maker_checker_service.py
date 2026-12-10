"""Unit tests for the maker-checker service.

Threshold arithmetic and validation are pure. Credential and
permission checks need a DB; those live in the integration file.
"""

from decimal import Decimal

import pytest

from app.tenants.savings.services import maker_checker_service as mc
from app.tenants.savings.services.maker_checker_service import (
    DEFAULT_THRESHOLD,
    MakerCheckerError,
)


class TestIsRequired:
    def test_below_threshold(self, app):
        # Below the default threshold; no DB lookup required because
        # the tenant has no config row and the default applies.
        assert mc.is_required(1, Decimal("100")) is False

    def test_exactly_at_threshold_is_not_required(self, app):
        # ADR-0025 §D3: strict greater, not greater-or-equal.
        assert mc.is_required(1, Decimal(DEFAULT_THRESHOLD)) is False

    def test_above_threshold_requires(self, app):
        assert mc.is_required(1, Decimal(DEFAULT_THRESHOLD) + Decimal("0.01")) is True


class TestRequireApproval:
    def test_below_threshold_returns_none(self, app):
        result = mc.require_approval(
            tenant_id=1,
            amount=Decimal("100"),
            maker_user_id=1,
            approver_username=None,
            approver_password=None,
        )
        assert result is None

    def test_above_threshold_no_credentials(self, app):
        with pytest.raises(MakerCheckerError) as exc:
            mc.require_approval(
                tenant_id=1,
                amount=Decimal(DEFAULT_THRESHOLD) + Decimal("1"),
                maker_user_id=1,
                approver_username=None,
                approver_password=None,
            )
        assert exc.value.code == "approval_required"

    def test_above_threshold_username_only(self, app):
        with pytest.raises(MakerCheckerError) as exc:
            mc.require_approval(
                tenant_id=1,
                amount=Decimal(DEFAULT_THRESHOLD) + Decimal("1"),
                maker_user_id=1,
                approver_username="alice",
                approver_password="",
            )
        assert exc.value.code == "approval_required"


class TestErrorCarriesCode:
    def test_code_attribute(self):
        err = MakerCheckerError("approval_required")
        assert err.code == "approval_required"
        assert "approval_required" in str(err)

    def test_message_preserved(self):
        err = MakerCheckerError("custom_code", "long form")
        assert err.code == "custom_code"
        assert "long form" in str(err)
