# Runbook — Dev Environment

Day-to-day workflow, common tasks, and troubleshooting for local
development on PostgreSQL 17.

For production operations (K8s, RDS, backups, incident response), see
`docs/14b_runbook_prod.md` (breach notification section landed in Phase 9.2a; other sections in Phase 11).

---

## 1. Prerequisites

- PostgreSQL 17 running as a Windows service (`postgresql-x64-17`)
- Python 3.13 installed at
  `C:\Users\<you>\AppData\Local\Programs\Python\Python313\`
- PowerShell 5.1 or later
- The repo at `D:\Dev_Apps\sacco_mis` (or wherever you cloned it)

Verify:

    Get-Service -Name postgresql-x64-17
    py -3.13 --version
    psql --version

---

## 2. One-command setup (recommended)

From a fresh clone on Windows:

    powershell -ExecutionPolicy Bypass -File ops\scripts\setup-dev.ps1

This script is idempotent. It verifies Python 3.13 and PostgreSQL 17,
creates the `sacco` role and both databases, enables extensions, sets
up `.venv`, installs dependencies, copies `.env.example` to `.env`,
and runs migrations + seeding. Safe to re-run at any time.

Companion scripts:

- `ops/scripts/reset-dev-db.ps1` — wipe and rebuild `sacco_dev`.
- `ops/scripts/reset-test-db.ps1` — wipe `sacco_test`.

The sections below (2b.1–2b.4) are the manual equivalent.

---

## 2b. Manual setup

### 2b.1 One-time: create role + databases

    psql -U postgres -h localhost -p 5432

Inside psql:

    CREATE ROLE sacco WITH LOGIN PASSWORD 'sacco';
    CREATE DATABASE sacco_dev  OWNER sacco;
    CREATE DATABASE sacco_test OWNER sacco;

    \c sacco_dev
    GRANT ALL ON SCHEMA public TO sacco;
    ALTER SCHEMA public OWNER TO sacco;

    \c sacco_test
    GRANT ALL ON SCHEMA public TO sacco;
    ALTER SCHEMA public OWNER TO sacco;
    \q

### 2b.2 One-time: enable extensions

    psql -U postgres -h localhost -p 5432 -d sacco_dev  -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
    psql -U postgres -h localhost -p 5432 -d sacco_test -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

### 2b.3 One-time: venv + deps

    cd D:\Dev_Apps\sacco_mis
    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements\dev.txt

### 2b.4 One-time: `.env`

    copy .env.example .env
    notepad .env

Confirm these lines:

    FLASK_ENV=dev
    FLASK_APP=app:create_app
    DATABASE_URL=postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev
    SECRET_KEY=dev-secret-change-me
    JWT_SECRET_KEY=dev-jwt-change-me
    ENCRYPTION_KEY=dev-enc-key-change-me
    BASE_DOMAIN=localhost

---

## 3. Daily workflow

### 3.1 Open a shell

    cd D:\Dev_Apps\sacco_mis
    .\.venv\Scripts\Activate.ps1
    $env:FLASK_ENV = "dev"
    $env:FLASK_APP = "app:create_app"

### 3.2 Run the app

    flask run --host 127.0.0.1 --port 8000 --debug

Open:

- Login: http://127.0.0.1:8000/auth/login?__tenant=demo
- Credentials: `admin` / `demo-password-1`

### 3.3 Stop the app

`Ctrl+C` in the terminal.

### 3.4 Run tests

    $env:FLASK_ENV = "test"
    $env:TEST_DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_test"
    pytest -q

Expected: **1776 passed, 1 skipped**.

The 1 skip is a documented empty parametrize in
`test_platform_ui_smoke.py` (`PLATFORM_POST_ROUTES` is
intentionally empty until per-route form fields are verified).

Runtime varies with hardware and cache state. The Phase 4 close
measurement was 573s for the then-1370-test suite. A 2026-10-19
run of the same 1370-test regression subset measured 860s on this
machine; the full 1695-test suite will run longer still. The
dominant cost is `engine.dispose()` in the central test wipe,
called twice per test (~2848 pool flushes at 1695 tests). If the
runtime becomes painful, drop `_db.engine.dispose()` from `_wipe()`
in `app/conftest.py` and keep only `_db.session.remove()` — the
suite stays green and runs substantially faster, at the cost of
the `ResourceWarning`s that are currently suppressed.

Historical note: an earlier version of the local `_clean_ui_smoke`
fixture in `test_ui_smoke.py` used a bare-cursor `SET LOCAL` that
the `before_cursor_execute` listener overwrote on the next
statement, so every DELETE ran under RLS and deleted nothing.
Fixed during Phase 4 Part 4 by switching to
`set_platform_admin(True)` + `db.engine.begin()`. The bug never
lost test data — the central wipe in `conftest.py` was still
working — but the local wipe was executing ~400 no-op DELETEs per
run.

Run only the unit tests:

    pytest tests/unit -v

Run only the security tests:

    pytest tests/security -v

Run only the health tests:

    pytest app/health/tests -v

### 3.5 Run tests with coverage

    pytest -q --cov=app --cov-report=term-missing

CI enforces a **70% minimum**. To check the gate locally:

    pytest -q --cov=app --cov-report=term-missing --cov-fail-under=70

Generate an HTML report:

    pytest -q --cov=app --cov-report=html
    Start-Process htmlcov\index.html

### 3.6 Run a single test

    pytest tests/security/test_rls_enforced.py -v

### 3.7 Lint and format

    ruff check app tests
    ruff format --check app tests

Auto-fix:

    ruff check --fix app tests
    ruff format app tests

### 3.8 Security scan

    bandit -r app -ll -q
    pip-audit

### 3.9 Run the Celery worker + Beat (Phase 7)

Phase 7 added Celery for the SMS pipeline. Two processes run alongside
the Flask app:

**Worker (delivers queued SMS, runs scans):**

    celery -A app.extensions:celery_init_app worker -Q notify,batch,reports -l info

**Beat (schedules the recurring scans):**

    celery -A app.extensions:celery_init_app beat -l info

Beat fires two entries from `app/extensions.py`:
- `dispatch-due-sms` every 60s — scans sms_outbox for pending rows
  whose scheduled_for has passed, dispatches deliver_sms per row.
- `dispatch-meeting-reminders` daily at 06:00 Africa/Kampala — scans
  group_meetings for tomorrow's date, enqueues meeting_reminder per
  member.

Without the worker, enqueued rows accumulate as `status='pending'` and
nothing sends. Without Beat, queued rows never get dispatched even if
the worker runs. In dev, start both in separate terminals; in prod both
are separate deployments (see ops/).

Bypass Celery entirely for a manual dispatch in dev:

    python -c "from app import create_app; from app.tasks.notification_tasks import dispatch_due_sms; app = create_app('dev'); app.app_context().push(); print(dispatch_due_sms())"

---

## 4. Common tasks

### 4.1 Add a migration

After changing a model:

    flask db migrate -m "short description"

Inspect the generated file under `migrations\versions\`. Autogenerate
is a draft, not a guarantee. Fix anything wrong, then:

    flask db upgrade

### 4.2 Revert the last migration

    flask db downgrade <previous_revision>  # explicit revision; '-1' is broken in Flask-Migrate

### 4.3 See the migration graph

    flask db history
    flask db heads
    flask db current

### 4.4 Merge multiple heads

If `flask db heads` shows more than one revision:

    flask db merge -m "merge heads" heads
    flask db upgrade

### 4.5 Reset the dev database

    powershell -ExecutionPolicy Bypass -File ops\scripts\reset-dev-db.ps1

Or manually:

    psql -U postgres -h localhost -p 5432 -d postgres -c "DROP DATABASE sacco_dev;"
    psql -U postgres -h localhost -p 5432 -d postgres -c "CREATE DATABASE sacco_dev OWNER sacco;"
    psql -U sacco -h localhost -p 5432 -d sacco_dev -c "GRANT ALL ON SCHEMA public TO sacco; ALTER SCHEMA public OWNER TO sacco;"
    psql -U postgres -h localhost -p 5432 -d sacco_dev -c "CREATE EXTENSION IF NOT EXISTS pgcrypto; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

    $env:FLASK_ENV = "dev"
    $env:FLASK_APP = "app:create_app"
    flask db upgrade

    # Modern one-command path (platform + demo + vsla-demo):
    flask demo-reset --fresh

    # Or manual bootstrap only:
    # flask seed-platform
    # flask seed-demo-tenant

### 4.6 Reset the test database

    powershell -ExecutionPolicy Bypass -File ops\scripts\reset-test-db.ps1

The schema is created by pytest fixtures on the next test run.

### 4.7 Check RLS status

    psql -U sacco -h localhost -p 5432 -d sacco_dev -c "SELECT tablename, rowsecurity FROM pg_tables WHERE schemaname='public' ORDER BY tablename;"

Expected as of migration head `0060_egress_events`:

**RLS = `t`** — 65 tables:

- Phase 0–1: `tenant_configs`, `tenant_feature_flags`, `branches`,
  `users`, `user_sessions`, `password_resets`, `recovery_codes`,
  `gl_accounts`, `subscriptions`, `invoices`, `invoice_lines`,
  `payments`
- Phase 2: `members`, `next_of_kin`, `beneficiaries`,
  `member_documents`
- Phase 3: `journal_entries`, `journal_lines`, `savings_products`,
  `savings_product_rates`, `savings_accounts`, `savings_transactions`,
  `share_products`, `share_accounts`, `share_transactions`,
  `cash_sessions`, `cash_movements`, `dividend_declarations`,
  `dividend_allocations`
- Phase 4: `bank_accounts`, `loan_products`, `loan_product_rates`,
  `loan_product_fees`, `loan_applications`, `loan_guarantors`,
  `loans`, `loan_schedule`, `loan_transactions`, `loan_provisions`
  - Phase 5: `bank_statement_imports`, `bank_statement_lines`,
    `bank_reconciliations`, `journal_adjustments`, `accounting_periods`
  - Phase 6: `group_cycles`, `group_meetings`, `group_attendance`,
    `group_meeting_entries`, `group_fines_catalog`, `group_fines_applied`,
    `group_positions`, `group_loans`, `group_loan_repayments`,
    `group_shareout_runs`, `group_shareout_payouts`, `group_fund_transactions`
  - Phase 7: `sms_outbox`, `sms_delivery_log`, `notification_preferences`,
    `sms_usage`
  - Phase 9.2a: `member_dsr_requests`, `member_pii_escrow`,
    `anomaly_alerts`, `anomaly_alert_events`, `egress_events`

**RLS = `f`** — 9 tables:

| Table | Why no RLS |
|---|---|
| `tenants` | Root table; tenants are addressed by ID, not scoped by one |
| `tenant_domains` | Migration `0028` (ADR-0040) — resolver reads it before any tenant context exists |
| `roles` | Migration `0005` (ADR-0011) — system catalogue, `tenant_id IS NULL` |
| `audit_log` | Migration `0024` — global hash chain across all tenants |
| `plans` | Platform catalogue |
| `plan_features` | Platform catalogue |
| `tenant_signups` | Platform staging (pre-tenant) |
| `impersonation_sessions` | Platform-scoped |
| `alembic_version` | Alembic internal |

To confirm the two that changed: `SELECT relname, relrowsecurity
FROM pg_class WHERE relname IN ('audit_log', 'tenant_domains');`
should show `f` for both. The original `audit_log` policy was
dropped in `0024`; the original `tenant_domains` policy was disabled
in `0028` (it remains defined but is inert — see
`SELECT polname FROM pg_policy WHERE polrelid = 'tenant_domains'::regclass`).

On `loans`, `loan_schedule`, and `loan_transactions`, the policy
was created by `0033_loans` with a two-branch form that omitted
the platform-admin bypass and the `NULLIF` guard. `0034_loans_hardening`
drops and recreates all three policies in the three-branch form
matching `conftest._apply_rls`:

```sql
USING (
    current_setting('app.is_platform_admin', true) = 'true'
    OR tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::bigint
)
```

Confirm with:

```powershell
psql -U sacco -h localhost -d sacco_dev -c "SELECT polname, pg_get_expr(polqual, polrelid) FROM pg_policy WHERE polrelid IN ('loans'::regclass, 'loan_schedule'::regclass, 'loan_transactions'::regclass);"
```

Each expression should contain is_platform_admin and NULLIF.
`loan_provisions`, added by `0037_loans_provisioning` (Phase 4
Part 8), was given the correct three-branch policy from the
start — no correction migration was needed.

### 4.8 Query data as the app sees it (tenant-scoped)

```powershell
psql -U sacco -h localhost -p 5432 -d sacco_dev -c "SET app.current_tenant = 1; SELECT id, username FROM users;"
```

Without the SET, RLS hides every row.

### 4.9 Query data as the superuser (bypasses RLS)

```powershell
psql -U postgres -h localhost -p 5432 -d sacco_dev -c "SELECT id, username, tenant_id FROM users;"
```

Use only for debugging.

### 4.10 Wipe bytecode caches

Sometimes .pyc files hide changes after moving or renaming modules:

```powershell
Get-ChildItem -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Recurse -Include *.pyc | Remove-Item -Force -ErrorAction SilentlyContinue
```

### 4.11 Commit

```powershell
git status
git add .
git commit -m "feat: describe change"
git push
```

Never commit .env. If it appears in git status, check
.gitignore.

## 5. Migration chain

Current linear chain, single head. Verify with flask db heads.

| Revision | Purpose |
|---|---|
| 0001_initial | Tenancy, identity, audit schema |
| 0002_rls_policies | Enable RLS on tenant-scoped tables |
| 0003_audit_log | audit_log table + RLS |
| 0004_gl_accounts | gl_accounts table + RLS |
| 0005_roles_no_rls | Remove RLS from roles (ADR-0011) |
| 0006_plans | plans, plan_features, subscriptions |
| 0007_billing | invoices, invoice_lines, payments |
| 0008_tenant_signups | tenant_signups staging table |
| 0009_billing_hardening | invoice_lines.quantity cast to INTEGER |
| 0010_platform_admin | Nullable tenant_id; impersonation_sessions; platform_admin role |
| 0011_recovery_codes | recovery_codes table + RLS |
| 0012_members | members, next_of_kin, beneficiaries, member_documents |
| 0013_uploaded_by_nullable | member_documents.uploaded_by nullable |
| 0014_phone_hash_index | Index on (tenant_id, phone_hash) |
| 0015_gender_widen | members.gender widened |
| 0016_branch_columns | branches.address, branches.phone |
| 0017_gl_core | journal_entries, journal_lines |
| 0018_savings | Four savings tables |
| 0019_shares | Three shares tables |
| 0020_cash | cash_sessions, cash_movements |
| 0021_cash_gl_accounts | Backfill 4030/5050 |
| 0022_cash_variance_check | Relax variance CHECK |
| 0023_dividends | dividend_declarations, dividend_allocations |
| 0024_audit_log_no_rls | Drop RLS on audit_log |
| 0025_tenant_columns | Reserve country_code, entity_type, parent_tenant_id on tenants (ADR-0038) |
| 0026_bank_accounts | Reserve bank_accounts (ADR-0039) |
| 0027_backfill_bank_gl | Backfill 1050 Bank - In Transit, 5051 Bank Charges |
| 0028_tenant_domains_no_rls | Disable RLS on tenant_domains (ADR-0040) |
| 0029_loan_products | loan_products, loan_product_rates, loan_product_fees + RLS |
| 0030_backfill_loan_gl | Backfill 1090, 2050, 5060 |
| 0031_loan_applications | loan_applications, loan_guarantors + RLS |
| 0032_loan_approval_threshold | loan_products.approval_threshold (ADR-0032 §D1) |
| 0033_loans | loans, loan_schedule, loan_transactions + RLS |
| 0034_loans_hardening | Status/kind CHECKs, UNIQUE (tenant_id, application_id), FK SET NULL, RLS policy fix on the three loan tables |
| 0035_loans_accrual | loans.last_accrued_date, loans.interest_accrued_unposted; ck_loan_transactions_kind += 'interest_accrual' |
| 0036_loans_penalty | loans.days_past_due, penalty_rate_per_day, penalty_accrued_unposted, penalty_accrued_total, last_penalty_date, grace_days, penalty_cap_percent; loan_products.grace_days, penalty_cap_percent; ck_loan_transactions_kind += 'penalty_accrual' |
| 0037_loans_provisioning | loan_provisions table; loans.status_reason, status_reason_code, status_changed_at |
| 0038_fix_gl_account_types | Fix seeded `gl_accounts` types: 1090 `ASSET`→`asset`, 2050 `LIABILITY`→`liability`, 5060 `EXPENSE`→`income` (Phase 5 Part 1 — Phase 4 seed-bug fix; see `docs/23_handoff.md` §4.10) |
| 0039_bank_reconciliation | `bank_statement_imports`, `bank_statement_lines`, `bank_reconciliations` + RLS (Phase 5 Part 2) |
| 0040_journal_adjustments | `journal_adjustments` review-queue table + RLS (Phase 5 Part 3) |
| 0041_journal_adjustment_lines | `journal_adjustments.lines` JSONB staging column (Phase 5 Part 3) |
| 0042_period_close | `accounting_periods` table (strict RLS) (Phase 5 Part 4) |
| 0043_bank_gl_codes | `ux_bank_accounts_tenant_gl_active` partial unique index (Phase 5 Part 5) |
| 0044_group_cycles_meetings | 7 group tables: cycles, meetings, attendance, meeting_entries, fines_catalog, fines_applied, positions (Phase 6, ADR-0047) |
| 0045_group_loans | 2 group tables: group_loans, group_loan_repayments (Phase 6) |
| 0046_group_shareout_funds | 3 group tables: shareout_runs, shareout_payouts, fund_transactions (Phase 6) |
| 0047_sms_delivery | 4 SMS tables: sms_outbox, sms_delivery_log, notification_preferences, sms_usage (Phase 7, ADR-0049) |
| 0048_sms_outbox_feature_disabled | Extends ck_sms_outbox_status with 'feature_disabled' (Phase 7) |
| 0049_rls_pa_branch | RLS platform_admin branch on the 16 Phase 6/7 tables via ALTER POLICY (Phase 7.4e) |

Head is `0060_egress_events`. Single line from `flask db heads`.

If more than one head is shown, see section 4.4 (merge).

## 6. How RLS context is set

Every tenant-scoped query must run with app.current_tenant set on
its Postgres session. Three places do this:

### 6.1 Per request — before_request

app/__init__.py:_install_request_hooks resolves the tenant and
issues SET LOCAL once per request.

### 6.2 Before every statement — before_cursor_execute on Engine

app/core/models/base.py registers a listener on Engine that
re-issues SET LOCAL app.current_tenant,
SET LOCAL app.is_platform_admin, and SET LOCAL app.enc_key
before every statement. This fires on the exact connection the
statement will use, so the setting and the statement share a
transaction.

app.enc_key is what crypto.py's pgp_sym_encrypt /
pgp_sym_decrypt calls read (`current_setting('app.enc_key')`).
Without it, every encrypt or decrypt raises
`unrecognized configuration parameter "app.enc_key"`. The key is
config-sourced (`ENCRYPTION_KEY` in app.config), never derived
from user input; single-quote escaping is defence-in-depth.
Added in the Phase 4 post-close hardening pass.

Why not after_begin or do_orm_execute: both fire in contexts
that may not see the current contextvar, or on a different connection
than the pending statement. See
docs/07_multi_tenancy.md section 3.2 for the full discussion.

### 6.3 On connection checkout — PoolEvents.checkout

Added in Phase 1 Part 11. When a connection is retrieved from the
pool, app/core/models/base.py issues a plain (session-scoped)
SET app.is_platform_admin = 'false' and SET app.current_tenant = ''.
This ensures a connection never carries a stale flag from a previous
checkout into a new request.

### 6.4 Explicitly, in provisioning

app/core/tenancy/provisioning.py:provision_tenant sets both the
contextvar and SET LOCAL before writing tenant-scoped rows.

### 6.5 In tests

app/conftest.py provides a use_tenant context manager and
reapplies RLS policies on the test DB via _apply_rls().

## 7. Troubleshooting

### 7.1 ModuleNotFoundError: No module named 'app'

Confirm pyproject.toml has:

[tool.pytest.ini_options]
pythonpath = [".", "app"]
7.2 fixture 'app' not found, or autouse fixtures not firing for tests under tests/

Fixtures live in app/conftest.py (visible to app/**/tests/) and
are re-exported by tests/conftest.py.

tests/conftest.py must list fixtures BY NAME, not use import *.
Python's from module import * skips every name starting with an
underscore (unless the source module defines __all__). Four autouse
fixtures in app/conftest.py are underscore-prefixed:

_reset_tenancy_context
_reset_rls_session_vars
_reset_feature_flags
_wipe_tenant_tables

A star import silently drops all four. Tests under tests/ then run
with no central wipe at all — rows from one test survive into the
next, and any count == N assertion on a table fails with the count
from all prior tests (typically 1000+). Tests under app/**/tests/
inherit directly from app/conftest.py and are unaffected.

This asymmetry caused a multi-hour debugging session during Phase 4
Part 2, when the loan test files were the first to rely solely on the
central wipe. The fix is an explicit import list in
tests/conftest.py; see the file for the current shape.

When a new autouse fixture lands in app/conftest.py — for a
future phase, say — add it to tests/conftest.py's explicit list by
name. Otherwise tests under tests/ will not use it.

Symptom to recognise: test_member_import.py, test_member_search.py,
test_members_crud.py all show member counts of 1000+ when run in
the full suite, but pass individually. The pattern is "individual
test files are correct; the suite as a whole is not" — and the root
cause is not in those test files.
7.3 psycopg.errors.InsufficientPrivilege: new row violates row-level security policy

A write occurred without app.current_tenant set.

    App code: check before_request in app/__init__.py.

    Provisioning: provision_tenant should set context before writes.

    Tests: use the use_tenant context manager.

    Scripts: set the context manually, or run as superuser.

If the write is from the platform admin context (impersonation,
platform-level operations), call set_platform_admin(True) before
the write. The before_cursor_execute listener in
app/core/models/base.py reads that contextvar and issues
SET LOCAL app.is_platform_admin = 'true' before every ORM
statement, on the exact connection the statement will use.

Do not issue SET LOCAL directly from inside code whose
contextvar is False. The listener re-stamps
SET LOCAL app.is_platform_admin = 'false' before each subsequent
statement, overriding the manual set. The write then fails RLS with
no error trace pointing at the SET LOCAL — it looks like the write
simply vanished. This was the root cause of a wipe that silently
deleted nothing during Phase 4 Part 2. The fix is
set_platform_admin(True): the listener honours the contextvar and
issues SET LOCAL 'true' for every statement the surrounding
transaction makes.

Cross-tenant reads from raw SQL connections are the exception: a
connection that bypasses the ORM does not fire the listener, so a
raw connection must issue SET LOCAL inside an explicit
transaction block (BEGIN, SET LOCAL, queries, COMMIT). The
same rule applies to writes from db.engine.raw_connection() used
by migration scripts and the CLI.
7.4 syntax error at or near "$1" on SET LOCAL

Postgres does not accept bind parameters in SET. Use:

db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tid)}"))

See ADR-0012.
7.5 invalid input syntax for type bigint: ""

Some query ran with app.current_tenant set to the empty string.
Fix: use
NULLIF(current_setting('app.current_tenant', true), '')::bigint
in RLS policies (already done in 0002_rls_policies.py and every
later migration — including the 0034_loans_hardening fix to the
three loan tables, which the original 0033_loans had omitted).
7.6 attempted relative import beyond top-level package

Too many leading dots in a relative import. Count the folders between
the file and app/. See docs/18_blueprint_conventions.md section 5.

### 7.7 NoReferencedTableError: Foreign key ... 'branches'

db.create_all() ran before the model was imported. Ensure
app/__init__.py imports every model module before return app
(see _import_models).

### 7.8 Multiple head revisions are present

Two migrations share a down_revision. Merge:

flask db merge -m "merge heads" heads
flask db upgrade
7.9 alembic.ini not found

alembic.ini must be at the repo root with
script_location = migrations.

### 7.10 No tenant resolved on the login page

The request has no tenant context. Append ?__tenant=demo to URLs,
or set BASE_DOMAIN=localhost and use demo.localhost.

### 7.11 Postgres service not running

Get-Service -Name postgresql-x64-17
Start-Service postgresql-x64-17
7.12 relation "audit_log" does not exist

The migration 0003_audit_log has not been applied. Run:

flask db upgrade

### 7.13 Coverage below 70%

The CI gate fails. Inspect the worst files:

pytest -q --cov=app --cov-report=term-missing

The Missing column lists uncovered line numbers. Add tests, then
re-run.
7.14 flask db upgrade prints nothing and the version does not advance

This is the "silent migration failure" observed on the dev database.
The migration body runs, but the DDL transaction is rolled back
without an error, and alembic_version does not advance. The
underlying cause is an interaction between Flask-Migrate's
with_appcontext wrapper and the engine returned by env.py's
get_engine().

Workaround: run the migration via the Alembic Python API:

python ops\scripts\migrate.py

The script wraps alembic.command.upgrade, which does not suffer
from the wrapper interaction. It accepts optional arguments:

python ops\scripts\migrate.py # upgrade to head
python ops\scripts\migrate.py 0010_platform_admin
python ops\scripts\migrate.py downgrade 0010_platform_admin

Guard rail: migrations/env.py now asserts that alembic_version
matches the script head after run_migrations() returns. A silent
failure raises RuntimeError instead of passing.

Note: the guard rail currently fires on every Alembic command,
including read-only ones (current, heads, history, show,
stamp). On a DB that is behind head, flask db current raises the
same RuntimeError — even though current never writes the version
and could not advance it. Confirmed on sacco_dev during Phase 4
Part 3. The next migration that touches env.py should gate the
assertion on config.cmd_opts.cmd == "upgrade" so the read-only
commands become usable again. Until then, run python ops\scripts\migrate.py first, then flask db current; the assert
passes on a DB already at head.

### 7.15 RuntimeError: Working outside of application context in a migration

Some code path is touching the DB at module import time. Move the
call inside the function that runs during the migration. See the
fix for BranchService.ensure_default() in
app/core/tenancy/provisioning.py (Phase 1 Part 9).

### 7.16 TypeError: ... got an unexpected keyword argument

A caller passes a keyword that the callee does not accept. Common
cases in this codebase:

    SubscriptionService.subscribe accepts tenant_id, plan_code,
    and the keyword-only notes. Passing an unknown keyword raises.

    FeatureService.reconcile_with_plan(plan, tenant_id=None) — a
    caller that omits tenant_id from a platform admin context will
    read the contextvar, which is empty in that context.

Check the callee's signature. Grep for the method name if the
traceback points at a call site you did not write.

### 7.17 Table 'X' is already defined for this MetaData instance

Two model classes declare the same __tablename__. This happens
during a model move (e.g. Branch from platform/tenants to
organization, or TenantFeatureFlag from platform/tenants to
features). Delete the old class — a move is a move, not a copy.

### 7.18 Feature flags look wrong across tests

The feature flag cache lives on flask.g, which is app-context
scoped. In tests, an outer app context can persist across requests.
The autouse _reset_feature_flags fixture in app/conftest.py
wipes tenant_feature_flags before and after every test and clears
the cache. If a test still sees a stale flag, check that the fixture
is applied and that its body sets the platform-admin contextvar
before the wipe.

### 7.19 SMS not dispatching

Check, in order:

1. **Feature flag.** `FeatureService.is_enabled("sms_notifications")`
   must return True. The flag is plan-gated (minimum_plan="standard");
   trial tenants on free plan have it off by default. Flip via
   `/features` (tenant admin) or ORM insert for testing.

2. **Celery worker running.** `ps` or `docker ps` — is the worker
   process alive? Check the worker log for errors.

3. **Celery Beat running.** Even with a worker up, no rows dispatch if
   Beat isn't firing dispatch_due_sms. Beat log should show
   `Scheduler: Sending due task dispatch-due-sms` every 60s.

4. **Quota exhausted.** Row status will be `quota_exceeded`. Check
   `/notifications/usage` — current month's `sent_count + failed_count`
   vs plan cap.

5. **Opt-out at send time.** Row status `skipped_opt_out` for
   non-critical events when the member opted out via
   `/notifications/preferences`.

6. **Gateway not configured.** `AFRICASTALKING_USERNAME` or
   `AFRICASTALKING_API_KEY` unset in config. Adapter returns
   `gateway_not_configured` without touching the network. Check
   `sms_delivery_log` for the error message.

7. **`last_error` column.** The `sms_outbox.last_error` field carries
   the most recent failure reason. `/notifications/log` shows it in the
   last column.
   
### 7.20 SMS outbox retention & credential handling

`sms_outbox.context_json` holds the template's render inputs. For
`member_otp` that's the 6-digit code; for `guarantor_consent` it's
the raw consent URL with its plaintext token. Both are credential-
bearing — a DB read of `sms_outbox` for these template codes grants
the same access as intercepting the SMS.

`/notifications/log` shows `context_json` verbatim. Restrict that
view to platform-admin. When pruning old rows, treat `member_otp`
and `guarantor_consent` bodies the same way — purge on delivery + a
short retention window (24h is generous; the tokens expire at 1h
and 7d respectively). Do not archive these bodies to analytics.

Any new SQL reading `context_json` for these template codes is a
security-sensitive change: review it as carefully as adding a new
SMS template.

## 8. File locations quick reference

| Thing | Path |
|---|---|
| App factory | app/__init__.py |
| Config | app/config.py |
| Extensions | app/extensions.py |
| Tenancy | app/core/tenancy/ |
| Security | app/core/security/ |
| Audit listener | app/core/security/audit.py |
| RBAC | app/core/security/rbac.py |
| Feature decorator | app/core/security/features.py |
| Base models | app/core/models/base.py |
| UTC helper | app/core/utils/dates.py |
| Tenant model | app/platform/tenants/models.py |
| Identity models | app/tenants/identity/models.py |
| Organization models | app/tenants/organization/models.py |
| Features models | app/tenants/features/models.py |
| Audit model | app/tenants/audit/models.py |
| Accounting model | app/tenants/accounting/models.py |
| Migrations | migrations/versions/ |
| Migration workaround | ops/scripts/migrate.py |
| CLI | app/cli.py |
| Test fixtures | app/conftest.py + tests/conftest.py |
| Factories | tests/factories/ |
| Unit tests | tests/unit/ |
| Integration tests | tests/integration/ |
| Security tests | tests/security/ |
| Dev scripts | ops/scripts/ |
| Env template | .env.example |

## 9. Shell one-liners

Set the environment for the current shell:

```powershell
$env:FLASK_ENV = "dev"
$env:FLASK_APP = "app:create_app"
$env:DATABASE_URL = "postgresql+psycopg://sacco:sacco@localhost:5432/sacco_dev"
```

Load the app context interactively:

flask shell

Inside:

```python
from app.platform.tenants.models import Tenant
from app.extensions import db
from app.core.tenancy.context import set_tenant
from sqlalchemy import text

