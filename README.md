# Akibatrack-MIS (Group edition)

> **Fork provenance — Akibatrack-MIS (Group edition)**
>
> Forked from `sacco_mis@e121bd3`, a multi-edition product (SACCO, Group, Money-lender, Hybrid).
> This fork retains the **Group (VSLA / Akiba) edition only**. Sections below that describe the
> SACCO or Money-lender editions are historical context — the live code path is Group only.
> See `docs/36_sanitization_notice.md` for the sanitization roadmap.


A multi-tenant SaaS platform for SACCOs (Savings and Credit Cooperative
Organizations) and informal savings groups in Uganda and the wider
East African Community.

**One platform, two editions:**

- **SACCO Edition** — for UMRA-regulated Tier-4 SACCOs with 100–5,000
  members. Formal accounting, KYC, IFRS 9 provisioning, regulatory
  returns.
- **Group Edition** — for VSLAs, SILCs, ROSCAs, and table-banking
  groups with 10–50 members. Cycle-based, meeting-centric, fines,
  share-out.

Both editions share a common domain core (members, savings, loans,
transactions) and diverge in workflow, vocabulary, and reporting.

---

## Status

**Phases 0–4 complete. Phase 5 in progress — Parts 1, 2, 3
delivered. Part 1 tagged `v0.15.1-phase5-part1`; Parts 2 and 3
combined-tagged `v0.15.3-phase5-part3`.**

Bank reconciliation closes against manual journal adjustments: an
unmatched statement line has a one-click path to a pre-filled
adjustment in the maker-checker review queue (ADR-0042 §D11
"Part 2.5" bridge).

| Area | State |
|---|---|
| Foundations (tenancy, auth, RLS, audit) | done |
| Plans, billing, signup wizard | done |
| Platform admin console | done |
| Password reset, 2FA enrolment, feature flags | done |
| Branches CRUD, audit viewer | done |
| Members + KYC | done (Phase 2) |
| Savings + shares + teller cash | done (Phase 3) |
| Loans: products, applications, approval, accounts, disbursements, repayments, accrual, penalties, provisioning | done (Phase 4) |
| Financial statements: income, balance sheet, cash flow | done (Phase 5 Part 1) |
| Bank reconciliation: CSV import, auto/manual match, finalise | done (Phase 5 Part 2) |
| Manual journal entries: maker-checker adjustments, GL posting | done (Phase 5 Part 3) |
| Migration head | `0041_journal_adjustment_lines` |
| Test suite | **1484 passed, 1 skipped** |

**Next:** Phase 5 Part 4 — Period close (fiscal-year locks per ADR-0044).

See `docs/21_development_phases.md` for the full roadmap,
`docs/23_handoff.md` for current state, `docs/phase3_state.md` for
the working state snapshot, `docs/phase4_complete.md` for the Phase
4 closure narrative, and `docs/30_phase5_plan.md` for the Phase 5
working plan.

---

## Stack

| Layer | Technology |
|---|---|
| Language | Python 3.13 |
| Web | Flask 3, Jinja2, Bootstrap 5 |
| ORM | SQLAlchemy 2 + Flask-SQLAlchemy |
| Migrations | Alembic via Flask-Migrate |
| Database | **PostgreSQL 17** |
| Cache / broker | Redis 7 |
| Tasks | Celery 5 |
| Auth | Flask-Login, Flask-JWT-Extended, Argon2id, TOTP |
| PII crypto | pgcrypto + HMAC-SHA256 blind index |
| Multi-tenancy | Shared DB + `tenant_id` + Postgres RLS |
| Deploy | Docker, K8s, Terraform (production) |
| CI | GitHub Actions |

---

## Quick start (dev)

### Prerequisites

- **PostgreSQL 17** running as a Windows service (`postgresql-x64-17`)
- **Python 3.13** (via `py -3.13`)
- **PowerShell 5.1+**

Verify:

    Get-Service -Name postgresql-x64-17
    py -3.13 --version
    psql --version

### One-command setup

From a fresh clone:

    powershell -ExecutionPolicy Bypass -File ops\scripts\setup-dev.ps1

