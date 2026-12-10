"""Unit tests for FineService (Phase 6 Part 4).

Scoped to catalog CRUD + service-level validation. Member-dependent
flows defer to integration (Member requires a Branch and 8 NOT NULL
columns; the applied table FKs on members.id).

Each test wipes prior committed rows for this tenant before running.
The `_wipe_tenant_tables` fixture in conftest.py predates the group
tables and does not know about group_fines_catalog / group_fines_applied,
so without this wipe the UNIQUE (tenant_id, code) constraint fires on
second create_catalog in a separate test. Root fix: add group tables
to _wipe_tenant_tables (see commit message).
"""

from decimal import Decimal

import pytest

from app.conftest import use_tenant
from app.extensions import db
from app.tenants.group.classification import GroupError
from app.tenants.group.models import GroupFineApplied, GroupFineCatalog
from app.tenants.group.services.fine_service import FineService


def _wipe_fines(tenant_id):
    """Remove committed fine rows left by prior tests (fixture gap)."""
    db.session.query(GroupFineApplied).filter_by(tenant_id=tenant_id).delete()
    db.session.query(GroupFineCatalog).filter_by(tenant_id=tenant_id).delete()
    db.session.commit()


class TestCatalogCreate:
    def test_create_returns_active_row(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                cat = FineService.create_catalog(
                    code="LATE",
                    name="Late attendance",
                    amount=Decimal("5000.00"),
                    reason_type="late",
                )
                db.session.commit()
                assert cat.id is not None
                assert cat.active is True
                assert cat.code == "LATE"
                assert cat.reason_type == "late"
                assert cat.tenant_id == tenant["id"]

    def test_duplicate_code_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000.00"),
                    reason_type="late",
                )
                with pytest.raises(GroupError) as exc:
                    FineService.create_catalog(
                        code="LATE",
                        name="Late again",
                        amount=Decimal("6000.00"),
                        reason_type="late",
                    )
                assert exc.value.code == "duplicate_code"

    def test_negative_amount_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                with pytest.raises(GroupError) as exc:
                    FineService.create_catalog(
                        code="BAD",
                        name="Bad",
                        amount=Decimal("-100.00"),
                        reason_type="other",
                    )
                assert exc.value.code == "negative_amount"

    def test_empty_code_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                with pytest.raises(GroupError) as exc:
                    FineService.create_catalog(
                        code="   ",
                        name="N",
                        amount=Decimal("100"),
                        reason_type="other",
                    )
                assert exc.value.code == "code_required"

    def test_empty_name_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                with pytest.raises(GroupError) as exc:
                    FineService.create_catalog(
                        code="X",
                        name="",
                        amount=Decimal("100"),
                        reason_type="other",
                    )
                assert exc.value.code == "name_required"

    def test_empty_reason_type_rejected(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                with pytest.raises(GroupError) as exc:
                    FineService.create_catalog(
                        code="X",
                        name="N",
                        amount=Decimal("100"),
                        reason_type="",
                    )
                assert exc.value.code == "reason_type_required"


class TestCatalogList:
    def test_list_returns_all_active_by_default(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000"),
                    reason_type="late",
                )
                FineService.create_catalog(
                    code="ABSENT",
                    name="Absent",
                    amount=Decimal("10000"),
                    reason_type="absent_no_apology",
                )
                db.session.commit()
                rows = FineService.list_catalog()
                assert len(rows) == 2

    def test_inactive_excluded_by_default(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                c1 = FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000"),
                    reason_type="late",
                )
                c2 = FineService.create_catalog(
                    code="ABSENT",
                    name="Absent",
                    amount=Decimal("10000"),
                    reason_type="absent_no_apology",
                )
                FineService.deactivate_catalog(c2)
                db.session.commit()

                active = FineService.list_catalog()
                assert len(active) == 1
                assert active[0].id == c1.id

                all_rows = FineService.list_catalog(active_only=False)
                assert len(all_rows) == 2


class TestDeactivate:
    def test_deactivate_sets_flag(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                cat = FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000"),
                    reason_type="late",
                )
                FineService.deactivate_catalog(cat)
                db.session.commit()
                assert cat.active is False

    def test_deactivated_still_readable(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                cat = FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000"),
                    reason_type="late",
                )
                cat_id = cat.id
                FineService.deactivate_catalog(cat)
                db.session.commit()

                reloaded = db.session.get(GroupFineCatalog, cat_id)
                assert reloaded is not None
                assert reloaded.active is False


class TestTenantIsolation:
    def test_catalog_rows_carry_tenant_id(self, app, tenant):
        with app.app_context():
            with use_tenant(tenant):
                _wipe_fines(tenant["id"])
                FineService.create_catalog(
                    code="LATE",
                    name="Late",
                    amount=Decimal("5000"),
                    reason_type="late",
                )
                db.session.commit()
                rows = FineService.list_catalog(active_only=False)
                assert len(rows) == 1
                assert rows[0].tenant_id == tenant["id"]