t = Tenant.query.filter_by(slug="demo").first()
set_tenant(t)
db.session.execute(text(f"SET LOCAL app.current_tenant = {int(t.id)}"))
# now queries return tenant-scoped data

from app.tenants.identity.models import User
print(User.query.count())
```

## 10. When to stop and ask

Stop and raise an issue if you see:

    A migration that drops or renames a column on a table with data.

    A change to any RLS policy — this affects every tenant.

    A change to app/core/security/ — the crown jewels.

    A test failure that only appears on Postgres (likely a real
    multi-tenant or RLS issue).

    Anything touching tenant_id semantics.

These are the areas where a bug can affect every tenant at once.

## 11. References

    docs/07_multi_tenancy.md — RLS plumbing, pitfalls

    docs/08_security.md — security design

    docs/06_data_model.md — schema reference

    docs/18_blueprint_conventions.md — module conventions

    docs/19_implementation_document.md — full design

    docs/23_handoff.md — current state

    ops/scripts/migrate.py — migration workaround

## Member portal testing (web + Flutter)

### PWA offline testing

*Phase 8.5 scope. Manual test matrix -- cannot be exercised in pytest.*

**Prerequisites:**
- Modern browser with Service Worker + IndexedDB (Chrome, Edge,
  Firefox, Safari 16.4+).
- Portal served over HTTPS or localhost (service workers require a
  secure context).
- Dev: `python -m flask --app app run` on `localhost:5000`, then
  visit `http://acme.localhost:5000/portal/login`.

