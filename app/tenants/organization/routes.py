"""
Organization routes — branches CRUD.

    GET  /organization/branches/               — list
    GET  /organization/branches/new            — create form
    POST /organization/branches/new            — create
    GET  /organization/branches/<id>           — detail
    GET  /organization/branches/<id>/edit      — edit form
    POST /organization/branches/<id>/edit      — update
    POST /organization/branches/<id>/activate  — toggle on
    POST /organization/branches/<id>/deactivate — toggle off
    GET  /organization/branches/<id>/delete    — delete confirm
    POST /organization/branches/<id>/delete    — delete

All routes require `branches.read`; write routes additionally require
`branches.write`.
"""

from flask import flash, redirect, render_template, url_for
from flask_login import login_required

from ...core.security.rbac import require_permission
from .blueprint import bp
from .forms import BranchForm, DeleteBranchForm
from .permissions import BRANCHES_READ, BRANCHES_WRITE
from .services.branch_service import BranchError, BranchService

# ===========================================================================
# List
# ===========================================================================


@bp.route("/branches/")
@login_required
@require_permission(BRANCHES_READ)
def list_branches():
    branches = BranchService.list_all()
    # Decorate each branch with its user count for the list view.
    rows = [{"branch": b, "user_count": BranchService.user_count(b.id)} for b in branches]
    return render_template(
        "organization/list.html",
        rows=rows,
        active_count=BranchService.active_count(),
    )


# ===========================================================================
# Detail
# ===========================================================================


@bp.route("/branches/<int:branch_id>")
@login_required
@require_permission(BRANCHES_READ)
def detail(branch_id: int):
    branch = BranchService.get(branch_id)
    if branch is None:
        return render_template("errors/404.html"), 404

    return render_template(
        "organization/detail.html",
        branch=branch,
        user_count=BranchService.user_count(branch.id),
    )


# ===========================================================================
# Create
# ===========================================================================


@bp.route("/branches/new", methods=["GET", "POST"])
@login_required
@require_permission(BRANCHES_WRITE)
def create():
    form = BranchForm()
    if form.validate_on_submit():
        try:
            branch = BranchService.create(
                code=form.code.data,
                name=form.name.data,
                address=form.address.data,
                phone=form.phone.data,
                active=form.active.data,
            )
        except BranchError as e:
            flash(e.message, "danger")
        else:
            flash(f"Branch {branch.code} created.", "success")
            return redirect(url_for("organization.detail", branch_id=branch.id))

    return render_template(
        "organization/form.html",
        form=form,
        mode="create",
        branch=None,
    )


# ===========================================================================
# Edit
# ===========================================================================


@bp.route("/branches/<int:branch_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission(BRANCHES_WRITE)
def edit(branch_id: int):
    branch = BranchService.get(branch_id)
    if branch is None:
        return render_template("errors/404.html"), 404

    form = BranchForm(obj=branch)
    if form.validate_on_submit():
        try:
            BranchService.update(
                branch,
                code=form.code.data,
                name=form.name.data,
                address=form.address.data,
                phone=form.phone.data,
                active=form.active.data,
            )
        except BranchError as e:
            flash(e.message, "danger")
        else:
            flash("Branch updated.", "success")
            return redirect(url_for("organization.detail", branch_id=branch.id))

    return render_template(
        "organization/form.html",
        form=form,
        mode="edit",
        branch=branch,
    )


# ===========================================================================
# Activate / deactivate
# ===========================================================================


@bp.route("/branches/<int:branch_id>/activate", methods=["POST"])
@login_required
@require_permission(BRANCHES_WRITE)
def activate(branch_id: int):
    branch = BranchService.get(branch_id)
    if branch is None:
        return render_template("errors/404.html"), 404

    try:
        BranchService.set_active(branch, True)
        flash(f"Branch {branch.code} activated.", "success")
    except BranchError as e:
        flash(e.message, "danger")

    return redirect(url_for("organization.detail", branch_id=branch.id))


@bp.route("/branches/<int:branch_id>/deactivate", methods=["POST"])
@login_required
@require_permission(BRANCHES_WRITE)
def deactivate(branch_id: int):
    branch = BranchService.get(branch_id)
    if branch is None:
        return render_template("errors/404.html"), 404

    try:
        BranchService.set_active(branch, False)
        flash(f"Branch {branch.code} deactivated.", "info")
    except BranchError as e:
        flash(e.message, "danger")

    return redirect(url_for("organization.detail", branch_id=branch.id))


# ===========================================================================
# Delete
# ===========================================================================


@bp.route("/branches/<int:branch_id>/delete", methods=["GET", "POST"])
@login_required
@require_permission(BRANCHES_WRITE)
def delete(branch_id: int):
    branch = BranchService.get(branch_id)
    if branch is None:
        return render_template("errors/404.html"), 404

    form = DeleteBranchForm()
    user_count = BranchService.user_count(branch.id)

    if form.validate_on_submit():
        try:
            code = branch.code
            BranchService.delete(branch)
        except BranchError as e:
            flash(e.message, "danger")
            return redirect(url_for("organization.detail", branch_id=branch_id))
        else:
            flash(f"Branch {code} deleted.", "success")
            return redirect(url_for("organization.list_branches"))

    return render_template(
        "organization/delete.html",
        branch=branch,
        form=form,
        user_count=user_count,
    )
