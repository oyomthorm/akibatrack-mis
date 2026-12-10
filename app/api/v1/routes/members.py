"""Member endpoints for /api/v1 (Phase 8.3 commit 6, ADR-0050 section 4.1).

Endpoints (README section Endpoints L427):
    GET   /api/v1/members         list, paginated, PII masked
    POST  /api/v1/members         create, requires Idempotency-Key
    GET   /api/v1/members/<id>    detail, PII masked or revealed
    PATCH /api/v1/members/<id>    update, requires first_name + last_name

Search `q` (name / NIN / phone) is deferred -- not in README's /members
scope (L427). Status filter is supported (MEMBER_STATUSES from models).

PII policy (docs/08_security.md:268-271):
    - Revealed only to tenant_admin, manager, accountant.
    - Masked for everyone else (including auditor -- see note below).
    - The `has_permission` helper treats `*.read` as granting
      `members.pii.read`, which violates docs/08_security.md. The API
      uses an explicit role check to match the security contract, not
      the wildcard expansion. Web UI has the same over-grant
      (routes.py:74-93 _user_has_permission) -- flagged for Phase 7
      cleanup, not fixed here.

PATCH requires first_name AND last_name per MemberService.update's
contract (it is not truly partial). A future PUT/PATCH split would need
a service-layer change.

Branch default: if `branch_id` is omitted on POST, the first active
Branch is used (matches web routes.py:102-108 _default_branch_id).

Tenant scoping: RLS via TenantMixin's do_orm_execute listener (see
app/core/models/base.py:158). No manual tenant filter -- cross-tenant
requests see zero rows and the API returns 404 (deliberate per README
section Response format L259-263).
"""

from datetime import date

from flask import g, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from ....core.security.rbac import ROLES_WITH_PII_READ
from ....tenants.members.models import MEMBER_STATUSES, Member
from ....tenants.members.services.member_service import MemberError, MemberService
from ....tenants.organization.models import Branch
from ..blueprint import bp
from ..errors import api_error
from ..middleware import api_require_permission, idempotent, paginate

#: Roles permitted to see unmasked PII. Alias for ROLES_WITH_PII_READ, which
#: derives from ROLE_PERMISSIONS named grants -- see [107-b] (s100). Do not
#: hardcode; the source of truth is app/core/security/rbac.py. Named roles
#: must match docs/08_security.md:268-271.
_PII_READ_ROLES = ROLES_WITH_PII_READ


def _can_read_pii() -> bool:
    role = getattr(current_user, "role", None)
    return role is not None and role.name in _PII_READ_ROLES


def _to_dict(member: Member, *, reveal_pii: bool = False) -> dict:
    """Serialize a Member. Uses MemberService's existing masked/reveal helpers."""
    nin_fn = MemberService.reveal_nin if reveal_pii else MemberService.masked_nin
    phone_fn = MemberService.reveal_phone if reveal_pii else MemberService.masked_phone
    dob = getattr(member, "date_of_birth", None)
    joined = getattr(member, "joined_at", None)
    return {
        "id": member.id,
        "member_no": member.member_no,
        "first_name": member.first_name,
        "middle_name": member.middle_name,
        "last_name": member.last_name,
        "date_of_birth": dob.isoformat() if isinstance(dob, date) else dob,
        "gender": member.gender,
        "email": member.email,
        "address": member.address,
        "branch_id": member.branch_id,
        "status": member.status,
        "joined_at": joined.isoformat() if hasattr(joined, "isoformat") else joined,
        "nin": nin_fn(member),
        "phone": phone_fn(member),
    }


def _default_branch_id():
    branch = Branch.query.filter(Branch.active.is_(True)).order_by(Branch.id).first()
    return branch.id if branch else None


def _member_error_response(exc: MemberError):
    return api_error(422, code=exc.code, message=str(exc) or exc.code)


# ===========================================================================
# Endpoints
# ===========================================================================


@bp.route("/members", methods=["GET"])
@jwt_required()
@api_require_permission("members.read")
def list_members():
    status = request.args.get("status") or None
    if status and status not in MEMBER_STATUSES:
        return api_error(
            400,
            code="invalid_status",
            message=f"Unknown status {status!r}. Valid: {', '.join(MEMBER_STATUSES)}.",
        )

    q = Member.query.filter(Member.deleted_at.is_(None))
    if status:
        q = q.filter(Member.status == status)
    q = q.order_by(Member.member_no)

    envelope = paginate(q)
    reveal = _can_read_pii()
    envelope["items"] = [_to_dict(m, reveal_pii=reveal) for m in envelope["items"]]
    return jsonify(envelope), 200


@bp.route("/members", methods=["POST"])
@jwt_required()
@api_require_permission("members.write")
@idempotent()
def create_member():
    body = request.get_json(silent=True) or {}

    data = {
        "first_name": body.get("first_name"),
        "middle_name": body.get("middle_name"),
        "last_name": body.get("last_name"),
        "date_of_birth": _parse_iso_date(body.get("date_of_birth")),
        "gender": body.get("gender"),
        "phone": body.get("phone"),
        "email": body.get("email"),
        "address": body.get("address"),
        "nin": body.get("nin"),
    }

    branch_id = body.get("branch_id") or _default_branch_id()
    if branch_id is None:
        return api_error(
            422,
            code="no_branch",
            message="No active branch available for this tenant.",
        )
    data["branch_id"] = int(branch_id)

    try:
        member = MemberService.create(
            tenant_id=int(g.tenant.id),
            actor_id=getattr(current_user, "id", None),
            data=data,
        )
    except MemberError as exc:
        return _member_error_response(exc)

    return jsonify({"item": _to_dict(member, reveal_pii=False)}), 201


@bp.route("/members/<int:member_id>", methods=["GET"])
@jwt_required()
@api_require_permission("members.read")
def get_member(member_id: int):
    member = MemberService.get(member_id)
    if member is None or member.deleted_at is not None:
        return api_error(404, code="not_found", message="Member not found.")
    return jsonify({"item": _to_dict(member, reveal_pii=_can_read_pii())}), 200


@bp.route("/members/<int:member_id>", methods=["PATCH"])
@jwt_required()
@api_require_permission("members.write")
def patch_member(member_id: int):
    member = MemberService.get(member_id)
    if member is None or member.deleted_at is not None:
        return api_error(404, code="not_found", message="Member not found.")

    body = request.get_json(silent=True) or {}

    data = {
        "first_name": body.get("first_name"),
        "middle_name": body.get("middle_name"),
        "last_name": body.get("last_name"),
        "date_of_birth": _parse_iso_date(body.get("date_of_birth")),
        "gender": body.get("gender"),
        "email": body.get("email"),
        "address": body.get("address"),
    }

    try:
        member = MemberService.update(
            member,
            data,
            actor_id=getattr(current_user, "id", None),
        )
    except MemberError as exc:
        return _member_error_response(exc)

    return jsonify({"item": _to_dict(member, reveal_pii=False)}), 200


# ===========================================================================
# Helpers
# ===========================================================================


def _parse_iso_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
