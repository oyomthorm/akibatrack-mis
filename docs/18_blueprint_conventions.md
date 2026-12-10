# Blueprint Conventions

Every module in SACCO MIS is a **Flask blueprint** with a fixed,
self-contained file layout. The rules here prevent the class of
problems we hit during Phase 0 (import cycles, template collisions,
missing `bp` exports, wrong-depth relative imports). Follow them
exactly.

---

## 1. What a blueprint is

A blueprint is a folder under one of:

- `app/platform/` — SaaS operator modules (tenants, plans, billing)
- `app/tenants/` — tenant-scoped business modules
- `app/api/v1/` — REST API resources
- `app/api/webhooks/` — provider callbacks
- `app/health/` — health endpoints

Every blueprint is a **bounded context**. It owns its models, its
templates, its static assets, its tests, and its README. It never
reaches into another blueprint's internals.

---

## 2. Required layout

Every blueprint folder contains exactly these files and folders:

```
<blueprint>/
├── __init__.py                  # exports bp (required)
├── blueprint.py                 # defines bp (required)
├── routes.py                    # HTTP handlers (required)
├── forms.py                     # WTForms (optional)
├── permissions.py               # permission strings (optional)
├── classification.py            # status enums, labels, badges,
│                                # module-local error class (optional
│                                # but used by bank and journal_adjustments
│                                # — see §28)
├── models.py                    # SQLAlchemy models (optional)
├── README.md                    # responsibilities, models, events (required)
├── services/
│   ├── __init__.py              # (required if services/ exists)
│   └── <service>.py             # one file per service
├── templates/<blueprint>/       # Jinja templates (required if the
│                                # blueprint renders HTML). Must be
│                                # passed as template_folder="templates"
│                                # to Blueprint(...) — see §3.
├── static/                      # blueprint-scoped assets (optional)
│   ├── css/
│   └── js/
└── tests/
    ├── __init__.py              # (required)
    └── test_*.py                # (required)
```

The `<blueprint>` name in `templates/<blueprint>/` **matches the
blueprint's `name` string**, not the folder name. For example,
`app/platform/tenants/` has `name="platform_tenants"` and its
templates live in `templates/tenants/`.

---

## 3. The three-file core

The blueprint object, its routes, and the package export are
separated. This is not optional — it prevents import cycles.

### `__init__.py`

```python
from .blueprint import bp

__all__ = ["bp"]
```

Nothing else. No `from . import routes`. No direct blueprint
definition. The `__init__.py` exists solely to re-export `bp` so that
`app/__init__.py` can do:

```python
from .tenants.identity import bp as identity_bp
```

### `blueprint.py`

```python
from flask import Blueprint

bp = Blueprint(
    "identity",                              # blueprint name
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/identity",      # namespaced static
)

# Imported last, after bp is fully defined.
from . import routes  # noqa: E402, F401
```

Two invariants:

1. `bp` is defined **before** `routes` is imported.
2. `static_url_path` is unique across the app, typically
   `/static/<blueprint_name>`.

A third invariant applies whenever the blueprint renders HTML:
**`template_folder="templates"` is required.** `Blueprint("bank",
__name__, url_prefix="/bank")` alone does not make Flask discover
`app/tenants/bank/templates/`. Without `template_folder=`, the
blueprint contributes nothing to Jinja's search path, and
`render_template("bank/index.html")` raises `TemplateNotFound` at
request time — not at import time, and not at startup. A module
whose HTTP tests only follow redirects or assert on DB state will
not catch the omission; a GET-page test per template does.

### `routes.py`

```python
from flask import render_template
from flask_login import login_required

from .blueprint import bp          # NOTE: .blueprint, not .


@bp.route("/")
@login_required
def index():
    return render_template("identity/index.html")
```

The import is always `from .blueprint import bp`. Never
`from . import bp` — that pulls `bp` from `__init__.py`, which is
still being initialised when `routes` is loaded, and produces:

```
ImportError: cannot import name 'bp' from partially initialized module
```

---

## 4. Why this shape

The three-file split exists because of a specific bug we hit in
Phase 0. Consider the naive design where `__init__.py` both defines
`bp` and imports `routes`:

```
__init__.py:
    bp = Blueprint(...)
    from . import routes      # (A)

routes.py:
    from . import bp          # (B)
```

Execution:

1. Python loads `__init__.py`.
2. `bp` is created.
3. Line (A) triggers `routes.py`.
4. `routes.py` runs line (B): `from . import bp`.
5. Python looks for `bp` in the `__init__` module — but the module
   has not finished executing. `bp` exists, but the namespace lookup
   can still fail because Python has not yet *exported* it.
