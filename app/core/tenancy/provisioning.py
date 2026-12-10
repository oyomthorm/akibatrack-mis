"""
Tenant provisioning. Called on signup and by the CLI seed command.

Steps:
  1. Insert `tenants` row.
  2. Insert `tenant_configs`.
  3. Seed roles (platform-level roles exist once; tenant adds role rows).
  4. Seed GL accounts (SACCO edition) or cash-box defaults (Group edition).
  5. Seed default savings products and their initial rates.
  6. Seed default share products.
  7. Seed default loan products (Phase 4).
  8. Create the first tenant_admin user.
  9. Create the default HQ branch.
 10. Emit `tenant_provisioned`.

Provisioning runs with the platform-admin flag set (ADR-0018). This is
required because the audit listener fires an INSERT into `audit_log`
when the new `tenants` row is flushed — before any tenant context
exists. Without the flag, that insert fails RLS.

The savings-product seed mirrors migration `0018_savings`. Tenants
created before that migration get their products from the migration's
SQL seed; tenants created after get them from this code. The two paths
are idempotent.

The shares-product seed has no matching migration. Share products are
SACCO-specific and, unlike savings, are not seeded by a migration.
Existing tenants created before Phase 3 will not have a share product
until one is created manually or a backfill is run (see
``_seed_default_shares_products``).

The loan-product seed (Phase 4) likewise has no migration for the
product rows themselves. New tenants get them here; existing tenants
get them from `_seed_products()` in `app/cli.py` when `demo-reset` runs.
"""

from datetime import date
from decimal import Decimal

from ...extensions import db
from ...signals import tenant_provisioned

DEFAULT_ROLES = [
    ("tenant_admin", "Tenant Administrator"),
    ("manager", "Manager"),
    ("accountant", "Accountant"),
    ("loan_officer", "Loan Officer"),
    ("teller", "Teller"),
    ("auditor", "Auditor"),
    ("member", "Member"),
    ("group_chair", "Group Chairperson"),
    ("group_secretary", "Group Secretary"),
    ("group_treasurer", "Group Treasurer"),
]

DEFAULT_GL_ACCOUNTS = [
    ("1000", "Cash on Hand", "asset"),
    ("1010", "Bank - Main", "asset"),
    ("1020", "MoMo Collection", "asset"),
    ("1050", "Bank - In Transit", "asset"),
    ("1100", "Loans Receivable", "asset"),
    ("1110", "Interest Receivable", "asset"),
    ("1200", "Fixed Assets", "asset"),
    ("2000", "Member Savings", "liability"),
    ("2010", "Member Shares", "liability"),
    ("2020", "Interest Payable", "liability"),
    ("2030", "Dividends Payable", "liability"),
    ("3000", "Retained Earnings", "equity"),
    ("4000", "Interest Income - Loans", "income"),
    ("4010", "Fees & Charges", "income"),
    ("4020", "Penalty Income", "income"),
    ("4030", "Cash Over", "income"),
    ("5000", "Interest Expense - Savings", "expense"),
    ("5010", "Salaries", "expense"),
    ("5020", "Rent", "expense"),
    ("5030", "Loan Loss Provision", "expense"),
    ("5040", "Utilities", "expense"),
    ("5050", "Cash Short", "expense"),
    ("5051", "Bank Charges", "expense"),
    # Phase 4 — loan chart (migration 0030_backfill_loan_gl)
    ("1090", "Allowance for Loan Losses", "asset"),
    ("2050", "Member Loan Credits", "liability"),
    ("5060", "Loan Recoveries", "income"),
]

#: GL account codes that exist only for SACCO/hybrid editions.
#: Moneylender tenants have no member savings, no shares, no
#: dividends payable -- those accounts would be dead rows. Skipped at
#: seed time per ADR-0053 D5. If future editions add these features
#: back, remove from this list, do not branch on edition.
_SACCO_ONLY_GL_CODES = frozenset(
    {
        "2000",  # Member Savings (liability)
        "2010",  # Member Shares (liability)
        "2030",  # Dividends Payable (liability)
        "2050",  # Member Loan Credits (liability)
        "5000",  # Interest Expense - Savings (expense)
    }
)


