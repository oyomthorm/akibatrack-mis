"""Classification constants must stay in sync with the journal's source kinds
and the seeded chart of accounts.

If a new source_kind lands in KNOWN_SOURCE_KINDS without a matching entry
in CASH_FLOW_CATEGORY, CashFlowService would raise at render time. This
test catches the drift at import time, not at report time.
"""

from __future__ import annotations

import pytest

from app.core.tenancy.provisioning import DEFAULT_GL_ACCOUNTS
from app.tenants.accounting.services.gl_service import KNOWN_SOURCE_KINDS
from app.tenants.reports.classification import (
    CASH_ACCOUNTS,
    CASH_FLOW_CATEGORY,
)


def test_cash_accounts_subset_of_chart():
    chart_codes = {code for code, _, _ in DEFAULT_GL_ACCOUNTS}
    missing = CASH_ACCOUNTS - chart_codes
    assert not missing, (
        f"CASH_ACCOUNTS references codes not in DEFAULT_GL_ACCOUNTS: " f"{sorted(missing)}"
    )


def test_cash_accounts_are_asset_type():
    chart_types = {code: type_ for code, _, type_ in DEFAULT_GL_ACCOUNTS}
    for code in CASH_ACCOUNTS:
        assert chart_types[code] == "asset", (
            f"{code} is in CASH_ACCOUNTS but has type {chart_types[code]!r}; "
            f"cash accounts must be asset-type"
        )


def test_cash_flow_category_covers_known_source_kinds():
    """Every KNOWN_SOURCE_KINDS entry needs a cash-flow classification.

    ``<kind>.reversal`` entries inherit their base kind's classification
    automatically (ADR-0037 §D11), so they are not required to appear in
    the constant.
    """
    missing = set()
    for kind in KNOWN_SOURCE_KINDS:
        if kind in CASH_FLOW_CATEGORY:
            continue
        if kind.endswith(".reversal"):
            base = kind.removesuffix(".reversal")
            if base in CASH_FLOW_CATEGORY:
                continue
        missing.add(kind)
    assert not missing, f"CASH_FLOW_CATEGORY missing classifications for: {sorted(missing)}"


def test_cash_flow_category_values_are_valid():
    valid = {"operating", "investing", "financing"}
    invalid = {k: v for k, v in CASH_FLOW_CATEGORY.items() if v not in valid}
    assert not invalid, f"CASH_FLOW_CATEGORY has invalid categories: {invalid}"


def test_cash_flow_category_covers_no_unknown_kinds():
    """Extra entries in CASH_FLOW_CATEGORY that aren't in KNOWN_SOURCE_KINDS
    are dead code. Prune them.
    """
    extra = set(CASH_FLOW_CATEGORY) - set(KNOWN_SOURCE_KINDS)
    assert not extra, (
        f"CASH_FLOW_CATEGORY has entries not in KNOWN_SOURCE_KINDS: " f"{sorted(extra)}"
    )
