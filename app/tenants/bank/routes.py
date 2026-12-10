"""Bank reconciliation routes (Phase 5 Part 2, ADR-0042 §D11).

All endpoints require `BANK_RECONCILE` (from `.permissions`). Per
ADR-0042 §D11 interim, this single permission gates bank-account CRUD
as well as the reconciliation workflow until Part 5 splits
`bank.accounts.manage`.

The permission gate uses `has_permission(user, permission)` — the
signature is subject-first, permission-second. See
`app/core/security/rbac.py`. The user object comes from
`flask_login.current_user` (or `g.current_user` / `g.user` if a
codebase hoists it). `_resolve_current_user()` below tries all three.

If `BANK_RECONCILE` is not yet in the RBAC map for tenant_admin /
manager / accountant, add it there — `test_role_smoke.py` encodes the
contract (200 for those three, 403 for auditor / teller /
loan_officer). The test is the source of truth.
"""

from __future__ import annotations

from decimal import Decimal
from functools import wraps

from flask import (
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import text

from app.core.security.rbac import has_permission
from app.core.tenancy.context import get_tenant_id
from app.extensions import db
from app.tenants.accounting.models import BankAccount, GLAccount
from app.tenants.bank.blueprint import bp
from app.tenants.bank.classification import (
    IMPORT_STATUS_BADGES,
    IMPORT_STATUS_LABELS,
    MATCH_STATUS_BADGES,
    MATCH_STATUS_LABELS,
    BankError,
)
from app.tenants.bank.forms import BankAccountForm, ImportForm, ManualMatchForm
from app.tenants.bank.models import (
    BankReconciliation,
    BankStatementImport,
    BankStatementLine,
)
from app.tenants.bank.permissions import (
    BANK_ACCOUNTS_MANAGE,
    BANK_RECONCILE,
)
from app.tenants.bank.services import importer_service, reconciliation_service
from app.tenants.bank.services.bank_account_service import (
    BankAccountError,
    BankAccountService,
)
from app.tenants.journal_adjustments.permissions import JOURNAL_PREPARE

# ---------------------------------------------------------------------------
# Permission gate — one hook for the whole module.
# ---------------------------------------------------------------------------


def _resolve_current_user():
    """Return the authenticated user object, or None.

    Tries flask_login first (the most common pattern in this stack),
    then falls back to `g.current_user` / `g.user`.
    """
    try:
        from flask_login import current_user  # type: ignore[import-not-found]

        if current_user and getattr(current_user, "is_authenticated", False):
            return current_user
    except (ImportError, RuntimeError, AttributeError):
        # RuntimeError: flask_login's LocalProxy outside a request context.
        pass

    for attr in ("current_user", "user"):
        u = getattr(g, attr, None)
        if u is not None:
            return u
    return None


@bp.before_request
def _require_bank_reconcile():
    """ADR-0042 §D11 interim: `BANK_RECONCILE` gates everything here."""
    if get_tenant_id() is None:
        abort(404)

    user = _resolve_current_user()
    if user is None:
        # The auth middleware upstream should have redirected
        # unauthenticated requests to /auth/login. Fail closed.
        abort(403)

    if not has_permission(user, BANK_RECONCILE):
        abort(403)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _current_user_id() -> int | None:
    """Best-effort current user id for the audit columns."""
    user = _resolve_current_user()
    return getattr(user, "id", None) if user is not None else None


def _tenant_bank_account_choices(tenant_id: int) -> list[tuple[int, str]]:
    """Return [(id, label), ...] of this tenant's active bank accounts."""
    rows = db.session.execute(
        text(
            "SELECT id, bank_name, account_name, account_number "
            "FROM bank_accounts "
            "WHERE tenant_id = :t AND active "
            "ORDER BY bank_name, account_number"
        ),
        {"t": tenant_id},
    ).all()
    return [(int(r[0]), f"{r[1]} — {r[2]} ({r[3]})") for r in rows]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"])
def index():
    tenant_id = get_tenant_id()
    imports = (
        db.session.query(BankStatementImport)
        .filter_by(tenant_id=tenant_id)
        .order_by(BankStatementImport.imported_at.desc())
        .limit(50)
        .all()
    )
    has_bank_account = bool(_tenant_bank_account_choices(tenant_id))
    return render_template(
        "bank/index.html",
        imports=imports,
        has_bank_account=has_bank_account,
        import_labels=IMPORT_STATUS_LABELS,
        import_badges=IMPORT_STATUS_BADGES,
    )


@bp.route("/import", methods=["GET", "POST"])
def import_statement():
    tenant_id = get_tenant_id()
    form = ImportForm()
    form.bank_account_id.choices = _tenant_bank_account_choices(tenant_id)
    has_accounts = bool(form.bank_account_id.choices)

    if has_accounts and form.validate_on_submit():
        upload = form.file.data
        try:
            imp = importer_service.import_csv(
                tenant_id=tenant_id,
                bank_account_id=form.bank_account_id.data,
                filename=upload.filename or "statement.csv",
                content_bytes=upload.read(),
                actor_id=_current_user_id(),
            )
            db.session.commit()
            flash(
                f"Imported {imp.line_count} lines from {imp.filename}.",
                "success",
            )
            return redirect(url_for("bank.detail", import_id=imp.id))
        except BankError as exc:
            db.session.rollback()
            flash(f"Import failed — {exc}", "danger")

    return render_template("bank/import.html", form=form, has_accounts=has_accounts)


@bp.route("/imports/<int:import_id>", methods=["GET"])
def detail(import_id):
    tenant_id = get_tenant_id()
    imp = db.session.get(BankStatementImport, import_id)
    if imp is None or imp.tenant_id != tenant_id:
        abort(404)

    lines = (
        db.session.query(BankStatementLine)
        .filter_by(import_id=import_id)
        .order_by(BankStatementLine.line_number)
        .all()
    )
    match_form = ManualMatchForm()
    return render_template(
        "bank/detail.html",
        imp=imp,
        lines=lines,
        match_form=match_form,
        import_labels=IMPORT_STATUS_LABELS,
        import_badges=IMPORT_STATUS_BADGES,
        match_labels=MATCH_STATUS_LABELS,
        match_badges=MATCH_STATUS_BADGES,
        can_prepare_adjustment=has_permission(_resolve_current_user(), JOURNAL_PREPARE),
    )


@bp.route("/imports/<int:import_id>/auto-match", methods=["POST"])
def auto_match(import_id):
    tenant_id = get_tenant_id()
    try:
        summary = reconciliation_service.auto_match(tenant_id, import_id)
        db.session.commit()
        flash(
            f"Auto-matched {summary['matched']} of "
            f"{summary['matched'] + summary['unmatched']} lines.",
            "success" if summary["unmatched"] == 0 else "warning",
        )
    except BankError as exc:
        db.session.rollback()
        flash(f"Auto-match failed — {exc}", "danger")
    return redirect(url_for("bank.detail", import_id=import_id))


@bp.route("/lines/<int:line_id>/match", methods=["POST"])
def match_line(line_id):
    tenant_id = get_tenant_id()
    form = ManualMatchForm()
    if not form.validate_on_submit():
        flash("Invalid match request.", "danger")
        return redirect(request.referrer or url_for("bank.index"))

    try:
        reconciliation_service.match_manually(
            tenant_id,
            line_id,
            form.journal_entry_id.data,
            actor_id=_current_user_id(),
        )
        db.session.commit()
        flash("Matched.", "success")
    except BankError as exc:
        db.session.rollback()
        flash(f"Match failed — {exc}", "danger")
    return redirect(request.referrer or url_for("bank.index"))


@bp.route("/lines/<int:line_id>/prepare-adjustment", methods=["GET"])
def prepare_adjustment(line_id):
    """Redirect to the journal-adjustment form with prefill derived
    from the bank statement line (ADR-0042 §D11 / Part 2.5 wiring).

    Computes the bank-side GL line from the statement line:
      - statement credit (money in)  → DR <bank gl code>
      - statement debit  (money out) → CR <bank gl code>
    The opposite side is left blank — the preparer fills in the
    correcting account (this is the whole point of an adjustment:
    the bank side is fixed, the other side is judgement).

    Permission: gated by `bank.reconcile` in `_require_bank_reconcile`
    (the module-wide hook); the journal_adjustments `new()` route
    separately requires `journal.adjustment.prepare`. A user with
    bank.reconcile but without prepare sees no button (checked in
    the template); if they navigate to the URL directly, the
    journal_adjustments route 403s.
    """
    from sqlalchemy import text

    tenant_id = get_tenant_id()
    line = db.session.get(BankStatementLine, line_id)
    if line is None or line.tenant_id != tenant_id:
        abort(404)
    if line.match_status != "unmatched":
        flash("Only unmatched lines can be recorded as adjustments.", "warning")
        return redirect(url_for("bank.detail", import_id=line.import_id))

    imp = db.session.get(BankStatementImport, line.import_id)
    if imp is None or imp.tenant_id != tenant_id:
        abort(404)

    # Resolve the bank's GL code. The bank account row carries the
    # FK; the code is what GLService.post expects.
    gl_code = db.session.execute(
        text(
            "SELECT ga.code FROM bank_accounts ba "
            "JOIN gl_accounts ga ON ga.id = ba.gl_account_id "
            "WHERE ba.id = :id AND ba.tenant_id = :t"
        ),
        {"id": imp.bank_account_id, "t": tenant_id},
    ).scalar()
    if not gl_code:
        flash(
            "Bank account has no GL account configured. " "Set it before recording adjustments.",
            "danger",
        )
        return redirect(url_for("bank.detail", import_id=imp.id))

    # Derive the bank side of the entry.
    amount = line.credit if line.credit > 0 else line.debit
    bank_side = f"{gl_code},{amount},0" if line.credit > 0 else f"{gl_code},0,{amount}"

    # Compose the reason with enough context that the approver can
    # trace the adjustment back to the source file.
    reason_parts = [
        f"Unreconciled bank item from {imp.filename} line {line.line_number}",
    ]
    if line.reference:
        reason_parts.append(f"ref {line.reference}")
    reason = " — ".join(reason_parts)[:500]

    # Prefill only the bank side. The preparer fills in the other side;
    # leaving both sides blank would waste the derivation, and filling
    # both sides would guess at the correction — which is exactly what
    # the maker-checker workflow exists to avoid.
    lines_hint = bank_side + "\n"

    return redirect(
        url_for(
            "journal_adjustments.new",
            reference=f"BANK-{imp.id}-{line.line_number}",
            description=line.description[:200],
            reason=reason,
            period_year=imp.statement_period_end.year,
            period_month=imp.statement_period_end.month,
            lines_hint=lines_hint,
        )
    )


@bp.route("/imports/<int:import_id>/finalise", methods=["POST"])
def finalise(import_id):
    tenant_id = get_tenant_id()
    try:
        rec = reconciliation_service.finalise(tenant_id, import_id, actor_id=_current_user_id())
        db.session.commit()
        if rec.status == "completed":
            flash("Reconciliation completed — books match the statement.", "success")
        else:
            flash(
                f"Reconciliation saved with residual {rec.difference}.",
                "warning",
            )
    except BankError as exc:
        db.session.rollback()
        flash(f"Finalise failed — {exc}", "danger")
    return redirect(url_for("bank.detail", import_id=import_id))


# ---------------------------------------------------------------------------
# ADR-0045 Part 5 - bank account CRUD (D7 route table)
# ---------------------------------------------------------------------------
# The @bp.before_request gate already enforces BANK_RECONCILE on every
# route in this blueprint. The write routes below add a second gate:
# BANK_ACCOUNTS_MANAGE (tenant_admin, accountant; NOT manager). Read
# routes (list, detail) rely on the blueprint gate only - per D7, "any
# user who can see reconciliations can see bank accounts".


def _require_bank_accounts_manage(view):
    """ADR-0045 D7: write operations require bank.accounts.manage."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        user = _resolve_current_user()
        if user is None or not has_permission(user, BANK_ACCOUNTS_MANAGE):
            abort(403)
        return view(*args, **kwargs)

    return wrapper


def _next_gl_code(tenant_id: int) -> str:
    """Suggest the next unused 10XX asset code (ADR-0045 D4 UI note)."""
    rows = (
        db.session.execute(
            text(
                "SELECT code FROM gl_accounts "
                "WHERE tenant_id = :t AND code ~ '^10[0-9][0-9]$' "
                "ORDER BY code"
            ),
            {"t": tenant_id},
        )
        .scalars()
        .all()
    )
    existing = set(rows)
    for n in range(1010, 1100):
        if str(n) not in existing:
            return str(n)
    return "1099"  # all in use - user must pick manually


@bp.route("/accounts", methods=["GET"])
def accounts_list():
    tenant_id = get_tenant_id()
    accounts = (
        db.session.query(BankAccount)
        .filter_by(tenant_id=tenant_id)
        .order_by(BankAccount.active.desc(), BankAccount.bank_name, BankAccount.id)
        .all()
    )
    return render_template(
        "bank/accounts_list.html",
        accounts=accounts,
    )


@bp.route("/accounts/new", methods=["GET", "POST"])
@_require_bank_accounts_manage
def accounts_new():
    form = BankAccountForm()
    if form.validate_on_submit():
        try:
            account = BankAccountService.create(
                bank_name=form.bank_name.data,
                account_number=form.account_number.data,
                gl_code=form.gl_code.data,
                account_name=form.account_name.data or None,
                branch_name=form.branch_name.data or None,
                account_type=form.account_type.data,
                currency=form.currency.data,
                opening_balance=form.opening_balance.data or Decimal("0.00"),
                opening_balance_date=form.opening_balance_date.data,
                notes=form.notes.data or None,
                force_placeholder=bool(form.force_placeholder.data),
                user=_resolve_current_user(),
            )
            db.session.commit()
            flash(f"Bank account \u2018{account.bank_name}\u2019 created.", "success")
            return redirect(
                url_for("bank.accounts_detail", account_id=account.id),
            )
        except BankAccountError as e:
            db.session.rollback()
            flash(f"{e.code}: {e}", "danger")
    elif not form.gl_code.data:
        form.gl_code.data = _next_gl_code(get_tenant_id())
    return render_template(
        "bank/accounts_form.html",
        form=form,
        mode="create",
        account=None,
    )


@bp.route("/accounts/<int:account_id>", methods=["GET"])
def accounts_detail(account_id: int):
    account = BankAccountService.get(account_id)
    if account is None:
        abort(404)
    gl = db.session.get(GLAccount, account.gl_account_id)
    last_reconciliation = (
        db.session.query(BankReconciliation)
        .filter_by(
            tenant_id=get_tenant_id(),
            bank_account_id=account.id,
        )
        .order_by(BankReconciliation.reconciled_at.desc())
        .first()
    )
    return render_template(
        "bank/accounts_detail.html",
        account=account,
        gl=gl,
        last_reconciliation=last_reconciliation,
    )


@bp.route("/accounts/<int:account_id>/edit", methods=["GET", "POST"])
@_require_bank_accounts_manage
def accounts_edit(account_id: int):
    account = BankAccountService.get(account_id)
    if account is None:
        abort(404)
    form = BankAccountForm(obj=account)
    if form.validate_on_submit():
        try:
            BankAccountService.update(
                account,
                bank_name=form.bank_name.data,
                branch_name=form.branch_name.data or None,
                account_name=form.account_name.data or None,
                account_number=form.account_number.data,
                account_type=form.account_type.data,
                currency=form.currency.data,
                notes=form.notes.data or None,
                opening_balance=form.opening_balance.data,
                opening_balance_date=form.opening_balance_date.data,
                user=_resolve_current_user(),
            )
            db.session.commit()
            flash("Bank account updated.", "success")
            return redirect(
                url_for("bank.accounts_detail", account_id=account.id),
            )
        except BankAccountError as e:
            db.session.rollback()
            flash(f"{e.code}: {e}", "danger")
    # On GET or re-render: populate gl_code from the account's GL row
    # (D9: gl_code is immutable, shown read-only in the template).
    if not form.gl_code.data:
        gl = db.session.get(GLAccount, account.gl_account_id)
        form.gl_code.data = gl.code if gl is not None else ""
    return render_template(
        "bank/accounts_form.html",
        form=form,
        mode="edit",
        account=account,
    )


@bp.route("/accounts/<int:account_id>/deactivate", methods=["POST"])
@_require_bank_accounts_manage
def accounts_deactivate(account_id: int):
    account = BankAccountService.get(account_id)
    if account is None:
        abort(404)
    try:
        BankAccountService.deactivate(
            account,
            user=_resolve_current_user(),
        )
        db.session.commit()
        flash(
            f"Bank account \u2018{account.bank_name}\u2019 deactivated.",
            "success",
        )
    except BankAccountError as e:
        db.session.rollback()
        flash(f"{e.code}: {e}", "danger")
    return redirect(
        url_for("bank.accounts_detail", account_id=account.id),
    )


@bp.route("/accounts/<int:account_id>/reactivate", methods=["POST"])
@_require_bank_accounts_manage
def accounts_reactivate(account_id: int):
    account = BankAccountService.get(account_id)
    if account is None:
        abort(404)
    try:
        BankAccountService.reactivate(
            account,
            user=_resolve_current_user(),
        )
        db.session.commit()
        flash(
            f"Bank account \u2018{account.bank_name}\u2019 reactivated.",
            "success",
        )
    except BankAccountError as e:
        db.session.rollback()
        flash(f"{e.code}: {e}", "danger")
    return redirect(
        url_for("bank.accounts_detail", account_id=account.id),
    )