#: Default savings products seeded for every new tenant. Mirrors the
#: SQL seed in migration `0018_savings`. If the two diverge, tenants
#: created before and after the migration will have different
#: catalogues.
DEFAULT_SAVINGS_PRODUCTS = [
    {
        "code": "ORDINARY",
        "name": "Ordinary Savings",
        "description": "Standard withdrawable savings account.",
        "interest_method": "average_daily_balance",
        "interest_rate": Decimal("3.00"),
        "minimum_balance": Decimal("0.00"),
        "monthly_fee": Decimal("0.00"),
        "term_months": None,
    },
    {
        "code": "FIXED",
        "name": "Fixed Deposit",
        "description": ("Fixed-term deposit; funds locked until maturity."),
        "interest_method": "average_daily_balance",
        "interest_rate": Decimal("6.00"),
        "minimum_balance": Decimal("100000.00"),
        "monthly_fee": Decimal("0.00"),
        "term_months": 12,
    },
    {
        "code": "TARGET",
        "name": "Target Savings",
        "description": "Savings toward a member-defined goal.",
        "interest_method": "average_daily_balance",
        "interest_rate": Decimal("4.00"),
        "minimum_balance": Decimal("0.00"),
        "monthly_fee": Decimal("0.00"),
        "term_months": 12,
    },
    {
        "code": "CHILDREN",
        "name": "Children Savings",
        "description": "A savings account for a child or ward.",
        "interest_method": "average_daily_balance",
        "interest_rate": Decimal("3.50"),
        "minimum_balance": Decimal("0.00"),
        "monthly_fee": Decimal("0.00"),
        "term_months": None,
    },
]

#: Default share products seeded for every new tenant. A SACCO
#: typically offers one product with a fixed par value and a small
#: minimum holding. The seed is a convenience, not a rule — the
#: SACCO edits or replaces the product at will.
DEFAULT_SHARES_PRODUCTS = [
    {
        "code": "ORD",
        "name": "Ordinary Shares",
        "description": "Ordinary member shares.",
        "par_value": Decimal("10000.00"),
        "minimum_shares": 5,
    },
]


#: Default governance body catalogue seeded for every SACCO/hybrid tenant
#: (ADR-0057 D4). Uganda statutory enabled by default; optional + Kenya
#: statutory present with requires_tenant_config=True (enable per tenant).
DEFAULT_BODY_CATALOGUE = [
    {
        "code": "BOARD",
        "display_name": "Board of Directors",
        "min_size": 7,
        "max_size": 9,
        "quorum_size": 5,
        "term_years": 3,
        "requires_tenant_config": False,
        "jurisdiction": "UG",
    },
    {
        "code": "SUPERVISORY",
        "display_name": "Supervisory Committee",
        "min_size": 3,
        "max_size": 3,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": False,
        "jurisdiction": "UG",
    },
    {
        "code": "VETTING",
        "display_name": "Vetting Committee",
        "min_size": 3,
        "max_size": 3,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": False,
        "jurisdiction": "UG",
    },
    {
        "code": "EDUCATION",
        "display_name": "Education Committee",
        "min_size": 3,
        "max_size": 5,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": True,
        "jurisdiction": "UG",
    },
    {
        "code": "FINANCE_ADMIN",
        "display_name": "Finance & Administration",
        "min_size": 3,
        "max_size": 5,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": True,
        "jurisdiction": "UG",
    },
    {
        "code": "CREDIT",
        "display_name": "Credit Committee",
        "min_size": 3,
        "max_size": 3,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": True,
        "jurisdiction": "KE",
    },
    {
        "code": "AUDIT",
        "display_name": "Audit Committee",
        "min_size": 1,
        "max_size": 3,
        "quorum_size": 2,
        "term_years": 3,
        "requires_tenant_config": True,
        "jurisdiction": "KE",
    },
]

