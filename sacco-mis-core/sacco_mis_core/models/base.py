"""
Declarative base and common mixins.

TenantMixin:
    - adds `tenant_id` FK + index
    - installs SQLAlchemy events to auto-stamp tenant_id on insert and
      auto-filter SELECTs by the current tenant (contextvar driven).
    - in Postgres, RLS policies are the second layer of enforcement.

Bypassing the filter:
    Some queries must see across tenants. The audit chain is the main
    example — the hash chain is global and must link to the very last
    row regardless of tenant. Pass `execution_options={"include_all_tenants": True}`
    on the query to skip the automatic WHERE clause.

    Platform admins are the other case. When `is_platform_admin()` is
    True, the SELECT filter steps aside. Platform staff operate across
    tenants by design, and the RLS policy (with its platform-admin
    branch) is what governs their access.

Stamping tenant_id:
    The stamping listener fires on flush and fills in `tenant_id` on
    new objects that were constructed without it. It deliberately does
    NOT skip when the platform-admin flag is set: provisioning runs
    with the flag on (for the audit-log RLS bypass) and still needs
    tenant-scoped rows to be stamped.

    The rule is per-object, not per-context: an object whose
    `tenant_id` was explicitly passed to the constructor is left
    alone, even if the value is None. That is how a platform staff
    account — deliberately created with `tenant_id=None` — keeps
    None, while a `Branch` created without a `tenant_id` argument
    gets stamped from the contextvar.

RLS context:
    The `before_cursor_execute` listener on Engine issues `SET LOCAL`
    for `app.current_tenant`, `app.is_platform_admin`, and
    `app.enc_key` immediately before each statement, on the exact
    connection the statement will use.

    Why before_cursor_execute, not do_orm_execute?
        `do_orm_execute` fires at the ORM layer. Opening the connection
        inside the listener (via session.connection()) may return a
        different connection than the one the pending statement will
        use, in which case SET LOCAL is issued on the wrong connection
        and has no effect.

        `before_cursor_execute` fires on the connection itself, right
        before the cursor executes. The SET LOCAL we issue and the
        outer statement run in the same transaction on the same
        connection.

    Why on every statement, not cached?
        `SET LOCAL` is transaction-scoped (ADR-0012). Every commit
        clears it. Issuing it before every statement guarantees it is
        always set. The cost is three extra statements per query —
        under 1 ms — and the correctness is worth it.

    Why `app.enc_key` here?
        `app/core/security/crypto.py` uses
        `current_setting('app.enc_key')` inside `pgp_sym_encrypt` /
        `pgp_sym_decrypt` calls. Without this SET, every encrypt or
        decrypt raises `unrecognized configuration parameter`.
        `ENCRYPTION_KEY` is config-sourced (not user input) and read
        once per statement; the interpolation is safe.

    See:
      - ADR-0002 — multi-tenancy via shared DB + RLS
      - ADR-0012 — SET LOCAL via interpolated integer
      - ADR-0016 — after_begin listener re-applies RLS context
      - ADR-0018 — platform admin RLS context
"""

from datetime import UTC, datetime

from flask import current_app, has_app_context
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from ..db import db
from ..tenancy.context import (
    get_tenant_id,
    is_platform_admin as _ctx_is_platform_admin,
)

# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


class Base(db.Model):
    __abstract__ = True


# ---------------------------------------------------------------------------
# Mixins
# ---------------------------------------------------------------------------


class TimestampMixin:
    created_at = db.Column(db.DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )


class SoftDeleteMixin:
    deleted_at = db.Column(db.DateTime(timezone=True), index=True)
    deleted_by = db.Column(db.BigInteger)

    def soft_delete(self, user_id: int | None = None):
        self.deleted_at = datetime.now(UTC)
        self.deleted_by = user_id


class TenantMixin:
    """Marker mixin; the events below only fire for classes that subclass it."""

    pass


# ---------------------------------------------------------------------------
# Global events: stamp tenant_id + filter SELECTs
# ---------------------------------------------------------------------------


