> **HISTORICAL — demo-tenants context, not applicable to this fork**
>
> The origin product seeded 4 demo tenants (`demo-sacco`, `demo-vsla`,
> `demo-moneylender`, `demo-hybrid`). This fork seeds `demo-vsla` only
> (see commit `8818753`).

# Demo Tenants

Reference for the four seeded demo tenants on `sacco_dev`. Login URLs,
credentials, expected data state, and how to recreate them.

Last updated: 2026-10-24.

## Quick reference

All passwords are `demo-password-1`. Base URL is `http://127.0.0.1:8000`.

| Slug | Edition | Data | Login URL |
|---|---|---|---|
| `demo` | SACCO | Full: 50 members, 2 loans, 3 cash movements, 1 bank import | `http://127.0.0.1:8000/auth/login?__tenant=demo` |
| `vsla-demo` | Group | Full: 20 members, cycle active, 3 open loans, funds | `http://127.0.0.1:8000/auth/login?__tenant=vsla-demo` |
| `sacco-shell` | SACCO | Shell: 1 admin, GL chart, products. No members or transactions. | `http://127.0.0.1:8000/auth/login?__tenant=sacco-shell` |
| `vsla-shell` | Group | Shell: 1 admin, branch. No members, cycles, or meetings. | `http://127.0.0.1:8000/auth/login?__tenant=vsla-shell` |

## Member portal

Members sign in via OTP at:

    http://127.0.0.1:8000/portal/login?__tenant=<slug>

Enter the member number, receive a 6-digit code by SMS, then enter
the code on the verify page. In dev with `AfricaTalkingAdapter`
unconfigured, the code lives in `sms_outbox.context_json["code"]`;
query from flask shell:

    from app.tenants.notifications.models import SmsOutbox
    row = SmsOutbox.query.filter_by(template_code="member_otp").order_by(SmsOutbox.id.desc()).first()
    row.context_json["code"]

`demo` (SACCO) and `vsla-demo` (Group) have members seeded and can
be used to exercise the portal end-to-end.

### Flutter member app

Flutter client at `sacco_mobile/` (gitignored) targets the JSON bridge at `/portal/api/*` (ADR-0050 R6).

- Build: `flutter build apk --debug`
- Chrome: `flutter run -d chrome --web-port=8080` (port 8080 matches dev CORS; different port needs app/__init__.py edit)
- Phone: `adb reverse tcp:5000 tcp:5000` + `baseUrl = "http://localhost:5000"`
- Emulator: `baseUrl = "http://10.0.2.2:5000"`
- Mock mode: swap `HttpApiClient()` for `MockApiClient()` in `lib/main.dart`

OTP retrieval same as web: `sms_outbox.context_json["code"]` from flask shell.


## Users per tenant

| Tenant | Username | Role |
|---|---|---|
| `demo` | `admin` | tenant_admin |
| `demo` | `manager1` | manager |
| `demo` | `teller1` | teller |
| `demo` | `accountant1` | accountant |
| `demo` | `auditor1` | auditor |
| `vsla-demo` | `admin` | group_chair |
| `vsla-demo` | `secretary1` | group_secretary |
| `vsla-demo` | `treasurer1` | group_treasurer |
| `sacco-shell` | `admin` | tenant_admin |
| `vsla-shell` | `admin` | group_chair |
## Expected state

### `demo` - SACCO, fully seeded

- 27 GL accounts, balanced trial balance; 177 journal entries
- 50 members, 50 savings accounts, 50 share accounts
- 1 dividend declaration (150,000.00 UGX across 50 allocations)
- 4 loan products; 5 loan applications
- **2 disbursed loans**: 1 active (150,000.00 principal, 40% repaid), 1 closed (100,000.00 fully repaid)
- 1 open cash session with **3 movements** (net +135,000.00)
- 2 bank accounts; **1 with a statement imported** (5 lines, unmatched - ready to reconcile)

### `vsla-demo` - Group, fully seeded

- 20 active members; 1 active cycle
- 19 meetings (4 closed, 1 active, 14 scheduled)
- 80 attendance rows, 80 meeting entries
- 5 loans: 2 active, 1 closed, 1 pending, 1 written_off
- 3 fines: 1 waived, 1 settled, 1 outstanding
- Social fund 7,800.00; welfare fund 3,400.00
- Cashbox 103,201.92 at meeting 4
- **No shareout run** - cycle still active (see "Known limitations")

### `sacco-shell` - SACCO, provisioned only

- 26 GL accounts, 4 loan products
- 0 members, 0 transactions, 0 journal entries
- Balanced trial balance (0 = 0)

### `vsla-shell` - Group, provisioned only

- 1 branch (HQ); 0 members, 0 cycles, 0 meetings, 0 loans
## How to create

Run `flask demo-reset --fresh` to wipe and reseed the two full tenants.
Then recreate the two shells (they get wiped by `--fresh`):

    flask create-tenant --slug=sacco-shell --name="SACCO Shell" --edition=sacco --admin-email=admin@sacco-shell.test --admin-password=demo-password-1
    flask create-tenant --slug=vsla-shell --name="VSLA Shell" --edition=group --admin-email=admin@vsla-shell.test --admin-password=demo-password-1

Note: I switched the code-fence style to indented code blocks because pasting backtick-fenced blocks kept triggering truncation. Both render identically in markdown.
## Known limitations

**Members CAN sign in (item 17 closed 2026-10-25).** Phase 8.1 (member
portal foundation) shipped: OTP authentication via `member_no` + 6-digit
code, portal shell at `/portal/login`, data routes (dashboard, savings,
shares, loans). No `User` row required -- session binds to `member_id`
directly via the `current_member` ContextVar (ADR-0050 §2.1 + R1.2).

**`flask state` display bugs — FIXED 2026-10-25.** Three cosmetic fixes
in `app/cli.py::register_cli.state`:

- Summary loop now shows `entity=<edition>` (`sacco`/`group`/`hybrid`);
  was `entity=?` because the field name `entity_type` doesn't exist on
  the Tenant model (correct field is `edition`).
- `sacco-shell` consistency now shows `[OK]` for `savings/member=0/0`;
  was `[MISMATCH]` because the check required `member_count > 0`.
  0/0 is trivially consistent.
- `vsla-shell` now shows `Shareout run: none` (0 cycles); was
  `none (cycle still active)` because the else branch unconditionally
  claimed an active cycle. Split into `elif active_cycle` (real active
  cycle) and `else` (no cycles at all).

**VSLA shareout demo is not seeded.** A VSLA cycle cannot close while
any loan is open (`CycleService.initiate_shareout` raises `loans_open`).
The demo shows 3 open loans - the richest loan-lifecycle state. See
resume doc item 15.