**8.5a -- Installability**

- [ ] DevTools -> Application -> Manifest: all fields populated, no
      errors, two icons listed, service worker scope shown.
- [ ] DevTools -> Application -> Service Workers: status is
      "activated and is running".
- [ ] DevTools -> Application -> Cache Storage: `sacco-portal-v1`
      exists and contains `/portal/login`, `/portal/manifest.json`,
      `icon-192.png`, `icon-512.png`.
- [ ] Address bar shows install icon (Chrome/Edge). Click install;
      app opens in a standalone window with the SACCO icon.
- [ ] Clear all site data. Reload `/portal/login`. SW re-registers
      automatically, cache repopulates within 1-2 seconds.
- [ ] Check console for SW registration errors -- should be none.

**8.5b -- Queue write capture (later)**

*To be added when IndexedDB queue lands. Expected:*
- Offline: submit a loan application. Queue grows by 1.
- Reload while offline: queue survives (IndexedDB, not sessionStorage).
- Reconnect: queue drains automatically.

**8.5c -- Sync on online event**

*Manual verification matrix. Run before the 8.5 docs-close commit.
Cannot be exercised in pytest (JS + IndexedDB + fetch).*

- **Offline submit -> reconnect -> drain in order.** Go offline
  (DevTools -> Network -> Offline). Submit N loan applications. Check
  IndexedDB `sacco-portal` -> `queue`: N rows, `status: 'pending'`,
  IDs ascending. Go online. Within ~1 s of the `online` event, queue
  length returns to 0 and N applications appear on the loans list.
