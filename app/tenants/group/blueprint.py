"""Group Edition blueprint — mounted at /group/.

Route registration happens in routes.py via `@bp.route(...)`.
`template_folder="templates"` is relative to the blueprint's root_path,
so `render_template("group/cycles/list.html")` resolves to
`app/tenants/group/templates/group/cycles/list.html`.
"""

from flask import Blueprint

bp = Blueprint(
    "group",
    __name__,
    url_prefix="/group",
    template_folder="templates",
)


from . import routes  # noqa: E402, F401
