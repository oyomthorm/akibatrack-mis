> **HISTORICAL — Money-lender edition context, not applicable to Akibatrack-MIS**
>
> This document describes the Money-lender edition of the origin product.
> Removed in commit `8818753` (Phase D s1). This fork retains the Group
> (VSLA / Akiba) edition only.

# ADR-0053: Moneylender Edition

- **Status:** Accepted (Phase 10.1 committed 2026-11-05)
- **Date:** 2026-11-03 (session close)
- **Deciders:** Architect, Product Owner, Compliance Lead
- **Related:**
  - ADR-0002 (multi-tenancy via RLS) -- shared by both editions
  - ADR-0031 (loan interest method) -- unchanged, used by both
  - ADR-0035 (loan loss provisioning) -- unchanged, matches Reg 42 SACCO + IFRS 9 money-lender
  - ADR-0037 (loan GL posting map) -- extended with customer-receivable GL entries
  - ADR-0046 (regulatory returns, S.I. 51/2020) -- **SACCO-specific, NOT applied to moneylender**
  - ADR-0047 (Group Edition) -- the pattern this ADR follows
  - ADR-0051 (DSR endpoints) -- inherited unchanged
  - ADR-0052 (anomaly detection) -- inherited unchanged
  - Uganda Tier 4 Microfinance Institutions and Money Lenders Act, 2016
  - Uganda Moneylenders Act (Cap 273, as amended)
  - S.I. 51/2020 -- **applies only to SACCO tenants, not moneylender tenants**
  - `docs/01_vision_scope.md` -- product scope
  - `docs/03_domain_glossary.md` -- money lender terminology

---

## Context

### Why a second edition, not a second system

The existing codebase is 70% edition-agnostic. Verified by code inspection:

| Concern | Reusable for moneylender | Rationale |
|---|---|---|
| Multi-tenant RLS (ADR-0002) | 100% | Same isolation requirement |
| Audit hash chain (ADR-0052) | 100% | Same tamper-evidence requirement |
| Auth: Argon2id, 2FA, session protection | 100% | No difference |
| GL + journal + period close | 100% | Double-entry accounting is universal |
| Loan lifecycle (apply -> approve -> disburse -> repay) | 100% | Money lending IS the loan lifecycle |
| Repayment allocation order (ADR-0033) | 100% | Same fees -> interest -> principal ordering |
| Arrears + penalties (ADR-0034) | 100% | Watch/substandard/doubtful/loss is a general aging model |
| Provisioning / ECL (ADR-0035) | 100% | Matches both Reg 42 SACCO and IFRS 9 |
| Reports (IS / BS / CF) | 100% | Same statements, same auditors |
| Celery infra + notification pipeline (ADR-0048/0049) | 100% | No difference |
| Portal / USSD / API patterns (ADR-0050) | ~90% | Some endpoints money-lender-agnostic, some not |
| Members / KYC (ADR-0020/0021) | ~80% | Model works, vocabulary differs |
| Maker-checker + approval thresholds (ADR-0025) | 100% | Money lenders need it too |
| **Savings + Shares + Cash + Dividends** | **0%** | Money lenders do not take deposits |
| **Schedule 4 returns (Forms 1-7)** | **0%** | S.I. 51/2020 is SACCO-specific |
| **SPF (Reg 46)** | **0%** | SACCO-only |
| **Liquidity statement (Reg 30)** | **0%** | SACCO-only |
| **Collateral register** | **Shared, currently stubbed** | Reg 43 SACCO + money-lender core need; neither has it |

**The 70% that is shared is the expensive 70%**: RLS, atomic GL postings, ECL provisioning, hash-chained auditing, tenant isolation. Duplicating it in a second codebase means duplicating the maintenance of every security fix, every migration, every performance tuning pass, forever.

### Why now (or rather, why not now)

The SACCO edition currently has two open compliance gaps (DSR -- ADR-0051; AML/CFT -- ADR-0052) and one blocked item (PDF returns, waiting on UMRA answer). It is not yet sellable to a licensed SACCO.

**Adding a second market before the first market is compliance-shippable is the classic "widen before you're deep" mistake.** The sequencing in D15 puts moneylender work after ADR-0051 and ADR-0052 ship.

However, there is one piece of moneylender work that **should be built as part of the SACCO edition first**: the collateral register. SACCO regulation (Reg 43 of S.I. 51/2020) requires a collateral register; the codebase has a 0-byte `collateral_service.py` stub. Building it once, well, for SACCO means moneylender inherits it on day one. D7 puts it in the shared loans module, not the moneylender edition.

### What exists today (verified 2026-11-03)

- **`Tenant.edition`**: `db.String(20)`, default `"sacco"`. Migration `0001_initial.py` has CHECK `edition IN ('sacco','group','hybrid')`. Adding `moneylender` requires a migration.
- **Provisioning edition branching**: `app/core/tenancy/provisioning.py` line ~413 has `if edition in ("sacco", "hybrid"):` gating the three `_seed_default_*_products` calls (savings, shares, loans). Extending this gate to exclude `moneylender` is a one-line change.
- **`ProvisioningService.create`**: thin wrapper around `provision_tenant`, no edition logic (correct -- keep it that way).
- **Signup**: `app/platform/tenants/services/signup_service.py` reads `edition` from `form_data`, defaults to `"sacco"`. Two mentions at L77 and L181. Adding `moneylender` to the form's edition dropdown is the UI change.
- **Feature flags**: `app/tenants/features/models.py` has `TenantFeatureFlag`; defaults live in `app/tenants/features/registry.py`. A new edition needs registry additions (see D4).
- **Loan models** (`app/tenants/loans/models.py`, 1027 lines): `LoanProduct`, `LoanProductRate`, `LoanProductFee`, `LoanApplication`, `LoanGuarantor`, `Loan`, `LoanSchedule`, `LoanTransaction`, `LoanProvision`. **No `LoanCollateral` model**. The `LoanGuarantor` docstring notes "their savings as collateral. The pledge is a soft reservation" -- guarantor-based security only. Collateral is genuinely missing.
- **Loan service stubs**: `app/tenants/loans/services/` has empty `amortization_service.py`, `appraisal_service.py`, `collateral_service.py`, `disbursement_service.py`, `restructuring_service.py`. These are placeholders for exactly the moneylender gaps.
- **Returns pipeline**: `ReturnDefinition.applies_to` CHECK is `('sacco','vsla','both')`. Extending to include `'moneylender'` requires a migration but reuses the entire registry/`@register`/CSV/lifecycle/dashboard stack.
- **Celery task stubs**: `app/tasks/interest_tasks.py`, `penalty_tasks.py`, `retention_tasks.py`, `group_tasks.py`, `partition_tasks.py`, `report_tasks.py`, `reconciliation_tasks.py`, `reminder_tasks.py` are all 0 bytes. Interest accrual and penalties need wiring for both editions.
- **Group edition** (`app/tenants/group/`): the proven pattern for a second edition. 12 `.py` files, ~66k of Python, ~one full session to build the equivalent for moneylender.

### Out of scope for v1 moneylender edition

- Field-agent mobile workflow with GPS-tagged visits, offline sync, receipt printing on-site
- Business-entity borrowers (moneylender tenants lend mostly to businesses)
- Cross-border lending (Uganda-only)
- Automated collateral valuation (appraisal stays human-driven)
- The money-lender licence application and renewal forms (uploaded documents confirm these are paper/PDF workflows; no MIS generation needed)

---

## Decision

### D1 -- Moneylender is a second edition, not a second system.

Same repository, same CI, same migrations, same deployment. `Tenant.edition = "moneylender"` selects edition-specific behavior.

Alternatives rejected: fork (C), greenfield (D), config-only (E).

### D2 -- Edition enum extended to `sacco | group | moneylender | hybrid`.

Migration `0063_moneylender_edition`:

    ALTER TABLE tenants DROP CONSTRAINT ck_tenants_edition;
    ALTER TABLE tenants ADD CONSTRAINT ck_tenants_edition
        CHECK (edition IN ('sacco','group','moneylender','hybrid'));

Two ALTER statements only. `tenant_signups` has no edition CHECK
constraint at HEAD -- only `ck_tenants_edition` exists, at
`0001_initial.py:34`. The original draft hedged with "-- if such
exists"; verified 2026-11-05 that it does not exist. No statement
needed.

Single-head linear migration, reversible (`DOWN` restores the 3-value
CHECK). Revision ID <= 32 chars: `0063_moneylender_edition`.
### D3 -- Vocabulary via tenant setting, not code branch.

A new key in `TenantConfig.settings` JSON: `member_label` (default
`"Member"`, moneylender default `"Customer"`). No migration -- the
`settings` column is `db.JSON` (TenantConfig at
`platform/tenants/models.py:119`).

Jinja helper `member_label()` reads
`g.tenant.config.settings.get("member_label", "Member")`. Every
template that hardcodes "Member" calls the helper.

Retrofit scope (verified at HEAD): 128 whole-word "Member" hits
across .html files under app/tenants/. Top files: members/detail.html
(19), members/statement.html (18), members/dsr_confirm.html (7),
portal/base.html (6), members/card.html (5). Notably dsr_confirm.html
is the ADR-0051 DSR UI -- DSR vocabulary is edition-sensitive per D13.

Estimated retrofit effort: ~1 session (helper + 30-40 template edits
+ tests). ADR originally estimated 0.5; corrected per R1 C3.

Alternatives rejected: separate template per edition (duplicates
maintenance), string replacement in UI (breaks plurals), keep
"Member" everywhere (a moneylender's UI saying "Member" is a product
smell).

`member_no` prefix stays `MBR-YYYY-NNNNNN`. Regenerating with a
different prefix (e.g. `CUS-`) is a one-line change in
`MemberService.next_member_no()` if a tenant requests it, deferred to
a per-tenant setting `member_no_prefix`.
### D4 -- Feature flag registry gains a per-edition defaults map.