- **409 replay treated as success.** With one queued item, submit the
  same `idempotency_key` from the console first (gets 201), then come
  online. Drain sees 409, removes the item, no duplicate application.
- **5xx backoff, 3 attempts max.** Stop Flask (browser stays online).
  Call `SaccoPWA.drain()` from console. Backend 500 -> item
  `attempts: 1`, a retry is scheduled with `setTimeout`. If backend
  stays down, after 3 attempts the item is `status: 'failed'`, kept
  in queue for 8.5d's manual retry UI.
- **401 leaves pending (no data loss).** Log out, call
  `SaccoPWA.drain()` from console. Queue untouched, no attempt
  consumed. Log back in, call again -> submits.
- **Login-page guard.** With one pending item, navigate to
  `/portal/login`. Call `SaccoPWA.drain()`. Returns
  `{skipped: 'unauthenticated-page'}`, queue untouched.
- **Concurrent drain is a no-op.** Call `SaccoPWA.drain()` twice in
  one tick with one pending item. Second returns
  `{skipped: 'already-draining'}`. Item submits once.

**8.5d -- Loan-apply offline UX**

*Manual verification matrix. Run alongside the 8.5c matrix before the
8.5 docs-close commit. Cannot be exercised in pytest (JS + IndexedDB
+ navigator.onLine).*