#: Default governance position catalogue (ADR-0057 D3). The four officers
#: require board membership; MEMBER is open.
DEFAULT_POSITION_CATALOGUE = [
    {
        "code": "CHAIR",
        "display_name": "Chairperson",
        "requires_board_membership": True,
        "is_officer": True,
    },
    {
        "code": "VICE_CHAIR",
        "display_name": "Vice Chairperson",
        "requires_board_membership": True,
        "is_officer": True,
    },
    {
        "code": "TREASURER",
        "display_name": "Treasurer",
        "requires_board_membership": True,
        "is_officer": True,
    },
    {
        "code": "SECRETARY",
        "display_name": "Secretary",
        "requires_board_membership": True,
        "is_officer": True,
    },
    {
        "code": "MEMBER",
        "display_name": "Ordinary Member",
        "requires_board_membership": False,
        "is_officer": False,
    },
]


def provision_tenant(
    slug,
    name,
    edition,
    admin_email,
    admin_password,
    plan="free",
    legal_name=None,
    umra_license_no=None,
    tin=None,
    primary_domain=None,
    fiscal_year_start_month=1,
):
    from sqlalchemy import text

    from ...core.tenancy.context import (
        clear_platform_admin,
        set_platform_admin,
        set_tenant,
    )
    from ...platform.tenants.models import Tenant, TenantConfig
    from ...tenants.identity.models import Role, User
    from ...tenants.organization.services.branch_service import BranchService

    if Tenant.query.filter_by(slug=slug).first():
        raise ValueError(f"Tenant slug '{slug}' already exists")

    # Provisioning is a platform-level operation. Set the platform-admin
    # flag so the audit-listener inserts (which fire on the `tenants`
    # flush, before any tenant context exists) pass RLS.
    set_platform_admin(True)
    db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))

    try:
        tenant = Tenant(
            slug=slug,
            name=name,
            legal_name=legal_name,
            umra_license_no=umra_license_no,
            tin=tin,
            edition=edition,
            plan=plan,
            status="trial",
            primary_domain=primary_domain,
        )
        db.session.add(tenant)
        db.session.flush()  # assigns tenant.id; audit row passes via flag

        # Now scope subsequent writes to the new tenant. The flag stays
        # set; the tenant context is additive (either branch of the RLS
        # policy grants access).
        set_tenant(tenant)
        tid = int(tenant.id)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tid}"))

        # ADR-0044 §D3: fiscal_year_start_month is a provisioning-time
        # setting. Phase 5 fixes it to 1 (calendar year) for all tenants;
        # a future ADR lifts that restriction with a UI to change it.
        if not (1 <= int(fiscal_year_start_month) <= 12):
            raise ValueError(
                f"fiscal_year_start_month must be 1..12, " f"got {fiscal_year_start_month!r}"
            )
        db.session.add(
            TenantConfig(
                tenant_id=tenant.id,
                fiscal_year_start_month=int(fiscal_year_start_month),
            )
        )

        # Roles
        role_map = {}
        for name_, desc in DEFAULT_ROLES:
            r = Role.query.filter_by(name=name_, tenant_id=None).first()
            if not r:
                r = Role(name=name_, description=desc, tenant_id=None)
                db.session.add(r)
                db.session.flush()
            role_map[name_] = r

        # GL accounts (all accounting-active editions: sacco, hybrid,
        # moneylender). Group uses a cash-box model, no GL.
        if edition in ("sacco", "hybrid", "moneylender"):
            from ...tenants.accounting.models import GLAccount

            for code, gname, gtype in DEFAULT_GL_ACCOUNTS:
                if edition == "moneylender" and code in _SACCO_ONLY_GL_CODES:
                    continue
                db.session.add(
                    GLAccount(
                        tenant_id=tenant.id,
                        code=code,
                        name=gname,
                        type=gtype,
                    )
                )

            # Default product catalogues, edition-split.
            # Group edition uses a cash-box model, not SACCO products.
            # Moneylender gets its own catalogue (no savings, no shares,
            # no SACCO-style loan products) -- see below.
            #
            # All SACCO/hybrid seeders are idempotent: they skip any row
            # whose code already exists for this tenant. Notes per
            # catalogue:
            # - Savings mirrors the SQL seed in migration 0018_savings.
            # - Shares has no migration equivalent; pre-Phase-3 tenants
            #   are not backfilled by it.
            # - Loans starter set applies to new tenants; existing
            #   tenants pick it up via `_seed_products` on demo-reset.
            if edition in ("sacco", "hybrid"):
                _seed_default_savings_products(tenant.id)
                _seed_default_shares_products(tenant.id)
                _seed_default_loan_products(tenant.id)
                _seed_default_governance_catalogues(tenant.id)
            elif edition == "moneylender":
                _seed_default_moneylender_products(tenant.id)

            # ADR-0058 D2 / D7: new tenants provision at LIMITED mode
            # (sacco, hybrid, moneylender). Group edition has its own
            # governance model (ADR-0057 D10/D13; ADR-0058 revisit
            # criteria) -- do not seed the mode key there.
            # The JSON key defaults to absent (= LIMITED) if not set; we
            # set it explicitly so the audit log has a starting point and
            # the mode-page can display "declared on <date>".
            from ...platform.tenants.models import TenantConfig

            config = (
                db.session.query(TenantConfig)
                .filter(TenantConfig.tenant_id == tenant.id)
                .one_or_none()
            )
            if config is not None:
                existing = dict(config.settings or {})
                _changed = False
                if "sod_operating_mode" not in existing:
                    existing["sod_operating_mode"] = "LIMITED"
                    _changed = True

                # ADR-0053 D14 (Phase 10.5b): member vocabulary. Seed at
                # creation so templates render it from day 1. Group keeps
                # "Member" -- its governance model is separate (ADR-0057),
                # but its people are still members.
                _is_ml = edition == "moneylender"
                if "member_label" not in existing:
                    existing["member_label"] = "Customer" if _is_ml else "Member"
                    _changed = True
                if "member_label_plural" not in existing:
                    existing["member_label_plural"] = "Customers" if _is_ml else "Members"
                    _changed = True

                if _changed:
                    config.settings = existing

        # Admin user
        admin = User(
            tenant_id=tenant.id,
            username="admin",
            email=admin_email,
            full_name="Administrator",
            role_id=role_map["tenant_admin"].id,
            active=True,
        )
        admin.set_password(admin_password)
        db.session.add(admin)

        # Default branch: every tenant needs at least one active branch
        # for user assignment. Idempotent — returns None if one already
        # exists.
        BranchService.ensure_default()

        db.session.commit()
        tenant_provisioned.send(tenant=tenant, admin=admin)
        return tenant, admin
    finally:
        # Clear the platform-admin context so subsequent operations in
        # the same request are correctly scoped.
        clear_platform_admin()


