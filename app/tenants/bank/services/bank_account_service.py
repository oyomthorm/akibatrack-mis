"""BankAccountService - write path for BankAccount (ADR-0045 Part 5).

The service is the sole entry point for creating, updating, deactivating
and reactivating bank accounts. It enforces the ADR's decision set:

  - D1/D8:  GL must be an asset-type account, and not in
            DISALLOWED_GL_CODES (1000, 1050, 1090, 1100, 1110).
  - D2:     at most one active bank account per (tenant, gl_account_id).
  - D4:     on-demand GL creation, validate-before-create ordering
            (revised in R1.4 to reject codes before any DB write).
  - D6:     deactivation refused while in-progress reconciliations exist
            (revised in R1.5 - the status is 'in_progress', not 'draft').
  - D9:     gl_account_id is immutable on update; a wrong code means
            deactivate-and-recreate.

RLS: operations run in the caller's tenant context (or lack thereof).
The service does not set app.is_platform_admin; the route/CLI wraps
it in whatever scope it needs.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import BankAccount, GLAccount
from app.tenants.bank.classification import BankError
from app.tenants.bank.models import BankReconciliation

if TYPE_CHECKING:
    from app.tenants.identity.models import User


log = logging.getLogger(__name__)


#: Reserved asset-type codes that must not be used for a bank account
#: (ADR-0045 D1 / D8).
DISALLOWED_GL_CODES = frozenset({"1000", "1050", "1090", "1100", "1110"})

#: Values permitted by ck_bank_accounts_type.
_VALID_ACCOUNT_TYPES = frozenset({"current", "savings", "fixed_deposit", "loan", "momo"})

#: Placeholder metadata used by migration 0043 and the demo seed.
_PLACEHOLDER_BANK_NAME = "Bank - Main"
_PLACEHOLDER_ACCOUNT_NUMBER = "TBD"


class BankAccountError(BankError):
    """Raised by BankAccountService on validation or state conflicts.

    Subclasses ``BankError`` (ADR-0045 R1.9) so routes can catch the
    bank-module base and handle every failure uniformly. No
    ``__init__`` override - ``BankError.__init__`` and ``__str__``
    already provide the ``"code: message"`` shape.
    """


def _validate_gl_account(gl: GLAccount) -> None:
    """Raise if ``gl`` cannot back a bank account (D1 / D8)."""
    if gl.type != "asset":
        raise BankAccountError(
            "invalid_gl_type",
            f"Bank account GL must be an asset; {gl.code} is {gl.type}.",
        )
    if gl.code in DISALLOWED_GL_CODES:
        raise BankAccountError(
            "invalid_gl_code",
            f"GL code {gl.code} ({gl.name}) is reserved for another "
            f"purpose and cannot back a bank account.",
        )


def _validate_bank_name(name: str, force_placeholder: bool) -> None:
    if not name or not name.strip():
        raise BankAccountError(
            "invalid_bank_name",
            "bank_name is required.",
        )
    if name == _PLACEHOLDER_BANK_NAME and not force_placeholder:
        raise BankAccountError(
            "placeholder_value",
            f"bank_name '{_PLACEHOLDER_BANK_NAME}' is the migration "
            f"placeholder. Supply a real bank name, or pass "
            f"force_placeholder=True (CLI only).",
        )


def _validate_account_number(number: str, force_placeholder: bool) -> None:
    if not number or not number.strip():
        raise BankAccountError(
            "invalid_account_number",
            "account_number is required.",
        )
    if number == _PLACEHOLDER_ACCOUNT_NUMBER and not force_placeholder:
        raise BankAccountError(
            "placeholder_value",
            f"account_number '{_PLACEHOLDER_ACCOUNT_NUMBER}' is the "
            f"migration placeholder. Supply a real number, or pass "
            f"force_placeholder=True (CLI only).",
        )


def _validate_account_type(account_type: str) -> None:
    if account_type not in _VALID_ACCOUNT_TYPES:
        raise BankAccountError(
            "invalid_account_type",
            f"account_type must be one of "
            f"{sorted(_VALID_ACCOUNT_TYPES)}; got {account_type!r}.",
        )


class BankAccountService:
    """CRUD for tenant bank accounts (ADR-0045)."""

    # -- create ------------------------------------------------------

    @classmethod
    def create(
        cls,
        *,
        bank_name: str,
        account_number: str,
        gl_code: str,
        account_name: str | None = None,
        branch_name: str | None = None,
        account_type: str = "current",
        currency: str = "UGX",
        opening_balance: Decimal | None = None,
        opening_balance_date: date | None = None,
        notes: str | None = None,
        force_placeholder: bool = False,
        user: User | None = None,
    ) -> BankAccount:
        """Create a bank account, creating its GL code on demand.

        Order of operations (R1.4):

          1. Reject ``gl_code`` in ``DISALLOWED_GL_CODES`` **before**
             touching the DB - prevents a dirty session on re-render.
          2. Validate the metadata (bank_name, account_number,
             account_type, effective account_name).
          3. Resolve or create the ``gl_accounts`` row.
          4. ``_validate_gl_account`` (defence in depth - catches an
             existing non-asset GL at the same code).
          5. Pre-check for an existing active account at this GL.
          6. Insert the ``bank_accounts`` row; catch ``IntegrityError``
             from the partial unique index as the race backstop.
        """
        # 1. Fast pre-check - reserved codes never get auto-created.
        if gl_code in DISALLOWED_GL_CODES:
            raise BankAccountError(
                "invalid_gl_code",
                f"GL code {gl_code} is reserved (ADR-0045 D8).",
            )

        # 2. Metadata validation.
        _validate_bank_name(bank_name, force_placeholder)
        _validate_account_number(account_number, force_placeholder)
        _validate_account_type(account_type)
        effective_account_name = account_name or bank_name

        tenant_id = get_tenant_id()

        # 3. Resolve or create the GL account.
        gl = GLAccount.query.filter_by(
            tenant_id=tenant_id,
            code=gl_code,
        ).first()
        if gl is None:
            gl = GLAccount(
                tenant_id=tenant_id,
                code=gl_code,
                name=f"Bank - {bank_name}",
                type="asset",
            )
            db.session.add(gl)
            db.session.flush()

        # 4. Defence in depth - existing GL might be non-asset.
        _validate_gl_account(gl)

        # 5. Pre-check for an existing active account.
        conflict = BankAccount.query.filter(
            BankAccount.tenant_id == tenant_id,
            BankAccount.gl_account_id == gl.id,
            BankAccount.active.is_(True),
        ).first()
        if conflict is not None:
            raise BankAccountError(
                "code_in_use",
                f"GL code {gl_code} is already used by active bank "
                f"account '{conflict.bank_name}'.",
            )

        opening = opening_balance if opening_balance is not None else Decimal("0.00")
        today = datetime.now(UTC).date()

        account = BankAccount(
            tenant_id=tenant_id,
            bank_name=bank_name,
            branch_name=branch_name,
            account_name=effective_account_name,
            account_number=account_number,
            account_type=account_type,
            currency=currency,
            gl_account_id=gl.id,
            opening_balance=opening,
            opening_balance_date=((opening_balance_date or today) if opening else None),
            current_balance=opening,
            current_balance_date=((opening_balance_date or today) if opening else None),
            active=True,
            notes=notes,
        )
        db.session.add(account)
        try:
            # 6. Race backstop - the partial unique index fires here if
            #    a concurrent request claimed the GL between the
            #    pre-check and this flush.
            db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            raise BankAccountError(
                "code_in_use",
                f"GL code {gl_code} was claimed by another active bank "
                f"account between the pre-check and the insert.",
            ) from exc
        return account

    # -- update ------------------------------------------------------

    @classmethod
    def update(
        cls,
        account: BankAccount,
        *,
        bank_name: str | None = None,
        branch_name: str | None = None,
        account_name: str | None = None,
        account_number: str | None = None,
        account_type: str | None = None,
        currency: str | None = None,
        notes: str | None = None,
        opening_balance: Decimal | None = None,
        opening_balance_date: date | None = None,
        gl_account_id: int | None = None,
        user: User | None = None,
    ) -> BankAccount:
        """Update editable fields. ``gl_account_id`` is immutable (D9).

        ``opening_balance`` is editable with a warning - once journal
        activity exists on the GL code, changing it corrupts the
        reconciliation's opening-balance display (D9).
        """
        if gl_account_id is not None:
            raise BankAccountError(
                "gl_account_immutable",
                "gl_account_id cannot be changed. Deactivate this "
                "account and create a new one at the new code "
                "(ADR-0045 D9).",
            )

        if bank_name is not None:
            if not bank_name or not bank_name.strip():
                raise BankAccountError(
                    "invalid_bank_name",
                    "bank_name cannot be empty.",
                )
            account.bank_name = bank_name
        if account_name is not None:
            if not account_name or not account_name.strip():
                raise BankAccountError(
                    "invalid_account_name",
                    "account_name cannot be empty.",
                )
            account.account_name = account_name
        if account_number is not None:
            if not account_number or not account_number.strip():
                raise BankAccountError(
                    "invalid_account_number",
                    "account_number cannot be empty.",
                )
            account.account_number = account_number
        if account_type is not None:
            _validate_account_type(account_type)
            account.account_type = account_type
        if branch_name is not None:
            account.branch_name = branch_name
        if currency is not None:
            account.currency = currency
        if notes is not None:
            account.notes = notes
        if opening_balance is not None:
            if opening_balance != account.opening_balance:
                log.warning(
                    "bank_account_service: opening_balance changed on "
                    "account.id=%s. If journal activity already exists "
                    "on gl_account_id=%s, the reconciliation "
                    "opening-balance display will be stale "
                    "(ADR-0045 D9).",
                    account.id,
                    account.gl_account_id,
                )
            account.opening_balance = opening_balance
        if opening_balance_date is not None:
            account.opening_balance_date = opening_balance_date

        db.session.flush()
        return account

    # -- deactivate / reactivate ------------------------------------

    @classmethod
    def deactivate(
        cls,
        account: BankAccount,
        *,
        user: User | None = None,
    ) -> BankAccount:
        """Mark ``account.active = False``.

        Refused if any reconciliation is in progress against the
        account (R1.5 - status is ``'in_progress'``; the ADR prose
        calls it "draft", the schema calls it ``'in_progress'``).
        The GL code stays assigned and postable; only the
        ``bank_accounts`` row's status changes.
        """
        if not account.active:
            raise BankAccountError(
                "already_inactive",
                f"Bank account {account.id} is already inactive.",
            )

        # R1.5: in-progress reconciliation guard.
        in_progress = BankReconciliation.query.filter(
            BankReconciliation.tenant_id == account.tenant_id,
            BankReconciliation.bank_account_id == account.id,
            BankReconciliation.status == "in_progress",
        ).first()
        if in_progress is not None:
            raise BankAccountError(
                "open_draft_reconciliations",
                f"Bank account {account.id} has an in-progress "
                f"reconciliation (id={in_progress.id}). Void or "
                f"finalise it first.",
            )

        account.active = False
        db.session.flush()
        return account

    @classmethod
    def reactivate(
        cls,
        account: BankAccount,
        *,
        user: User | None = None,
    ) -> BankAccount:
        """Mark ``account.active = True``.

        Pre-checks the partial unique index and catches the race via
        ``IntegrityError``. Re-validates the GL (defence in depth -
        the code may have been reclassified since deactivation).
        """
        if account.active:
            raise BankAccountError(
                "already_active",
                f"Bank account {account.id} is already active.",
            )

        # Defence in depth: the GL might now be non-asset or
        # disallowed (e.g. if a future ADR moves the exclusion list).
        gl = GLAccount.query.filter_by(
            tenant_id=account.tenant_id,
            id=account.gl_account_id,
        ).first()
        if gl is not None:
            _validate_gl_account(gl)

        # R1.9 / D6: pre-check for conflicting active account.
        conflict = BankAccount.query.filter(
            BankAccount.tenant_id == account.tenant_id,
            BankAccount.gl_account_id == account.gl_account_id,
            BankAccount.active.is_(True),
            BankAccount.id != account.id,
        ).first()
        if conflict is not None:
            gl_label = gl.code if gl is not None else account.gl_account_id
            raise BankAccountError(
                "code_in_use",
                f"GL code {gl_label} is already used by active bank "
                f"account '{conflict.bank_name}'.",
            )

        account.active = True
        try:
            db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            raise BankAccountError(
                "code_in_use",
                f"GL code {account.gl_account_id} was claimed by "
                f"another active bank account between the pre-check "
                f"and the update.",
            ) from exc
        return account

    # -- read helpers ------------------------------------------------

    @classmethod
    def get(cls, account_id: int) -> BankAccount | None:
        tenant_id = get_tenant_id()
        return BankAccount.query.filter_by(
            tenant_id=tenant_id,
            id=account_id,
        ).first()

    @classmethod
    def list_active(cls) -> list[BankAccount]:
        tenant_id = get_tenant_id()
        return (
            BankAccount.query.filter_by(tenant_id=tenant_id, active=True)
            .order_by(BankAccount.bank_name, BankAccount.id)
            .all()
        )
