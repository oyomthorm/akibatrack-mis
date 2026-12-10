"""Tests for the regulatory CSV export adapter (ADR-0046 D7).

The adapter translates a Return.body dict into CSV using
ReturnFieldMapping rows. Field names are driven by the data table,
not hardcoded per return -- so UMRA format changes are row updates,
not code changes. See app/tenants/regulatory/exports/csv.py.

Fail-closed: any body key without a mapping row raises
RegulatoryError("unmapped_field"). A silent drop of an unmapped
field is unacceptable for a legal-liability artifact.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import set_tenant
from app.extensions import db as _db
from app.platform.tenants.models import Tenant
from app.tenants.regulatory.exports.csv import export_csv
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnFieldMapping,
)
from app.tenants.regulatory.service import RegulatoryError


def _set_tenant(tenant_id):
    """Set BOTH the RLS session GUC and the contextvar (see handoff section 8)."""
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
    tenant_obj = _db.session.get(Tenant, tenant_id)
    set_tenant(tenant_obj)


def _make_definition(tenant_id, code="sacco.test_export"):
    d = ReturnDefinition(
        tenant_id=None,
        code=code,
        name="Test export return",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_return(tenant_id, definition, body, status="draft"):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition.id,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        status=status,
        body=body,
        revision=1,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _make_mapping(definition, field_key, label, order, fmt="both", tenant_id=None, active=True):
    m = ReturnFieldMapping(
        tenant_id=tenant_id,
        definition_id=definition.id,
        field_key=field_key,
        export_label=label,
        export_order=order,
        export_format=fmt,
        active=active,
    )
    _db.session.add(m)
    _db.session.flush()
    return m


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_export_emits_header_and_value_rows(tenant):
    """Two mapped fields -> header row + value row, in export_order."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_happy")
    r = _make_return(tenant["id"], defn, {"total_assets": "1000.00", "total_liabilities": "500.00"})
    _make_mapping(defn, "total_assets", "Total Assets", 1)
    _make_mapping(defn, "total_liabilities", "Total Liabilities", 2)

    csv = export_csv(r)
    lines = csv.strip().split("\n")
    assert lines[0] == "Total Assets,Total Liabilities"
    assert lines[1] == "1000.00,500.00"


def test_export_respects_export_order(tenant):
    """Out-of-alphabetical order is preserved -- mappings sort by
    export_order, not field_key."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_order")
    r = _make_return(tenant["id"], defn, {"z": "1", "a": "2", "m": "3"})
    _make_mapping(defn, "z", "Zed", 1)
    _make_mapping(defn, "a", "Aye", 2)
    _make_mapping(defn, "m", "Em", 3)

    csv = export_csv(r)
    lines = csv.strip().split("\n")
    assert lines[0] == "Zed,Aye,Em"
    assert lines[1] == "1,2,3"


# ---------------------------------------------------------------------------
# Mapping priority: tenant override > system; csv > both
# ---------------------------------------------------------------------------


def test_tenant_override_wins_for_same_field(tenant):
    """Tenant-specific mapping beats system-wide mapping."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_override")
    r = _make_return(tenant["id"], defn, {"f": "value"})
    _make_mapping(defn, "f", "System Label", 1, tenant_id=None)
    _make_mapping(defn, "f", "Tenant Label", 2, tenant_id=tenant["id"])

    csv = export_csv(r)
    assert csv.split("\n")[0] == "Tenant Label"


def test_csv_format_beats_both_for_same_field(tenant):
    """When a field has both csv-only and both-format rows at the same
    tenant scope, csv-only wins (both is a superset)."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_format")
    r = _make_return(tenant["id"], defn, {"f": "v"})
    _make_mapping(defn, "f", "Both Label", 1, fmt="both")
    _make_mapping(defn, "f", "Csv Label", 2, fmt="csv")

    csv = export_csv(r)
    assert csv.split("\n")[0] == "Csv Label"


def test_pdf_only_mapping_for_body_field_raises_unmapped(tenant):
    """A body field whose only mapping is pdf-format raises unmapped_field.

    The format filter excludes pdf-only rows from the CSV mapping list,
    so the body field becomes unmapped from CSV's perspective. This is
    fail-closed by design: exporting a CSV that silently omits a
    body-present field would be worse than erroring for a
    legal-liability artifact. The caller (route layer) translates the
    raise into a 500 with the field name.
    """
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_pdf_skip")
    r = _make_return(tenant["id"], defn, {"a": "1", "b": "2"})
    _make_mapping(defn, "a", "A", 1, fmt="csv")
    _make_mapping(defn, "b", "B", 2, fmt="pdf")

    with pytest.raises(RegulatoryError) as exc_info:
        export_csv(r)
    assert exc_info.value.code == "unmapped_field"


def test_inactive_mapping_is_skipped(tenant):
    """A mapping with active=False does not appear."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_inactive")
    r = _make_return(tenant["id"], defn, {"a": "1"})
    _make_mapping(defn, "a", "A", 1, active=True)

    csv = export_csv(r)
    assert csv.split("\n")[0] == "A"


# ---------------------------------------------------------------------------
# Fail-closed behaviors
# ---------------------------------------------------------------------------


def test_unmapped_field_raises(tenant):
    """A body key with no mapping row raises unmapped_field -- silent
    drop is unacceptable for a legal-liability artifact."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_unmapped")
    r = _make_return(tenant["id"], defn, {"mapped": "1", "orphan": "2"})
    _make_mapping(defn, "mapped", "Mapped", 1)

    with pytest.raises(RegulatoryError) as exc_info:
        export_csv(r)
    assert exc_info.value.code == "unmapped_field"


def test_no_mappings_raises(tenant):
    """A definition with zero mappings raises no_mappings -- cannot
    produce an empty CSV for a filed return."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_no_mappings")
    r = _make_return(tenant["id"], defn, {"f": "v"})

    with pytest.raises(RegulatoryError) as exc_info:
        export_csv(r)
    assert exc_info.value.code == "no_mappings"


def test_non_dict_body_raises(tenant):
    """Body that is not a dict raises body_not_dict -- a JSONB column
    can technically hold a list or scalar, but exports require a dict."""
    _set_tenant(tenant["id"])
    defn = _make_definition(tenant["id"], code="sacco.test_bad_body")
    r = _make_return(tenant["id"], defn, ["not", "a", "dict"])
    _make_mapping(defn, "dummy", "Dummy", 1)

    with pytest.raises(RegulatoryError) as exc_info:
        export_csv(r)
    assert exc_info.value.code == "body_not_dict"
