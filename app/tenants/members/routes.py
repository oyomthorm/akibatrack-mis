"""Routes for the Members module.

Part 2 provides CRUD: list, new, detail, edit. Status transitions,
KYC uploads, bulk import, and PDFs land in Parts 3–9.
"""

from __future__ import annotations

from flask import (
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.core.security.rbac import has_permission, require_permission
from app.core.storage import (
    ObjectNotFound,
    get_store,
)
from app.tenants.members.blueprint import bp
from app.tenants.members.forms import (
    BeneficiaryForm,
    ImportUploadForm,
    MemberForm,
    NextOfKinForm,
    StatusChangeForm,
)
from app.tenants.members.permissions import (
    MEMBERS_IMPORT,
    MEMBERS_PII_ERASE,
    MEMBERS_PII_ESCROW_READ,
    MEMBERS_PII_EXPORT,
    MEMBERS_PII_READ,
    MEMBERS_READ,
    MEMBERS_WRITE,
)
from app.tenants.members.services.beneficiary_service import (
    BeneficiaryError,
    BeneficiaryService,
)
from app.tenants.members.services.document_service import (
    DocumentError,
    DocumentService,
)
from app.tenants.members.services.import_service import (
    ImportError_,
    ImportService,
)
from app.tenants.members.services.kyc_service import KycError
from app.tenants.members.services.member_service import (
    MemberError,
    MemberService,
)
from app.tenants.members.services.next_of_kin_service import (
    KinError,
    NextOfKinService,
)
from app.tenants.members.services.search_service import (
    SearchService,
)
from app.tenants.members.services.statement_service import (
    StatementService,
)

# ---------------------------------------------------------------------------
# Permission helper (mirrors @require_permission's wildcard logic)
# ---------------------------------------------------------------------------


def _user_has_permission(perm: str) -> bool:
    """[103] Delegates to ``has_permission`` for one permission model.

    The previous hand-rolled matcher used ``endswith(".<action>")``,
    which over-matched multi-segment resources: auditor (holding
    only ``*.read``) was granted ``members.pii.read`` because that
    string ends with ``".read"``. ``has_permission`` splits on the
    first dot, so the resource is ``"members"`` and ``*.read`` does
    not apply to ``"members.pii.read"``. See docs/08_security.md
    section 4.3 (field-level restrictions).
    """
    if not current_user.is_authenticated:
        return False
    return has_permission(current_user, perm)


def _current_tenant_id() -> int:
    if not getattr(g, "tenant", None):
        abort(404)
    return int(g.tenant.id)


def _default_branch_id() -> int | None:
    if getattr(current_user, "branch_id", None):
        return current_user.branch_id
    from app.tenants.organization.models import Branch

    branch = Branch.query.filter(Branch.active.is_(True)).order_by(Branch.id).first()
    return branch.id if branch else None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@bp.route("/", methods=["GET"])
@login_required
@require_permission(MEMBERS_READ)
def list_members():
    status = request.args.get("status") or None
    q = request.args.get("q") or None
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    rows, total, detected_field = SearchService.search(
        q=q,
        status=status,
        page=page,
        per_page=25,
    )

    return render_template(
        "members/list.html",
        rows=rows,
        total=total,
        page=page,
        status=status,
        q=q,
        detected_field=detected_field,
    )


@bp.route("/new", methods=["GET", "POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def new_member():
    form = MemberForm()
    if form.validate_on_submit():
        branch_id = _default_branch_id()
        if branch_id is None:
            flash(
                "No active branch is available for this tenant.",
                "danger",
            )
            return render_template(
                "members/form.html",
                form=form,
                mode="new",
            )

        data = {
            "first_name": form.first_name.data,
            "middle_name": form.middle_name.data,
            "last_name": form.last_name.data,
            "date_of_birth": form.date_of_birth.data,
            "gender": form.gender.data,
            "phone": form.phone.data,
            "email": form.email.data,
            "address": form.address.data,
            "nin": form.nin.data,
            "branch_id": branch_id,
        }
        try:
            member = MemberService.create(
                tenant_id=_current_tenant_id(),
                actor_id=current_user.id,
                data=data,
            )
            flash(f"Member {member.member_no} created.", "success")
            return redirect(
                url_for(
                    "members.detail_member",
                    member_id=member.id,
                )
            )
        except MemberError as exc:
            flash(
                f"Could not create member: {exc.code}.",
                "danger",
            )

    return render_template("members/form.html", form=form, mode="new")


@bp.route("/<int:member_id>", methods=["GET"])
@login_required
@require_permission(MEMBERS_READ)
def detail_member(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    can_read_pii = _user_has_permission(MEMBERS_PII_READ)

    status_form = StatusChangeForm()
    allowed = MemberService.allowed_from(member.status)
    status_form.status.choices = [(s, s.replace("_", " ").title()) for s in sorted(allowed)]

    return render_template(
        "members/detail.html",
        member=member,
        can_read_pii=can_read_pii,
        status_form=status_form,
        nin_display=(
            MemberService.reveal_nin(member) if can_read_pii else MemberService.masked_nin(member)
        ),
        phone_display=(
            MemberService.reveal_phone(member)
            if can_read_pii
            else MemberService.masked_phone(member)
        ),
        kin_rows=NextOfKinService.list_for_member(member),
        kin_form=NextOfKinForm(),
        beneficiaries=BeneficiaryService.list_for_member(member),
        beneficiary_form=BeneficiaryForm(),
        beneficiary_total=BeneficiaryService.total_shares(member),
        reveal_kin_phone=(
            NextOfKinService.reveal_phone if can_read_pii else NextOfKinService.masked_phone
        ),
        reveal_ben_phone=(
            BeneficiaryService.reveal_phone if can_read_pii else BeneficiaryService.masked_phone
        ),
    )


@bp.route("/<int:member_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def edit_member(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    form = MemberForm(obj=member)
    if request.method == "GET":
        form.phone.data = MemberService.reveal_phone(member)
        form.nin.data = MemberService.reveal_nin(member)

    if form.validate_on_submit():
        data = {
            "first_name": form.first_name.data,
            "middle_name": form.middle_name.data,
            "last_name": form.last_name.data,
            "date_of_birth": form.date_of_birth.data,
            "gender": form.gender.data,
            "email": form.email.data,
            "address": form.address.data,
        }
        try:
            MemberService.update(
                member,
                data,
                actor_id=current_user.id,
            )
            flash("Member updated.", "success")
            return redirect(
                url_for(
                    "members.detail_member",
                    member_id=member.id,
                )
            )
        except MemberError as exc:
            flash(
                f"Could not update member: {exc.code}.",
                "danger",
            )

    return render_template(
        "members/form.html",
        form=form,
        mode="edit",
        member=member,
    )


@bp.route("/<int:member_id>/status", methods=["POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def change_status(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    form = StatusChangeForm()
    if not form.validate_on_submit():
        flash("Invalid status change request.", "danger")
        return redirect(url_for("members.detail_member", member_id=member.id))

    try:
        MemberService.transition(
            member,
            to_status=form.status.data,
            reason=form.reason.data,
            actor_id=current_user.id,
        )
        flash(f"Status changed to {member.status}.", "success")
    except MemberError as exc:
        flash(f"Could not change status: {exc.code}.", "danger")
    except KycError as exc:
        flash(f"KYC requirement not met: {exc.code}.", "danger")

    return redirect(url_for("members.detail_member", member_id=member.id))


# ---------------------------------------------------------------------------
# Next of kin
# ---------------------------------------------------------------------------


@bp.route("/<int:member_id>/kin/new", methods=["POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def add_kin(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    form = NextOfKinForm()
    if form.validate_on_submit():
        try:
            NextOfKinService.create(member, form.data)
            flash("Next of kin added.", "success")
        except KinError as exc:
            flash(f"Could not add next of kin: {exc.code}.", "danger")
    else:
        flash("Please correct the form and try again.", "danger")

    return redirect(url_for("members.detail_member", member_id=member.id))


@bp.route(
    "/<int:member_id>/kin/<int:kin_id>/edit",
    methods=["POST"],
)
@login_required
@require_permission(MEMBERS_WRITE)
def edit_kin(member_id: int, kin_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)
    kin = NextOfKinService.get(kin_id)
    if kin is None or kin.member_id != member.id:
        abort(404)

    form = NextOfKinForm()
    if form.validate_on_submit():
        try:
            NextOfKinService.update(member, kin, form.data)
            flash("Next of kin updated.", "success")
        except KinError as exc:
            flash(f"Could not update: {exc.code}.", "danger")
    else:
        flash("Please correct the form and try again.", "danger")

    return redirect(url_for("members.detail_member", member_id=member.id))


@bp.route(
    "/<int:member_id>/kin/<int:kin_id>/delete",
    methods=["POST"],
)
@login_required
@require_permission(MEMBERS_WRITE)
def delete_kin(member_id: int, kin_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)
    kin = NextOfKinService.get(kin_id)
    if kin is None or kin.member_id != member.id:
        abort(404)

    NextOfKinService.delete(kin)
    flash("Next of kin removed.", "success")
    return redirect(url_for("members.detail_member", member_id=member.id))


# ---------------------------------------------------------------------------
# Beneficiaries
# ---------------------------------------------------------------------------


@bp.route("/<int:member_id>/beneficiaries/new", methods=["POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def add_beneficiary(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    form = BeneficiaryForm()
    if form.validate_on_submit():
        try:
            BeneficiaryService.create(member, form.data)
            flash("Beneficiary added.", "success")
        except BeneficiaryError as exc:
            flash(f"Could not add beneficiary: {exc.code}.", "danger")
    else:
        flash("Please correct the form and try again.", "danger")

    return redirect(url_for("members.detail_member", member_id=member.id))


@bp.route(
    "/<int:member_id>/beneficiaries/<int:ben_id>/edit",
    methods=["POST"],
)
@login_required
@require_permission(MEMBERS_WRITE)
def edit_beneficiary(member_id: int, ben_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)
    ben = BeneficiaryService.get(ben_id)
    if ben is None or ben.member_id != member.id:
        abort(404)

    form = BeneficiaryForm()
    if form.validate_on_submit():
        try:
            BeneficiaryService.update(member, ben, form.data)
            flash("Beneficiary updated.", "success")
        except BeneficiaryError as exc:
            flash(f"Could not update: {exc.code}.", "danger")
    else:
        flash("Please correct the form and try again.", "danger")

    return redirect(url_for("members.detail_member", member_id=member.id))


@bp.route(
    "/<int:member_id>/beneficiaries/<int:ben_id>/delete",
    methods=["POST"],
)
@login_required
@require_permission(MEMBERS_WRITE)
def delete_beneficiary(member_id: int, ben_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)
    ben = BeneficiaryService.get(ben_id)
    if ben is None or ben.member_id != member.id:
        abort(404)

    BeneficiaryService.delete(ben)
    flash("Beneficiary removed.", "success")
    return redirect(url_for("members.detail_member", member_id=member.id))


# ---------------------------------------------------------------------------
# Documents (ADR-0022)
# ---------------------------------------------------------------------------


@bp.route("/<int:member_id>/documents/presign", methods=["POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def presign_document(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    payload = request.get_json(silent=True) or {}
    try:
        result = DocumentService.presign(
            member=member,
            kind=payload.get("kind", ""),
            content_type=payload.get("content_type", ""),
            size_bytes=payload.get("size_bytes", 0),
        )
    except DocumentError as exc:
        return jsonify(
            {
                "error": {"code": exc.code, "message": str(exc)},
            }
        ), 400

    return jsonify(result), 200


@bp.route("/<int:member_id>/documents/complete", methods=["POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def complete_document(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    payload = request.get_json(silent=True) or {}
    try:
        doc = DocumentService.complete(
            member=member,
            key=payload.get("key", ""),
            checksum_sha256=payload.get("checksum_sha256", ""),
            actor_id=current_user.id,
        )
    except DocumentError as exc:
        return jsonify(
            {
                "error": {"code": exc.code, "message": str(exc)},
            }
        ), 400

    return jsonify(
        {
            "id": doc.id,
            "kind": doc.kind,
            "size_bytes": doc.size_bytes,
            "mime_type": doc.mime_type,
            "uploaded_at": doc.uploaded_at.isoformat(),
        }
    ), 201


@bp.route(
    "/<int:member_id>/documents/<int:doc_id>",
    methods=["GET"],
)
@login_required
@require_permission(MEMBERS_READ)
def download_document(member_id: int, doc_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    doc = DocumentService.get(doc_id)
    if doc is None or doc.member_id != member.id:
        abort(404)
    if doc.deleted_at is not None:
        abort(404)

    try:
        url = DocumentService.presign_download(doc)
    except DocumentError:
        abort(500)

    return redirect(url)


@bp.route(
    "/<int:member_id>/documents/<int:doc_id>/delete",
    methods=["POST"],
)
@login_required
@require_permission(MEMBERS_WRITE)
def delete_document(member_id: int, doc_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    doc = DocumentService.get(doc_id)
    if doc is None or doc.member_id != member.id:
        abort(404)

    DocumentService.delete(doc)
    flash("Document removed.", "success")
    return redirect(url_for("members.detail_member", member_id=member.id))


# ---------------------------------------------------------------------------
# Search (Phase 2 Part 7)
# ---------------------------------------------------------------------------


@bp.route("/search", methods=["GET"])
@login_required
@require_permission(MEMBERS_READ)
def search_members_json():
    """Return search results as JSON.

    Used by the list page's autocomplete (Phase 8 and later) and
    available as a small read-only surface for integrations.
    """
    q = (request.args.get("q") or "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = max(
            1,
            min(50, int(request.args.get("per_page", 10))),
        )
    except (TypeError, ValueError):
        page, per_page = 1, 10

    rows, total, field = SearchService.search(
        q=q,
        page=page,
        per_page=per_page,
    )

    return jsonify(
        {
            "q": q,
            "field": field,
            "total": total,
            "page": page,
            "per_page": per_page,
            "items": [
                {
                    "id": m.id,
                    "member_no": m.member_no,
                    "name": m.full_name,
                    "status": m.status,
                }
                for m in rows
            ],
        }
    ), 200


# ---------------------------------------------------------------------------
# Bulk import (Phase 2 Part 8)
# ---------------------------------------------------------------------------


@bp.route("/import", methods=["GET"])
@login_required
@require_permission(MEMBERS_IMPORT)
def import_members():
    form = ImportUploadForm()
    return render_template("members/import.html", form=form)


@bp.route("/import", methods=["POST"])
@login_required
@require_permission(MEMBERS_IMPORT)
def import_members_upload():
    form = ImportUploadForm()
    if not form.validate_on_submit():
        flash("Choose an .xlsx file and try again.", "danger")
        return render_template("members/import.html", form=form), 400

    try:
        summary = ImportService.stage(
            tenant_id=_current_tenant_id(),
            file_stream=form.file.data.stream,
            filename=form.file.data.filename or "",
        )
    except ImportError_ as exc:
        flash(f"Could not read the file: {exc.code}.", "danger")
        return render_template("members/import.html", form=form), 400

    return redirect(
        url_for(
            "members.import_members_preview",
            token=summary["token"],
        )
    )


@bp.route("/import/<token>", methods=["GET"])
@login_required
@require_permission(MEMBERS_IMPORT)
def import_members_preview(token: str):
    try:
        preview = ImportService.preview(
            tenant_id=_current_tenant_id(),
            token=token,
        )
    except ImportError_ as exc:
        flash(f"Import unavailable: {exc.code}.", "danger")
        return redirect(url_for("members.import_members"))

    return render_template(
        "members/import_preview.html",
        preview=preview,
        token=token,
    )


@bp.route("/import/<token>/commit", methods=["POST"])
@login_required
@require_permission(MEMBERS_IMPORT)
def import_members_commit(token: str):
    try:
        result = ImportService.commit(
            tenant_id=_current_tenant_id(),
            token=token,
            actor_id=current_user.id,
        )
    except ImportError_ as exc:
        flash(f"Import failed: {exc.code}.", "danger")
        return redirect(url_for("members.import_members"))

    flash(
        f"Imported {result['imported']} members in "
        f"{result['elapsed_seconds']}s "
        f"({result['skipped']} skipped).",
        "success",
    )
    return redirect(url_for("members.list_members"))


# ---------------------------------------------------------------------------
# Statement and card (Phase 2 Part 9)
# ---------------------------------------------------------------------------


@bp.route("/<int:member_id>/statement", methods=["GET"])
@login_required
@require_permission(MEMBERS_READ)
def member_statement(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    can_read_pii = _user_has_permission(MEMBERS_PII_READ)
    ctx = StatementService.statement_context(
        member,
        reveal_pii=can_read_pii,
    )
    return render_template("members/statement.html", **ctx)


@bp.route("/<int:member_id>/card", methods=["GET"])
@login_required
@require_permission(MEMBERS_READ)
def member_card(member_id: int):
    member = MemberService.get(member_id)
    if member is None:
        abort(404)

    ctx = StatementService.card_context(member)
    return render_template("members/card.html", **ctx)


@bp.route(
    "/<int:member_id>/documents/<int:doc_id>/content",
    methods=["GET"],
)
@login_required
@require_permission(MEMBERS_READ)
def document_content(member_id: int, doc_id: int):
    """Return the document bytes inline.

    Used by the card template to embed the member's photo. Not a
    substitute for ``download_document``: this route is for
    same-origin <img> tags, not for user-facing downloads. The
    permission check is the same.
    """
    member = MemberService.get(member_id)
    if member is None:
        abort(404)
    doc = DocumentService.get(doc_id)
    if doc is None or doc.member_id != member.id:
        abort(404)
    if doc.deleted_at is not None:
        abort(404)

    store = get_store()
    try:
        data, content_type = store.read_bytes(doc.s3_key)
    except ObjectNotFound:
        abort(404)

    return Response(
        data,
        mimetype=content_type or doc.mime_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "Content-Disposition": "inline",
        },
    )


# ---------------------------------------------------------------------------
# DSR routes (ADR-0051, Phase 9.2a)
# ---------------------------------------------------------------------------


@bp.route("/<int:member_id>/dsr/erase/confirm", methods=["GET"])
@login_required
@require_permission(MEMBERS_PII_ERASE)
def dsr_erase_confirm(member_id):
    """Render the erasure confirmation page (typed-string confirm)."""
    from app.extensions import db
    from app.tenants.members.models import Member

    member = db.session.get(Member, member_id)
    if member is None:
        abort(404)
    return render_template("members/dsr_confirm.html", member=member)


@bp.route("/<int:member_id>/dsr/erase", methods=["POST"])
@login_required
@require_permission(MEMBERS_PII_ERASE)
def dsr_erase_execute(member_id):
    """Execute erasure (ADR-0051 D4-D11, ADR-0058 D4 two-step).

    Step 1 (POST with confirm but no approver): re-render confirm page
    with approver credentials fieldset visible. Nothing is erased.
    Step 2 (POST with confirm + approver): validate distinct approver
    holding ``members.pii.erase``, then call DsrService.erase with
    ``approver_id`` set.
    """
    from app.core.security.maker_checker import (
        ApproverError,
        validate_approver,
    )
    from app.extensions import db
    from app.tenants.members.models import Member
    from app.tenants.members.services.dsr_service import (
        DsrError,
        DsrService,
    )

    confirm = (request.form.get("confirm") or "").strip()
    reason = (request.form.get("reason") or "").strip()
    approver_username = (request.form.get("approver_username") or "").strip()
    approver_password = request.form.get("approver_password") or ""

    if confirm != "ERASE":
        flash("Type ERASE to confirm erasure.", "error")
        return redirect(url_for("members.dsr_erase_confirm", member_id=member_id))

    if not reason:
        flash("A written reason is required.", "error")
        return redirect(url_for("members.dsr_erase_confirm", member_id=member_id))

    member = db.session.get(Member, member_id)
    if member is None:
        abort(404)

    # Step 1: no approver yet -> re-render with approver fieldset.
    if not approver_username:
        return render_template(
            "members/dsr_confirm.html",
            member=member,
            reason=reason,
            approval_required=True,
        )

    # Step 2: validate distinct approver (ADR-0058 D4).
    try:
        approver_id = validate_approver(
            tenant_id=member.tenant_id,
            originator_user_id=current_user.id,
            required_permission=MEMBERS_PII_ERASE,
            approver_username=approver_username,
            approver_password=approver_password,
        )
    except ApproverError as exc:
        _msgs = {
            "approval_required": ("Approver credentials are required for erasure."),
            "approval_invalid_credentials": ("Approver credentials are incorrect."),
            "self_approval_refused": (
                "The approver cannot be the same person as the " "erasure initiator."
            ),
            "approver_lacks_permission": (
                "The approver does not have permission to erase " "member PII."
            ),
        }
        flash(_msgs.get(exc.code, f"Approval failed: {exc.code}."), "error")
        return render_template(
            "members/dsr_confirm.html",
            member=member,
            reason=reason,
            approval_required=True,
        )

    from app.core.security.audit import emit_audit_event

    emit_audit_event(
        action="sod.critical_path_approved",
        entity="member_dsr_requests",
        entity_id=None,
        old_value=None,
        new_value={
            "operation": "dsr.erase",
            "member_id": member_id,
            "initiated_by": current_user.id,
            "approved_by": approver_id,
        },
        tenant_id=member.tenant_id,
        actor_user_id=approver_id,
    )

    try:
        DsrService.erase(
            member_id=member_id,
            actor_user_id=current_user.id,
            reason=reason,
            approver_id=approver_id,
        )
    except DsrError as exc:
        flash(f"Erasure failed: {exc.code}", "error")
        return redirect(url_for("members.dsr_erase_confirm", member_id=member_id))
    flash("Member PII erased and sealed in escrow.", "success")
    return redirect(url_for("members.detail_member", member_id=member_id))


@bp.route("/<int:member_id>/dsr/export", methods=["GET", "POST"])
@login_required
@require_permission(MEMBERS_PII_EXPORT)
def dsr_export(member_id):
    """Export member data as JSON (ADR-0051 D3, ADR-0058 D4).

    GET: render the confirm page with approver credentials form.
    POST: validate distinct approver holding ``members.pii.export``,
    then call DsrService.export with ``approver_id`` set and return
    the JSON payload.

    POST without approver fields returns 400 ``approval_required``
    (JSON), preserving the original HTTP-response-only contract for
    API clients that have been updated to supply approver credentials
    directly.
    """
    from app.core.security.maker_checker import (
        ApproverError,
        validate_approver,
    )
    from app.extensions import db
    from app.tenants.members.models import Member
    from app.tenants.members.services.dsr_service import (
        DsrError,
        DsrService,
    )

    member = db.session.get(Member, member_id)
    if member is None:
        abort(404)

    if request.method == "GET":
        return render_template(
            "members/dsr_export_confirm.html",
            member=member,
        )

    # POST: validate approver (ADR-0058 D4).
    approver_username = (request.form.get("approver_username") or "").strip()
    approver_password = request.form.get("approver_password") or ""

    try:
        approver_id = validate_approver(
            tenant_id=member.tenant_id,
            originator_user_id=current_user.id,
            required_permission=MEMBERS_PII_EXPORT,
            approver_username=approver_username or None,
            approver_password=approver_password or None,
        )
    except ApproverError as exc:
        return jsonify(
            {
                "error": exc.code,
                "message": "Approval failed.",
            }
        ), 400

    from app.core.security.audit import emit_audit_event

    emit_audit_event(
        action="sod.critical_path_approved",
        entity="member_dsr_requests",
        entity_id=None,
        old_value=None,
        new_value={
            "operation": "dsr.export",
            "member_id": member_id,
            "initiated_by": current_user.id,
            "approved_by": approver_id,
        },
        tenant_id=member.tenant_id,
        actor_user_id=approver_id,
    )

    try:
        payload = DsrService.export(
            member_id=member_id,
            actor_user_id=current_user.id,
            approver_id=approver_id,
        )
    except DsrError as exc:
        return jsonify({"error": exc.code, "message": str(exc)}), 400
    return jsonify(payload)


@bp.route("/<int:member_id>/dsr/escrow/read", methods=["POST"])
@login_required
@require_permission(MEMBERS_PII_ESCROW_READ)
def dsr_escrow_read(member_id):
    """Read sealed PII for an erased member (ADR-0051 D6).

    Requires a written reason (access_log audit). Returns the decrypted
    PII blob as JSON. Rarely-called path -- a dedicated console is
    deferred per ADR Alternative I; the route gated by the escrow
    permission is the v1 mechanism.
    """
    from app.extensions import db
    from app.tenants.members.models import MemberPiiEscrow
    from app.tenants.members.services.dsr_service import DsrError, DsrService

    escrow = db.session.query(MemberPiiEscrow).filter_by(original_member_id=member_id).first()
    if escrow is None:
        return jsonify({"error": "escrow_not_found"}), 404

    reason = (request.form.get("reason") or "").strip()
    try:
        payload = DsrService.read_escrow(
            escrow_id=escrow.id,
            actor_user_id=current_user.id,
            reason=reason,
        )
    except DsrError as exc:
        return jsonify({"error": exc.code, "message": str(exc)}), 400
    return jsonify(payload)
