"""Integration tests for bulk import (Phase 2 Part 8).

Includes the exit-criterion test: 1,000 members in under 30 seconds.
"""

from __future__ import annotations

import io
import time
from datetime import date

import pytest
from sqlalchemy import text

from app.core.tenancy.context import clear_all, set_tenant
from app.extensions import db
from app.platform.tenants.models import Tenant
from app.tenants.members.models import (
    Beneficiary,
    Member,
    MemberDocument,
    NextOfKin,
)
from app.tenants.members.services.import_service import (
    ImportError_,
    ImportService,
)
from app.tenants.members.services.member_service import MemberService
from app.tenants.organization.models import Branch


@pytest.fixture(autouse=True)
def _clean(app):
    def _wipe_db():
        from app.core.tenancy.context import set_platform_admin

        set_platform_admin(True)
        try:
            db.session.execute(text("SET LOCAL app.is_platform_admin = 'true'"))
            db.session.query(MemberDocument).delete()
            db.session.query(Beneficiary).delete()
            db.session.query(NextOfKin).delete()
            db.session.query(Member).delete()
            db.session.commit()
        except BaseException:
            db.session.rollback()
        finally:
            clear_all()

    def _wipe_stage():
        import shutil
        from pathlib import Path

        root = Path(app.instance_path) / "imports"
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)

    with app.app_context():
        _wipe_db()
        _wipe_stage()
    yield
    with app.app_context():
        _wipe_db()
        _wipe_stage()


@pytest.fixture
def tb(app, tenant):
    with app.app_context():
        t = db.session.get(Tenant, tenant["id"])
        set_tenant(t)
        db.session.execute(text(f"SET LOCAL app.current_tenant = {tenant['id']}"))
        b = Branch.query.filter(Branch.active.is_(True)).first()
        if b is None:
            b = Branch(
                tenant_id=tenant["id"],
                code="HQ",
                name="HQ",
                active=True,
            )
            db.session.add(b)
            db.session.commit()
        return {"tenant_id": tenant["id"], "branch_id": b.id}


def _xlsx(rows: list[list]) -> io.BytesIO:
    """Build a minimal .xlsx in memory. ``rows[0]`` is the header."""
    import openpyxl

    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet()
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _header():
    return [
        "first_name",
        "last_name",
        "date_of_birth",
        "phone",
        "nin",
        "branch_code",
    ]


# ---------------------------------------------------------------------------
# Stage
# ---------------------------------------------------------------------------


