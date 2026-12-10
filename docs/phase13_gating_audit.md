# Phase 13 gating audit -- s54 (2026-11-15)

**Status:** Recon complete. Delivered with Phase 13 open; informs 13a Tier 2.
**Author:** s54, from scope kicked off in s53.
**Companion:** docs/phase13_scope.md.

## Executive summary

R1 ("gating by tenant by permission") is **R1=(b): permission-level gap,
not RLS leak**. Every dashboard query is correctly tenant-scoped at the
ORM level; no cross-tenant data exposure was found. The one concrete
defect is that the dashboard route has only `@login_required` (no
`@require_permission`) and renders 4 KPI cards with no template-level
gating. A teller, loan_officer, or member landing on `/` sees the SACCO's
total savings, loans outstanding, cash on hand, and member count.

R2 ("Tier 1 vs Tier 2 priority") answered as **(b) audit-first**: the
audit was necessary to discover the actual scope. Prior s53 scope
assumed "[88a] is 7 zero-byte files"; reality is 2 populated templates
and an ungated route. Had s54 gone straight to filling files, it would
have built the wrong thing.

## Route inventory

216 `@route` decorators across 33 modules:

  Tenants (178):
    loans 33, members 27, shares 17, portal 15, savings 15,
    identity 14, bank 13, group 11, governance 9, regulatory 8,
    cash 7, journal_adjustments 7, onboarding 7, organization 7,
    accounting 6, anomalies 5, features 4, reports 4, audit 3,
    notifications 3, dashboard 1,
    compliance 0, help 0, member_portal 0, payments 0, ussd 0

  Platform (38):
    platform_admin 13, tenants 10, billing 6, plans 6,
    anomalies 2, status 1

**Dead modules (0 routes):** compliance, help, member_portal, payments,
ussd. These carry [88f], [88j] stub templates but should not exist as
modules. Deletion candidates.

## Findings

### F1 -- Dashboard route is @login_required only (severity: high)

    app/tenants/dashboard/routes.py (766 bytes, single route):

      @bp.route("/")
      @login_required
      def index():
          role = getattr(current_user, "role", None)
          role_name = getattr(role, "name", None) if role else None
          if role_name and role_name.startswith("group_"):
              return redirect(url_for("group.dashboard"))
          data = SaccoDashboardService.summary()
          return render_template("dashboard/index.html", **data)

No `@require_permission(...)`. Any authenticated user reaches `/`.

### F2 -- Dashboard 4 KPI cards ungated (severity: high)

    app/tenants/dashboard/templates/dashboard/index.html

    {% if kpis %}
      ... 4 x {% include 'dashboard/components/kpi_card.html' %} ...
    {% endif %}

Renders total_savings, loans_outstanding, cash_on_hand, member_count to
any role that reaches `/`. No `has_perm()` wrapper on the KPI block.

### F3 -- Dashboard 6 quick links ARE gated (severity: info, correct)

Six quick-link cards gated via `has_perm()`:
  members.read, savings.read, loans.read, bank.reconcile,
  accounting.read, report.view

The pattern is correct; it's just not applied to the KPI row.

### F4 -- KpiService is tenant-scoped correctly (severity: info)

    app/tenants/dashboard/services/kpi_service.py

All 4 compute methods filter `.tenant_id == tenant_id` explicitly. Plus
savings_accounts, loans, journal_entries, journal_lines, gl_accounts,
and members are all in `TENANT_TABLES` (RLS active). No cross-tenant
leak. Confirms R1=(b), not (a)/(c).

### F5 -- Platform admin sidebar is exemplary gating reference (severity: info)

    app/core/templates/layouts/base.html lines 200-500

Every item gated:
  Anomaly alerts  -> has_perm('platform.anomaly.read')
  Plans           -> has_perm('plans.read')
  Billing         -> has_perm('billing.read')
  Overview/Tenants/Status/Profile: ungated (correct)

This is the target pattern for the tenant sidebar.

### F6 -- Tenant sidebar sections gated correctly, but sacco/hybrid/moneylender share one file (severity: medium)

    app/core/templates/components/sidebar_sacco.html (12,615 bytes)

Serves sacco, hybrid, AND moneylender editions via a single file with
one embedded `edition_in('moneylender')` conditional (hides Governance).
The savings/shares/dividends sections are conditionally rendered via
`{% if feature_enabled('savings') and has_perm('savings.read') %}`, so
moneylender tenants don't see them at runtime (feature flag is False).

The gating is correct, but the coupling is fragile:
  - Every edit to sacco sidebar risks breaking moneylender
  - The `edition_in('moneylender')` inside sacco section is a smell
  - ADR-0047 R1.6 names hybrid as "SACCO with group products" future
    scope; today it's identical to sacco in this file

s54 action (per user directive): split into 4 files, one per edition.

### F7 -- [88a] pipe row is stale (severity: low, ledger drift)

    | [88a] OPEN (P11)  app/tenants/dashboard/*.html (7 zero-byte files)

Reality:
  index.html          5,214 B  populated (not 0-byte)
  kpi_card.html       1,179 B  populated (not 0-byte)
  forms.py            0 B      actually stub
  models.py           0 B      actually stub
  permissions.py      0 B      actually stub (no dashboard perms defined)
  static/js/dashboard.js  0 B  stale stub
  services/__init__.py    0 B  missing package marker
  tests/__init__.py       0 B  zero tests in module

[88a] reframes from "7 zero-byte files" to:
  - 2 populated templates (index, kpi_card)
  - 5 actual zero-byte files, but 3 are non-templates (models/forms/perms)
  - No test coverage for dashboard module
  - Role-specific dashboard variants (sacco/group/accountant/officer/teller)
    that [88a] claimed are NOT implemented -- single index.html serves all

## Recommendations for 13a Tier 2

Immediate (in 13a Tier 2 or as a hotfix, single-session):

  1. Gate the KPI row on a permission. Design decision:
     - `accounting.read` -- only accountants + tenant_admin see financials
     - `report.view` -- broader (manager, accountant, auditor)
     - new `dashboard.kpi.read` -- granular, but 2 more places to grant
     Recommendation: `report.view`. Teller/loan_officer/member excluded.
  2. Split `sidebar_sacco.html` into 4 edition-specific files (in progress
     s54).

Phase 13.0 deferred (moves to s55):

  - handoff section 10 (RLS map): add Phases 6/7/8/9 tables
  - handoff section 11 (permission catalogue): add Phases 6/7/8/9 grants

## R1/R2 answers (locked)

R1 = (b) permission-level gap. Not RLS. Fix is route-level and
     template-level gating, not schema.

R2 = (b) audit-first, then fix. S54 audit revealed the "7 zero-byte
     files" premise was wrong. Had we filled files first, we would
     have built role-specific dashboards that [88a] said existed
     but that the actual product doesn't need yet.

## Edition-to-sidebar mapping (post-s54)

  sacco       -> sidebar_sacco.html       (existing, cleaned)
  hybrid      -> sidebar_hybrid.html      (new; byte-identical to sacco
                                          today per ADR-0047 R1.6)
  moneylender -> sidebar_moneylender.html (new; sacco minus savings/
                                          shares/dividends/governance;
                                          cash retained per ADR-0053 D5)
  group       -> sidebar_vsla.html        (existing, unchanged)