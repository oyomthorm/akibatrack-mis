# ADR-0003: Blueprints Own Their Templates

- **Status:** Accepted, implemented in Phase 0
- **Date:** Phase 0 (design); updated at Phase 0 sign-off
- **Deciders:** Architect, Tech Lead
- **Related:** ADR-0001 (modular monolith), ADR-0009 (Jinja + HTMX)

---

## Context

Flask's default convention is a single `templates/` folder at the
application root:

```
app/
├── __init__.py
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── members/
│   │   ├── list.html
│   │   ├── detail.html
│   │   └── form.html
│   ├── loans/
│   │   ├── list.html
│   │   ├── apply.html
│   │   └── detail.html
│   └── reports/
│       └── ...
└── static/
    ├── css/
    └── js/
```

This works well for small applications. It does not scale to a
multi-module codebase like SACCO MIS, which will have **eighteen
business modules** by the end of Phase 6:

- `identity`, `dashboard`, `audit`, `accounting`
- `members`, `savings`, `shares`, `cash`, `loans`
- `group`
- `payments`, `notifications`
- `reports`, `compliance`
- `member_portal`, `ussd`, `help`
- plus platform modules: `tenants`, `plans`, `billing`, `usage`,
  `support`, `impersonation`, `status`, `announcements`, `analytics`

If every module's templates live in a shared `templates/` folder,
several problems emerge:

1. **Ownership is unclear.** Given `templates/list.html`, which module
   owns it? Which routes render it? Who reviews it?

2. **Collisions.** Every module wants a `list.html`. A shared
   `templates/` folder forces awkward disambiguation
   (`members_list.html`, `loans_list.html`, `reports_list.html` — a
   flat namespace that grows ugly).

3. **Moving a module becomes a multi-step refactor.** To extract
   `loans` into its own service (a real possibility per ADR-0001),
   you must also hunt down every template it owns across the shared
   folder.

4. **Review friction.** A PR that adds a members feature touches
   `app/templates/members/...` and `app/tenants/members/...` — two
   separate trees. Reviewers must mentally stitch them together.

5. **Giant folders.** By Phase 6, a single `templates/` folder has
   300+ files in a two-level hierarchy. Filesystem and editor
   navigation suffer.

6. **Static assets have the same problem.** Bootstrap and app-wide
   CSS belong in a global `static/`, but a module-specific
   `teller.js` or `meeting.css` should live with the module that
   uses it.

## Decision

**Every blueprint owns its templates and (optional) static assets.**

Directory layout:

```
app/
├── core/
│   └── templates/                       # cross-cutting only
│       ├── layouts/
│       │   ├── base.html
│       │   ├── auth_layout.html
│       │   ├── fragment.html
│       │   └── print_layout.html
│       ├── components/
│       │   ├── flash.html
│       │   └── pagination.html
│       ├── errors/
│       │   └── 4xx, 5xx
│       └── emails/
│           └── base.html
│
├── tenants/
│   ├── identity/
│   │   ├── templates/identity/
│   │   │   ├── login.html
│   │   │   ├── two_factor.html
│   │   │   ├── profile.html
│   │   │   └── ...
│   │   └── static/identity/
│   │       └── js/identity.js
│   │
│   ├── members/
│   │   ├── templates/members/
│   │   │   ├── list.html
│   │   │   ├── detail.html
│   │   │   └── ...
│   │   └── static/members/
│   │       └── js/import_wizard.js
│   │
│   └── loans/
│       ├── templates/loans/
│       └── static/loans/
│
└── platform/
    └── tenants/
        └── templates/tenants/
```

### How the blueprint declares its template folder

Each `blueprint.py` sets `template_folder`:

```python
bp = Blueprint(
    "members",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static/members",   # unique per blueprint
)
```

Flask then searches every registered blueprint's `templates/` folder
when resolving a template name.

### How templates are namespaced

The template **inside** the blueprint's `templates/` folder is named
with the blueprint's name as a sub-folder:

```
app/tenants/members/templates/members/list.html
```

This is what makes `render_template("members/list.html")` unique.
Two blueprints can both have a `list.html` without conflict:

```
app/tenants/members/templates/members/list.html
app/tenants/loans/templates/loans/list.html
```

The blueprint's `name` string (the first argument to `Blueprint(...)`)
**must match** the sub-folder name inside `templates/`. For
`platform/tenants`:

- Blueprint name: `platform_tenants`
- Template folder: `templates/tenants/`
- Template names: `tenants/list.html`, `tenants/signup.html`, ...

The template sub-folder uses the **short** form (`tenants`), not the
long form (`platform_tenants`), to keep template names readable while
still being unique across the app.

---

## Why this is better

### Clarity

Looking at a path, you know exactly what owns it:

```
app/tenants/members/templates/members/list.html
    ^           ^         ^        ^
    module      type     tmpl    template name
```

### Isolation

Removing or extracting a module is a **single-folder move**:

```powershell
git mv app/tenants/loans app/extracted/loans-service
```

Its templates, static assets, services, models, and tests move with
it.

### No collisions

Two modules can each have `list.html`, `form.html`, `detail.html`
without renaming. The template namespace is the union of the
sub-folders, and each sub-folder is a single blueprint's name.

### Review ergonomics

A PR that adds a "members list" feature touches **one tree**:

```
app/tenants/members/
├── routes.py
├── services/member_service.py
├── templates/members/list.html
└── tests/test_list.py
```

A reviewer sees the full surface in one place.

### Static asset ownership

Per-module static assets are served under a unique URL path
(`/static/members/...`) and referenced with the blueprint's static
endpoint:

```html
<link rel="stylesheet"
      href="{{ url_for('members.static', filename='css/members.css') }}">
```