def test_stage_accepts_minimal_file(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772123456", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["valid_rows"] == 1
    assert summary["error_rows"] == 0


def test_stage_rejects_missing_columns(db_session, tb):
    xlsx = _xlsx([["first_name", "phone"], ["Jane", "0772123456"]])
    with pytest.raises(ImportError_) as exc:
        ImportService.stage(tb["tenant_id"], xlsx, "test.xlsx")
    assert exc.value.code == "missing_columns"


def test_stage_rejects_non_xlsx(db_session, tb):
    with pytest.raises(ImportError_) as exc:
        ImportService.stage(
            tb["tenant_id"],
            io.BytesIO(b"irrelevant"),
            "test.csv",
        )
    assert exc.value.code == "invalid_extension"


def test_stage_reports_bad_phone(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "abc", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["valid_rows"] == 0
    assert summary["error_rows"] == 1
    assert "phone" in summary["errors"][0]["reason"]


def test_stage_reports_bad_date(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "not-a-date", "0772123456", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["error_rows"] == 1
    assert "date_of_birth" in summary["errors"][0]["reason"]


def test_stage_reports_invalid_nin(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772123456", "XX1234567890AB", "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["error_rows"] == 1
    assert "nin" in summary["errors"][0]["reason"]


def test_stage_reports_duplicate_nin_in_file(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772111111", "CM1234567890AB", "HQ"],
            ["John", "Okello", "1991-01-01", "0772222222", "CM1234567890AB", "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["valid_rows"] == 1
    assert summary["error_rows"] == 1
    assert "duplicate_nin" in summary["errors"][0]["reason"]


def test_stage_allows_partial_success(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772111111", None, "HQ"],
            ["Bad", "Row", "not-a-date", "0772222222", None, "HQ"],
            ["John", "Okello", "1991-01-01", "0772333333", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    assert summary["valid_rows"] == 2
    assert summary["error_rows"] == 1


# ---------------------------------------------------------------------------
# Commit
# ---------------------------------------------------------------------------


def test_commit_inserts_rows(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772111111", None, "HQ"],
            ["John", "Okello", "1991-01-01", "0772222222", None, "HQ"],
            ["Mary", "Achieng", "1992-02-02", "0772333333", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    result = ImportService.commit(
        tb["tenant_id"],
        summary["token"],
        None,
    )
    assert result["imported"] == 3

    members = Member.query.all()
    assert len(members) == 3
    assert all(m.status == "draft" for m in members)


def test_commit_assigns_sequential_member_numbers(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["A", "One", "1990-01-01", "0772111111", None, "HQ"],
            ["B", "Two", "1990-01-01", "0772222222", None, "HQ"],
            ["C", "Three", "1990-01-01", "0772333333", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    ImportService.commit(tb["tenant_id"], summary["token"], None)

    nos = sorted(m.member_no for m in Member.query.all())
    assert nos[0].endswith("000001")
    assert nos[1].endswith("000002")
    assert nos[2].endswith("000003")


def test_commit_honors_supplied_member_no(db_session, tb):
    header = [*_header(), "member_no"]
    xlsx = _xlsx(
        [
            header,
            ["A", "One", "1990-01-01", "0772111111", None, "HQ", "MBR-2026-000500"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    ImportService.commit(tb["tenant_id"], summary["token"], None)

    m = Member.query.one()
    assert m.member_no == "MBR-2026-000500"
    assert m.legacy_member_no == "MBR-2026-000500"


def test_commit_encrypts_phone(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772123456", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    ImportService.commit(tb["tenant_id"], summary["token"], None)

    m = Member.query.one()
    assert m.phone_enc
    assert m.phone_enc != b"0772123456"
    assert m.phone_hash


def test_commit_sets_nin_when_present(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772123456", "CM1234567890AB", "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    ImportService.commit(tb["tenant_id"], summary["token"], None)

    m = Member.query.one()
    assert m.nin_enc
    assert m.nin_hash


def test_commit_expires_token(db_session, tb):
    xlsx = _xlsx(
        [
            _header(),
            ["Jane", "Nakato", "1990-05-14", "0772123456", None, "HQ"],
        ]
    )
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "test.xlsx",
    )
    ImportService.commit(tb["tenant_id"], summary["token"], None)
    with pytest.raises(ImportError_):
        ImportService.commit(
            tb["tenant_id"],
            summary["token"],
            None,
        )


# ---------------------------------------------------------------------------
# Exit criterion: 1,000 members in under 30 seconds
# ---------------------------------------------------------------------------


@pytest.mark.slow
def test_import_1000_members_under_30_seconds(db_session, tb):
    rows = [_header()]
    for i in range(1000):
        rows.append(
            [
                f"Member{i}",
                "Load",
                "1990-01-01",
                f"0772{i:06d}",
                None,
                "HQ",
            ]
        )

    xlsx = _xlsx(rows)

    t0 = time.monotonic()
    summary = ImportService.stage(
        tb["tenant_id"],
        xlsx,
        "bulk.xlsx",
    )
    ImportService.commit(
        tb["tenant_id"],
        summary["token"],
        None,
    )
    elapsed = time.monotonic() - t0

    assert summary["valid_rows"] == 1000, summary["errors"][:3]
    assert Member.query.count() == 1000
    assert elapsed < 30.0, f"import took {elapsed:.2f}s"