def _seed_default_savings_products(tenant_id: int) -> None:
    """Create the four default savings products for a tenant.

    Idempotent: skips any product whose `code` already exists for
    the tenant. Called during provisioning; safe to call again for
    backfill of pre-existing tenants.

    Runs inside the caller's tenant context. If called standalone,
    sets the tenant context itself.

    Kept in Python, not SQL, so the logic is testable and so the
    provisioning path does not depend on the RLS listener's state.
    """
    from ...core.tenancy.context import get_tenant_id, set_tenant
    from ...platform.tenants.models import Tenant
    from ...tenants.savings.models import (
        SavingsProduct,
        SavingsProductRate,
    )

    tenant = db.session.get(Tenant, int(tenant_id))
    if tenant is None:
        return

    if get_tenant_id() != int(tenant_id):
        set_tenant(tenant)

    for spec in DEFAULT_SAVINGS_PRODUCTS:
        existing = (
            db.session.query(SavingsProduct)
            .filter(
                SavingsProduct.tenant_id == tenant.id,
                SavingsProduct.code == spec["code"],
            )
            .one_or_none()
        )
        if existing is not None:
            continue

        product = SavingsProduct(
            tenant_id=tenant.id,
            code=spec["code"],
            name=spec["name"],
            description=spec["description"],
            interest_method=spec["interest_method"],
            interest_rate=spec["interest_rate"],
            minimum_balance=spec["minimum_balance"],
            monthly_fee=spec["monthly_fee"],
            term_months=spec["term_months"],
            active=True,
        )
        db.session.add(product)
        db.session.flush()  # assigns product.id

        rate = SavingsProductRate(
            tenant_id=tenant.id,
            product_id=product.id,
            effective_from=date.today(),
            annual_rate=spec["interest_rate"],
        )
        db.session.add(rate)

    db.session.flush()


