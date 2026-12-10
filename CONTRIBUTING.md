# Contributing to SACCO MIS

Thank you for contributing. This document covers the workflow, the
conventions, and the tools you need.

For day-to-day developer operations (setup, migrations, troubleshooting),
see `docs/14_runbook.md`. This document focuses on **how to make a
change that will be accepted**.

---

## 1. Before you start

### Required

- Python 3.13 (`py -3.13 --version`)
- PostgreSQL 17 running locally (`Get-Service postgresql-x64-17`)
- Git
- PowerShell 5.1+ (Windows) or bash (Linux/macOS)

### Recommended reading, in order

1. `docs/19_implementation_document.md` — what the system is and how
   it's built.
2. `docs/07_multi_tenancy.md` — how tenants are isolated.
3. `docs/18_blueprint_conventions.md` — how modules are laid out.
4. `docs/14_runbook.md` — daily workflow.
5. `docs/adr/` — the decisions we've locked in.

### One-time environment setup

Follow `docs/14_runbook.md` §2. At the end you should be able to:

```powershell
flask run --host 127.0.0.1 --port 8000 --debug
```

and log in as `admin` / `demo-password-1` at
<http://127.0.0.1:8000/auth/login?__tenant=demo>.

---

## 2. Branching and commits

### Branches

Trunk-based development. `main` is always deployable.

- Feature: `feat/<short-topic>` — e.g. `feat/member-crud`
- Fix: `fix/<short-topic>` — e.g. `fix/rls-context-on-login`
- Chore: `chore/<short-topic>` — e.g. `chore/bump-alembic`
- Docs: `docs/<short-topic>` — e.g. `docs/update-runbook`

Delete the branch after merge.

### Commits

[Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <short description>

<optional body>

<optional footer>
```

Types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `perf`,
`build`, `ci`.

Examples:

```
feat(members): add member CRUD with per-tenant numbering
fix(tenancy): set tenant context before provisioning writes
docs(runbook): add RLS troubleshooting section
refactor(security): extract _set_db_tenant helper
```

Keep commits focused. One logical change per commit.

### Signing

Not required, but encouraged if you have a GPG key configured.

---

## 3. Making a change

### 3.1 Create a branch

```powershell
git checkout main
git pull
git checkout -b feat/<topic>
```

### 3.2 Write code following conventions

The conventions below are **not optional** — CI and code review enforce
them.

### 3.3 Test

Before pushing:

```powershell
ruff check app tests
ruff format --check app tests
pytest -q
```

Run the tests against **Postgres**, not SQLite — RLS and other
Postgres-only behaviors are part of the suite:

```powershell
$env:FLASK_ENV = "test"
$env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
pytest -q
```

### 3.4 Migration (if the change touches the schema)

```powershell
$env:FLASK_ENV = "dev"
$env:FLASK_APP = "wsgi.py"
flask db migrate -m "short description"
```

Inspect the generated file under `migrations/versions/` **carefully**.
Autogenerate is a draft, not a guarantee. Then:

```powershell
flask db upgrade
```

### 3.5 Documentation

Update the relevant files:

- `README.md` — if you changed setup or commands
- `docs/07_multi_tenancy.md` — if you changed tenancy
- `docs/14_runbook.md` — if you changed the dev workflow
- `docs/21_development_phases.md` — if you completed a phase deliverable
- `docs/22_expanded_repository_tree.md` — if you added files
- `docs/adr/` — if you made an architecture decision
- The blueprint's own `README.md`

### 3.6 Commit and push

```powershell
git add .
git status          # confirm .env and instance/ are not staged
git commit -m "feat(<scope>): <description>"
git push -u origin feat/<topic>
```

### 3.7 Open a pull request

Use the PR template. Fill in:

- What changed and why.
- Which phase this belongs to.
- Test coverage.
- Any RLS, migration, or security implications.
- Screenshots for UI changes.

**Never push directly to `main`.** Branch protection requires a PR and
at least one approving review.

---

## 4. Code conventions

### 4.1 Python

- **Python 3.13**, no deprecated features.
- **Type hints** on function signatures in services and models.
- **Docstrings** on modules, classes, and non-trivial functions.
- **Line length**: 100 (enforced by ruff).
- **Imports**: sorted (ruff `I` rule).

### 4.2 Blueprint layout

Every module under `app/platform/`, `app/tenants/`, `app/api/v1/`, or
`app/health/` follows:

```
<blueprint>/
├── __init__.py             from .blueprint import bp
├── blueprint.py            defines bp; imports routes at bottom
├── routes.py               from .blueprint import bp
├── forms.py                optional
├── permissions.py          optional
├── models.py               optional
├── README.md               responsibilities, models, events
├── services/
│   └── <service>.py
├── templates/<blueprint>/  only in the blueprint's template_folder
├── static/                 optional, namespaced
└── tests/
    └── test_*.py
```

**Two hard rules** that prevent import cycles:

1. `routes.py` imports `bp` from `.blueprint`, **never** from `.`.
2. `from . import routes` sits **at the bottom** of `blueprint.py`,
   after `bp = Blueprint(...)`.

See `docs/18_blueprint_conventions.md` for the full rules.

### 4.3 Relative imports

The number of leading dots equals the number of folders between the
file and `app/`.

| File | To reach `app.extensions` |
|---|---|
| `app/tenants/identity/routes.py` | `from ...extensions import db` |
| `app/tenants/identity/services/auth_service.py` | `from ....extensions import db` |
| `app/platform/tenants/models.py` | `from ...extensions import db` |
| `app/health/routes.py` | `from ..extensions import db` |
| `app/__init__.py` | `from .extensions import db` |

If you see `attempted relative import beyond top-level package`, you
have one too many dots.

### 4.4 Models

- Every tenant-scoped model inherits `TenantMixin, TimestampMixin`
  (and `SoftDeleteMixin` if the record can be deleted).
- Money columns are `db.Numeric(18, 2)`. In Python, use
  `decimal.Decimal`, never `float`.
- Timestamps are `db.DateTime(timezone=True)`, values are UTC.
- Every tenant-scoped table has a `tenant_id` column with a
  `ForeignKey("tenants.id")` and an index.
- Sensitive fields are named `*_enc` (BYTEA ciphertext) with a paired
  `*_hash` (CHAR(64) blind index).

See `app/core/models/base.py`.

### 4.5 Migrations

- One migration per logical change. Don't bundle.
- Descriptive message: `flask db migrate -m "add members table"`.
- **Every migration that creates a tenant-scoped table must also
  enable RLS** on it. Copy the pattern from
  `migrations/versions/0002_rls_policies.py`.
- If the new table has a nullable `tenant_id` (like `audit_log`),
  the RLS policy must allow `tenant_id IS NULL`.
- If the table is a system catalogue (like `roles`), the migration
  must **not** enable RLS, and an ADR must explain why.
- Every migration must be reversible. Test with
  `flask db downgrade -1` before committing.

### 4.6 RLS — for every new table

When you add a table:

1. In the model, inherit `TenantMixin`.
2. In the migration, `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL
   SECURITY` + create the isolation policy.
3. In `app/conftest.py`, add the table name to `TENANT_TABLES` so the
   test fixture reapplies RLS. **Exception**: system catalogues like
   `roles`.

If you skip step 3, RLS-specific tests will pass vacuously in the test
environment — a leak that only shows up in production.

### 4.7 Services

Business logic lives in services, not in routes.

```python
# Good
# app/tenants/members/services/member_service.py
def create_member(data, actor) -> Member:
    ...

# app/tenants/members/routes.py
member = MemberService.create(form.to_dict(), current_user)

# Bad — logic in the route
@bp.route("/new", methods=["POST"])
def create():
    m = Member(...)
    db.session.add(m)
    ...
```

Services never import another blueprint's models. They call the other
blueprint's *service* interface.

### 4.8 Templates

- **Inside the blueprint's `templates/<blueprint>/` folder.** Never in
  a shared top-level templates folder.
- Cross-cutting layouts and partials live in
  `app/core/templates/`.
- Use `{% extends "layouts/base.html" %}` for full pages and
  `{% extends "layouts/fragment.html" %}` for HTMX fragments (arrives
  in Phase 1).
- Money is formatted with the `ugx` filter: `{{ amount|ugx }}`.

### 4.9 Security

- **Never log secrets or PII.** NIN, phone numbers, passwords, JWTs,
  and encryption keys must never appear in logs.
- **Never commit `.env`.** It is gitignored. `.env.example` is the
  template.
- **Never use `text(f"...")` with user input.** The only exception is
  `SET LOCAL app.current_tenant = {int(tid)}` (see ADR-0012).
- **Never disable CSRF** except in test config.
- **Never bypass RLS** in application code. If you must query across
  tenants, do it in an admin CLI command that connects as the
  superuser role explicitly, and log the action.

### 4.10 Errors

- Routes return templates or redirects; services raise exceptions.
- User-facing errors are flashed messages (`flash("...", "danger")`).
- Unexpected errors are logged with `app.logger.exception(...)` and
  surfaced as the 500 page.

---

## 5. Testing

### 5.1 Levels

| Level | Location | What it tests |
|---|---|---|
| Unit | `<blueprint>/tests/` | Services in isolation |
| Integration | `tests/integration/` | Multiple modules, DB included |
| Security | `tests/security/` | RLS, audit chain, auth |
| End-to-end | `tests/load/` (Phase 9) | Load and behavior under load |

### 5.2 Fixtures

The authoritative fixtures live in `app/conftest.py`:

- `app` — session-scoped; creates schema, applies RLS, drops at end
- `client` — plain Flask test client
- `db_session` — session-scoped SQLAlchemy session
- `tenant` — provisions an `acme` tenant once
- `tenant_client` — test client with `Host` set to the tenant subdomain
- `seed_user` — a manager user for the tenant

`tests/conftest.py` re-exports them so tests under `tests/` see the
same fixtures.

### 5.3 Writing tests

- Name test files `test_<thing>.py` and test functions `test_<behavior>`.
- One assertion per concept, but multiple asserts per test if they
  belong to the same behavior.
- Use factories from `tests/factories/` — don't insert rows inline.
- Use `set_tenant(t)` when a test needs to switch tenant context.
- Always clear context in a `finally` block: `clear_tenant()`.

### 5.4 Required tests for a change

| Change type | Required tests |
|---|---|
| New model | Migration test (up + down), model unit test |
| New service | Unit test of the happy path + 2 failure paths |
| New route | Integration test with the client |
| New RLS-protected table | RLS isolation test in `tests/security/` |
| New form | Validation test (invalid input rejected) |
| New template | At least one render test |

### 5.5 Coverage

CI requires:

- **60% overall** at Phase 0
- **75% from Phase 1 onward**

The threshold rises as the codebase matures.

---

## 6. Review process

### 6.1 What reviewers look for

1. **Correctness.** Does the change do what the PR says?
2. **Tenancy.** Does it leak data across tenants? Does every new table
   have RLS (or a documented exception)?
3. **Security.** Any new PII? Any new secrets? Any new external
   integration?
4. **Tests.** Do the tests cover the change? Do they run on Postgres?
5. **Migrations.** Are they reversible? Do they preserve data?
6. **Conventions.** Blueprint layout, import depth, service boundaries.
7. **Docs.** Is `docs/` updated?

### 6.2 Author responsibilities

- Keep PRs focused. A 2,000-line PR is not reviewed well.
- Rebase onto `main` before requesting review.
- Respond to review comments within 1 business day.
- Don't merge your own PR.

### 6.3 Approvals

- At least **one** approval required.
- For changes touching:
  - `app/core/security/`
  - `app/core/models/base.py`
  - `app/core/tenancy/`
  - any migration enabling or changing RLS
  - `app/__init__.py`

  ...**two** approvals are required, at least one from the Architect
  or Tech Lead.

### 6.4 Merge

- **Squash and merge** for feature branches.
- **Rebase and merge** for docs or small fixes.
- Delete the branch after merge.

---

## 7. CI

The CI pipeline on every push and PR runs:

- `ruff check app tests`
- `ruff format --check app tests`
- `pytest -q --cov=app --cov-fail-under=60`
- `bandit -r app -ll`
- `pip-audit`
- Trivy scan on the built image

All must pass before merge.

If CI fails:

1. Read the log. It tells you exactly what failed.
2. Fix locally and push.
3. Don't disable or skip the failing check — fix the underlying issue.

---

## 8. Phase alignment

Every PR belongs to a phase. If your change:

- **Completes a deliverable** — mention the deliverable in the PR,
  and update `docs/21_development_phases.md`.
- **Adds scope** — stop and discuss. MVP scope is locked.
  Additions require Product Owner approval and a change to the phase
  plan.
- **Fixes a bug** — reference the phase where the code was introduced.

If you're not sure which phase your change belongs to, ask before
coding.

---

## 9. Getting help

- **General questions**: open a Discussion on GitHub.
- **Bug reports**: open an Issue with reproduction steps.
- **Security issues**: email `security@sacco.ug` — **never** open a
  public issue.
- **Design questions**: open an ADR draft and request review.

---

## 10. Code of conduct

Participation is governed by `CODE_OF_CONDUCT.md`. Be respectful.
Report concerns to `conduct@sacco.ug`.

---

## 11. Attribution

By contributing, you agree that your contributions are licensed under
the project's license (see `LICENSE`).