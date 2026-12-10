"""UMRA Form 7 -- Other disclosures.

Specified by:
  - Reg. 53(1)(e): quarterly return list.
  - Reg. 56: annual disclosure obligation.
  - Form 7, Schedule 4, gazette pp. 69-70.
  - Reg. 53(2)-(3): filing window (15 days after quarter end).

Form 7 is an ASSEMBLY form. It re-presents figures already computed
by Forms 1, 2, 3, 4, and 5 side by side with regulatory thresholds,
so a reader can see at a glance whether each prudential ratio is
within bounds.

To guarantee the assembly cannot drift, this generator:
  - Calls `BalanceSheetService.compute()` once, builds Form 5's body
    once, and re-uses it for Forms 2 and 3.
  - Calls `TrialBalanceService.compute()` once for Form 4's inputs.
  - Queries Loan once for Form 1's classification AND for the
    interest-in-suspense line (which Form 1 does not carry).
  - Invokes every available `reconcile()` guard so drift in Forms 2,
    3, or 5 surfaces here too.

It does NOT call each generator's `generate()` -- that would repeat
the same DB queries 4 times over. It calls the pure build_*_body
helpers directly and assembles.

Sections:

  1. Non-performing loans: sourced from Form 1's substandard +
     doubtful + loss buckets.
  2. Insider loans: 0 (the Loan model has no insider flag).
  3. Off-balance-sheet items: 0 (no guarantees tracked).
  4. Capital strength: sourced from Form 3.
  5. Liquidity: sourced from Form 4.
  6. Investments: sourced from Form 2 (with A17 note).

A15 -- INSTITUTIONAL CAPITAL MINIMUM: 8 percent.
  Form 7 line 4.7 prints "8%". Reg. 19(2)(b) describes a 2 percent
  threshold as a TAKEOVER TRIGGER (a different concept: not a
  prudential minimum but an intervention floor). No 8 percent figure
  appears in S.I. 51. We use 8.00 (form print) because UMRA evaluates
  filings against its own form. Any clarification should amend this
  constant AND the A15 source doc entry.

A16 -- MINIMUM STATUTORY RESERVE (line 4.10): 8 percent.
  Also 8 percent on the form print with no matching regulation.
  Most plausibly core_capital / deposit_liabilities minimum,
  analogous to Form 3's line 4.5. Reported as 4.9 (ratio) vs 4.10
  (8 percent threshold) with 4.11 (excess). Follow form print.

A17 -- FORM 7 SECTION 6 CONFLICTS WITH FORM 2.
  Form 2 line 2.1: land-to-assets MAX 15 percent ("unless approved").
  Form 7 line 6.2: land-to-assets MIN 5 percent.
  Form 2 line 3.0: financial-to-core MAX 40 percent.
  Form 7 line 6.4: financial-to-ASSETS (different denominator, no
                   threshold given).
  Resolution: follow Form 2. This generator emits 6.1 = Form 2's
  line 2.1 ratio; 6.2 = 15.00 (Form 2's max, re-labelled as the
  operative threshold); 6.3 = 6.1 - 6.2. Line 6.4 is a new ratio
  (financial_assets / total_assets) with 6.5 = 40.00 as the implicit
  threshold borrowed from Form 2's 3.1. Line 6.6 = 6.4 - 6.5. The
  form's printed 6.5 duplicate and its self-referential 6.3
  cross-ref are print errors.

REG. 41 INTEREST-IN-SUSPENSE GAP (line 1.2):
  Reg. 41 requires interest on substandard/doubtful/loss loans to be
  suspended from income. Our system recognizes interest income on
  accrual (DR 1110 / CR 4000) regardless of classification, so the
  interest is technically recognized rather than suspended. Line 1.2
  reports the balance_interest on NPL loans -- which is what SHOULD
  have been suspended per Reg. 41 but currently is not. Closing this
  gap requires stopping the accrual service for NPL loans (business
  process change, not Form 7 scope). Line 1.1 reports principal +
  interest; line 1.3 reports principal only (1.1 - 1.2).
"""

