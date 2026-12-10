"""Unit tests for the savings account service.

Validation-only. Anything that touches ``savings_accounts`` or
``members`` belongs in the integration file.
"""

import pytest

from app.tenants.savings.services.account_service import (
    AccountError,
    _validate_account_no,
)


class TestValidateAccountNo:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("SAV-00000001", "SAV-00000001"),
            ("sav-00000042", "SAV-00000042"),
            ("  SAV-1  ", "SAV-1"),
            ("acct_123", "ACCT_123"),
            ("a", "A"),
        ],
    )
    def test_accepts(self, raw, expected):
        assert _validate_account_no(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "   ",
            "A" * 21,
            "has space",
            "semi;colon",
            "slash/bad",
            None,
            42,
            True,
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(AccountError):
            _validate_account_no(raw)


class TestListAccountsValidation:
    """``list_accounts`` validates status before touching the DB."""

    def test_rejects_unknown_status(self, app):
        from app.tenants.savings.services import account_service

        with pytest.raises(AccountError, match="status"):
            account_service.list_accounts(status="frozen")

    def test_accepts_known_status(self, app):
        # Would hit the DB if the status were accepted; run inside a
        # request-less app context so the RLS filter sees no tenant
        # and the query returns an empty list.
        from app.tenants.savings.services import account_service

        assert account_service.list_accounts(status="active") == []