- **Badge hidden when queue empty.** Load `/portal/loans` with an
  empty queue: no badge next to "Loans", no retry button, no offline
  banner. Visually identical to the page before 8.5d.
- **Badge shows pending count when queue non-empty.** Go offline
  (DevTools -> Network -> Offline). Submit 2 loan applications.
  Return to `/portal/loans`. Badge reads "2 queued" next to "Loans".
  Offline banner is visible. Retry button is visible but disabled.
- **Reconnect hides banner, enables retry, drains.** Go online.
  Banner disappears within one event tick. Retry button becomes
  enabled. Because 8.5c's `online` listener also fires `drain()`,
  the queue will likely empty before the retry button can be
  clicked; the badge hides when the count reaches 0.
- **Manual retry drains on demand.** With one pending item and the
  browser offline, click retry -> it is disabled, no-op. Go online,
  queue a second item before the automatic drain fires (or stop
  Flask to force a 5xx hold), click retry -> `SaccoPWA.drain()`
  is invoked; on resolve the badge refreshes to the new count.
- **No auto-reload after successful drain.** After drain succeeds,
  the loan list is NOT auto-refreshed; applications created
  server-side by the drain do not appear until the user navigates
  or refreshes. Intentional (Q3 decision, 8.5d commit): avoids a
  jarring reload on the 'online' event path and keeps 8.5d
  strictly the indicator phase. A follow-up may add a "list
  changed, refresh" toast; not this commit.