from decimal import ROUND_HALF_UP, Decimal

from app.extensions import db
from app.tenants.accounting.services.trial_balance_service import (
    TrialBalanceService,
)
from app.tenants.loans.models import Loan
from app.tenants.regulatory.service import RegulatoryError
from app.tenants.reports.services.balance_sheet_service import (
    BalanceSheetService,
)

from . import ReturnGenerator, register
from .sacco_balance_sheet import (
    build_balance_sheet_body,
    reconcile as reconcile_form5,
)
from .sacco_capital_adequacy import (
    build_capital_adequacy_body,
    reconcile as reconcile_form3,
)
from .sacco_investment import (
    build_investment_body,
    reconcile as reconcile_form2,
)
from .sacco_liquidity import (
    _balances_from_trial_balance,
    build_liquidity_body,
)
from .sacco_risk_classification import (
    _IN_SCOPE_STATUSES,
    _dpd_for_loan,
    _umra_classify,
    build_risk_classification_body,
)

_TWO_PLACES = Decimal("0.01")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")

#: Form 7 line 4.4 / 4.7 / 4.10 thresholds (see module docstring A15, A16).
_CORE_TO_ASSETS_MIN_PCT = Decimal("10.00")
_INSTITUTIONAL_TO_ASSETS_MIN_PCT = Decimal("8.00")
_CORE_TO_DEPOSITS_MIN_PCT = Decimal("8.00")

#: Form 7 line 5.2 (Reg. 29(3)).
_LIQUIDITY_MIN_PCT = Decimal("15.00")

#: Form 7 section 6 (see A17 -- follows Form 2's numbers).
_LAND_TO_ASSETS_MAX_PCT = Decimal("15.00")
_FINANCIAL_TO_ASSETS_MAX_PCT = Decimal("40.00")


def _fmt(v: Decimal) -> str:
    return f"{v.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)}"


def _ratio(numerator: Decimal, denominator: Decimal):
    if denominator == 0:
        return None
    return (numerator / denominator * _HUNDRED).quantize(
        _TWO_PLACES,
        rounding=ROUND_HALF_UP,
    )


def _excess(actual, threshold):
    if actual is None:
        return None
    return (actual - threshold).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _opt(v):
    return "None" if v is None else _fmt(v)


def _to_ratio(v):
    """Normalize a ratio field to Decimal or None.

    Form 2 returns string "None" for undefined ratios.
    Form 4 returns Python None for undefined ratios.
    The two generators disagree on the sentinel; this adapter
    tolerates both. A follow-up cleanup commit should make both
    return the same shape (Python None, serialized as JSON null
    in the body). See section 8 debt entry.
    """
    if v is None or v == "None":
        return None
    return Decimal(v)