@event.listens_for(Session, "before_flush", propagate=True)
def _stamp_tenant_id(session, flush_context, instances):
    """Stamp tenant_id from the contextvar onto new objects that lack it.

    The check is per-object, not per-context: an object whose
    `tenant_id` was explicitly passed to the constructor — even as
    `None` — is left alone. This distinguishes "the caller did not
    set tenant_id" (the common case, stamp it) from "the caller
    deliberately set tenant_id to None" (a platform staff account
    with no tenant, leave it).

    `obj.__dict__` records exactly which attributes were set by the
    constructor; SQLAlchemy's declarative `__init__` only writes the
    keys the caller passed.
    """
    tid = get_tenant_id()
    if tid is None:
        return
    for obj in list(session.new) + list(session.dirty):
        if not isinstance(obj, TenantMixin):
            continue
        # Explicitly set (including explicitly set to None) → leave.
        if "tenant_id" in obj.__dict__:
            continue
        # Not set at all → stamp from the contextvar.
        obj.tenant_id = tid


@event.listens_for(Session, "do_orm_execute", propagate=True)
def _filter_by_tenant(execute_state):
    """
    Inject `WHERE tenant_id = current` into every SELECT touching a
    TenantMixin model — unless the query opts out with
    `execution_options={"include_all_tenants": True}` or the current
    context is a platform admin.

    Platform admins see across tenants by design (ADR-0018). The RLS
    policy is the enforcement layer for their access; the ORM filter
    would narrow every query to the request's resolved tenant and
    hide the cross-tenant rows the console exists to read.
    """
    if not execute_state.is_select:
        return
    if execute_state.is_column_load:
        return
    if execute_state.execution_options.get("include_all_tenants"):
        return
    if _ctx_is_platform_admin():
        return

    tid = get_tenant_id()
    if tid is None:
        return

    for mapper in execute_state.all_mappers:
        cls = mapper.class_
        if issubclass(cls, TenantMixin) and hasattr(cls, "tenant_id"):
            execute_state.statement = execute_state.statement.where(cls.tenant_id == tid)


# ---------------------------------------------------------------------------
# Global event: apply RLS session variables before every statement
# ---------------------------------------------------------------------------


@event.listens_for(Engine, "before_cursor_execute", propagate=True)
def _apply_rls_before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    """Issue `SET LOCAL` for the RLS / crypto session variables.

    Fires on the connection the statement will actually run on, right
    before the cursor executes. The `SET LOCAL` we issue and the outer
    statement run in the same transaction on the same connection.

    Sets three variables:

      app.current_tenant      — the tenant id (integer), or unset
      app.is_platform_admin   — 'true' | 'false'
      app.enc_key             — the pgcrypto passphrase (crypto.py)

    See the module docstring for why we use this instead of
    `do_orm_execute`.
    """
    # Skip the SET LOCAL statements we issue ourselves, to avoid
    # recursion.
    stripped = statement.lstrip().lower()
    if stripped.startswith("set local"):
        return
    # Skip if the statement is a transaction-control command that
    # would fail inside another statement's transaction.
    if stripped.startswith(("commit", "rollback", "begin", "savepoint", "release")):
        return

    tid = get_tenant_id()
    flag = "true" if _ctx_is_platform_admin() else "false"

    try:
        if tid is not None:
            cursor.execute(f"SET LOCAL app.current_tenant = {int(tid)}")
        cursor.execute(f"SET LOCAL app.is_platform_admin = '{flag}'")

        # pgcrypto passphrase for pgp_sym_encrypt / pgp_sym_decrypt.
        # The key comes from config (never user input); single-quote
        # escaping is defence-in-depth against a mangled env value.
        if has_app_context():
            enc_key = current_app.config.get("ENCRYPTION_KEY")
            if enc_key:
                escaped = str(enc_key).replace("'", "''")
                cursor.execute(f"SET LOCAL app.enc_key = '{escaped}'")
    except Exception:
        # If the SET fails (e.g. because we're outside a transaction),
        # don't block the outer statement. RLS will fail closed; a
        # crypto call will fail with a clear "parameter not set" error.
        pass