Cross-module assets (Bootstrap, fonts, logo) stay in `app/static/`
and are referenced with the endpoint-less `static`:

```html
<link rel="stylesheet"
      href="{{ url_for('static', filename='css/app.css') }}">
```

---

## Consequences

### Positive

- **Unambiguous ownership.** Every file has exactly one home.
- **Unique names without prefixing.** `list.html` in two modules is
  fine.
- **Move/extract without surgery.** A module is a folder.
- **Consistent with ADR-0001.** The modular monolith's boundaries are
  physical.
- **Scales to hundreds of templates.** No flat folder with hundreds
  of files.
- **Simpler PR review.** One folder per change.

### Negative

- **Slight Jinja search overhead.** Flask iterates the registered
  template folders when resolving a name. Negligible in practice
  (a `dict` lookup per folder, not per file).
- **Requires discipline.** A developer must remember to set the
  `template_folder` and the namespaced sub-folder correctly. The
  blueprint conventions in `docs/18` and the `bootstrap_blueprints.ps1`
  script enforce this.
- **Cross-module includes get longer paths.** A member template that
  includes a shared partial writes
  `{% include "components/flash.html" %}` — the same as before, since
  shared partials are in `core/templates/`. No extra complexity.
- **Static URL paths must be unique.** Every blueprint sets a
  `static_url_path`; a duplicate would cause Flask to raise at
  registration. Easy to check and enforce.

### Neutral

- **Jinja's `render_template("members/list.html")` doesn't change.** Only
  the file location changes.
- **Flask's blueprint system was designed for this.** We are using the
  feature as intended, not fighting the framework.

---

## Alternatives considered

### Alternative A — Single global `templates/` folder

Rejected. The problems in the Context section (collisions, unclear
ownership, moving modules) outweigh the simplicity of a single
location.

### Alternative B — Global `templates/` with a strict prefix per module

```
app/templates/
├── members_list.html
├── members_detail.html
├── loans_list.html
├── loans_detail.html
└── ...
```

Rejected. The prefix is a workaround, not a boundary. Reviewers still
have to mentally group `members_*` files, and moving a module means
finding all matching files.

### Alternative C — Two template roots: global + per-module

Keep both `app/templates/` (for shared layouts) and per-blueprint
`templates/` (for module templates).

Rejected. Two locations for the same kind of file blurs the rule. We
use a single rule: shared layouts live in `app/core/templates/`,
module templates live in the module.

### Alternative D — Jinja `PackageLoader` per blueprint

An alternative technique where each blueprint uses its own Jinja
environment with a `PackageLoader` pointing at its package. This is
how some Flask extensions do module isolation.

Rejected because:

- It bypasses Flask's blueprint template system.
- It requires manually wiring each blueprint's loader.
- It breaks the ability for a module to include a shared partial
  (`components/flash.html`) without duplicating it.
- The simpler `template_folder` mechanism is exactly what Flask
  provides; we should use it.

### Alternative E — Monolithic Jinja namespace, no folder prefix

Templates live in `templates/` at the app root with no namespace.

Rejected because the isolation problem is not solved — same issues as
Alternative A.

---

## Implementation snapshot (Phase 0)

Every blueprint in Phase 0 follows the rule:

| Blueprint | Template folder | Static URL |
|---|---|---|
| `identity` | `app/tenants/identity/templates/identity/` | `/static/identity` |
| `dashboard` | `app/tenants/dashboard/templates/dashboard/` | `/static/dashboard` |
| `audit` | `app/tenants/audit/templates/audit/` | `/static/audit` |
| `accounting` | `app/tenants/accounting/templates/accounting/` | `/static/accounting` |
| `platform_tenants` | `app/platform/tenants/templates/tenants/` | `/static/platform-tenants` |
| `platform_status` | `app/platform/status/templates/status/` | `/static/platform-status` |

Cross-cutting layouts live in `app/core/templates/layouts/` and are
registered as a Jinja search path in `app/__init__.py`:

```python
import jinja2, os

core_templates = os.path.join(os.path.dirname(__file__), "core", "templates")
app.jinja_loader = jinja2.ChoiceLoader([
    jinja2.FileSystemLoader(core_templates),
    app.jinja_loader,
])
```

This ensures `render_template("layouts/base.html")` works from every
blueprint without each blueprint re-declaring the layout.

Verified:

- Every blueprint's `blueprint.py` sets `template_folder="templates"`.
- Every template path is namespaced with the blueprint's short name.
- `render_template("members/list.html")` resolves correctly.
- No collisions across blueprints.
- Static asset URLs are unique.

---

## Rules for future blueprints

Every new blueprint must:

1. Set `template_folder="templates"` in `Blueprint(...)`.
2. Set `static_folder="static"` and a **unique**
   `static_url_path="/static/<short_name>"`.
3. Place templates in `templates/<short_name>/`.
4. Namespace every template name in `render_template` with the same
   `<short_name>/` prefix.
5. Not write to `app/templates/` or `app/core/templates/` unless the
   file is genuinely cross-cutting.

The `bootstrap_blueprints.ps1` script (dev-only) and the code review
checklist in `docs/18_blueprint_conventions.md` §18 enforce these
rules.

---

## Revisit criteria

This decision should be revisited if:

- Flask changes the blueprint template semantics (unlikely).
- Template search latency becomes measurable (unlikely; the search is
  a small map lookup per folder).
- A future requirement demands a single, flattened template namespace
  for a third-party integration (very unlikely).

---

## References

- ADR-0001 — Modular monolith over microservices
- ADR-0009 — Jinja + HTMX over SPA
- `docs/18_blueprint_conventions.md`
- `docs/20_repository_structure.md`
- `docs/22_expanded_repository_tree.md`
- Flask docs: Blueprints, `template_folder`