This is idempotent. It creates the `sacco` role, both databases
(`sacco_dev`, `sacco_test`), enables `pgcrypto` and `pg_trgm`, sets up
`.venv`, installs dependencies, copies `.env.example` to `.env`, and
runs migrations + seeding.

### Manual setup

See `docs/14_runbook.md` section 2 for the step-by-step equivalent.

### Run the app

    cd D:\Dev_Apps\sacco_mis
    .\.venv\Scripts\Activate.ps1

    $env:FLASK_ENV = "dev"
    $env:FLASK_APP = "app:create_app"

    flask run --host 127.0.0.1 --port 8000 --debug

Then:

- **Login:** `http://127.0.0.1:8000/auth/login?__tenant=demo`
- **Credentials:** `admin` / `demo-password-1`

### Run the tests

    $env:FLASK_ENV = "test"
    $env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"

    pytest -q

**Expected:** `1484 passed, 1 skipped`. The single skip is a
documented empty parametrize in `test_platform_ui_smoke.py`.
Runtime varies with hardware and cache state; a full run is
roughly 10–12 minutes on the developer machine. See
`docs/14_runbook.md` §3.4 for the runtime tradeoff and the
`engine.dispose()` note.

Run only the security tests:

    pytest tests/security -v

Run a single file:

    pytest tests/integration/test_reports_balance.py -v

---

## Project layout

    sacco_mis/
    ├── app/                    Application package
    │   ├── core/               Cross-cutting: tenancy, security, models
    │   ├── platform/           SaaS operator modules
    │   │   ├── admin/          Platform admin console
    │   │   ├── billing/        SaaS invoicing
    │   │   ├── plans/          Subscription plans
    │   │   ├── status/         Public status page
    │   │   └── tenants/        Tenant lifecycle + provisioning
    │   ├── tenants/            Tenant-scoped business modules
    │   │   ├── identity/       Users, sessions, 2FA, password reset
    │   │   ├── onboarding/     Public signup wizard
    │   │   ├── organization/   Branches CRUD
    │   │   ├── features/       Feature flags
    │   │   ├── audit/          Audit log + viewer
    │   │   ├── dashboard/      Landing pages
    │   │   ├── members/        Members + KYC + documents + import (Phase 2)
    │   │   ├── accounting/     GL core + journal + trial balance + bank accounts
    │   │   ├── savings/        Products, accounts, transactions, interest (Phase 3)
    │   │   ├── shares/         Products, purchases, dividends, certificates (Phase 3)
    │   │   ├── cash/           Teller cash sessions + movements (Phase 3)
    │   ├── loans/          Loan products, applications, approval, accounts,
    │   │                   repayments, accrual, penalties, provisioning (Phase 4)
    │   ├── reports/        Income statement, balance sheet, cash flow
    │   │                   (Phase 5 Part 1; read-only, no models)
    │   ├── bank/           Bank statement import, reconciliation sessions
    │   │                   (Phase 5 Part 2)
    │   └── journal_adjustments/
    │                       Manual GL adjustments, maker-checker workflow
    │                       (Phase 5 Part 3; url prefix
    │                       /accounting/journal-adjustments)
    │   ├── api/v1/             REST API
    │   └── health/             Liveness + readiness
    ├── migrations/             Alembic migration history
    ├── tests/                  Test suite (mirrors app/)
    ├── ops/                    Docker, K8s, Terraform, dev scripts
    │   ├── scripts/            Dev helpers (setup, reset, migrate)
    │   └── ...
    ├── docs/                   Design docs + ADRs
    ├── requirements/           Pinned dependencies
    ├── .github/workflows/      CI/CD
    └── wsgi.py                 WSGI entry point

Full tree in `docs/20_repository_structure.md`.

---

## Documentation

Start here:

