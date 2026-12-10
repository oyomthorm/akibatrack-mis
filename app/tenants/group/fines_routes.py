"""Fine routes — part of the group blueprint."""

from flask import abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from ...extensions import db
from ..members.models import Member
from ._helpers import tid
from .blueprint import bp
from .classification import GroupError
from .forms import FineCatalogForm, FineWaiveForm
from .models import GroupFineApplied, GroupFineCatalog
from .permissions import (
    GROUP_FINE_MANAGE,
    GROUP_FINE_WAIVE,
    GROUP_READ,
    require_permission,
)
from .services.fine_service import FineService


@bp.route("/fines/")
@login_required
@require_permission(GROUP_READ)
def fines_applied_list():
    rows = FineService.list_applied()
    member_ids = {r.member_id for r in rows}
    members = (
        {m.id: m for m in Member.query.filter(Member.id.in_(member_ids)).all()}
        if member_ids
        else {}
    )
    catalog_by_id = {c.id: c for c in FineService.list_catalog(active_only=False)}
    waive_form = FineWaiveForm()
    return render_template(
        "group/fines/list.html",
        rows=rows,
        members=members,
        catalog_by_id=catalog_by_id,
        waive_form=waive_form,
    )


@bp.route("/fines/catalog")
@login_required
@require_permission(GROUP_READ)
def fines_catalog():
    rows = FineService.list_catalog(active_only=False)
    return render_template("group/fines/catalog.html", rows=rows)


@bp.route("/fines/catalog/new", methods=["GET", "POST"])
@login_required
@require_permission(GROUP_FINE_MANAGE)
def fines_catalog_new():
    form = FineCatalogForm()
    if form.validate_on_submit():
        try:
            FineService.create_catalog(
                code=form.code.data,
                name=form.name.data,
                amount=form.amount.data,
                reason_type=form.reason_type.data,
            )
            db.session.commit()
            flash("Fine catalog entry created.", "success")
            return redirect(url_for("group.fines_catalog"))
        except GroupError as e:
            db.session.rollback()
            flash(str(e), "danger")
    return render_template("group/fines/catalog_new.html", form=form)


@bp.route("/fines/catalog/<int:cat_id>/deactivate", methods=["POST"])
@login_required
@require_permission(GROUP_FINE_MANAGE)
def fines_catalog_deactivate(cat_id):
    row = GroupFineCatalog.query.filter_by(tenant_id=tid(), id=cat_id).first()
    if row is None:
        abort(404)
    FineService.deactivate_catalog(row)
    db.session.commit()
    flash("Catalog entry deactivated.", "success")
    return redirect(url_for("group.fines_catalog"))


@bp.route("/fines/<int:fine_id>/waive", methods=["POST"])
@login_required
@require_permission(GROUP_FINE_WAIVE)
def fines_waive(fine_id):
    row = GroupFineApplied.query.filter_by(tenant_id=tid(), id=fine_id).first()
    if row is None:
        abort(404)
    form = FineWaiveForm()
    try:
        FineService.waive(
            row,
            user=current_user,
            reason=(form.reason.data or "").strip(),
        )
        db.session.commit()
        flash("Fine waived.", "success")
    except GroupError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("group.fines_applied_list"))