6. `ImportError` — a partial module.

Putting the definition in `blueprint.py` and importing routes at the
bottom of that file breaks the cycle: `bp` is created and exported
before `routes.py` ever runs.

**Rule:** the blueprint object lives in `blueprint.py`. Everything
else imports it from there.

---

## 5. Relative import depth

The number of leading dots equals the number of folders between the
file and `app/`.

| File | Reaching `app.extensions` |
|---|---|
| `app/__init__.py` | `from .extensions import db` |
| `app/health/routes.py` | `from ..extensions import db` |
| `app/tenants/identity/routes.py` | `from ...extensions import db` |
| `app/tenants/identity/models.py` | `from ...extensions import db` |
| `app/tenants/identity/services/auth_service.py` | `from ....extensions import db` |
| `app/platform/tenants/routes.py` | `from ...extensions import db` |
| `app/platform/tenants/services/tenant_service.py` | `from ....extensions import db` |

Too many dots:

```
ImportError: attempted relative import beyond top-level package
```

Too few dots:

```
ModuleNotFoundError: No module named 'extensions'
```

### Quick reference table

| Folder depth below `app/` | Dots |
|---|---|
| 0 (i.e. `app/x.py`) | 1 (`.`) |
| 1 (`app/<pkg>/x.py`) | 2 (`..`) |
| 2 (`app/<pkg>/<sub>/x.py`) | 3 (`...`) |
| 3 (`app/<pkg>/<sub>/<subsub>/x.py`) | 4 (`....`) |

The maximum in this project is four dots, used by `services/` files
under a blueprint.

---

## 6. Services

Business logic lives in `services/`, not in `routes.py`.

### Structure

- One file per service, named `<domain>_service.py`.
- A `services/__init__.py` file that is either empty or re-exports
  the public functions.
- Functions are module-level or static methods on a class. Both
  styles are acceptable; pick one per blueprint and stay consistent.

### Boundaries

A service:

- **May** import from `app.core.*`.
- **May** import its own blueprint's models, forms, and signals.
- **May** call **another blueprint's service** (not its models).
- **Must not** import another blueprint's models directly.
- **Must not** import Flask `request`, `session`, or `g`. Those are
  HTTP concerns; pass what you need as function arguments.

Example:

```python
# Good
from app.tenants.savings.services.savings_service import deposit

def disburse_loan(loan, teller):
    ...
    deposit(loan.member.savings_account, loan.principal, teller)

# Bad — reaches into savings models directly
from app.tenants.savings.models import SavingsAccount
```

---

## 7. Templates

### Location

Templates live **only** inside their blueprint:

```
app/tenants/identity/templates/identity/login.html
app/tenants/savings/templates/savings/deposit.html
app/platform/tenants/templates/tenants/list.html
```

The path inside the blueprint is `templates/<blueprint_name>/...`.
When Flask resolves `render_template("identity/login.html")`, Jinja
searches every blueprint's `templates/` folder and finds the file at
`app/tenants/identity/templates/identity/login.html`.