def _seed_default_shares_products(tenant_id: int) -> None:
    """Create the default share product for a tenant.

    Idempotent: skips any product whose `code` already exists for
    the tenant. Called during provisioning; safe to call again for
    backfill of pre-existing tenants.

    Runs inside the caller's tenant context. If called standalone,
    sets the tenant context itself.

    Unlike savings, share products have no matching migration. Tenants
    created before Phase 3 must be backfilled by hand (or by a
    one-off CLI command that calls this function) — the UI's
    "Products → New" form is the intended manual path.
    """
    from ...core.tenancy.context import get_tenant_id, set_tenant
    from ...platform.tenants.models import Tenant
    from ...tenants.shares.models import ShareProduct

    tenant = db.session.get(Tenant, int(tenant_id))
    if tenant is None:
        return

    if get_tenant_id() != int(tenant_id):
        set_tenant(tenant)

    for spec in DEFAULT_SHARES_PRODUCTS:
        existing = (
            db.session.query(ShareProduct)
            .filter(
                ShareProduct.tenant_id == tenant.id,
                ShareProduct.code == spec["code"],
            )
            .one_or_none()
        )
        if existing is not None:
            continue

        product = ShareProduct(
            tenant_id=tenant.id,
            code=spec["code"],
            name=spec["name"],
            description=spec["description"],
            par_value=spec["par_value"],
            minimum_shares=spec["minimum_shares"],
            active=True,
        )
        db.session.add(product)

    db.session.flush()


