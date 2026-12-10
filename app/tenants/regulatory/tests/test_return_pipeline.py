"""Pipeline end-to-end test: protocol -> generate -> export.

Proves the plumbing before any UMRA content exists (per
docs/32_phase9_1b_recon.md). Uses a test-only ReturnDefinition +
ReturnFieldMapping + TestReturnGenerator; no real generators.

The registry is process-global. Tests use a fixture that registers
TestReturnGenerator and pops on teardown — a leaked entry would
pollute subsequent tests.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from app.extensions import db as _db
from app.tenants.regulatory.exports.csv import export_csv
from app.tenants.regulatory.models import ReturnDefinition, ReturnFieldMapping
from app.tenants.regulatory.returns import (
    _REGISTRY,
    ReturnGenerator,
    get_generator,
    register,
    registered_codes,
)
from app.tenants.regulatory.service import RegulatoryError, ReturnService

_T = datetime(2026, 11, 1, 12, 0, 0, tzinfo=UTC)


def _set_tenant(tenant_id):
    _db.session.execute(text(f"SET LOCAL app.current_tenant = {int(tenant_id)}"))


def _make_definition(tenant_id, *, code="TEST_RET"):
    d = ReturnDefinition(
        tenant_id=tenant_id,
        code=code,
        name=f"Test {code}",
        cadence="monthly",
        applies_to="sacco",
        active=True,
        version=1,
        effective_from=date(2026, 1, 1),
    )
    _db.session.add(d)
    _db.session.flush()
    return d


def _make_mappings(definition_id, rows, *, tenant_id=None):
    """rows = [(field_key, label, order)] — system rows unless tenant_id set."""
    out = []
    for key, label, order in rows:
        m = ReturnFieldMapping(
            tenant_id=tenant_id,
            definition_id=definition_id,
            field_key=key,
            export_label=label,
            export_order=order,
            export_format="both",
            active=True,
        )
        _db.session.add(m)
        out.append(m)
    _db.session.flush()
    return out


class TestReturnGenerator(ReturnGenerator):
    code = "TEST_RET"

    def generate(self, tenant, period_start, period_end):
        return {"_test": True, "value": 42}


@pytest.fixture
def test_generator_registered():
    register(TestReturnGenerator)
    try:
        yield
    finally:
        _REGISTRY.pop(TestReturnGenerator.code, None)


# ------------------------------------------------------------------ protocol


class TestProtocol:
    def test_register_and_get(self):
        @register
        class _G(ReturnGenerator):
            code = "PIPE_PROTO_1"

            def generate(self, t, a, b):
                return {}

        try:
            gen = get_generator("PIPE_PROTO_1")
            assert isinstance(gen, _G)
        finally:
            _REGISTRY.pop("PIPE_PROTO_1", None)

    def test_get_unknown_returns_none(self):
        assert get_generator("NEVER_REGISTERED") is None

    def test_duplicate_code_raises(self):
        @register
        class _A(ReturnGenerator):
            code = "DUP_1"

            def generate(self, t, a, b):
                return {}

        try:
            with pytest.raises(RegulatoryError) as exc:

                @register
                class _B(ReturnGenerator):
                    code = "DUP_1"

                    def generate(self, t, a, b):
                        return {}

            assert exc.value.code == "duplicate_generator"
        finally:
            _REGISTRY.pop("DUP_1", None)

    def test_missing_code_raises(self):
        with pytest.raises(RegulatoryError) as exc:

            @register
            class _C(ReturnGenerator):
                def generate(self, t, a, b):
                    return {}

        assert exc.value.code == "generator_missing_code"

    def test_registered_codes_snapshot(self):
        @register
        class _S(ReturnGenerator):
            code = "SNAP_1"

            def generate(self, t, a, b):
                return {}

        try:
            assert "SNAP_1" in registered_codes()
        finally:
            _REGISTRY.pop("SNAP_1", None)


# ------------------------------------------------------------------ csv export


class TestCsvExport:
    def test_ordering_respects_export_order(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="ORDER_RET")
        _make_mappings(d.id, [("b", "Bee", 2), ("a", "Ay", 1), ("c", "Cee", 3)])
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"a": 1, "b": 2, "c": 3},
        )
        assert export_csv(r) == "Ay,Bee,Cee\n1,2,3\n"

    def test_unmapped_body_field_raises(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="GAP_RET")
        _make_mappings(d.id, [("a", "Ay", 0)])
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"a": 1, "extra": 2},
        )
        with pytest.raises(RegulatoryError) as exc:
            export_csv(r)
        assert exc.value.code == "unmapped_field"
        assert "extra" in str(exc.value)

    def test_no_mappings_raises(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="NOMAP_RET")
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"a": 1},
        )
        with pytest.raises(RegulatoryError) as exc:
            export_csv(r)
        assert exc.value.code == "no_mappings"

    def test_tenant_override_wins(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="OVR_RET")
        _make_mappings(d.id, [("v", "SYSTEM_LABEL", 0)])
        _make_mappings(d.id, [("v", "TENANT_LABEL", 0)], tenant_id=tenant["id"])
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"v": "x"},
        )
        assert export_csv(r) == "TENANT_LABEL\nx\n"

    def test_inactive_mapping_skipped(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="INACT_RET")
        _db.session.add(
            ReturnFieldMapping(
                tenant_id=None,
                definition_id=d.id,
                field_key="v",
                export_label="Active",
                export_order=0,
                export_format="both",
                active=True,
            )
        )
        _db.session.add(
            ReturnFieldMapping(
                tenant_id=None,
                definition_id=d.id,
                field_key="dead",
                export_label="Dead",
                export_order=1,
                export_format="both",
                active=False,
            )
        )
        _db.session.flush()
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"v": 1},
        )
        assert export_csv(r) == "Active\n1\n"

    def test_pdf_only_mapping_skipped_for_csv(self, db_session, tenant):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"], code="PDF_RET")
        _db.session.add(
            ReturnFieldMapping(
                tenant_id=None,
                definition_id=d.id,
                field_key="v",
                export_label="CSV_FIELD",
                export_order=0,
                export_format="csv",
                active=True,
            )
        )
        _db.session.add(
            ReturnFieldMapping(
                tenant_id=None,
                definition_id=d.id,
                field_key="p",
                export_label="PDF_ONLY",
                export_order=1,
                export_format="pdf",
                active=True,
            )
        )
        _db.session.flush()
        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body={"v": "x"},
        )
        assert export_csv(r) == "CSV_FIELD\nx\n"


# ------------------------------------------------------------------ end-to-end


class TestEndToEnd:
    def test_draft_generate_export(
        self,
        db_session,
        tenant,
        test_generator_registered,
    ):
        _set_tenant(tenant["id"])
        d = _make_definition(tenant["id"])
        _make_mappings(d.id, [("value", "VALUE", 0), ("_test", "TEST", 1)])

        gen = get_generator("TEST_RET")
        assert gen is not None
        body = gen.generate(tenant, date(2026, 11, 1), date(2026, 11, 30))

        r = ReturnService.create_draft(
            tenant_id=tenant["id"],
            definition_id=d.id,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            body=body,
        )
        assert export_csv(r) == "VALUE,TEST\n42,True\n"
