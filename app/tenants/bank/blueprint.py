"""Bank blueprint — `name="bank"`, `url_prefix="/bank"`.

Kept in its own module rather than in `__init__.py` so `routes.py`
can import `bp` without triggering `__init__.py` (which imports
`routes`, which imports `bp` — the reordering that lives in
`__init__.py` is what breaks the cycle, but the parallel to the
reports module's `blueprint.py` makes the intent explicit).

`template_folder="templates"` is relative to the blueprint's
`root_path`, which is `app/tenants/bank/` — so `render_template
("bank/index.html")` resolves to
`app/tenants/bank/templates/bank/index.html`.
"""

from flask import Blueprint

bp = Blueprint(
    "bank",
    __name__,
    url_prefix="/bank",
    template_folder="templates",
)