def _seed_default_loan_products(tenant_id: int) -> None:
    """Seed a starter loan catalogue for a tenant.

    Four products reflecting Ugandan SACCO practice
    (docs/28_phase4_plan.md §3.1):

      EMERG     Emergency Loan       flat 3%/mo        1–6 mo   no guarantors
      BUSINESS  Business Loan        declining 2%/mo   3–24 mo  2 guarantors
      DEVELOP   Development Loan     declining 1.5%/mo 6–36 mo  3 guarantors
      AGRI      Agricultural Loan    flat 1.5%/mo      3–12 mo  bullet repayment

    `AGRI` uses a `bullet` schedule so the demo set exercises that
    frequency end-to-end when Phase 4 Part 4 lands. Every product has
    one illustrative fee row so fee management is exercisable from
    Part 1.

    Each product carries an `approval_threshold` (ADR-0032 §D1). The
    seeded values are calibrated so the demo exercises both tiers:

      EMERG     100,000  most emergency loans self-approve; those
                         above 100k go to committee.
      BUSINESS  500,000  ADR default; the 100k–5M business range
                         exercises both tiers.
      DEVELOP   2,000,000  the development product exists for larger
                           projects; the higher threshold keeps small
                           cases off the committee's agenda.
      AGRI      500,000  ADR default.

    Migration 0032 adds the column with server_default 500,000.00.
    Products that already existed before the migration will show that
    uniform value until an operator edits each product, or until
    `demo-reset` re-seeds. New tenants get the calibrated per-product
    values here.

    Idempotent: a product whose code already exists is skipped, so
    re-running the seed (demo-reset, dev re-provision) does not
    duplicate. Matches `_seed_default_savings_products` and
    `_seed_default_shares_products`.

    Runs inside the caller's tenant context. If called standalone,
    sets the tenant context itself. Ends with `flush()`, not
    `commit()` — the caller commits (provision_tenant) or flushes
    (seed-demo-sacco) as part of a larger transaction.
    """
    from ...core.tenancy.context import get_tenant_id, set_tenant
    from ...platform.tenants.models import Tenant
    from ...tenants.loans.models import LoanProduct, LoanProductFee

    tenant = db.session.get(Tenant, int(tenant_id))
    if tenant is None:
        return

    if get_tenant_id() != int(tenant_id):
        set_tenant(tenant)

    # (code, name, method, monthly_rate_pct, min_amount, max_amount,
    #  min_term, max_term, max_savings_multiple, guarantors,
    #  penalty_per_day_pct, schedule_frequency, approval_threshold)
    defaults = [
        (
            "EMERG",
            "Emergency Loan",
            "flat",
            "3.000000",
            "50000",
            "500000",
            1,
            6,
            "1.00",
            0,
            "0.500000",
            "monthly",
            "100000.00",
        ),
        (
            "BUSINESS",
            "Business Loan",
            "declining_balance",
            "2.000000",
            "100000",
            "5000000",
            3,
            24,
            "3.00",
            2,
            "0.500000",
            "monthly",
            "500000.00",
        ),
        (
            "DEVELOP",
            "Development Loan",
            "declining_balance",
            "1.500000",
            "500000",
            "20000000",
            6,
            36,
            "3.00",
            3,
            "0.500000",
            "monthly",
            "2000000.00",
        ),
        (
            "AGRI",
            "Agricultural Loan",
            "flat",
            "1.500000",
            "50000",
            "2000000",
            3,
            12,
            "2.00",
            2,
            "0.500000",
            "bullet",
            "500000.00",
        ),
    ]

    # (product_code, fee_code, fee_name, basis, rate, timing)
    default_fees = {
        "EMERG": [
            ("PROC", "Processing fee", "percentage_of_principal", "2.000000", "at_disbursement"),
        ],
        "BUSINESS": [
            ("PROC", "Processing fee", "percentage_of_principal", "3.000000", "at_disbursement"),
            ("INS", "Insurance fee", "percentage_of_principal", "1.000000", "at_disbursement"),
        ],
        "DEVELOP": [
            ("PROC", "Processing fee", "percentage_of_principal", "3.000000", "at_disbursement"),
            ("INS", "Insurance fee", "percentage_of_principal", "1.500000", "at_disbursement"),
        ],
        "AGRI": [
            ("PROC", "Processing fee", "percentage_of_principal", "2.000000", "at_disbursement"),
        ],
    }

    for (
        code,
        name,
        method,
        rate,
        min_amt,
        max_amt,
        min_term,
        max_term,
        mult,
        guarantors,
        penalty,
        freq,
        threshold,
    ) in defaults:
        exists = db.session.query(LoanProduct).filter_by(tenant_id=tenant.id, code=code).first()
        if exists is not None:
            continue

        product = LoanProduct(
            tenant_id=tenant.id,
            code=code,
            name=name,
            interest_method=method,
            interest_rate=Decimal(rate),
            min_amount=Decimal(min_amt),
            max_amount=Decimal(max_amt),
            min_term_months=min_term,
            max_term_months=max_term,
            max_savings_multiple=Decimal(mult),
            requires_guarantors=guarantors,
            penalty_rate_per_day=Decimal(penalty),
            schedule_frequency=freq,
            approval_threshold=Decimal(threshold),
            active=True,
        )
        db.session.add(product)
        db.session.flush()  # assigns product.id

        for fee_code, fee_name, basis, fee_rate, timing in default_fees[code]:
            db.session.add(
                LoanProductFee(
                    tenant_id=tenant.id,
                    product_id=product.id,
                    code=fee_code,
                    name=fee_name,
                    basis=basis,
                    rate=Decimal(fee_rate),
                    timing=timing,
                    active=True,
                )
            )

    db.session.flush()


