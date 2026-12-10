from flask import render_template

from .blueprint import bp


@bp.route("/")
def public():
    return render_template("status/public.html")