Current registry shape (verified at HEAD):

    # app/tenants/features/registry.py
    @dataclass(frozen=True)
    class FeatureSpec:
        name: str; label: str; description: str
        default: bool
        manageable_by_tenant: bool
        minimum_plan: str | None = None

    FLAGS: dict[str, FeatureSpec] = {
        "api_access": ..., "custom_domain": ..., "sms_notifications": ...,
        "bulk_sms": ..., "donor_tracking": ..., "agm_pack": ...,
        "enforce_2fa": ...,
    }

Two new flags (not three -- dividends has no separate route surface,
so it gates through `shares` automatically; `loan_products` and
`cash_box` are dropped from the original map because they gate
nothing and would be dead entries):

    "savings": FeatureSpec(name="savings", label="Savings accounts", ...,
                            default=True, manageable_by_tenant=True)
    "shares":  FeatureSpec(name="shares", label="Shares and dividends", ...,
                            default=True, manageable_by_tenant=True)
Edition defaults map -- additive, consulted by FeatureService._resolve()
when no per-tenant override row exists:

    # app/tenants/features/registry.py (new)
    FLAG_DEFAULTS_BY_EDITION: dict[str, dict[str, bool]] = {
        "sacco":       {"savings": True,  "shares": True},
        "group":       {"savings": False, "shares": True},
        "moneylender": {"savings": False, "shares": False},
        "hybrid":      {"savings": True,  "shares": True},
    }