def _seed_default_moneylender_products(tenant_id: int) -> None:
    """Seed a starter loan catalogue for a moneylender tenant (ADR-0053 D6).

    Three products reflecting Uganda moneylender practice:

      ML_SHORT   Short-term      flat 20%/mo          1-3 mo    no guarantors
      ML_MEDIUM  Medium-term     declining 10%/mo    3-12 mo    no guarantors
      ML_SALARY  Salary-backed   declining 5%/mo     6-24 mo    no guarantors

    Moneylender-specific field shaping per ADR-0053 D6:

      * max_savings_multiple = "0.00" -- the column is NOT NULL
        (loans/models.py:62); a moneylender tenant has no member
        savings, so the multiple is semantically zero. "0.00" is
        the sentinel, not NULL.
      * requires_guarantors = 0 -- moneylender loans use collateral
        (ADR-0053 D7), not guarantors.
      * penalty_rate_per_day = "0.300000" (110%/year) -- Uganda
        Moneylenders Act caps penalty rates; the SACCO default
        (0.5%/day = 182%/yr) risks charging above a moneylender's
        licence. Tenants adjust to their own licence terms.
      * approval_threshold = "999999999.99" -- a one-person
        moneylender has no committee. All approvals route to the
        owner by default; tenants with a maker-checker flow lower it.

    Starter min/max/term values are placeholders; tenants adjust to
    their own product terms (same framing as the penalty-rate value
    above).

    Idempotent: a product whose code already exists is skipped.
    Runs inside the caller's tenant context; sets it if standalone.
    Ends with flush(), not commit() -- the caller commits.
    """
    from decimal import Decimal

    from ...core.tenancy.context import get_tenant_id, set_tenant
    from ...platform.tenants.models import Tenant
    from ...tenants.loans.models import LoanProduct, LoanProductFee

    tenant = db.session.get(Tenant, int(tenant_id))
    if tenant is None:
        return

    if get_tenant_id() != int(tenant_id):
        set_tenant(tenant)

    # (code, name, method, monthly_rate_pct, min_amount, max_amount,
    #  min_term, max_term, max_savings_multiple, guarantors,
    #  penalty_rate_per_day, schedule_frequency, approval_threshold)
    defaults = [
        (
            "ML_SHORT",
            "Short-term Loan",
            "flat",
            "20.000000",
            "10000",
            "500000",
            1,
            3,
            "0.00",
            0,
            "0.300000",
            "monthly",
            "999999999.99",
        ),
        (
            "ML_MEDIUM",
            "Medium-term Loan",
            "declining_balance",
            "10.000000",
            "50000",
            "2000000",
            3,
            12,
            "0.00",
            0,
            "0.300000",
            "monthly",
            "999999999.99",
        ),
        (
            "ML_SALARY",
            "Salary-backed Loan",
            "declining_balance",
            "5.000000",
            "100000",
            "5000000",
            6,
            24,
            "0.00",
            0,
            "0.300000",
            "monthly",
            "999999999.99",
        ),
    ]

    # (product_code, fee_code, fee_name, basis, rate, timing)
    default_fees = {
        "ML_SHORT": [
            ("PROC", "Processing fee", "percentage_of_principal", "3.000000", "at_disbursement"),
        ],
        "ML_MEDIUM": [
            ("PROC", "Processing fee", "percentage_of_principal", "3.000000", "at_disbursement"),
        ],
        "ML_SALARY": [
            ("PROC", "Processing fee", "percentage_of_principal", "2.000000", "at_disbursement"),
        ],
    }

    for (
        code,
        name,
        method,
        rate,
        min_amt,
        max_amt,
        min_term,
        max_term,
        mult,
        guarantors,
        penalty,
        freq,
        threshold,
    ) in defaults:
        exists = (
            db.session.query(LoanProduct)
            .filter_by(
                tenant_id=tenant.id,
                code=code,
            )
            .first()
        )
        if exists is not None:
            continue

        product = LoanProduct(
            tenant_id=tenant.id,
            code=code,
            name=name,
            interest_method=method,
            interest_rate=Decimal(rate),
            min_amount=Decimal(min_amt),
            max_amount=Decimal(max_amt),
            min_term_months=min_term,
            max_term_months=max_term,
            max_savings_multiple=Decimal(mult),
            requires_guarantors=guarantors,
            penalty_rate_per_day=Decimal(penalty),
            schedule_frequency=freq,
            approval_threshold=Decimal(threshold),
            active=True,
        )
        db.session.add(product)
        db.session.flush()

        for fee_code, fee_name, basis, fee_rate, timing in default_fees[code]:
            db.session.add(
                LoanProductFee(
                    tenant_id=tenant.id,
                    product_id=product.id,
                    code=fee_code,
                    name=fee_name,
                    basis=basis,
                    rate=Decimal(fee_rate),
                    timing=timing,
                    active=True,
                )
            )

    db.session.flush()