The blueprint name appears twice in the path — once as the
`template_folder="templates"` root (relative to the blueprint's
`root_path`, which is the blueprint's package directory) and once as
the subdirectory inside it. `render_template("bank/index.html")`
resolves to `app/tenants/bank/templates/bank/index.html`, not
`app/tenants/bank/templates/index.html`. A blueprint added without
the extra `<blueprint_name>/` subdirectory is invisible to Jinja
even with `template_folder=` set.

### Shared templates

Layouts and cross-cutting partials live in `app/core/templates/`:

```
app/core/templates/layouts/base.html
app/core/templates/layouts/auth_layout.html
app/core/templates/components/flash.html
app/core/templates/errors/500.html
app/core/templates/emails/base.html
```

`app/__init__.py` registers `app/core/templates` on the Jinja loader
so these are available from every blueprint.

### Collision prevention

Because every template is namespaced by blueprint name, collisions
are impossible. Two blueprints can both have `list.html` without
conflict:

```
identity/templates/identity/list.html
members/templates/members/list.html
```

### HTMX fragments (Phase 1+)

Fragment templates live alongside full pages and start with an
underscore:

```
templates/members/list.html      # full page
templates/members/_list.html     # fragment for HTMX partial swap
```

Fragment templates extend a minimal layout (`layouts/fragment.html`),
not `layouts/base.html`.

---

## 8. Static assets

Static files are namespaced per blueprint:

```
app/tenants/savings/static/css/savings.css
app/tenants/savings/static/js/teller.js
```

Referenced with `url_for`:

```html
<link rel="stylesheet" href="{{ url_for('savings.static', filename='css/savings.css') }}">
```

Global static assets (Bootstrap, fonts, logos) live in `app/static/`
and are referenced with the endpoint-less `static`:

```html
<link rel="stylesheet" href="{{ url_for('static', filename='css/app.css') }}">
```

**Do not** create `app/templates/` or `app/static/` sub-folders per
module. If an asset is cross-cutting, it belongs at the app level.

---

## 9. Models

### Inherit the mixins

Every tenant-scoped model:

```python
from ...extensions import db
from ...core.models.base import TimestampMixin, SoftDeleteMixin, TenantMixin


class Member(db.Model, TimestampMixin, SoftDeleteMixin, TenantMixin):
    __tablename__ = "members"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "member_no",
                            name="ux_member_no_tenant"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    member_no = db.Column(db.String(30), nullable=False, index=True)
    # ...
```

- `TenantMixin` gives the table a `tenant_id` column and wires the
  automatic filter/stamp events. **Every tenant-scoped table must
  have it.**
- `TimestampMixin` gives `created_at` / `updated_at`.
- `SoftDeleteMixin` gives `deleted_at` / `deleted_by` for masters.

### System catalogues

Tables that are **not** tenant-scoped (e.g. `roles`, `plans`,
`tenants` itself) do not inherit `TenantMixin`. Each one needs an ADR
explaining why.

### Naming

- Table names: plural, snake_case (`members`, `loan_repayments`).
- Column names: snake_case.
- Foreign keys: `<singular>_id` (`member_id`, `branch_id`).
- Encrypted fields: `<name>_enc` (BYTEA) paired with `<name>_hash`
  (CHAR(64) blind index).

### Tenant-scoped uniqueness

When a column must be unique per tenant, use a composite unique
constraint:

```python
db.UniqueConstraint("tenant_id", "member_no", name="ux_member_no_tenant")
```

Never a global unique constraint on a tenant-scoped column — two
different tenants may legitimately use the same member number in
their own sequence.

---

## 10. Migrations

Every schema change needs a migration. See `CONTRIBUTING.md` §4.6 for
the full rules. Summary:

- One migration per logical change.
- Every new tenant-scoped table must have RLS enabled in its
  migration.
- System catalogues (like `roles`) must **not** have RLS, and must
  have an ADR explaining the exception.
- Every migration must be reversible.
- Test `flask db downgrade <previous_revision>` before committing (explicit revision; `-1` is broken in current Flask-Migrate).

---

## 11. Permissions

Each blueprint declares its permission strings in `permissions.py`:

```python
# app/tenants/members/permissions.py
MEMBERS_READ = "members.read"
MEMBERS_WRITE = "members.write"
MEMBERS_EXPORT = "members.export"
```

Routes decorate with `@require_permission(MEMBERS_WRITE)`:

```python
from ...core.security.rbac import require_permission
from .permissions import MEMBERS_WRITE


@bp.route("/new", methods=["GET", "POST"])
@login_required
@require_permission(MEMBERS_WRITE)
def create():
    ...
```

The permission strings are mapped to roles centrally in
`app/core/security/rbac.py`. Blueprints never hard-code role names.

Two enforcement styles exist. Both call into the same RBAC layer:

1. **Decorator** — `@require_permission(MEMBERS_WRITE)` on the
   route. Suits routes with a single permission requirement.
2. **Inline in `before_request`** — the module-wide gate pattern
   used by `bank/` and `journal_adjustments/`:

       @bp.before_request
       def _require_bank_reconcile():
           user = _resolve_current_user()
           if user is None or not has_permission(user, BANK_RECONCILE):
               abort(403)

   Suits modules where every route shares a base permission. The
   `has_permission` signature is `has_permission(user, permission)`
   — subject first, permission second. Passing `has_permission(
   "bank.reconcile")` raises `TypeError: missing 1 required
   positional argument: 'permission'` at request time, not at
   import time. See §29.

The per-route overrides above the base gate (`JOURNAL_APPROVE`
gating `submit`/`approve`, `JOURNAL_PREPARE` gating `new`) stay
inline in the handler — the `before_request` hook establishes a
floor, not a ceiling.

---

## 12. Signals

Events are declared in `app/signals.py`. A blueprint publishes an
event after a significant operation:

```python
from ...signals import savings_deposited

# inside savings_service.deposit():
savings_deposited.send(txn=txn, account=account)
```

Subscribers live in the receiving blueprint:

```python
# app/tenants/notifications/subscribers.py
from ...signals import savings_deposited


@savings_deposited.connect
def on_savings_deposited(sender, txn, account, **kwargs):
    sms_service.send_receipt(account.member.phone, txn.amount)
```

Rules:

- A publisher does not know who consumes the event.
- A subscriber never imports the publisher's models — it uses the
  event payload.
- If you need to add a signal, add it in `app/signals.py` with a
  clear name in the domain language (`loan.disbursed`, not
  `loan_service_post_update`).

---

## 13. Tests

Every blueprint has a `tests/` folder with at least one test file.
Test files mirror the module they cover:

```
loans/services/loan_service.py      →  loans/tests/test_loan_service.py
loans/routes.py                     →  loans/tests/test_routes.py
loans/models.py                     →  loans/tests/test_models.py
```

Shared fixtures live in `app/conftest.py` and are re-exported by
`tests/conftest.py`. Do not duplicate them per blueprint.

When testing a route that uses the current tenant, use the
`tenant_client` fixture or set the tenant context manually:

```python
from app.core.tenancy.context import set_tenant, clear_tenant

def test_deposit(app, tenant):
    with app.app_context():
        set_tenant(tenant)
        try:
            ...
        finally:
            clear_tenant()
```

---

## 14. README

Every blueprint has a `README.md` that answers, in under a page:

1. **What this module does.**
2. **Its models** (table names, one-line purpose each).
3. **Its services** (file names, one-line purpose each).
4. **Its routes** (URL prefix, list of endpoints).
5. **Events it publishes** and **events it subscribes to**.
6. **Permissions it declares.**
7. **Anything non-obvious** a reviewer should know.

Example template:

```markdown
# Tenants — Members

Manage member registration, KYC, and lifecycle.

## Models
- `Member` — the primary member record
- `NextOfKin`, `Beneficiary` — related people
- `MemberDocument` — uploaded IDs and photos

## Services
- `member_service` — create, update, search
- `kyc_service` — NIN validation, document verification
- `member_number_service` — per-tenant auto numbering

## Routes (prefix `/members`)
- `GET  /` — list members
- `GET/POST /new` — create
- `GET  /<id>` — detail
- `POST /<id>/edit` — update

## Events
- Publishes: `member.created`, `member.updated`
- Subscribes: (none)

## Permissions
- `members.read`, `members.write`, `members.export`
```

---

## 15. Registering the blueprint

In `app/__init__.py`, `_register_blueprints(app)` adds the blueprint
with its URL prefix:

```python
from .tenants.members import bp as members_bp
app.register_blueprint(members_bp, url_prefix="/members")
```

URL prefix conventions:

| Module | Prefix | Package path |
|---|---|---|
| `platform/tenants` | `/platform/tenants` | `app/platform/tenants/` |
| `tenants/identity` | `/auth` | `app/tenants/identity/` |
| `tenants/dashboard` | `/` | `app/tenants/dashboard/` |
| `tenants/members` | `/members` | `app/tenants/members/` |
| `tenants/savings` | `/savings` | `app/tenants/savings/` |
| `tenants/loans` | `/loans` | `app/tenants/loans/` |
| `tenants/accounting` | `/accounting` | `app/tenants/accounting/` |
| `tenants/reports` | `/reports` | `app/tenants/reports/` |
| `tenants/bank` | `/bank` | `app/tenants/bank/` |
| `tenants/journal_adjustments` | `/accounting/journal-adjustments` | `app/tenants/journal_adjustments/` |
| `tenants/group` | `/group` | `app/tenants/group/` |
| `api/v1` | `/api/v1` | `app/api/v1/` |
| `health` | `/health` | `app/health/` |

Note that `journal_adjustments` has an **accounting-shaped URL**
(`/accounting/journal-adjustments`) but lives at
`app/tenants/journal_adjustments/` — sibling of `bank/`,
`reports/`, `savings/`, `shares/`, `loans/`, not a sub-package of
`accounting/`. The URL is a URL-family choice; the package path is
a code-structure choice. The structural test: if `reports/` isn't
nested under `accounting/`, neither is `journal_adjustments/`. See
§27.

---

## 16. Anti-patterns — do not do these

| Anti-pattern | Why it's wrong |
|---|---|
| `from . import bp` in `routes.py` | Circular import |
| Defining `bp` in `__init__.py` | Same, plus unclear ownership |
| `from . import routes` at the top of `blueprint.py` | `bp` not yet defined |
| `Blueprint(...)` without `template_folder="templates"` | Templates silently unrenderable; `TemplateNotFound` at request time |
| `@bp.route("/")` without `strict_slashes=False` when `url_prefix` is set | No-slash URL returns 308, breaking tests that don't follow redirects |
| Templates in `app/templates/<module>/` | Breaks module ownership |
| Static files without `static_url_path` | Collides with other blueprints |
| `import app.other_module.models` | Violates blueprint isolation |
| Logic in `routes.py` | Untestable; belongs in services |
| `tenant_id` on a model without `TenantMixin` | Bypasses RLS and app filter |
| Unique constraint without `tenant_id` | Breaks across tenants |
| Binding `SET LOCAL` parameter | Postgres rejects (ADR-0012) |
| Two `def test_name` in one test file | Python binds the last, silently discarding the first — a "fixed" test that still fails |
| `has_permission("module.action")` | Signature is `has_permission(user, permission)` — subject first |
| Committing `.env` | Secrets leak |
| Logging PII | Compliance violation |

---

## 17. Worked example — a new blueprint in 15 minutes

Suppose you're adding a `members` module in Phase 2.

```powershell
New-Item -ItemType Directory -Force -Path app\tenants\members
New-Item -ItemType Directory -Force -Path app\tenants\members\services
New-Item -ItemType Directory -Force -Path app\tenants\members\templates\members
New-Item -ItemType Directory -Force -Path app\tenants\members\tests
```

Create `app\tenants\members\__init__.py`:

```python
from .blueprint import bp

__all__ = ["bp"]
```

Create `app\tenants\members\blueprint.py`:

```python
from flask import Blueprint

bp = Blueprint(
    "members",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/members",
)

from . import routes  # noqa: E402, F401
```

Create `app\tenants\members\routes.py`:

```python
from flask import render_template
from flask_login import login_required

from .blueprint import bp


@bp.route("/")
@login_required
def index():
    return render_template("members/list.html")
```

Create `app\tenants\members\templates\members\list.html`:

```html
{% extends "layouts/base.html" %}
{% block title %}Members{% endblock %}
{% block content %}
<h3>Members</h3>
{% endblock %}
```

Create `app\tenants\members\tests\__init__.py` (empty) and
`app\tenants\members\tests\test_routes.py`:

```python
def test_members_index(tenant_client):
    r = tenant_client.get("/members/")
    assert r.status_code in (200, 302)
```

Create `app\tenants\members\README.md` (see §14 template).

Register in `app/__init__.py`:

```python
from .tenants.members import bp as members_bp
app.register_blueprint(members_bp, url_prefix="/members")
```

Verify:

```powershell
python -c "from app import create_app; create_app('dev'); print('OK')"
```

That is the minimum viable blueprint. Add `models.py`, `forms.py`,
`permissions.py`, and `services/` as the module grows.

---

## 18. Checklist for review

Use this when reviewing a PR that adds or modifies a blueprint:

- [ ] `__init__.py` exports `bp` and nothing else
- [ ] `blueprint.py` defines `bp` with `template_folder="templates"` (if the blueprint renders HTML)
- [ ] `blueprint.py` imports routes at the bottom
- [ ] `routes.py` imports `bp` from `.blueprint`
- [ ] Relative imports have the correct number of dots
- [ ] `/`-rooted routes pass `strict_slashes=False` when `url_prefix` is set
- [ ] Templates live in `templates/<blueprint_name>/`
- [ ] Static assets are namespaced and use `static_url_path`
- [ ] Models inherit `TenantMixin` if tenant-scoped
- [ ] Migrations enable RLS on new tenant-scoped tables
- [ ] Services don't import other blueprints' models
- [ ] Permissions are declared in `permissions.py` and enforced via `@require_permission(...)` or an inline `has_permission(user, ...)` gate
- [ ] Each test file's test functions are uniquely defined — `Select-String -Path <file> -Pattern "^def test_"` shows no duplicate names
- [ ] Every HTML template has at least one test that renders it (a GET-page test, not just a redirect test)
- [ ] Events are declared in `app/signals.py`
- [ ] `README.md` is present and current
- [ ] Tests exist and run on Postgres
- [ ] Blueprint is registered in `app/__init__.py`
- [ ] `docs/22_expanded_repository_tree.md` is updated

---

## 19. References

- ADR-0002 — Multi-tenancy via shared DB + RLS
- ADR-0003 — Blueprints own their templates
- ADR-0008 — Server-side sessions
- ADR-0009 — Jinja + HTMX over SPA
- ADR-0011 — `roles` is not RLS-protected
- ADR-0012 — `SET LOCAL` via interpolated integer
- `docs/07_multi_tenancy.md`
- `docs/19_implementation_document.md`
- `docs/20_repository_structure.md`
- `docs/22_expanded_repository_tree.md`

## 20. Migration revision ID length

`alembic_version.version_num` is `VARCHAR(32)`. A revision ID
longer than 32 characters fails at the final `UPDATE
alembic_version` step, and transactional DDL rolls the whole
migration back.

Keep revision IDs short: `<NNNN>_<short_slug>`. Examples:

    0012_members
    0013_uploaded_by_nullable
    0014_phone_hash_index
    0015_gender_widen

Not:

    0013_member_documents_uploaded_by_nullable    # 44 chars

The filename does not have to match the ID, but matching is
recommended for readability.

---

## 21. Services must not read `g.tenant`

The single source of truth for the current tenant is the
tenancy contextvar, read via `app.core.tenancy.context.get_tenant_id()`.
It is set by `set_tenant()` and works in every context:

  - HTTP request (`before_request` sets it)
  - CLI command
  - Background task
  - Service-level test

`g.tenant` is a request-scoped convenience for templates and route
handlers. A service that reads `g.tenant` will fail when called
outside an HTTP request. Use the contextvar.

If a service needs the tenant id to build a blind index or to
filter a query, resolve it this way:

    from app.core.tenancy.context import get_tenant_id

    def some_service_method():
        tid = get_tenant_id()
        if tid is None:
            raise SomeError("no_tenant")
        ...

The contextvar is what `TenantMixin` filters on and what the RLS
listener reads. There is no second source of truth.

---

## 22. Test against reality, not the spec

A unit test written against the spec verifies the spec. A unit
test written against reality verifies the code.

When a spec contains a factual claim about the outside world — a
phone number format, a NIN prefix, a country's leading digit —
write the test against the fact, not against the spec's version
of it. If the two disagree, the test surfaces the disagreement,
and the spec is corrected.

Two examples from Phase 2:

  - ADR-0020 §D8 says lowercase member numbers are normalised,
    not rejected. A test that asserted the opposite was wrong.
  - The SACCO spec originally omitted landline prefixes from the
    phone canonical form. A test using real Ugandan numbers
    caught it.

When a spec and a test disagree, the correct resolution is to
check the real-world fact. Trust neither blindly.

---

## 23. Column width vs. value length

When a column and its values are authored in different places —
a model in one message, a form choice in another, a seed in a
third — verify the longest literal fits the column before the
migration ships.

Phase 2 produced two failures of this class:

  - `members.gender` was `VARCHAR(10)`; the form defaulted to
    `"undisclosed"` (11 characters). Fixed by migration `0015`.
  - `member_documents.uploaded_by` was `NOT NULL`; the import
    service passed `None`. Fixed by migration `0013`.

The rule: when introducing an enumerated value, check its length
against every column that will hold it. A 30-second check saves a
migration.
## 24. Test cleanup for RLS-protected tables

Two rules, both learned the hard way during Phase 3.

### 24.1 Use a raw DBAPI connection

A test fixture that cleans up RLS-protected tables must use a raw
DBAPI connection obtained from `db.engine.raw_connection()`, not the
SQLAlchemy session.

Why: the `before_cursor_execute` listener that issues
`SET LOCAL app.is_platform_admin = <contextvar>` fires per cursor.
Between a standalone `SET LOCAL ... = 'true'` and the following
`DELETE`, the listener resets the flag from the contextvar. If the
contextvar read is unreliable — which happens after a test that
opened nested app contexts — the DELETE is RLS-filtered to zero rows
and the wipe silently no-ops.

Raw DBAPI cursors do not go through the SQLAlchemy execution path.
The listener does not fire. The `SET LOCAL` issued by the fixture
applies to every subsequent statement in the same transaction.

The full pattern:

    conn = db.engine.raw_connection()
    try:
        cur = conn.cursor()
        cur.execute("SET LOCAL app.is_platform_admin = 'true'")
        cur.execute("SET LOCAL app.current_tenant = ''")
        cur.execute("DELETE FROM ...")
        cur.execute("SET LOCAL app.is_platform_admin = 'false'")
        conn.commit()
    finally:
        conn.close()

### 24.2 Cleanup raises or prints on failure

Never swallow an exception in a cleanup path with `except: pass`.
A silent cleanup failure leaves residue that fails the *next* test
with a confusing, unrelated error.

Always print or raise:

    except Exception as exc:
        import sys
        print(f"[_clean] wipe failed: {exc}", file=sys.stderr)
        raise

Or, when a failure should not abort the run:

    except Exception as exc:
        import sys
        print(f"[_clean] wipe failed: {exc}", file=sys.stderr)

---

## 25. Migrations that seed across tenants

A migration that seeds data for every tenant must run its INSERTs
**before** enabling RLS on the target tables.

The migration's connection has no `app.current_tenant`. Under RLS,
the `WITH CHECK` clause rejects every cross-tenant row.

Correct order in `upgrade()`:

    op.create_table(...)
    # ... other tables ...
    op.execute("INSERT ... SELECT ... FROM tenants ...")
    for table in _RLS_TABLES:
        _enable_rls(table)

Do **not** rely on `SET LOCAL app.is_platform_admin = 'true'` for
the seed. Phase 3's `0021_cash_gl_accounts` failed twice with that
approach: `SET LOCAL` does not survive the statement boundary in
an Alembic migration context, so each INSERT ran with the flag
reset and `WITH CHECK` rejected the row. The migration was only
fixed by disabling RLS for the writes and re-enabling after.

Two patterns work; pick whichever the migration prefers:

1. **Insert before enabling RLS** (preferred — no RLS disable).
   Create the tables, INSERT, then `ALTER TABLE ... ENABLE ROW
   LEVEL SECURITY` on each table. This is what `_seed_default_*`
   migrations use.

2. **Disable RLS for the write** (used when RLS is already enabled
   and the migration must not toggle it). The Phase 3 pattern:

       op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
       try:
           # INSERT / UPDATE / DELETE
       finally:
           op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
           op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

   Both the ENABLE and the FORCE re-statements are needed. FORCE is
   what makes the owner subject to the policy; missing it in the
   re-enable leaves the table readable by the migration role
   without RLS, which was the original `0021` symptom.

See `docs/phase3_state.md` §2.6 and §17.5 for the incident that
produced this rule.

---

## 26. Migration columns must match the model

Every column the model declares must appear in the migration. The
test suite builds the schema from `db.create_all()`, which reads the
model. `sacco_dev` builds from migrations. If the two diverge, the
tests pass and the running app fails on the first query.

Phase 3 hit this three times:

  - `branches.address` — missing from `0001_initial`.
  - `member_documents.uploaded_by` — nullable mismatch.
  - `savings_products.deleted_by` and `savings_accounts.deleted_by` —
    missing from `0018_savings`.

A schema-drift test that compares `information_schema.columns` to
`Model.__table__.columns` for every model would catch every case.
`tests/architecture/test_schema_matches_migrations.py` does exactly
this since Phase 3 Part 10. It checks **column existence only** — it
does not catch CHECK constraint, UNIQUE constraint, or FK-action
drift. See `docs/23_handoff.md` §8 for the tracked follow-up.

The stronger test in place today: every new ORM model must land in
the **same commit** as its migration and its `TENANT_TABLES`
registration. `db.create_all()` builds the test schema from
metadata, so an ORM model without a migration passes tests and
fails on `sacco_dev`. A migration without an ORM model produces an
`UndefinedTable` in `_apply_rls()` on every test setup, because
`_apply_rls` iterates `TENANT_TABLES` and issues `ALTER TABLE ...
ENABLE ROW LEVEL SECURITY` for each — a table that `create_all()`
didn't build raises there.

---

## 27. Money-movement modules are peers, not sub-packages

Phase 5 clarified a structural rule that had been implicit through
Phases 3 and 4. The rule has two halves:

1. **Modules that touch the GL are siblings of `accounting/`, not
   sub-packages of it.** `savings/`, `shares/`, `loans/`, `cash/`,
   `bank/`, `journal_adjustments/`, and `reports/` all call
   `GLService` or reference `journal_entries`. None of them is
   nested under `accounting/`.

2. **URL family does not imply code-structure family.** A module
   can serve a URL under an existing module's prefix without its
   Python package living under that module's package. `bank/` is
   at `app/tenants/bank/` and serves `/bank/`.
   `journal_adjustments/` is at `app/tenants/journal_adjustments/`
   and serves `/accounting/journal-adjustments/`.

The structural test to apply when placing a new module: **if
`reports/` isn't nested inside `accounting/`, this module
probably isn't either.** Reports is the closest analogue — a
self-contained workflow that reads or writes the GL, has its own
blueprint, permissions, forms, templates, and services, and lives
as a peer.

The wrong structural instinct — worth naming so it can be
recognised and rejected — is "it's about accounting, so it should
live under `app/tenants/accounting/`." That instinct produced a
mid-build correction in Phase 5 Part 3, moving
`journal_adjustments/` out of `accounting/` and up to a peer. The
cost of catching it late is small because Part 3 wasn't committed
yet; the cost of catching it after the commit would have been a
full module move.

**Dependency direction:** a peer module may import from
`accounting.services.gl_service`. It does not import from another
peer module's *models* — that's the same rule as §6's service
boundaries. The one exception in Phase 5 is `bank/` importing
`JOURNAL_PREPARE` from `journal_adjustments.permissions`. That is a
permission *constant* (a string), not a model or service. It's the
minimum cross-module edge that lets `bank/` gate a button by
`journal_adjustments/`'s own permission. Inverting the direction —
`journal_adjustments/` importing from `bank/` — was rejected;
`bank/` is the module producing the "there's a problem here"
signal, so the bridge lives in `bank/`.

---

## 28. Module-level `classification.py`

Three Phase 5 modules established this file as a convention:
`app/tenants/reports/`, `app/tenants/bank/`,
`app/tenants/journal_adjustments/`. The pattern:

- **A module-local error class.** `BankError` (bank), `ReportError`
  (reports), `JournalAdjustmentError` (journal_adjustments). Each
  extends `Exception` (not `SQLAlchemyError`, not `HTTPException`)
  and carries a `code: str` attribute for the machine-readable
  reason and a `message: str` for humans. The two-argument
  constructor `(code, message="")` is the shared shape.
- **Status enums** — the finite set of status values the module's
  CHECK constraints allow, as a `frozenset`. Mirrors the migration
  exactly. Used by tests and by defense-in-depth validations.
- **Display labels** — `dict[str, str]` mapping raw status to
  human-readable label. Templates render via `labels.get(...,
  raw_value)` — missing keys fall back gracefully.
- **Bootstrap badge classes** — `dict[str, str]` mapping raw
  status to a Bootstrap 5 class name (`"bg-warning text-dark"`
  etc.). Templates render via `badges.get(..., "bg-secondary")`.
- **Transition map** (module-specific) — `dict[str, frozenset[str]]`
  of allowed state-machine edges. `journal_adjustments` uses this
  shape; `bank` doesn't need one because its status changes are
  simpler.

`classification.py` is **optional** — a module that has no statuses
and no module-local error doesn't need it. But once a module has
one, it typically has all four above. Splitting statuses across the
service and templates causes the two to drift; the file prevents
that.

Do **not** subclass a peer module's error class. `bank` and
`journal_adjustments` are peers; `JournalAdjustmentError`
extends `Exception`, not `BankError`. The temptation to share an
error hierarchy across peers is real — the sibling-sibling
inheritance reads naturally at first — but it creates a structural
dependency between two peer modules that neither needs. A
`base_module_error.py` in `app/core/` (not yet created) would be
the right home for a shared hierarchy, if the need recurs across
three or more peers.

---

## 29. Blueprint construction checklist

Every `Blueprint(...)` call needs the following. The failures
produced by each omission are listed so they can be recognised.

| Argument | Omission produces | When needed |
|---|---|---|
| `"<name>"` (first positional) | `ValueError: 'name' may not be empty` at `create_app` | Always |
| `__name__` (second positional) | `ValueError: 'import_name' may not be empty` | Always |
| `url_prefix="..."` | Route URLs are app-rooted, colliding with other blueprints' routes | Almost always |
| `template_folder="templates"` | `TemplateNotFound` at request time when the blueprint renders HTML | When the blueprint renders HTML |
| `static_url_path="/static/<name>"` | Static assets collide with app-level `static/` and other blueprints | When the blueprint has `static/` |
| `strict_slashes=False` on `@bp.route("/")` | No-slash URL returns 308 Permanent Redirect | When the route is `/`-rooted and `url_prefix` is set |

The `strict_slashes` omission is subtle because it produces a 308,
not a 404 — a browser follows it transparently, so manually clicking
the link works. It only fails in HTTP tests using
`follow_redirects=False`, and only when the URL in the test omits
the trailing slash. `test_bank_http.py::test_index_renders` failed
with `assert 308 == 200` before the fix.

The `template_folder` omission is equally subtle: no error at
import, no error at startup, no error on the first request that
doesn't render — only `TemplateNotFound` at request time on the
first GET-page that renders. A test file whose HTTP tests only
follow redirects or assert on DB state will not catch it. Every
module needs at least one GET-page test that renders each template
(as distinct from a redirect-asserting POST test).