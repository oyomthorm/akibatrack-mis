"""Smoke test for the three integration interfaces.

The interfaces have no implementations. This test exists so that
a syntax error or an import-time side effect in the interfaces
surfaces at test time, not at the moment a later phase tries to
implement one.

See ADR-0039 D6.
"""

from dataclasses import FrozenInstanceError

import pytest

from app.integrations.bank_statements.base import (
    BankStatementImporter,
    StatementLine,
)
from app.integrations.id_verification.base import (
    IDVerifier,
    VerificationResult,
)
from app.integrations.mobile_money.base import (
    CallbackResult,
    MobileMoneyProvider,
    PaymentRequest,
    PaymentStatus,
)


def test_mobile_money_methods_present():
    for name in ("initiate_payment", "handle_callback", "check_status"):
        assert hasattr(MobileMoneyProvider, name), name


def test_id_verification_method_present():
    assert hasattr(IDVerifier, "verify")


def test_bank_statements_methods_present():
    for name in ("parse", "detect_columns"):
        assert hasattr(BankStatementImporter, name), name


def test_interfaces_cannot_be_instantiated():
    with pytest.raises(TypeError):
        MobileMoneyProvider()  # type: ignore[abstract]
    with pytest.raises(TypeError):
        IDVerifier()  # type: ignore[abstract]
    with pytest.raises(TypeError):
        BankStatementImporter()  # type: ignore[abstract]


def test_result_dataclasses_are_frozen():
    """The frozen flag is part of the contract: a provider must
    not mutate a result after returning it."""

    from decimal import Decimal

    pr = PaymentRequest(
        reference="r-1",
        provider_reference="p-1",
        status="pending",
    )
    with pytest.raises(FrozenInstanceError):
        pr.status = "succeeded"  # type: ignore[misc]

    cr = CallbackResult(reference="r-1", status="succeeded")
    with pytest.raises(FrozenInstanceError):
        cr.status = "failed"  # type: ignore[misc]

    ps = PaymentStatus(reference="r-1", status="pending")
    with pytest.raises(FrozenInstanceError):
        ps.status = "succeeded"  # type: ignore[misc]

    vr = VerificationResult(verified=True, status="verified")
    with pytest.raises(FrozenInstanceError):
        vr.verified = False  # type: ignore[misc]

    from datetime import date

    sl = StatementLine(
        statement_date=date(2026, 1, 1),
        value_date=None,
        description="x",
        reference=None,
        debit=Decimal("0"),
        credit=Decimal("1.00"),
        balance_after=None,
    )
    with pytest.raises(FrozenInstanceError):
        sl.credit = Decimal("2.00")  # type: ignore[misc]