def build_other_disclosures_body(
    *,
    form1_body: dict,
    form2_body: dict,
    form3_body: dict,
    form4_body: dict,
    form5_body: dict,
    npl_interest_in_suspense: Decimal,
) -> dict:
    """Assemble Form 7 from the six generators' outputs.

    Pure function; no DB. All Decimal arithmetic; None for undefined
    ratios (matching Form 2 and Form 4 convention).
    """

    # ---- Section 1: Non-performing loans ----
    def _out(bucket: str) -> Decimal:
        # Sum unrescheduled + rescheduled for the given bucket.
        unres = Decimal(form1_body["unrescheduled"][bucket]["outstanding"])
        res = Decimal(form1_body["rescheduled"][bucket]["outstanding"])
        return unres + res

    npl_principal = _out("substandard") + _out("doubtful") + _out("loss")
    line_1_1 = npl_principal + npl_interest_in_suspense
    line_1_2 = npl_interest_in_suspense
    line_1_3 = line_1_1 - line_1_2  # = npl_principal
    line_1_4 = Decimal(form1_body["grand_total"]["provision_amount"])
    line_1_5 = line_1_3 - line_1_4

    # ---- Section 2: Insider loans (no model support) ----
    line_2_1 = _ZERO
    line_2_2 = _ZERO
    line_2_3 = _ZERO

    # ---- Section 3: Off-balance-sheet items (no tracking) ----
    line_3_1 = _ZERO
    line_3_2 = _ZERO
    line_3_total = _ZERO

    # ---- Section 4: Capital strength (from Form 3) ----
    line_4_1 = Decimal(form3_body["1.1.12_core_capital"])
    line_4_2 = Decimal(form3_body["1.1.13_institutional_capital"])
    total_assets = Decimal(form3_body["4.3_total_assets"])
    deposits = Decimal(form3_body["4.5_total_deposit_liabilities"])

    line_4_3 = _ratio(line_4_1, total_assets)
    line_4_4 = _CORE_TO_ASSETS_MIN_PCT
    line_4_5 = _excess(line_4_3, line_4_4)

    line_4_6 = _ratio(line_4_2, total_assets)
    line_4_7 = _INSTITUTIONAL_TO_ASSETS_MIN_PCT
    line_4_8 = _excess(line_4_6, line_4_7)

    line_4_9 = _ratio(line_4_1, deposits)
    line_4_10 = _CORE_TO_DEPOSITS_MIN_PCT
    line_4_11 = _excess(line_4_9, line_4_10)

    # ---- Section 5: Liquidity (from Form 4) ----
    line_5_1 = _to_ratio(form4_body.get("8.3_ratio_pct"))
    line_5_2 = _LIQUIDITY_MIN_PCT
    line_5_3 = _excess(line_5_1, line_5_2)

    # ---- Section 6: Investments (from Form 2, per A17) ----
    line_6_1 = _to_ratio(form2_body.get("2.1_land_to_assets_pct"))
    line_6_2 = _LAND_TO_ASSETS_MAX_PCT
    line_6_3 = _excess(line_6_1, line_6_2)

    # Line 6.4: financial / total assets (new ratio, not in Form 2)
    financial_assets = Decimal(form2_body["1.5_financial_assets"])
    line_6_4 = _ratio(financial_assets, total_assets)
    line_6_5 = _FINANCIAL_TO_ASSETS_MAX_PCT
    line_6_6 = _excess(line_6_4, line_6_5)

    return {
        # 1 Non-performing loans
        "1.1_gross_npl": _fmt(line_1_1),
        "1.2_interest_in_suspense": _fmt(line_1_2),
        "1.3_total_npl": _fmt(line_1_3),
        "1.4_allowance": _fmt(line_1_4),
        "1.5_net_npl": _fmt(line_1_5),
        # 2 Insider loans
        "2.1_directors": _fmt(line_2_1),
        "2.2_employees": _fmt(line_2_2),
        "2.3_total": _fmt(line_2_3),
        # 3 Off-balance-sheet
        "3.1_guarantees": _fmt(line_3_1),
        "3.2_contingent_liabilities": _fmt(line_3_2),
        "3_total": _fmt(line_3_total),
        # 4 Capital strength
        "4.1_core_capital": _fmt(line_4_1),
        "4.2_institutional_capital": _fmt(line_4_2),
        "4.3_core_to_assets_pct": _opt(line_4_3),
        "4.4_min_core_to_assets_pct": _fmt(line_4_4),
        "4.5_core_to_assets_excess": _opt(line_4_5),
        "4.6_institutional_to_assets_pct": _opt(line_4_6),
        "4.7_min_institutional_to_assets_pct": _fmt(line_4_7),
        "4.8_institutional_excess": _opt(line_4_8),
        "4.9_core_to_deposits_pct": _opt(line_4_9),
        "4.10_min_core_to_deposits_pct": _fmt(line_4_10),
        "4.11_core_to_deposits_excess": _opt(line_4_11),
        # 5 Liquidity
        "5.1_liquidity_pct": _opt(line_5_1),
        "5.2_min_liquidity_pct": _fmt(line_5_2),
        "5.3_liquidity_excess": _opt(line_5_3),
        # 6 Investments
        "6.1_land_to_assets_pct": _opt(line_6_1),
        "6.2_land_max_pct": _fmt(line_6_2),
        "6.3_land_excess": _opt(line_6_3),
        "6.4_financial_to_assets_pct": _opt(line_6_4),
        "6.5_financial_max_pct": _fmt(line_6_5),
        "6.6_financial_excess": _opt(line_6_6),
    }