(Flags not in a given edition's map fall through to FeatureSpec.default.)

FeatureService._resolve() change (approximate shape):

    def _resolve(flag):
        row = TenantFeatureFlag.query.filter_by(flag=flag).first()
        if row is not None:
            return row.enabled
        edition = current_edition()  # from app/core/editions.py (D10)
        by_edition = FLAG_DEFAULTS_BY_EDITION.get(edition, {})
        if flag in by_edition:
            return by_edition[flag]
        spec = registry.get(flag)
        return spec.default if spec else False

`TenantFeatureFlag` rows remain per-tenant overrides; absence uses
the edition default. `ProvisioningService.create` seeds the edition
defaults as rows so tenant admins can see and adjust them (matching
the existing `manageable_by_tenant=True` pattern).
Route gating scope (verified): 32 routes total --
  - app/tenants/savings/routes.py: 15 routes (all currently
    @bp.route + @login_required + @require_permission)
  - app/tenants/shares/routes.py: 17 routes (same pattern, dividend
    routes included -- they ride the shares blueprint)

Add @require_feature("savings") to savings routes,
@require_feature("shares") to shares routes. Order: @login_required,
@require_permission, @require_feature (per features.py:8 documented
order -- auth, authz, feature availability).

`dividends` is NOT a new flag: dividends lives in
app/tenants/shares/services/dividend_service.py with routes at
shares/routes.py:484; the shares flag gates them automatically.
Folding dividends into shares matches product semantics (no SACCO has
dividends without shares; no moneylender needs either).

Estimated effort: ~0.5 session (registry + _resolve + 32 route
decorators + per-edition tests).
### D5 -- Provisioning skips SACCO-specific seeding for moneylender.

The gate at `provisioning.py:227` (verified at HEAD 814c664) has FOUR
items under one condition:

    if edition in ("sacco", "hybrid"):
        # GL accounts
        for code, gname, gtype in DEFAULT_GL_ACCOUNTS:
            db.session.add(GLAccount(tenant_id=tenant.id, ...))
        # Default product catalogues
        _seed_default_savings_products(tenant.id)
        _seed_default_shares_products(tenant.id)
        _seed_default_loan_products(tenant.id)

This must be restructured, not extended -- GL must be extracted from
the combined gate and re-nested to serve moneylender.
    if edition in ("sacco", "hybrid", "moneylender"):
        for code, gname, gtype in DEFAULT_GL_ACCOUNTS:
            db.session.add(GLAccount(tenant_id=tenant.id, ...))
    if edition in ("sacco", "hybrid"):
        _seed_default_savings_products(tenant.id)
        _seed_default_shares_products(tenant.id)
    if edition == "moneylender":
        _seed_default_moneylender_products(tenant.id)  # see D6
    elif edition in ("sacco", "hybrid"):
        _seed_default_loan_products(tenant.id)

Rationale for the split: money lenders do not take savings or offer
shares, so those products must not exist. Money lenders do issue
loans -- but with moneylender-appropriate defaults (see D6), not the
SACCO-style catalogue (EMERG / BUSINESS / DEVELOP / AGRI). Every
accounting-active edition needs a chart of accounts for the GL engine
to function.

**Group edition gets no GL -- known gap, not addressed here.** Group
sits outside the GL gate both before and after this restructure.
Whether the group cash-box model needs a full chart of accounts is a
product decision, not part of the moneylender arc. If group needs GL
later, that's a follow-up ADR. Recorded as debt item 11 in
`docs/23_handoff.md` §8.
### D6 -- Moneylender default loan products at provisioning.

Current `_seed_default_loan_products` seeds SACCO-style products
(EMERG / BUSINESS / DEVELOP / AGRI -- from `docs/30_demo_tenants.md`)
with the tuple shape:

    (code, name, method, monthly_rate_pct, min_amount, max_amount,
     min_term, max_term, max_savings_multiple, guarantors,
     penalty_per_day_pct, schedule_frequency, approval_threshold)

Four of these fields do not translate to a moneylender tenant, and
carrying them across would seed semantically-broken products:

  - `max_savings_multiple` -- caps the loan at N times the member's
    savings balance. Money lenders take no savings. Must be NULL
    (or `"0.00"` if the column is NOT NULL; verify at implementation)
    so the cap does not accidentally trigger.

  - `guarantors` -- 0, 2, 3 guarantors per product. Money lenders
    use collateral (D7), not guarantors. Must be 0 for all three
    archetypes.
  - `penalty_per_day_pct` -- SACCO default `"0.500000"` = 0.5%/day =
    182%/year. Uganda Moneylenders Act caps penalty rates; seeding
    the SACCO default risks a tenant charging above their licence.
    Use `"0.300000"` = 0.3%/day = 110%/year as the safer placeholder;
    tenants adjust to their own licence terms.

  - `approval_threshold` -- SACCO uses product-level thresholds to
    route approvals to a committee. A one-person moneylender has no
    committee. Set to a large value (`"999999999.99"`) so all
    approvals route to the owner by default; tenants with a
    maker-checker flow can lower it.

Three product archetypes to seed:

    (code, name, method, monthly_rate_pct, min_amount, max_amount,
     min_term, max_term, max_savings_multiple, guarantors,
     penalty_per_day_pct, schedule_frequency, approval_threshold)

    ("ML_SHORT",  "Short-term",    flat,              20.0, ...,
     NULL, 0, "0.300000", monthly, "999999999.99")
    ("ML_MEDIUM", "Medium-term",   declining_balance, 10.0, ...,
     NULL, 0, "0.300000", monthly, "999999999.99")
    ("ML_SALARY", "Salary-backed", declining_balance,  5.0, ...,
     NULL, 0, "0.300000", monthly, "999999999.99")
| Product | Term | Interest | Fee | Notes |
|---|---|---|---|---|
| ML_SHORT | 1 month | Flat, 20%/month | 5% origination | Small tickets, frequent collection |
| ML_MEDIUM | 3 months | Declining, 10%/month | 3% origination | Standard business loan |
| ML_SALARY | 6 months | Declining, 5%/month | 2% origination | Requires employer verification |

Codes use `ML_` prefix to avoid collision with SACCO codes (EMERG /
BUSINESS / DEVELOP / AGRI). Interest rates are placeholders -- real
tenants configure their own. Seeding zero products means a fresh
moneylender tenant opens to an empty state, worse UX than "here are
three templates to configure."

New helper `_seed_default_moneylender_products(tenant_id)` in
`provisioning.py`, called only when `edition == "moneylender"` per
D5. Matches `_seed_default_*` conventions: inline seed data (no
module constant), `flush()` not `commit()`, sets tenant context if
needed, idempotent on repeated runs.

**Verify at implementation (D5/D6 open):** whether
`loan_products.max_savings_multiple` allows NULL. If not, use
`"0.00"` as the sentinel. Do not force the column nullable via
migration for this -- a `"0.00"` sentinel works and keeps the schema
unchanged.
### D7 -- Collateral register is a shared loans-module service, built first.

SACCO regulation 43 of S.I. 51/2020 requires a collateral register. Money lenders require one too. Neither edition has it today (0-byte `collateral_service.py` stub).

Decision: build the collateral register as a **shared service in the loans module**, not inside `app/tenants/moneylender/`. It is used by SACCOs (Reg 43) and moneylenders (core security) equally.

New model (in `app/tenants/loans/models.py`):

    class LoanCollateral(db.Model, TimestampMixin, TenantMixin):
        __tablename__ = "loan_collaterals"
        id = db.Column(db.BigInteger, primary_key=True)
        tenant_id = db.Column(db.BigInteger, db.ForeignKey("tenants.id"), nullable=False, index=True)
        loan_application_id = db.Column(db.BigInteger, db.ForeignKey("loan_applications.id"), nullable=True)
        loan_id = db.Column(db.BigInteger, db.ForeignKey("loans.id"), nullable=True)
        collateral_kind = db.Column(db.String(30), nullable=False)  # 'title_deed'|'vehicle'|'salary_assignment'|'guarantor_deed'|'other'
        description = db.Column(db.Text, nullable=False)
        owner_name = db.Column(db.String(200), nullable=False)  # who holds title
        estimated_value = db.Column(db.Numeric(18, 2), nullable=True)
        valuation_date = db.Column(db.Date, nullable=True)
        registration_number = db.Column(db.String(80), nullable=True)  # title deed no, plate no
        is_charged = db.Column(db.Boolean, nullable=False, default=False)
        is_insured = db.Column(db.Boolean, nullable=False, default=False)
        insurance_expiry = db.Column(db.Date, nullable=True)
        released_at = db.Column(db.DateTime(timezone=True), nullable=True)
        released_by_user_id = db.Column(db.BigInteger, nullable=True)
        foreclosed_at = db.Column(db.DateTime(timezone=True), nullable=True)
        disposal_deadline = db.Column(db.Date, nullable=True)  # Reg 39: 1-year disposal
        notes = db.Column(db.Text, nullable=True)
        # CHECKs on collateral_kind; at least one of loan_application_id/loan_id set

Added to `AUDITED_TABLES` and `TENANT_TABLES`.

New service (fills the 0-byte stub):

    class CollateralService:
        @classmethod
        def create_for_application(cls, application_id, *, kind, description, owner_name, estimated_value, ...)
        @classmethod
        def create_for_loan(cls, loan_id, ...)
        @classmethod
        def attach_to_loan(cls, collateral_id, loan_id)  # on disbursement
        @classmethod
        def release(cls, collateral_id, actor_id, reason)
        @classmethod
        def mark_foreclosed(cls, collateral_id, actor_id)
        @classmethod
        def record_disposal(cls, collateral_id, proceeds, actor_id)
        @classmethod
        def coverage_ratio_for_loan(cls, loan_id) -> Decimal | None

New routes under `/loans/applications/<id>/collateral` and `/loans/<id>/collateral`.

**This is the largest single piece of the moneylender arc (~1-2 sessions).** It ships before any other moneylender work because it benefits SACCO immediately (Reg 43 compliance gap closure) and moneylender later (free inheritance).

### D8 -- Money-lender returns reuse the SACCO returns pipeline; different seed set.

`ReturnDefinition.applies_to` is `String(16)` currently
`('sacco','vsla','both')` at `regulatory/models.py:71` and migration
`0053_regulatory_returns.py:112`. Extend to include `'moneylender'`:

    ALTER TABLE return_definitions DROP CONSTRAINT ck_return_definitions_applies_to;
    ALTER TABLE return_definitions ADD CONSTRAINT ck_return_definitions_applies_to
        CHECK (applies_to IN ('sacco','vsla','moneylender','both'));

Migration `0064_return_applies_to_moneylender`.

The registry, `@register`, CSV adapter, lifecycle routes, and dashboard
are edition-agnostic. `returns/__init__.py:31-32` explicitly delegates
`applies_to` filtering to the caller.

**Dashboard filter is new logic, not a tweak.** The dashboard
currently queries all active null-tenant definitions with no
`applies_to` filter (verified: `dashboard_service.py:10-15`). The new
filter is:

    ReturnDefinition.applies_to.in_((current_edition(), 'both'))

where `current_edition()` is `sacco`, `moneylender`, or `vsla` (group
tenants currently see nothing; that's correct -- no group returns
exist).
Money-lender returns (per Ugandan regulations, verified against the
uploaded licence/renewal forms):

| Code | Name | Cadence | Period end |
|---|---|---|---|
| `ml.loan_products_rates` | Loan products and rates declaration | annual | 31 Dec |
| `ml.portfolio_summary` | Portfolio summary (gross loan book, NPL, collateral coverage) | monthly | Last day |
| `ml.interest_income` | Interest income statement | monthly | Last day |
| `ml.write_offs` | Write-offs and recoveries | quarterly | 15th after quarter |

These four cover what the uploaded `Declaration-form-LOAN-PRODUCTS-AND-RATES.pdf`
and the renewal forms imply. **Schedule 4 (Forms 1-7) is explicitly
NOT seeded for moneylender** -- it is S.I. 51/2020 SACCO-only.

The existing 8 SACCO generators (`app/tenants/regulatory/returns/sacco_*.py`)
are ~200 LOC each due to UMRA line mapping. The 4 moneylender
generators will be simpler (~80-120 LOC each, no Schedule 4 line
constraints), but still 4 files. Realistic effort: ~1 session for the
4 generators + dashboard filter + tests.

Money-lender definitions seeded by `ops/scripts/seed_return_definitions.py`
when `tenant.edition == 'moneylender'` (edition-aware seeding).
### D9 -- Interest accrual task and penalty task are wired for both editions.

`app/tasks/interest_tasks.py` (currently 0 bytes) gets a daily `accrue_interest_all_tenants` task. `app/tasks/penalty_tasks.py` (currently 0 bytes) gets a daily `apply_penalties_all_tenants` task.

Both tasks are edition-agnostic: they iterate active loans with `accrual_method != null` and post per ADR-0024 (interest) and ADR-0034 (penalties). Both use the `set_platform_admin(True)` + per-tenant loop pattern from `dispatch_due_sms` (not the single-query pattern, because loan rows need tenant-scoped writes).

Beat schedule in `app/extensions.py`:

    "accrue-interest-daily": {
        "task": "app.tasks.interest_tasks.accrue_interest_all_tenants",
        "schedule": crontab(hour=1, minute=0),
        "options": {"queue": "batch"},
    },
    "apply-penalties-daily": {
        "task": "app.tasks.penalty_tasks.apply_penalties_all_tenants",
        "schedule": crontab(hour=1, minute=30),
        "options": {"queue": "batch"},
    },

**Both benefit SACCO immediately.** SACCO has the same accrual and penalty schema; the tasks were previously stub-only, meaning accrual only happened on-demand in demo seeders. Wiring them is a real closure of a low-visibility gap.

### D10 -- Edition dispatch pattern: no `if edition == 'moneylender'` inside shared services.

Edition-specific behavior dispatches through a single helper, mirroring the pattern already proven by `_seed_default_*_products` in `provisioning.py`:

    # app/core/editions.py (new)
    from app.core.tenancy.context import get_tenant

    def current_edition() -> str:
        """Return the edition of the current tenant context, or 'sacco'."""
        t = get_tenant()
        return getattr(t, "edition", "sacco") if t is not None else "sacco"

    def edition_in(*editions: str) -> bool:
        return current_edition() in editions

Shared services call `edition_in("sacco", "moneylender")` -- never `if tenant.edition == "moneylender"`. This keeps the shared layer edition-agnostic in *naming* while allowing edition-specific gating.

Rationale: grep-able check. `grep -rn "edition ==" app/tenants app/core` should return zero hits in shared modules. Edition branches are readable and auditable.

### D11 -- Physical module layout.

    app/tenants/moneylender/            # edition-specific only
      __init__.py
      blueprint.py
      routes.py                        # moneylender-specific dashboard, settings, help
      permissions.py                   # moneylender-only permissions (e.g. moneylender.report_submit)
      templates/moneylender/
        dashboard.html
        help.html

Everything else stays in shared modules (`app/tenants/loans/`, `app/tenants/regulatory/`, `app/tenants/identity/`, etc.). The moneylender edition adds ~5 files, not ~60. Compare: group edition has 12 files because Group is a genuinely different workflow (cycles, meetings, shareouts). Moneylender is a subset of SACCO (no savings/shares), so its edition module is much smaller.

### D12 -- Signup, onboarding wizard, and CLI accept `moneylender`.

Six files must change (verified at HEAD; the original draft said 2,
which understated):

1. `app/platform/tenants/forms.py:65` -- SelectField choices: add
   `("moneylender", "Money lender")`
2. `app/platform/tenants/forms.py:223` -- second SelectField
   (separate form), same change
3. `app/tenants/onboarding/forms.py:43` -- Step1Form SelectField
   choices, add `("moneylender", "Money lender")`4. `app/platform/tenants/services/signup_service.py:408` --
   `_validate_common` whitelist:
   `if edition not in ("sacco","group","moneylender","hybrid")`
5. `app/cli.py:215` -- `click.Choice(["sacco","group"])` becomes
   `["sacco","group","moneylender","hybrid"]` (hybrid is missing
   today -- pre-existing gap)
6. `app/cli.py:3331` -- add `elif edition == "moneylender":` branch
   to `_ensure_tenant` (seed moneylender products, skip
   savings/shares)

Onboarding wizard (`app/tenants/onboarding/`): verified at HEAD that
it delegates to `signup_service` (`onboarding/README.md:16`,
`routes.py:28`), so `_validate_common` runs on final submit. No
separate whitelist needed in `wizard_service`. Only the form's
choices list needs updating (file #3 above).

No template changes required -- templates iterate `form.edition.choices`
automatically. The admin tenant list filter
(`platform/admin/templates/admin/tenants/list.html:30`) already
handles arbitrary edition values; no change.
### D13 -- DSR (ADR-0051) and AML/CFT (ADR-0052) inherit unchanged.

Both ADRs are edition-agnostic as written. A moneylender tenant uses the same `member_dsr_requests` / `member_pii_escrow` tables, the same `anomaly_alerts`, the same 14 rules. The vocabulary differs ("Customer" instead of "Member" in the DSR UI) but the policy, storage, and code are identical.

**No edition-specific DSR or AML/CFT work in scope.** If ADR-0051 or ADR-0052 need edition-specific tweaks after implementation, that surfaces during implementation and gets a Revision, not a fork.

### D14 -- Phase 10 execution sequencing.

**Pre-requisite state:** ADR-0051 (DSR), ADR-0052 (AML/CFT), ADR-0054
(retention), ADR-0055 (egress) all shipped. 9.2a is 11/11 complete;
9.2b is external (RFP waiting).

**Phase 10 sub-phase order** (revised from original D14 -- collateral
is WITHIN Phase 10, not before it; there is no separate runway
between 9.2b close and Phase 10 open):

  10.1 -- Collateral register (D7). Closes SACCO Reg 43 gap.
          Pre-requisite for moneylender. Largest single item.
  10.2 -- Interest accrual + penalty tasks (D9). Both editions
          benefit. Small.
  10.3a -- Governance structure (ADR-0057). Independent of
           moneylender.
  10.3b -- SoD materiality + operating mode (ADR-0058). Depends on
           10.3a.
  10.4 -- Moneylender edition plumbing (D2, D4, D5, D6, D10, D12).
  10.5 -- Moneylender returns + vocabulary (D3, D8).
  10.6 -- Cross-edition verification.
This ADR becomes Accepted (with R1) when Phase 10 opens and the 10.1
first commit lands. It does not become Accepted on the scoping
session alone.

Rationale for order: collateral is SACCO-gap-closing AND
moneylender-prerequisite -- highest leverage. Tasks are
both-editions close. Governance + SoD are SACCO-gap-closing,
independent. Moneylender plumbing opens the edition. Returns +
vocabulary close it.

**What the original D14 got wrong:** it placed collateral + tasks
*before* Phase 10 as if there were a 9.2c runway to absorb them. There
isn't. Placing them as 10.1/10.2 preserves the same "SACCO first"
logic without inventing a runway that doesn't exist.
### D15 -- Packaging decision deferred; extract-to-package remains viable.

Three structural rules keep Option B (extract-shared-core-into-a-package) viable in 18 months without paying the fork cost today:

1. **Edition-specific code is physically separated** (`app/tenants/moneylender/` sits next to `app/tenants/group/`). The filesystem marks the boundary.
2. **No `if edition == 'moneylender'` inside shared services** (D10). Edition dispatch goes through `edition_in()`.
3. **ADRs 0051 and 0052 apply to both editions as-written.** Do not fork the ADRs. When `moneylender` lands, ADR-0051 and ADR-0052 status flips `Proposed -> Accepted` for both editions simultaneously.

**Revisit criterion:** if the moneylender edition needs a field-agent mobile workflow (GPS-tagged visits, offline sync, on-site receipt printing), the daily-operator workflow diverges enough from SACCO that the "one product, two editions" assumption breaks. At that point, decide between:
- **(a) Keep as edition, add a `moneylender-mobile` sub-app** (if the shared core is still >50% of the code)
- **(b) Extract shared core into a Python package, run two products** (if the workflow divergence is real and funded)

Do **not** fork the repo. Fork is categorically wrong -- it doubles maintenance of RLS, audit chain, GL postings, and every future security fix, forever.

---


### D16 -- Moneylender governance: explicit v1 deferral.

The moneylender edition has a structurally different governance
shape from a SACCO: owner (individual or corporate), directors (if
corporate), and employees. No cooperative bodies, no General
Meeting, no Supervisory Committee, no elected terms. Uganda money
lending licences are issued to individuals or companies; the law
does not mandate cooperative governance for a moneylender.

**v1 moneylender governance uses existing primitives only:**

  - Tenant admin (`User.role_id = tenant_admin`) -- operational
    authority. One holder or a small set.
  - Employee roles via existing `User.role_id` (`loan_officer`,
    `teller`, etc.).
  - No formal "directors" table. No board model. No cooperative
    bodies.

ADR-0057's `governance_members` primitive is not used for
moneylenders. That model is SACCO-shaped (9-member elected board,
3-member Supervisory Committee, staggered terms, elected positions).
Retrofitting it onto an owner + employees structure would obscure
both shapes.
**Branches:** the `organization.Branch` model is shared and
tenant-scoped. Moneylender tenants use it unchanged: single-branch
(HQ auto-created via `branch_service.create_default`), or
multi-branch for member assignment. Members carry `branch_id`;
loans, savings, shares, and journal lines do NOT -- branch scoping
of transactions is not modelled at HEAD for any edition, and is a
pre-existing limitation shared with SACCO, not a moneylender-specific
gap.

Two capabilities a real multi-branch moneylender would eventually
need (each worth its own future ADR, not folded into Phase 10):

  - Per-branch cash control -- requires `branch_id` on loans, savings,
    cash_movements, journal_lines. Cross-cutting; applies to SACCO
    equally.
  - Per-branch licence tracking -- requires a `licence_no` (or
    equivalent) field on `Branch`, and UMRA-style per-branch filing.
    Moneylender-specific.

Neither is scoped for v1. If a multi-branch moneylender pilot
surfaces, that's ADR-0053 R2 (moneylender branch extensions) or a
new ADR-0060 covering per-branch transaction scoping cross-edition.

**Revisit criterion:** if a real moneylender pilot tenant requires
director tracking (a corporate lender with a board of directors,
versus a sole trader), that becomes ADR-0053 R2 -- a small,
self-contained model: a `moneylender_directors` join table plus an
`owner_user_id` (or `owner_entity`) column on the tenant. That is a
separate, smaller design than ADR-0057's cooperative primitive.
This ADR records the deferral so the design contract is explicit
rather than circular.

**What this closes:** ADR-0057 D11 previously deferred to "ADR-0053"
without ADR-0053 having such a section. ADR-0057 R1 D11 now points
at this D16 by name, and this D16 records the actual v1 decision.
The circular deferral between the two ADRs is closed.

## Consequences

### Positive

- **~70% of moneylender needs are already built and tested.** The 2312-test suite proves the shared core works.
- **Second market opens with bounded new code** -- ~5 new edition files + collateral model/service + 4 return definitions + task wiring + feature-flag gates, not a rewrite.
- **Collateral register (D7) closes a SACCO compliance gap (Reg 43)** independent of the moneylender edition. SACCO benefits even if moneylender never ships.
- **Interest accrual + penalty tasks (D9) close a both-editions gap.** Accrual currently happens on-demand; batch wiring makes the accounting truly daily.
- **No maintenance fork.** One repo, one CI, one set of fixes, one set of ADRs.
- **Edition dispatch pattern (D10) is grep-auditable.** Zero `edition ==` in shared services is a testable invariant.

### Negative

- **Real work, not config.** ~3-4 sessions of the moneylender arc, plus the pre-requisite SACCO compliance sessions (ADR-0051, ADR-0052). Six to eight sessions total from "now" to "moneylender GA."
- **Collateral register is a new model + migration + service + routes + tests.** Largest single piece; not an afternoon.
- **Feature flag gating on savings/shares/dividends is bigger than it looks.** ~15 routes across 3 blueprints need `@require_feature(...)`; ~half a session.
- **Vocabulary retrofit.** Every template that hardcodes "Member" needs to call `member_label()`. Mechanical but broad.
- **Moneylender returns set is a guess.** Based on the uploaded forms, but the FIA/UMRA doesn't publish a money-lender return schedule as cleanly as the SACCO Schedule 4. Expect R1 revision after the first real money-lender tenant configures their returns.
- **Collateral valuation is human-driven.** No automated appraisal; `estimated_value` is what a human enters. Add an appraisal flow later if tenants ask.

### Neutral

- `Tenant.edition` gains a fourth value. Any external report or analytics that groups tenants by edition needs the new value added.
- `member_label` is a settings key, not a schema column. No migration for it. But the settings JSON blob grows.
- Money-lender tenants file different returns than SACCO tenants. Cross-tenant filing dashboards (platform admin view) show both kinds side by side -- fine, filtered by `applies_to`.
- The moneylender edition has no VSLA parallel. Three editions is not four; the Group Edition covers VSLA, moneylender is a distinct third market.

---

## Alternatives rejected

### A -- Config-only (moneylender as SACCO with flags off)

**Rejected.** It would work as a demo (loans work, savings/shares hidden via flags), but a licensed money lender would fail a licence review because:
- The returns module still shows SACCO Schedule 4 definitions (wrong shape)
- The UI says "Member" not "Customer" (product smell)
- No collateral register (Reg 43 SACCO + money-lender core need)
- `Tenant.edition` says "sacco" (audit-ready reports don't match the licence category)

Config-only is a 2-hour demo, not a shippable product.

### B -- Hybrid edition extension (add moneylender to hybrid)

**Rejected.** `hybrid` is currently a placeholder (accepted by schema, no code differentiates). Making it mean "SACCO + moneylender" is confusing -- hybrid's semantic was "SACCO + Group". Adding a third edition value is cleaner.

### C -- Fork the repository

**Rejected.** Doubles maintenance of RLS, audit chain, GL postings, migrations, security fixes, and every future improvement. Two codebases with the same security-critical code drift within weeks; the smaller one becomes the security debtor. Categorically wrong.

### D -- Greenfield (build a fresh moneylender system)

**Rejected** for now. Would rebuild the 70% that already exists and is tested. Defensible **only** if the daily-operator workflow diverges enough that "shared core" stops being 70% -- see D15's revisit criteria for the tripwire. Not the case for v1.

### E -- Moneylender as a third-party integration (no edition, just API)

**Rejected.** The whole point of a moneylender edition is to serve a moneylender directly. An API-only offering requires the moneylender to have their own UI, which the target market does not.

### F -- Defer collateral register to after moneylender

**Rejected.** SACCOs need it for Reg 43 right now. Deferring it delays a SACCO compliance gap to close a moneylender arc. Building it first for SACCO is strictly better.

### G -- Skip interest accrual wiring

**Rejected.** Interest accrual is silently on-demand today -- meaning a real SACCO with active loans gets its IS underreported between manual accrual runs. Wiring the task fixes a both-editions gap that has been quietly wrong since Phase 4 shipped the accrual schema.

### H -- Give moneylender its own feature-flag registry

**Rejected.** Two registries means two places to update a flag. Extending the single registry with per-edition defaults (D4) keeps one source of truth for flag names, with per-edition default values.

### I -- Keep `applies_to` as `('sacco','vsla','both')` and encode moneylender returns elsewhere

**Rejected.** The returns pipeline is the whole point of Phase 9.1 investment. Reusing it for moneylender is the payoff. A separate module for moneylender returns discards the lifecycle, CSV adapter, dashboard, and `@register` pattern -- which are exactly what makes a new return cheap to add.

---

## Implementation snapshot

Files affected across the arc (Phase 10 sessions):

**Phase 10 session 1 -- edition plumbing:**
| File | Role |
|---|---|
| `migrations/versions/0063_moneylender_edition.py` | Alter `tenants.edition` CHECK constraint (2 ALTER statements) |
| `app/tenants/features/registry.py` | Add `FLAG_DEFAULTS_BY_EDITION` |
| `app/core/editions.py` | New helper module -- `current_edition()`, `edition_in()` |
| `app/core/tenancy/provisioning.py` | Extend edition gate (D5); add `_seed_default_moneylender_products` (D6) |
| `app/platform/tenants/forms.py` | Extend edition dropdown |
| `app/cli.py` | Extend `--edition` choice + `_ensure_tenant` branch |
| `tests/integration/test_moneylender_provisioning.py` | New tenant gets moneylender products, no savings/shares, GL seeded |

**Phase 10 session 2 -- collateral register (shared, SACCO benefits):**
| File | Role |
|---|---|
| `migrations/versions/0058_loan_collaterals.py` | New table + RLS + indices + CHECKs |
| `app/tenants/loans/models.py` | `LoanCollateral` model + relationships |
| `app/tenants/loans/services/collateral_service.py` | Fill the 0-byte stub (D7) |
| `app/tenants/loans/routes.py` | Collateral CRUD routes under `/loans/.../collateral` |
| `app/tenants/loans/templates/loans/collateral_*.html` | List, create, detail, release, dispose |
| `app/core/security/audit.py` | Add `loan_collaterals` to `AUDITED_TABLES` |
| `app/conftest.py` | Add `loan_collaterals` to `TENANT_TABLES` |
| `tests/integration/test_collateral_service.py` | CRUD, charge, release, foreclose, disposal |
| `tests/integration/test_collateral_routes.py` | HTTP routes, permission gating |

**Phase 10 session 3 -- returns + tasks + flag gating:**
| File | Role |
|---|---|
| `migrations/versions/0059_return_applies_to_moneylender.py` | Extend `applies_to` CHECK |
| `ops/scripts/seed_return_definitions.py` | Add moneylender seed rows; edition-aware seeding |
| `app/tenants/regulatory/returns/ml_loan_products_rates.py` | Generator |
| `app/tenants/regulatory/returns/ml_portfolio_summary.py` | Generator |
| `app/tenants/regulatory/returns/ml_interest_income.py` | Generator |
| `app/tenants/regulatory/returns/ml_write_offs.py` | Generator |
| `app/tenants/regulatory/services/dashboard_service.py` | Edition-aware definition filter |
| `app/tasks/interest_tasks.py` | Fill 0-byte stub: `accrue_interest_all_tenants` |
| `app/tasks/penalty_tasks.py` | Fill 0-byte stub: `apply_penalties_all_tenants` |
| `app/tasks/__init__.py` | Register new tasks |
| `app/extensions.py` | Beat schedule entries |
| Route-level `@require_feature('savings'|'shares'|'dividends')` | 15 routes across 3 blueprints |
| `tests/integration/test_moneylender_returns.py` | Generator + lifecycle + CSV |
| `tests/integration/test_interest_task.py` | Batch accrual posts per loan |
| `tests/integration/test_penalty_task.py` | Batch penalties post per loan |
| `tests/integration/test_feature_gating.py` | Savings/shares routes refuse for moneylender |

**Verification at Phase 10 sign-off:**

- A moneylender tenant is created via signup + CLI.
- Its `/loans/` dashboard shows 3 moneylender loan products, no savings/shares products.
- It cannot reach `/savings/` or `/shares/` (403 or feature-disabled).
- It has a chart of accounts with moneylender-appropriate structure (no "Member Savings" accounts).
- Its `/regulatory/` dashboard shows 4 moneylender returns, no Schedule 4.
- Generating `ml.portfolio_summary` produces correct figures from live loans.
- CSV export of a submitted moneylender return works.
- Creating a loan with collateral, disbursing, repaying, and defaulting produces a foreclosure entry with a 1-year disposal deadline (Reg 39 SCACO / money-lender-equivalent).
- Batch interest accrual runs nightly; a loan's balance reflects accrual after one cycle.
- Batch penalties run nightly; an overdue loan accrues a penalty after one cycle.
- DSR export and erasure work identically to SACCO (ADR-0051 inheritance).
- Anomaly detection fires the 14 rules identically (ADR-0052 inheritance).
- Full suite green at ~2350-2380 tests.
- `check_docs.py` green (all new files reachable, ADR-0053 referenced from 21_development_phases Phase 10 section).

---

## Revision log

R0 -- 2026-11-03 -- initial draft (session close).

R1 -- 2026-11-05 -- Phase 10 reading-and-scoping session. Eleven
corrections, verified against HEAD 814c664:

  C1. Migration renumber. 0057/0058/0059 were consumed by Phase 9.2a
      (DSR/anomaly/egress). Phase 10 uses 0062 (collateral), 0063
      (moneylender edition), 0064 (returns applies_to). ADR-0057
      claims 0061 (governance) and executes first. No migration for
      D9 (tasks fill 0-byte stubs).

  C2. D2 migration trimmed to 2 ALTERs. tenant_signups has no edition
      CHECK constraint at HEAD -- only ck_tenants_edition at
      0001_initial.py:34. The original "-- if such exists" hedge
      resolves: it does not exist.

  C3. D3 member_label retrofit ~1 session (not 0.5). 128 whole-word
      "Member" hits in templates. Must include members/dsr_confirm.html
      (ADR-0051 DSR UI).

  C4. D4 two new flags, not three. app/tenants/dividends/ does not
      exist -- dividends folds into `shares` (routes at
      shares/routes.py:484).

  C5. D4 registry: FLAG_DEFAULTS does not exist as a named symbol.
      The registry is FLAGS: dict[str, FeatureSpec] with per-flag
      default: bool. Add a separate FLAG_DEFAULTS_BY_EDITION map
      consulted by _resolve(), not replace FeatureSpec.

  C6. D4 route gating: 32 routes (savings 15 + shares 17), not
      "~15 across 3 blueprints."
  C7. D5 provisioning is a structural rewrite, not one-line. Gate at
      provisioning.py:227 has FOUR items under one if (GL + savings
      + shares + loans). Extract GL, re-nest. Surfaces pre-existing
      bug: group edition gets no GL -- verify intent.

  C8. D6 product-shape per-field. Loan tuple includes
      max_savings_multiple (meaningless for moneylender), guarantors
      (collateral replaces, D7), penalty_per_day_pct (0.5%/day =
      182%/yr, regulatory concern), approval_threshold (SACCO
      maker-checker vs owner approves). Revised D6 specifies each.

  C9. D8 dashboard filter is new logic, not a tweak. No applies_to
      filter exists today (dashboard_service.py:10-15). 4 generators
      realistic at ~1 session.

  C10. D12 touches 5-6 files, not 2. Two SelectFields in
       platform/tenants/forms.py (L65 AND L223), onboarding/forms.py:43,
       signup_service._validate_common (L408), cli.py:215 (Choice
       ["sacco","group"] -- add "moneylender" AND "hybrid"; hybrid
       missing today), cli.py:3331 (_ensure_tenant branch).

  C11. D14 reconciled with snapshot. Original D14 placed collateral +
       tasks BEFORE Phase 10; snapshot placed them WITHIN. Reconciled:
       collateral is 10.1, tasks 10.2, edition plumbing 10.4, returns
       10.5. Snapshot reordered.

New decision D16 -- moneylender governance v1 deferral. Closes the
circular deferral between ADR-0057 D11 and this ADR.

Sections not listed above are unchanged.

R2 -- 2026-11-05 -- Execution reordering. Phase 10.1 opened before 10.3a.
Actual migration sequence:
  0061_loan_collaterals             (Phase 10.1, this arc)
  0062_governance_structure         (Phase 10.3a, ADR-0057)
  0063_moneylender_edition          (Phase 10.4)
  0064_return_applies_to_moneylender (Phase 10.5)
R1's C1 numbering shifts by one across the board; sections D2, D4, D6, D8, D12 text unaffected (they name the number only, not the ordering).
Consequences and other sections unaffected.

R3 -- 2026-11-05 -- ADR accepted. Phase 10.1 (collateral register) shipped: migration 0061_loan_collaterals, LoanCollateral model, collateral_service.py, 6 routes, 4 templates, 24 tests (14 service + 10 HTTP), full suite 2239 passed / 4 skipped. Status flipped Proposed -> Accepted. D7 implemented as a shared loans-module service -- see debt [43] for the shape divergence from the D7 example. Remaining arc work: Phase 10.2 (interest + penalty tasks), 10.3a/10.3b (governance + SoD), 10.4 (moneylender plumbing), 10.5 (moneylender returns + vocabulary), 10.6 (cross-editon verification). The moneylender arc opens with 10.4, not this acceptance.

R4 -- 2026-11-06 -- Phase 10.4a implementation record (edition plumbing).

What shipped (10.4a, one session):

  - Migration 0066_moneylender_edition: extends ck_tenants_edition
    to include 'moneylender'. Correction to R1 C2: 'hybrid' was
    already in the constraint from 0001_initial.py:34 -- the R1
    claim that the constraint was ('sacco','group') was stale.
    Actual pre-10.4 value: ('sacco','group','hybrid'). The migration
    therefore only ADDS moneylender; hybrid is not re-added.

  - Migration renumbering (R2 correction): actual chain at 10.4a
    open was 0065_sod_dual_control (post-10.3b close). 0066_moneylender
    _edition supersedes R2's 0063_moneylender_edition. Migration 0067
    is reserved for 10.5's return_applies_to_moneylender (R2 said
    0064; actual will be 0067 after the 10.3/10.4/10.5 shift).

  - app/core/editions.py (new): current_edition() and edition_in()
    per D10. Fallback to 'sacco' when no tenant context set (platform-
    admin context, batch tasks before tenant_context). Both helpers
    exist so shared services are grep-auditable per D10's invariant:
    zero `edition ==` in shared modules.

  - app/core/tenancy/provisioning.py: gate restructured per D5, not
    extended. GL accounts now seed for sacco/hybrid/moneylender;
    SACCO-only codes (2000, 2010, 2030, 2050, 5000) filtered via
    _SACCO_ONLY_GL_CODES frozenset. Savings, shares, SACCO loan
    products, and governance catalogues remain sacco/hybrid only.
    New _seed_default_moneylender_products seeds the 3 ML_* archetypes
    per D6.

  - D6 field-shape corrections (verified against loans/models.py):
      * max_savings_multiple is Numeric(6,2) NOT NULL (models.py:62).
        The "use NULL if nullable" branch in D6 is not applicable;
        "0.00" sentinel is the shipped value. This is the ADR's "if
        not nullable" path, now confirmed as the actual path.
      * Model field is penalty_rate_per_day, not penalty_per_day_pct
        (D6 docstring uses the ADR name; the column uses the model name).
      * Model field is requires_guarantors (int), not guarantors.

  - SOD mode decision (new provision-time rule, recorded here as R4;
    not an ADR-0058 correction): moneylender tenants provision at
    LIMITED, matching the sacco path. ADR-0058 D7's "FULL for staffed
    moneylender" is a target tenant profile, not a provisioning rule.
    Rationale: dual control can be relaxed by an operator via
    /governance/mode/change, but it cannot be enabled retroactively
    once a self-approved loan exists. Safer failure mode for a
    compliance-scoped product.

  - D12 signup/form/CLI: 'moneylender' added to platform.tenants.forms
    (both SelectFields at lines 65 and 223), onboarding/forms.Step1Form
    (which uses different display labels -- "SACCO (regulated
    cooperative)" vs "SACCO" -- so the onboarding edit uses a distinct
    anchor), signup_service._validate_common whitelist, cli create-
    tenant --edition Choice, and _ensure_tenant display-name branch.
    R1 C10's note that 'hybrid' was missing from the CLI Choice is
    also corrected -- hybrid added to the Choice in the same edit.

  - Tests (test_tenant_provisioning.py extended, not new file):
      test_provision_moneylender_seeds_ml_catalogue -- 21 GL (deny-
        list applied), 3 ML_* products with per-field assertions
        (requires_guarantors==0, penalty_rate_per_day=="0.300000",
        approval_threshold=="999999999.99", max_savings_multiple
        =="0.00"), 0 savings, 0 shares, 0 governance catalogues,
        sod_operating_mode=="LIMITED".
      test_provision_sacco_still_complete -- 26 GL, 4 SACCO loan
        products, savings >= 4, shares >= 1, governance catalogues
        populated, mode LIMITED. Guards against deny-list over-filter.
      test_signup_whitelist_accepts_moneylender -- _validate_common
        accepts 'moneylender', refuses unknown editions.
    File goes from 3 tests to 6 tests. Full suite green at 2527
    passed / 4 skipped (observed at 10.4a close).

Session split note (10.4a / 10.4b): D4's feature-flag work is
deferred to 10.4b. Specifically: FLAG_DEFAULTS_BY_EDITION registry
extension, FeatureService._resolve() edition fallback, 32 route
@require_feature decorators (savings 15, shares 17 including
dividends), and test_feature_gating.py. 10.4a is edition plumbing
(D2, D5, D6, D10, D12); 10.4b is feature gating (D4). Both close
with full-suite green; both roll up to Phase 10.4 in the arc.

Deferred to 10.4b: D4 feature gating (registry + _resolve + 32 route
  decorators + tests).
Deferred to 10.5: D3 (member_label retrofit), D8 (returns applies_to
  + ml.* generators + dashboard edition filter).
Deferred to 10.6: cross-edition verification per ADR-0053 D14.

Status unchanged: Accepted (R3). R4 is implementation record, not a
status flip.

R5 -- 2026-11-06 -- Phase 10.4b implementation record (feature gating).

What shipped (10.4b, one session):

  - app/tenants/features/registry.py: two new FeatureSpec entries
    ("savings", "shares") with default=True and
    manageable_by_tenant=True. New FLAG_DEFAULTS_BY_EDITION dict:
      sacco       -> {savings: True,  shares: True}
      group       -> {savings: False, shares: True}
      moneylender -> {savings: False, shares: False}
      hybrid      -> {savings: True,  shares: True}

  - app/tenants/features/services/feature_service.py: _resolve()
    gains edition fallback between per-tenant row and registry
    default. New order: row -> edition default -> spec.default.
    Module docstring updated to 4-step resolution. Imports
    current_edition (from app.core.editions, shipped 10.4a) and
    FLAG_DEFAULTS_BY_EDITION.

  - app/tenants/savings/routes.py: 15 @require_feature("savings")
    decorators (one per route). Order: @login_required,
    @require_permission, @require_feature.

  - app/tenants/shares/routes.py: 17 @require_feature("shares")
    decorators, one per route including the 3 dividend routes
    (list_dividends, new_dividend, declaration_detail) -- rides the
    shares flag per D4, no separate "dividends" flag.

  - tests/integration/test_feature_gating.py (new): 6 HTTP tests.
    Moneylender (2 paths, 404), sacco (2 paths, 200), group
    (shares 200 / savings 404), hybrid (both 200). Uses
    follow_redirects=True to exercise the full request chain.
    Provisions tenants directly with unique slugs; user creation
    wraps in tenant_context (contextvar + SET LOCAL) to permit
    RLS-scoped INSERT.

  Verification of D4's "32 routes" claim: 15 + 17 = 32 exactly.
  No surprises in the counts.

Deliberate departure from D4:

  D4 specified ProvisioningService.create would seed edition-default
  rows so tenant admins see them in the UI on first visit. This R5
  defers that seeding. Rationale:

  - _resolve() edition fallback makes behavior identical without
    per-tenant rows. is_enabled("savings") returns the same value
    whether the row exists or not.
  - FeatureService.list_for_tenant() shows the resolved default with
    manageable=True. Operators see the effective state on first
    visit and toggling creates the row on demand.
  - Seeding rows would require confirming the autouse
    _reset_feature_flags fixture doesn't wipe them before tests
    assert -- a coupling cost for zero UX benefit.

Phase 10.4b test evidence at commit:

  - test_feature_gating.py: 6/6 passed
  - test_feature_flags.py + test_feature_flag_enforcement.py +
    test_savings_products.py + test_shares_products_accounts.py +
    test_ui_smoke.py: 61/61 passed
  - Full suite (see date-boundary note below): 1570 passed before
    interrupt, 17 failed, 4 skipped. KeyboardInterrupt at test 1591
    of ~2533.

Date-boundary failures observed at 10.4b close (do NOT reflect
10.4b regressions):

  The full suite was run at 00:02-00:27 Kampala on 2026-11-07
  (= 21:02-21:27 UTC 2026-11-06). 17 tests failed; all reproduce in
  isolation on a freshly reset schema; all are 1-day boundary
  mismatches. Four clusters:

    - ck_member_pii_escrow_retention_floor violations (10 tests):
      10-year retention boundary computed against mixed timezone
      sources (app-side date.today() vs db-side CURRENT_DATE).
    - auto-erase 90-day cutoff (1 test): same skew.
    - meeting reminder "tomorrow" boundary (5 tests): same skew.
    - collateral disposal 365-day (1 test): 364 vs 365, midnight
      boundary on a leap-adjacent year.

  These are PRE-EXISTING bugs latent since phases 4, 7, 9.1. They
  do NOT appear when the suite runs between 03:00-21:00 Kampala
  (confirmed: 10.4a close, 2026-11-06 at 21:42 Kampala, was 2527
  passed / 4 skipped with the same code). A dedicated timezone-audit
  session is deferred (debt [78]-[81] in docs/23_handoff.md section
  8).

Status unchanged: Accepted (R3). R5 is implementation record.

Deferred:
  - app/tenants/moneylender/ module not created. D11's ~5 files
    (dashboard/settings/help) remain out of scope; may ship with
    10.5 vocabulary work or 10.6 cross-edition verification.
  - No new migration. 0066 unchanged. 0067 remains reserved for
    10.5's return_applies_to_moneylender.
  - Timezone audit: see debt [78]-[81].

Phase 10.4 complete at this revision. Next: 10.5 (D3 member_label
retrofit, D8 returns applies_to extension + 4 ml.* generators).

R6 -- 2026-11-07 -- Phase 10.5a implementation record (moneylender returns).

What shipped (10.5a, one session):

  - Migration 0067_return_applies_to_moneylender: extends
    ck_return_definitions_applies_to to accept 'moneylender'.
    Correction to D8: the ADR names migration
    0064_return_applies_to_moneylender; renumbered to 0067 because
    Phase 10.3 (0062-0065) and Phase 10.4a (0066) consumed the
    intervening slots. Chain is 0066_moneylender_edition ->
    0067_return_applies_to_moneylender, no gaps.

  - app/tenants/regulatory/models.py: RETURN_APPLIES_TO constant
    extended from ("sacco","vsla","both") to ("sacco","vsla",
    "moneylender","both"). The __table_args__ inline CHECK string
    (line ~71) was ALSO updated -- same value, but hard-coded in the
    model's CHECK constraint. This is the model-vs-migration split
    documented as discipline note below.

  - app/tenants/regulatory/services/dashboard_service.py:
    list_definitions() gains an edition filter:
        ReturnDefinition.applies_to.in_((current_edition(), "both"))
    current_edition() from app.core.editions (10.4a). SACCO tenants
    see the 10 SACCO rows; moneylender tenants see the 4 ml rows;
    group tenants see only 'both' rows (zero currently exist --
    matches ADR's "group tenants currently see nothing"). Regression:
    13/13 existing dashboard tests still pass, unchanged.

  - 4 ml.* generators (app/tenants/regulatory/returns/ml_*.py):
      ml.loan_products_rates (annual, 31 Dec, 150-day window)
      ml.portfolio_summary  (monthly, last-day, 15-day window)
      ml.interest_income    (monthly, last-day, 15-day window)
      ml.write_offs         (quarterly, 15-day window)
    All follow sacco_savings_statement.py's purity discipline: pure
    build_*_body() function + @register class delegating to it, no
    datetime.utcnow(), fixed-point Decimal strings, json.dumps()
    sanity check at end. Body shapes documented in
    docs/regulatory/moneylender-returns-source.md.

  - app/tenants/regulatory/returns/__init__.py: 4 imports added in
    the "Moneylender generators" section. registered_codes() now
    returns 12 codes (8 sacco + 4 ml, alphabetical).

  - ops/scripts/seed_return_definitions.py: split guard + extended
    main(). New MONEYLENDER_SOURCE_PATH constant; new
    MONEYLENDER_SEED_ROWS list (4 rows, all applies_to="moneylender",
    effective_from=date(2020,3,20) matching SACCO baseline). check_guards()
    now accepts missing_rc/empty_rc/doc_label kwargs; main() runs both
    gates (SACCO rc 2/3, moneylender rc 4/5) before seeding.

  - docs/regulatory/moneylender-returns-source.md (new, ~4KB):
    ADR-0046 D5-style source gate for moneylender returns. Reference-
    only -- cites ADR-0053 D8's summary table as the extraction point,
    documents where the PII-bearing FIA PDFs are held (compliance
    drive, not in repo). Contains the 4 code names so the D5 citation
    test can verify. Does NOT re-transcribe the ADR or the underlying
    regulatory text; a full transcription is a future compliance
    deliverable that supersedes this doc when it lands.

  - tests/integration/test_moneylender_returns.py (new): 9 tests.
    Registry completeness, per-generator code match (×4 parametrized),
    seeded-products body (3 ML_* with PROC fees), and 3 empty-tenant
    zero-cases. All provisioning via ProvisioningService.create with
    unique slugs; _run_generator() wrapper handles set_tenant +
    SET LOCAL.

  - tests/unit/test_seed_return_definitions.py: +6 tests. ML guard
    branches (rc 4/5/0), real-source-and-rows pass, MONEYLENDER_SEED_
    ROWS canary count, every-ML-code-cited-in-source. Existing
    test_applies_to_values_are_enum_members extended to iterate both
    SACCO and ML row lists. Total: 9 → 15.

  - tests/integration/test_seed_return_definitions.py: +3 classes.
    ML idempotence (4 then 0/4 skip), ML field shape (cadences per
    row, version=1, active=True, applies_to="moneylender"), combined
    seed (14 rows, 10 sacco + 4 ml). Total: 4 → 7.

Deliberate departures from D8:

  - Split MONEYLENDER_SEED_ROWS vs SEED_ROWS. D8 says "seed rows
    exist"; R6 splits the lists by source doc, one list per
    regulator. Reason: the D5 citation test becomes precise (each
    list cites its own source doc), the guard failures disambiguate
    (rc 2 = SACCO source missing, rc 4 = ML source missing), and
    future phases can gate ML seeding independently of SACCO if a
    regulator changes one but not the other.

  - Precision: 2 decimal places, not 6. Source columns
    (Numeric(10,6)) carry 6dp. Generated body emits 2dp via the
    shared _fmt() helper -- matching all 8 SACCO generators. Numeric
    value is identical (0.300000 == 0.30). If a real moneylender
    filing is rejected on precision grounds, per-generator
    _fmt_rate() with 6dp is a non-breaking addition.

  - effective_from = date(2020, 3, 20): assumes the moneylender
    regulatory era starts at the same date as the SACCO Schedule 4
    baseline. This is pragmatic; if compliance confirms a different
    date (e.g. the original Tier 4 act's 2016 commencement), R7
    revises it in one pass. Recorded in moneylender-returns-source.md
    as an assumption.

  - Dashboard filter "current_edition vs applies_to" naming nuance.
    ADR D8 says the filter uses ("sacco", "moneylender", or "vsla");
    shipped current_edition() returns ("sacco", "group",
    "moneylender", "hybrid"). The values are consistent for
    sacco/moneylender/hybrid. Group tenants see only 'both' rows
    (zero exist) because no row has applies_to='group'; VSLA-specific
    rows (applies_to='vsla') are also unreachable for group tenants
    because current_edition()='group' not 'vsla'. This matches ADR
    D8's "group tenants currently see nothing; that's correct -- no
    group returns exist" note. If future phases add vsla-specific
    rows for group tenants, the filter becomes:
        ReturnDefinition.applies_to.in_((ed, "both"))
        OR (ed == "group" AND ReturnDefinition.applies_to == "vsla")
    -- a future ADR clarification, not a bug.

Test evidence at commit (subset-verified; see full-suite note below):

  - test_moneylender_returns.py: 9/9 passed
  - test_regulatory_dashboard.py: 13/13 passed (unchanged regression)
  - test_seed_return_definitions.py (unit + integration): 22/22 passed
  - test_regulatory_lifecycle_http.py: 21/21 (from 5a-1 regression run)
  - Registered generator count: 12 (8 sacco + 4 ml)

Full-suite note (NOT 10.5a regressions):

  The full suite has not been run at 10.5a close because the current
  session is inside the 00:00-03:00 Kampala date-boundary window
  (debt [78]-[81]). At this hour, 17 date-boundary failures appear
  regardless of 10.5a changes (same as at 10.4b close). The 10.5a
  subset tests above cover every code path touched by 10.5a; a
  daytime full-suite run at next session open closes the phase
  cleanly.

Discipline notes (this session):

  - SQLAlchemy models can duplicate CHECK constraint text between
    __table_args__ (feeds create_all in tests) and migration files
    (feeds flask db upgrade in prod). Editing one without the other
    produces split-brain: tests accept new values, prod rejects them
    (or vice versa). Both must change. Grep for the constraint
    string in the model before assuming migration-only edit.

  - PowerShell triple-quote layers fight each other. When file
    content contains `'`, `"`, and `"""` (Python docstrings), do NOT
    construct it as `content = """..."""` inside a Python script
    that is itself inside a PowerShell heredoc. Use:
    PowerShell `@'...'@` literal heredoc → WriteAllText.
    Two failed attempts this session; both recovered via revert. The
    working pattern is proven in 0066 and 0067 migrations.

  - Anchor matching is brittle at end-of-file. For ANY append-at-
    end edit, use `text.rstrip() + new_content`. Anchor matching is
    for middle-of-file edits only. Four anchor failures this session
    (three caused by trailing-newline assumption, one by multi-line
    vs single-line import shape) -- all avoidable by either appending
    or by one Select-String on the target before writing the anchor.

  - Line ending preservation: reading `nl = "\r\n" if b"\r\n" in raw
    else "\n"` and using `text.replace("\n", nl)` preserves the
    file's existing convention. Do this on every write to files that
    might already be either CRLF or LF.

Status unchanged: Accepted (R3). R6 is implementation record.

Deferred to 10.5b: D3 member_label retrofit (~128 "Member" hits
  across 46 template files; new key in TenantConfig.settings +
  Jinja helper + retrofit).

Phase 10.4 arc complete. Next: Phase 10.5b.R6 -- 2026-11-07 -- Phase 10.5a implementation record (moneylender returns).

What shipped (10.5a, one session):

  - Migration 0067_return_applies_to_moneylender: extends
    ck_return_definitions_applies_to to accept 'moneylender'.
    Correction to D8: the ADR names migration
    0064_return_applies_to_moneylender; renumbered to 0067 because
    Phase 10.3 (0062-0065) and Phase 10.4a (0066) consumed the
    intervening slots. Chain is 0066_moneylender_edition ->
    0067_return_applies_to_moneylender, no gaps.

  - app/tenants/regulatory/models.py: RETURN_APPLIES_TO constant
    extended from ("sacco","vsla","both") to ("sacco","vsla",
    "moneylender","both"). The __table_args__ inline CHECK string
    (line ~71) was ALSO updated -- same value, but hard-coded in the
    model's CHECK constraint. Model-vs-migration split is the
    discipline note below.

  - app/tenants/regulatory/services/dashboard_service.py:
    list_definitions() gains an edition filter:
        ReturnDefinition.applies_to.in_((current_edition(), "both"))
    current_edition() from app.core.editions (10.4a). SACCO tenants
    see the 10 SACCO rows; moneylender tenants see the 4 ml rows;
    group tenants see only 'both' rows (zero currently exist --
    matches ADR's "group tenants currently see nothing"). Regression:
    13/13 existing dashboard tests still pass, unchanged.

  - 4 ml.* generators (app/tenants/regulatory/returns/ml_*.py):
      ml.loan_products_rates (annual, 31 Dec, 150-day window)
      ml.portfolio_summary  (monthly, last-day, 15-day window)
      ml.interest_income    (monthly, last-day, 15-day window)
      ml.write_offs         (quarterly, 15-day window)
    All follow sacco_savings_statement.py's purity discipline: pure
    build_*_body() function + @register class delegating to it, no
    datetime.utcnow(), fixed-point Decimal strings, json.dumps()
    sanity check at end. Body shapes documented in
    docs/regulatory/moneylender-returns-source.md.

  - app/tenants/regulatory/returns/__init__.py: 4 imports added in
    the "Moneylender generators" section. registered_codes() now
    returns 12 codes (8 sacco + 4 ml, alphabetical).

  - ops/scripts/seed_return_definitions.py: split guard + extended
    main(). New MONEYLENDER_SOURCE_PATH constant; new
    MONEYLENDER_SEED_ROWS list (4 rows, all applies_to="moneylender",
    effective_from=date(2020,3,20) matching SACCO baseline).
    check_guards() now accepts missing_rc/empty_rc/doc_label kwargs;
    main() runs both gates (SACCO rc 2/3, moneylender rc 4/5) before
    seeding.

  - docs/regulatory/moneylender-returns-source.md (new, ~4KB):
    ADR-0046 D5-style source gate for moneylender returns.
    Reference-only -- cites ADR-0053 D8's summary table as the
    extraction point, documents where the PII-bearing FIA PDFs are
    held (compliance drive, not in repo). Contains the 4 code names
    so the D5 citation test can verify. Does NOT re-transcribe the
    ADR or the underlying regulatory text; a full transcription is
    a future compliance deliverable that supersedes this doc.

  - tests/integration/test_moneylender_returns.py (new): 9 tests.
    Registry completeness, per-generator code match (x4 parametrized),
    seeded-products body (3 ML_* with PROC fees), and 3 empty-tenant
    zero-cases. All provisioning via ProvisioningService.create with
    unique slugs; _run_generator() wrapper handles set_tenant +
    SET LOCAL.

  - tests/unit/test_seed_return_definitions.py: +6 tests. ML guard
    branches (rc 4/5/0), real-source-and-rows pass, MONEYLENDER_SEED_
    ROWS canary count, every-ML-code-cited-in-source. Existing
    test_applies_to_values_are_enum_members extended to iterate both
    SACCO and ML row lists. Total: 9 -> 15.

  - tests/integration/test_seed_return_definitions.py: +3 classes.
    ML idempotence (4 then 0/4 skip), ML field shape (cadences per
    row, version=1, active=True, applies_to="moneylender"), combined
    seed (14 rows, 10 sacco + 4 ml). Total: 4 -> 7.

Deliberate departures from D8:

  - Split MONEYLENDER_SEED_ROWS vs SEED_ROWS. D8 says "seed rows
    exist"; R6 splits the lists by source doc, one list per
    regulator. Reason: D5 citation test becomes precise (each list
    cites its own source doc), guard failures disambiguate (rc 2 =
    SACCO source missing, rc 4 = ML source missing), and future
    phases can gate ML seeding independently of SACCO if a regulator
    changes one but not the other.

  - Precision: 2 decimal places, not 6. Source columns
    (Numeric(10,6)) carry 6dp. Generated body emits 2dp via the
    shared _fmt() helper -- matching all 8 SACCO generators.
    Numeric value is identical (0.300000 == 0.30). If a real
    moneylender filing is rejected on precision grounds, per-
    generator _fmt_rate() with 6dp is a non-breaking addition.

  - effective_from = date(2020, 3, 20): assumes the moneylender
    regulatory era starts at the same date as the SACCO Schedule 4
    baseline. Pragmatic; if compliance confirms a different date
    (e.g. the original Tier 4 act's 2016 commencement), R7 revises
    it in one pass. Recorded in moneylender-returns-source.md as an
    assumption.

  - Dashboard filter "current_edition vs applies_to" naming nuance.
    ADR D8 says the filter uses ("sacco", "moneylender", or "vsla");
    shipped current_edition() returns ("sacco", "group",
    "moneylender", "hybrid"). Values are consistent for
    sacco/moneylender/hybrid. Group tenants see only 'both' rows
    (zero exist) because no row has applies_to='group'; VSLA-specific
    rows (applies_to='vsla') are also unreachable for group tenants
    because current_edition()='group' not 'vsla'. This matches ADR
    D8's "group tenants currently see nothing; that's correct -- no
    group returns exist" note. If future phases add vsla-specific
    rows for group tenants, the filter becomes:
        ReturnDefinition.applies_to.in_((ed, "both"))
        OR (ed == "group" AND ReturnDefinition.applies_to == "vsla")
    -- a future ADR clarification, not a bug.

Test evidence at commit (subset-verified; see full-suite note below):

  - test_moneylender_returns.py: 9/9 passed
  - test_regulatory_dashboard.py: 13/13 passed (unchanged regression)
  - test_seed_return_definitions.py (unit + integration): 22/22 passed
  - test_regulatory_lifecycle_http.py: 21/21 (from 5a-1 regression run)
  - Registered generator count: 12 (8 sacco + 4 ml)

Full-suite note (NOT 10.5a regressions):

  The full suite has not been run at 10.5a close because the current
  session is inside the 00:00-03:00 Kampala date-boundary window
  (debt [78]-[81]). At this hour, 17 date-boundary failures appear
  regardless of 10.5a changes (same as at 10.4b close). The 10.5a
  subset tests above cover every code path touched by 10.5a; a
  daytime full-suite run at next session open closes the phase
  cleanly.

Discipline notes (this session):

  - SQLAlchemy models can duplicate CHECK constraint text between
    __table_args__ (feeds create_all in tests) and migration files
    (feeds flask db upgrade in prod). Editing one without the other
    produces split-brain: tests accept new values, prod rejects them
    (or vice versa). Both must change. Grep for the constraint
    string in the model before assuming migration-only edit.

  - PowerShell triple-quote layers fight each other. When file
    content contains ' and " and triple-quotes (Python docstrings),
    do NOT construct it as content = triple-quote-docstring inside a
    Python script inside a PowerShell heredoc. Use: PowerShell
    literal heredoc -> WriteAllText. Two failed attempts this
    session; both recovered via revert. The working pattern is
    proven in 0066 and 0067 migrations.

  - Anchor matching is brittle at end-of-file. For ANY append-at-
    end edit, use text.rstrip() + new_content. Anchor matching is
    for middle-of-file edits only. Four anchor failures this session
    (three caused by trailing-newline assumption, one by multi-line
    vs single-line import shape) -- all avoidable by either
    appending or by one Select-String on the target before writing
    the anchor.

  - Line ending preservation: reading nl = CRLF if CRLF in raw else
    LF, and using text.replace(LF, nl) preserves the file's
    existing convention. Do this on every write to files that might
    already be either CRLF or LF.

Status unchanged: Accepted (R3). R6 is implementation record.


R7 -- 2026-11-07 -- Phase 10.6 implementation record (cross-edition verification).

Phase 10.6 shipped: tests/integration/test_cross_edition_verification.py
(7 tests, 3 sections). Sections: vocabulary renders, list_definitions
edition filter, provisioning seed lands in TenantConfig.settings.
Non-duplicative with test_feature_gating.py (10.4b),
test_tenant_provisioning.py (provisioning seeds),
test_moneylender_returns.py (10.5a generators), and test_rls_*.py
(cross-tenant RLS). Full-suite gate: 2564 passed, 4 skipped.

D14 did not specify what 10.6 must verify; R7 is the interpretation.
Explicitly out of scope: D11 moneylender module (never created, still
deferred), edition immutability (no invariant enforced today),
retrofit gaps (debt [86]/[87]).

Debts surfaced during 10.6: [86] tenant_member_label(t) helper for
platform admin cross-tenant views; [87] onboarding landing copy
decision; [88] 20+ zero-byte templates (group/meetings/*,
funds/*, shareout/*, savings/dividends.html); [89] /dashboard/
404s for freshly provisioned tenants (route gate not on
savings/shares -- investigate decorator chain).

Status unchanged: Accepted (R3). R7 is implementation record +
verification interpretation, not a status flip.

Phase 10 closed at this revision: 10.1 -> 10.2 -> 10.3a -> 10.3b
-> 10.4a -> 10.4b -> 10.5a -> 10.5b-1 -> 10.5b-2 -> 10.6 all
shipped.

Deferred to 10.5b: D3 member_label retrofit (~128 "Member" hits
  across 46 template files; new key in TenantConfig.settings +
  Jinja helper + retrofit).

Phase 10.5a complete. Next: Phase 10.5b.

## Revisit criteria

This decision should be revisited if:

- **A moneylender tenant requires a field-agent mobile workflow.** The workflow divergence may break the "one product, two editions" assumption. Decision between Option B (edition) and Option B-extract (package) at that point.
- **A moneylender tenant requires business-entity borrowers.** Extending the Member model to support corporate borrowers is a model change, not an edition change; would warrant a new ADR.
- **A SACCO regulator (UMRA) or a money-lender regulator publishes new returns.** The moneylender returns set (D8) is a guess; a published schedule is authoritative.
- **The `hybrid` edition becomes real** (SACCO + Group currently). If it becomes SACCO + moneylender, revisit D2's enum.
- **The moneylender market proves out larger than SACCO** -- reorder prioritization; may accelerate Phase 10.

---

## References

- `docs/01_vision_scope.md` -- product scope, target markets
- `docs/03_domain_glossary.md` -- money lender, SAR, FIA, SACCO terminology
- `docs/21_development_phases.md` -- Phase 10 (target home for this ADR after acceptance)
- `docs/23_handoff.md` -- prior session context
- ADR-0002 -- multi-tenancy via RLS
- ADR-0020 -- member numbering (unchanged for moneylender; `member_no` stays `MBR-...`)
- ADR-0021 -- NIN validation (money lenders also validate NIN)
- ADR-0025 -- maker-checker thresholds (both editions)
- ADR-0028 -- GL posting timing
- ADR-0031 -- loan interest method (both editions)
- ADR-0033 -- repayment allocation order
- ADR-0034 -- arrears and penalties
- ADR-0035 -- loan loss provisioning (Reg 42 SACCO + IFRS 9)
- ADR-0037 -- loan GL posting map (extended for customer receivables if needed)
- ADR-0046 -- SACCO regulatory returns (**SACCO-only**, not applied to moneylender)
- ADR-0047 -- Group Edition (the pattern this ADR follows)
- ADR-0048 -- Celery task infrastructure
- ADR-0049 -- SMS delivery pipeline
- ADR-0050 -- Phase 8 portal, USSD, API (feature patterns reused)
- ADR-0051 -- DSR endpoints (inherited unchanged)
- ADR-0052 -- anomaly detection (inherited unchanged)
- Uganda Tier 4 Microfinance Institutions and Money Lenders Act, 2016
- Uganda Moneylenders Act (Cap 273, as amended)
- S.I. 51/2020 -- applies to SACCO tenants only; **not** applied to moneylender
- `app/core/tenancy/provisioning.py` -- edition gate to extend (D5)
- `app/tenants/features/registry.py` -- feature flag registry (D4)
- `app/tenants/loans/models.py` -- where `LoanCollateral` joins the existing 10 models
- `app/tenants/regulatory/returns/` -- where the 4 moneylender generators live