def _seed_default_governance_catalogues(tenant_id: int) -> None:
    """Create the default governance catalogues for a tenant (ADR-0057 D3, D4).

    Idempotent: skips any code already present for the tenant. Called
    during SACCO/hybrid provisioning; safe to re-run for backfill of
    pre-10.3a tenants.

    Group edition does not call this -- group_positions continues to
    serve it (D10/D13).

    Runs inside the caller's tenant context. If called standalone,
    sets the tenant context itself.
    """
    from ...core.tenancy.context import get_tenant_id, set_tenant
    from ...platform.tenants.models import Tenant
    from ...tenants.governance.models import (
        BodyCatalogue,
        PositionCatalogue,
    )

    tenant = db.session.get(Tenant, int(tenant_id))
    if tenant is None:
        return

    if get_tenant_id() != int(tenant_id):
        set_tenant(tenant)

    for spec in DEFAULT_POSITION_CATALOGUE:
        existing = (
            db.session.query(PositionCatalogue)
            .filter(
                PositionCatalogue.tenant_id == tenant.id,
                PositionCatalogue.code == spec["code"],
            )
            .one_or_none()
        )
        if existing is not None:
            continue
        db.session.add(
            PositionCatalogue(
                tenant_id=tenant.id,
                code=spec["code"],
                display_name=spec["display_name"],
                requires_board_membership=spec["requires_board_membership"],
                is_officer=spec["is_officer"],
                is_standard=True,
            )
        )

    for spec in DEFAULT_BODY_CATALOGUE:
        existing = (
            db.session.query(BodyCatalogue)
            .filter(
                BodyCatalogue.tenant_id == tenant.id,
                BodyCatalogue.code == spec["code"],
            )
            .one_or_none()
        )
        if existing is not None:
            continue
        db.session.add(
            BodyCatalogue(
                tenant_id=tenant.id,
                code=spec["code"],
                display_name=spec["display_name"],
                min_size=spec["min_size"],
                max_size=spec["max_size"],
                quorum_size=spec["quorum_size"],
                term_years=spec["term_years"],
                requires_tenant_config=spec["requires_tenant_config"],
                jurisdiction=spec["jurisdiction"],
            )
        )

    db.session.flush()