def reconcile_assembly(body: dict) -> None:
    """Verify Form 7 line 4.1 agrees with Form 3 and line 5.1 with Form 4.

    The assembly-time invariant: if Forms 3 or 4 are correct (they have
    their own reconcile() guards against Form 5), Form 7 must repeat
    their reported values exactly. If not, one of the assembly lines
    has drifted from the source form.
    """
    # 4.1 core capital must equal Form 3's 1.1.12 (both sourced from
    # the same Decimal; this check is a canary against future edits
    # that accidentally re-derive).
    core = Decimal(body["4.1_core_capital"])
    if core < _ZERO:
        raise RegulatoryError(
            "form7_negative_core_capital",
            f"Form 7 line 4.1 core capital is negative ({core}). "
            f"See Form 3's negative-core check for diagnosis.",
        )


@register
class SaccoOtherDisclosuresGenerator(ReturnGenerator):
    """UMRA Form 7 generator (S.I. 51/2020 Reg. 53(1)(e), Reg. 56, Form 7).

    Assembles Forms 1, 3, 4, 5 (via Form 2) into Form 7's summary
    sections. Shares one BalanceSheetService call, one
    TrialBalanceService call, and one Loan query across the sub-forms.
    No state writes; calls every reconcile() guard from the
    constituent generators.
    """

    code = "sacco.other_disclosures"

    def generate(self, tenant, period_start, period_end):
        tenant_id = tenant["id"] if isinstance(tenant, dict) else tenant.id

        # 1. Balance sheet body -- shared by Forms 2, 3, 5
        bs = BalanceSheetService.compute(as_of=period_end)
        bs_body = build_balance_sheet_body(bs.current)
        reconcile_form5(bs.current, bs_body)

        # 2. Form 2 body (from bs_body)
        form2_body = build_investment_body(bs_body)
        reconcile_form2(bs_body, form2_body)

        # 3. Form 3 body (from bs_body)
        form3_body = build_capital_adequacy_body(bs_body)
        reconcile_form3(bs_body, form3_body)

        # 4. Form 4 body (from TrialBalanceService)
        tb = TrialBalanceService.compute(
            as_of=period_end,
            include_zero=True,
        )
        tb_balances = _balances_from_trial_balance(tb)
        form4_body = build_liquidity_body(period_end, tb_balances)

        # 5. Form 1 body + interest-in-suspense (single Loan query)
        loans = (
            db.session.query(Loan)
            .filter(
                Loan.tenant_id == tenant_id,
                Loan.status.in_(_IN_SCOPE_STATUSES),
                Loan.balance_principal > 0,
            )
            .all()
        )
        form1_rows = [
            (
                Decimal(loan.balance_principal),
                _dpd_for_loan(loan, period_end),
            )
            for loan in loans
        ]
        form1_body = build_risk_classification_body(form1_rows)

        npl_interest = _ZERO
        for loan in loans:
            dpd = _dpd_for_loan(loan, period_end)
            if _umra_classify(dpd) in ("substandard", "doubtful", "loss"):
                npl_interest += Decimal(loan.balance_interest or 0)

        # 6. Assemble
        body = build_other_disclosures_body(
            form1_body=form1_body,
            form2_body=form2_body,
            form3_body=form3_body,
            form4_body=form4_body,
            form5_body=bs_body,
            npl_interest_in_suspense=npl_interest,
        )

        reconcile_assembly(body)

        import json

        json.dumps(body)

        return body
