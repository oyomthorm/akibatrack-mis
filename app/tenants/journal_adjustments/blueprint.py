"""Journal-adjustments blueprint — url_prefix="/accounting/journal-adjustments".

The URL prefix keeps the endpoints under the accounting family
(`/accounting/trial-balance`, `/accounting/journal-adjustments`) —
that's a URL decision, not a code-structure decision. The Python
package lives at `app.tenants.journal_adjustments`, sibling to
`app.tenants.accounting`.

`template_folder="templates"` resolves relative to the blueprint's
root_path, so `render_template("journal_adjustments/index.html")`
finds `app/tenants/journal_adjustments/templates/journal_adjustments/index.html`.
"""

from flask import Blueprint

bp = Blueprint(
    "journal_adjustments",
    __name__,
    url_prefix="/accounting/journal-adjustments",
    template_folder="templates",
)