- **No-JS fallback.** With JS disabled, the loans page shows no
  badge, no banner, no retry button -- visually identical to the
  page before 8.5d. (Same posture as 8.5b's native-form fallback.)


### Web portal

1. `flask run`
2. Open `http://localhost:5000/portal/login?__tenant=demo`
3. Get OTP from flask shell: `SmsOutbox.query.filter_by(template_code="member_otp").order_by(SmsOutbox.id.desc()).first().context_json["code"]`
4. Enter code -> dashboard

### Watch OTPs live

Instead of running a shell query after every login attempt, run this
in a third terminal alongside Flask and Flutter:

    python ops/scripts/watch_otp.py

Polls sms_outbox every 1.5s and prints each new member_otp row.
Trigger a login; copy the code straight from the watcher terminal.

    python ops/scripts/watch_otp.py --all        # replay history
    python ops/scripts/watch_otp.py --from-id N  # start from row N

Read-only. Platform-admin context. Dev only. Ctrl+C to stop.


### Flutter web (Chrome)

Requires Flask + dev CORS enabled (see `app/__init__.py`).

    cd sacco_mobile
    flutter run -d chrome --web-port=8080

Port must be 8080. Different port needs an `app/__init__.py` CORS edit.

### Flutter Android (mock)

Use `MockApiClient()` in `main.dart`. No backend needed.

### Flutter Android (real backend)

Via adb reverse:

    adb reverse tcp:5000 tcp:5000
    # in lib/config.dart: baseUrl = "http://localhost:5000"
    flutter run -d <device>

Via emulator:

    # in lib/config.dart: baseUrl = "http://10.0.2.2:5000"
    flutter run -d emulator-5554

### Common Android build failures

- `Package ndk not found`: install NDK 28.2.13676358 via SDK Manager -> SDK Tools -> NDK (Side by side) -> Show Package Details.
- `Could not close incremental caches ... different roots`: PUB_CACHE and project on different drive. Add `kotlin.incremental=false` to `android/gradle.properties`.
- First build 20-30 min (Gradle downloads); subsequent builds 60-90s.