| Doc | Purpose |
|---|---|
| `docs/23_handoff.md` | Current state and next steps |
| `docs/01_vision_scope.md` | Why the project exists, what it does, what it doesn't |
| `docs/02_personas_journeys.md` | Who uses it and how |
| `docs/03_domain_glossary.md` | Vocabulary — read before writing code |
| `docs/06_data_model.md` | Schema reference |
| `docs/07_multi_tenancy.md` | How tenant isolation works |
| `docs/08_security.md` | Security design |
| `docs/14_runbook.md` | Day-to-day dev workflow + troubleshooting |
| `docs/18_blueprint_conventions.md` | Blueprint layout rules |
| `docs/19_implementation_document.md` | Full design + as-built |
| `docs/21_development_phases.md` | Delivery plan |
| `docs/phase3_state.md` | Working state snapshot (canonical "what's on disk") |
| `docs/24_phase1_closure.md` | Phase 1 wrap-up |
| `docs/24_phase2_closure.md` | Phase 2 wrap-up |
| `docs/24_phase3_closure.md` | Phase 3 wrap-up |
| `docs/phase4_complete.md` | Phase 4 closure narrative (auditor-facing) |
| `docs/28_phase4_plan.md` | Phase 4 working plan (complete) |
| `docs/29_phase4_scope_amendments.md` | Phase 4 and 5 scope amendments |
| `docs/30_phase5_plan.md` | Phase 5 working plan |
| `docs/adr/0041` through `0045` | Phase 5 decisions (0041–0043 implemented; 0044–0045 Proposed) |

Architecture decisions live in `docs/adr/`. When you make a decision
that affects the design, write an ADR — even a short one.

---

## Working on the code

### Golden rules

1. **Read `docs/03_domain_glossary.md` first.** The vocabulary is
   precise. "Account" means either "savings account" or "GL account".
   "Customer" means "member" or "tenant". Use the exact term.

2. **Follow the blueprint conventions.** Every feature is a Flask
   blueprint under `app/platform/`, `app/tenants/`, `app/api/v1/`,
   or `app/health/`. The layout is fixed:
   `docs/18_blueprint_conventions.md` section 2.

3. **Tenant isolation is two layers.** SQLAlchemy filters SELECTs.
   Postgres RLS enforces the same at the DB. Do not bypass either.
   See `docs/07_multi_tenancy.md`.

4. **Every write to a sensitive table is audited.** The listener in
   `app/core/security/audit.py` picks it up automatically. If you add
   a new table that needs auditing, add it to `AUDITED_TABLES` there.

5. **Read before commit.** Tests must pass. Lint must be clean.

### Before you commit

    # Lint and format
    ruff check app tests
    ruff format --check app tests

    # Security scan
    bandit -r app -ll -q
    pip-audit

    # Full test suite
    $env:FLASK_ENV = "test"
    $env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
    pytest -q --cov=app --cov-report=term-missing

CI enforces a 70% coverage minimum. A plain `pytest -q` takes
several minutes; the coverage variant adds a few more. The time is
dominated by `engine.dispose()` in the central test wipe, called
twice per test — safe to drop if the runtime becomes painful. See
`docs/14_runbook.md` §3.4 for the tradeoff.

To check docs against disk:
    python ops/scripts/check_docs.py

### Adding a new module

See `docs/18_blueprint_conventions.md` section 17 for a 15-minute
worked example.

### Adding a migration

    flask db migrate -m "short description"
    # Inspect the generated file under migrations/versions/
    # Fix anything the autogenerate got wrong.
    flask db upgrade

**If `flask db upgrade` silently fails** (rare; see
`docs/14_runbook.md`), use the Python API wrapper:

    python ops\scripts\migrate.py

---

## Contributing

See `CONTRIBUTING.md`. In brief:

- Branch from `main`.
- One logical change per PR.
- Tests must pass. Coverage must not drop.
- Run `ruff format` before committing.
- ADR required for anything that changes the design.

---

## Security

See `SECURITY.md` for the vulnerability disclosure policy.

**Never commit:**

- `.env`
- Any secret, key, token, or password
- Any real member data (NIN, phone, address)

**Never log:**

- `password_hash`, `totp_secret`
- `nin_enc`, `phone_enc`
- Any raw PII

Gitleaks runs as a pre-commit hook and in CI. If it fires, fix the
commit — do not bypass.

---

## License

See `LICENSE`.

---

## Contact

- **Repo:** https://github.com/oyomthorm/sacco-mis (private)
- **Issues:** GitHub Issues