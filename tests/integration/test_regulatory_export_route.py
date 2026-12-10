"""Tests for the regulatory CSV export HTTP route.

The route is a thin wrapper around export_csv(): resolve the return,
guard permission + format + body presence, stream CSV as download.
Field-level adapter behavior lives in test_regulatory_export_csv.py
(this file only covers the HTTP wrapping).
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import set_tenant
from app.extensions import db as _db
from app.platform.tenants.models import Tenant
from app.tenants.regulatory.models import (
    Return,
    ReturnDefinition,
    ReturnFieldMapping,
)


def _set_tenant_ctx(tenant_id):
    """Set BOTH the RLS session GUC and the contextvar."""
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))
    tenant_obj = _db.session.get(Tenant, tenant_id)
    set_tenant(tenant_obj)


def _make_definition(code):
    """Create a system-wide ReturnDefinition with a unique code."""
    d = ReturnDefinition(
        tenant_id=None,
        code=code,
        name=f"Test route return {code}",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_return(tenant_id, definition, body):
    r = Return(
        tenant_id=tenant_id,
        definition_id=definition.id,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        status="draft",
        body=body,
        revision=1,
    )
    _db.session.add(r)
    _db.session.flush()
    return r


def _make_mapping(definition, field_key, label, order):
    m = ReturnFieldMapping(
        tenant_id=None,
        definition_id=definition.id,
        field_key=field_key,
        export_label=label,
        export_order=order,
        export_format="both",
        active=True,
    )
    _db.session.add(m)
    _db.session.flush()
    return m


@pytest.fixture
def seeded_return(app, tenant):
    """Create definition + return + mappings in the test tenant; commit."""
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_route_happy")
    r = _make_return(
        tenant["id"],
        defn,
        {"field_a": "100.00", "field_b": "200.00"},
    )
    _make_mapping(defn, "field_a", "Field A", 1)
    _make_mapping(defn, "field_b", "Field B", 2)
    _db.session.commit()
    return {"return_id": r.id, "definition_id": defn.id}


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_export_returns_csv_with_correct_headers(http_client, seeded_return):
    resp = http_client.get(f"/regulatory/returns/{seeded_return['return_id']}/export")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    disp = resp.headers.get("Content-Disposition", "")
    assert "attachment" in disp
    assert "sacco-test_route_happy-2026-01-01-to-2026-01-31.csv" in disp
    body = resp.data.decode("utf-8")
    lines = body.strip().split("\n")
    assert lines[0] == "Field A,Field B"
    assert lines[1] == "100.00,200.00"


def test_export_accepts_explicit_csv_format(http_client, seeded_return):
    resp = http_client.get(f"/regulatory/returns/{seeded_return['return_id']}/export?format=csv")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


def test_export_rejects_unsupported_format(http_client, seeded_return):
    resp = http_client.get(f"/regulatory/returns/{seeded_return['return_id']}/export?format=pdf")
    assert resp.status_code == 400


def test_export_nonexistent_return_returns_404(http_client, tenant):
    resp = http_client.get("/regulatory/returns/999999/export")
    assert resp.status_code == 404


def test_export_no_body_returns_400(http_client, tenant):
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_route_nobody")
    r = _make_return(tenant["id"], defn, None)
    _make_mapping(defn, "field_a", "Field A", 1)
    _db.session.commit()

    resp = http_client.get(f"/regulatory/returns/{r.id}/export")
    assert resp.status_code == 400


def test_export_unmapped_field_returns_500(http_client, tenant):
    _set_tenant_ctx(tenant["id"])
    defn = _make_definition("sacco.test_route_unmapped")
    r = _make_return(tenant["id"], defn, {"mapped": "1", "orphan": "2"})
    _make_mapping(defn, "mapped", "Mapped", 1)
    _db.session.commit()

    resp = http_client.get(f"/regulatory/returns/{r.id}/export")
    assert resp.status_code == 500
