"""Bulk member import from Excel (docs/04_functional_spec_sacco.md §10).

Flow:

    POST /members/import           -> stage(file) -> token
    GET  /members/import/<token>   -> preview(token)
    POST /members/import/<token>/commit -> commit(token)

``stage`` parses the workbook, validates every row, and writes the
valid rows to a JSON cache under ``instance/imports/<tenant>/``.
``preview`` reads that cache. ``commit`` reads it again and inserts
in batches.

Performance target
------------------
1,000 members in under 30 seconds (Phase 2 exit criterion). The
implementation achieves this by:

  - Parsing the workbook once, in openpyxl read-only mode.
  - Caching the parsed rows as JSON, so commit does not re-parse.
  - Encrypting the whole batch in one SQL call (``pgp_sym_encrypt``
    over an ``unnest``), not one call per row.
  - Inserting in batches of ``BATCH_SIZE`` with a single ``flush``
    per batch. The audit listener captures the whole batch in one
    ``before_flush`` / ``after_flush`` cycle.
"""

from __future__ import annotations

import contextlib
import json
import secrets
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from flask import current_app
from sqlalchemy import text

from app.extensions import db
from app.tenants.members.models import Member
from app.tenants.members.services.kyc_service import KycService
from app.tenants.members.services.member_number_service import (
    MemberNumberService,
)
from app.tenants.members.services.member_service import (
    _blind_index,
    _normalize_phone,
    _tenant_key,
)
from app.tenants.organization.models import Branch

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


REQUIRED_COLUMNS = {"first_name", "last_name", "date_of_birth", "phone"}

OPTIONAL_COLUMNS = {
    "middle_name",
    "email",
    "nin",
    "gender",
    "address",
    "branch_code",
    "joined_at",
    "member_no",
    "next_of_kin_name",
    "next_of_kin_relationship",
    "next_of_kin_phone",
    "beneficiary_name",
    "beneficiary_relationship",
    "beneficiary_phone",
    "beneficiary_share_percent",
}

ALL_COLUMNS = REQUIRED_COLUMNS | OPTIONAL_COLUMNS

#: Inserts per flush. Large enough to be fast, small enough that a
#: single bad row does not lose thousands of valid rows.
BATCH_SIZE = 500

#: Hard cap on rows per file, to bound memory and runtime.
MAX_ROWS = 10_000

#: Stage cache TTL. Stale files are deleted on next access.
STAGE_TTL_SECONDS = 3600


class ImportError_(Exception):
    """Bulk-import error. Name has an underscore to avoid shadowing
    the built-in ``ImportError`` used by Python import machinery.
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class RowError:
    row_number: int
    reason: str
    detail: str = ""


@dataclass
class ValidRow:
    row_number: int
    data: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Pure helpers (unit-tested)
# ---------------------------------------------------------------------------


def parse_date(value: Any) -> date | None:
    """Accept a ``datetime.date``, ``datetime.datetime``, or an ISO
    date string. Return ``None`` if unparseable.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def normalize_header(value: Any) -> str:
    """Turn a header cell into a canonical column name."""
    if value is None:
        return ""
    return str(value).strip().lower().replace(" ", "_")


def missing_required_columns(headers: Iterable[str]) -> set[str]:
    """Return the required columns absent from ``headers``."""
    present = {normalize_header(h) for h in headers}
    return REQUIRED_COLUMNS - present


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ImportService:
    # -- stage -----------------------------------------------------------

    @classmethod
    def stage(
        cls,
        tenant_id: int,
        file_stream,
        filename: str = "",
    ) -> dict:
        """Parse the workbook, cache the valid rows, return a summary.

        Does not write to the members table.
        """
        if not filename.lower().endswith(".xlsx"):
            raise ImportError_(
                "invalid_extension",
                "Upload an .xlsx file (Excel 2007 or later).",
            )

        try:
            import openpyxl
        except ImportError as exc:
            raise ImportError_(
                "openpyxl_missing",
                "openpyxl is required for bulk import.",
            ) from exc

        try:
            wb = openpyxl.load_workbook(
                file_stream,
                read_only=True,
                data_only=True,
            )
        except Exception as exc:
            raise ImportError_(
                "invalid_workbook",
                str(exc),
            ) from exc

        try:
            sheet = wb.active
            rows_iter = sheet.iter_rows(values_only=True)

            try:
                header_row = next(rows_iter)
            except StopIteration:
                raise ImportError_("empty_file", "The file has no rows.")

            headers = [normalize_header(h) for h in header_row]
            missing = missing_required_columns(headers)
            if missing:
                raise ImportError_(
                    "missing_columns",
                    "Missing required columns: " + ", ".join(sorted(missing)),
                )

            header_index = {h: i for i, h in enumerate(headers)}

            valid_rows, errors = cls._parse_rows(
                rows_iter,
                header_index,
                tenant_id,
            )
        finally:
            wb.close()

        if not valid_rows and not errors:
            raise ImportError_(
                "no_data_rows",
                "The file has no data rows.",
            )
        if len(valid_rows) > MAX_ROWS:
            raise ImportError_(
                "too_many_rows",
                f"At most {MAX_ROWS} rows per import.",
            )

        token = secrets.token_urlsafe(16)
        cls._write_stage(
            tenant_id,
            token,
            valid_rows,
            errors,
        )

        return {
            "token": token,
            "total_rows": len(valid_rows) + len(errors),
            "valid_rows": len(valid_rows),
            "error_rows": len(errors),
            "errors": [asdict(e) for e in errors[:200]],
        }

    # -- preview ---------------------------------------------------------

    @classmethod
    def preview(cls, tenant_id: int, token: str) -> dict:
        payload = cls._read_stage(tenant_id, token)
        valid = payload["valid_rows"]
        errors = payload["errors"]
        return {
            "token": token,
            "total_rows": len(valid) + len(errors),
            "valid_rows": len(valid),
            "error_rows": len(errors),
            "errors": errors[:200],
            "sample": [{"row_number": r["row_number"], "data": r["data"]} for r in valid[:50]],
        }

    # -- commit ----------------------------------------------------------

    @classmethod
    def commit(
        cls,
        tenant_id: int,
        token: str,
        actor_id: int | None,
    ) -> dict:
        payload = cls._read_stage(tenant_id, token)
        valid_rows = payload["valid_rows"]

        if not valid_rows:
            cls._drop_stage(tenant_id, token)
            return {
                "imported": 0,
                "skipped": 0,
                "elapsed_seconds": 0.0,
            }

        branches = cls._branch_lookup(tenant_id)
        default_branch = branches.get("HQ")
        if default_branch is None:
            any_branch = next(iter(branches.values()), None)
            if any_branch is None:
                raise ImportError_(
                    "no_branch",
                    "Tenant has no branches. Create one first.",
                )
            default_branch = any_branch

        key = _tenant_key(tenant_id)
        started = time.monotonic()

        imported = 0
        skipped = 0

        for chunk in cls._chunks(valid_rows, BATCH_SIZE):
            prepared = cls._prepare_chunk(
                chunk,
                tenant_id,
                key,
                branches,
                default_branch,
            )
            if not prepared:
                skipped += len(chunk)
                continue

            members = cls._build_members(prepared)
            db.session.add_all(members)
            db.session.flush()
            db.session.commit()
            imported += len(members)
            skipped += len(chunk) - len(members)

        elapsed = time.monotonic() - started
        cls._drop_stage(tenant_id, token)

        return {
            "imported": imported,
            "skipped": skipped,
            "elapsed_seconds": round(elapsed, 3),
        }

    # -- parsing ---------------------------------------------------------

    @classmethod
    def _parse_rows(cls, rows_iter, header_index, tenant_id):
        valid: list[ValidRow] = []
        errors: list[RowError] = []

        seen_nins: set[str] = set()
        seen_member_nos: set[str] = set()

        existing_nins, existing_member_nos = cls._existing_keys(
            tenant_id,
        )

        for row_number, row in enumerate(rows_iter, start=2):
            if row is None or all(v is None for v in row):
                continue

            data = cls._row_to_dict(row, header_index)
            err = cls._validate_row(
                data,
                row_number,
                seen_nins,
                seen_member_nos,
                existing_nins,
                existing_member_nos,
            )
            if err is not None:
                errors.append(err)
                continue

            if data.get("nin"):
                seen_nins.add(data["nin"])
            if data.get("member_no"):
                seen_member_nos.add(data["member_no"])
            valid.append(ValidRow(row_number=row_number, data=data))

        return valid, errors

    @staticmethod
    def _row_to_dict(row, header_index) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for column, idx in header_index.items():
            if column not in ALL_COLUMNS:
                continue
            if idx >= len(row):
                continue
            out[column] = row[idx]
        return out

    @classmethod
    def _validate_row(
        cls,
        data: dict[str, Any],
        row_number: int,
        seen_nins: set[str],
        seen_member_nos: set[str],
        existing_nins: set[str],
        existing_member_nos: set[str],
    ) -> RowError | None:
        first = (str(data.get("first_name") or "")).strip()
        last = (str(data.get("last_name") or "")).strip()
        if not first:
            return RowError(row_number, "missing_first_name")
        if not last:
            return RowError(row_number, "missing_last_name")

        dob = parse_date(data.get("date_of_birth"))
        if dob is None:
            return RowError(row_number, "invalid_date_of_birth")
        if dob > date.today():
            return RowError(row_number, "date_of_birth_in_future")

        raw_phone = (str(data.get("phone") or "")).strip()
        ok, reason = KycService.verify_phone(raw_phone)
        if not ok:
            return RowError(row_number, f"phone_{reason}")

        raw_nin = (str(data.get("nin") or "")).strip() or None
        if raw_nin:
            ok, reason = KycService.verify_nin(raw_nin)
            if not ok:
                return RowError(row_number, f"nin_{reason}")
            normalized = KycService.normalize_nin(raw_nin)
            if normalized in seen_nins:
                return RowError(row_number, "duplicate_nin_in_file")
            if normalized in existing_nins:
                return RowError(row_number, "duplicate_nin_in_db")
            data["nin"] = normalized

        raw_member_no = str(data.get("member_no") or "").strip().upper() or None
        if raw_member_no:
            if not MemberNumberService.validate(raw_member_no):
                return RowError(row_number, "invalid_member_no")
            if raw_member_no in seen_member_nos:
                return RowError(row_number, "duplicate_member_no_in_file")
            if raw_member_no in existing_member_nos:
                return RowError(row_number, "duplicate_member_no_in_db")
            data["member_no"] = raw_member_no

        data["first_name"] = first
        data["last_name"] = last
        data["middle_name"] = str(data.get("middle_name") or "").strip() or None
        data["date_of_birth"] = dob
        data["phone"] = raw_phone
        data["email"] = str(data.get("email") or "").strip() or None
        data["gender"] = str(data.get("gender") or "").strip().lower() or "undisclosed"
        data["address"] = str(data.get("address") or "").strip() or None
        data["branch_code"] = str(data.get("branch_code") or "").strip().upper() or None
        joined = parse_date(data.get("joined_at"))
        data["joined_at"] = joined.isoformat() if joined else None
        data["date_of_birth"] = dob.isoformat()

        return None

    # -- preparation -----------------------------------------------------

    @staticmethod
    def _chunks(seq: list, size: int):
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    @classmethod
    def _prepare_chunk(
        cls,
        chunk: list[dict],
        tenant_id: int,
        key: str,
        branches: dict[str, int],
        default_branch: int,
    ) -> list[dict]:
        """Build a list of insert-ready dicts for one batch.

        Encrypts all phones and NINs in a single SQL call per batch.
        """
        phones = [_normalize_phone(r["data"]["phone"]) for r in chunk]
        nins = [r["data"].get("nin") for r in chunk]

        phone_ciphers = cls._encrypt_batch(phones, key)
        nin_ciphers = cls._encrypt_batch(
            [n for n in nins if n],
            key,
        )

        nin_iter = iter(nin_ciphers)
        out: list[dict] = []

        for row, phone_norm in zip(chunk, phones, strict=False):
            data = row["data"]

            nin_plain = data.get("nin")
            nin_enc = next(nin_iter) if nin_plain else None
            nin_hash = _blind_index(nin_plain, tenant_id) if nin_plain else None

            branch_id = branches.get(data.get("branch_code") or "") or default_branch

            out.append(
                {
                    "tenant_id": tenant_id,
                    "member_no": data.get("member_no"),
                    "first_name": data["first_name"],
                    "middle_name": data.get("middle_name"),
                    "last_name": data["last_name"],
                    "nin_enc": nin_enc,
                    "nin_hash": nin_hash,
                    "phone_enc": phone_ciphers[len(out)],
                    "phone_hash": _blind_index(phone_norm, tenant_id),
                    "email": data.get("email"),
                    "date_of_birth": date.fromisoformat(data["date_of_birth"]),
                    "gender": data["gender"],
                    "address": data.get("address"),
                    "branch_id": branch_id,
                    "status": "draft",
                    "joined_at": (
                        datetime.fromisoformat(data["joined_at"])
                        if data.get("joined_at")
                        else datetime.now(UTC)
                    ),
                    "legacy_member_no": data.get("member_no"),
                }
            )

        return out

    @staticmethod
    def _encrypt_batch(values: list[str], key: str) -> list[bytes]:
        """Encrypt a list of plaintexts in one round trip."""
        if not values:
            return []
        rows = db.session.execute(
            text("SELECT pgp_sym_encrypt(v, :k) " "FROM unnest(CAST(:vals AS text[])) AS v"),
            {"k": key, "vals": values},
        ).fetchall()
        return [r[0] for r in rows]

    @classmethod
    def _build_members(cls, prepared: list[dict]) -> list[Member]:
        """Allocate member numbers and construct ORM objects.

        Rows that already supplied a ``member_no`` keep it. Rows
        without one get the next sequential value.
        """
        members: list[Member] = []
        pending = [p for p in prepared if not p["member_no"]]
        seq_start = cls._next_sequence_start(
            prepared[0]["tenant_id"],
            len(pending),
        )

        counter = seq_start
        for p in prepared:
            if not p["member_no"]:
                p["member_no"] = cls._format_member_no(
                    counter,
                    p["joined_at"],
                )
                counter += 1

            m = Member(
                tenant_id=p["tenant_id"],
                member_no=p["member_no"],
                legacy_member_no=p["legacy_member_no"],
                first_name=p["first_name"],
                middle_name=p["middle_name"],
                last_name=p["last_name"],
                nin_enc=p["nin_enc"],
                nin_hash=p["nin_hash"],
                phone_enc=p["phone_enc"],
                phone_hash=p["phone_hash"],
                email=p["email"],
                date_of_birth=p["date_of_birth"],
                gender=p["gender"],
                address=p["address"],
                branch_id=p["branch_id"],
                status=p["status"],
                joined_at=p["joined_at"],
            )
            members.append(m)

        return members

    @classmethod
    def _next_sequence_start(cls, tenant_id: int, needed: int) -> int:
        """Return the integer suffix to continue from.

        The current highest ``MBR-YYYY-NNNNNN`` for the tenant's year,
        plus one. If no members exist, starts at 1.
        """
        year = datetime.now(UTC).year
        prefix = f"MBR-{year}-"
        last = (
            db.session.query(Member.member_no)
            .filter(
                Member.tenant_id == tenant_id,
                Member.member_no.like(f"{prefix}%"),
            )
            .order_by(Member.member_no.desc())
            .limit(1)
            .scalar()
        )
        if last is None:
            return 1
        try:
            return int(last.split("-")[-1]) + 1
        except (ValueError, IndexError):
            return 1

    @staticmethod
    def _format_member_no(n: int, when: datetime) -> str:
        return f"MBR-{when.year}-{n:06d}"

    @staticmethod
    def _branch_lookup(tenant_id: int) -> dict[str, int]:
        rows = (
            db.session.query(Branch.code, Branch.id)
            .filter(
                Branch.tenant_id == tenant_id,
                Branch.active.is_(True),
            )
            .all()
        )
        return {code.upper(): bid for code, bid in rows}

    # -- existing-data lookup -------------------------------------------

    @staticmethod
    def _existing_keys(tenant_id: int) -> tuple[set[str], set[str]]:
        """Load existing NIN hashes and member numbers for the tenant.

        Used at parse time to surface duplicate-in-database errors
        before the user commits. The unique constraints re-check at
        commit; this is best-effort.
        """
        rows = (
            db.session.query(Member.nin_hash, Member.member_no)
            .filter(Member.tenant_id == tenant_id)
            .all()
        )
        nins = {r.nin_hash for r in rows if r.nin_hash}
        nos = {r.member_no for r in rows if r.member_no}
        return nins, nos

    # -- staging ---------------------------------------------------------

    @classmethod
    def _stage_dir(cls, tenant_id: int) -> Path:
        root = Path(current_app.instance_path) / "imports" / str(int(tenant_id))
        root.mkdir(parents=True, exist_ok=True)
        return root

    @classmethod
    def _stage_path(cls, tenant_id: int, token: str) -> Path:
        if not token or "/" in token or "\\" in token:
            raise ImportError_("invalid_token")
        return cls._stage_dir(tenant_id) / f"{token}.json"

    @classmethod
    def _write_stage(
        cls,
        tenant_id: int,
        token: str,
        valid: list[ValidRow],
        errors: list[RowError],
    ) -> None:
        payload = {
            "created_at": datetime.now(UTC).isoformat(),
            "valid_rows": [{"row_number": v.row_number, "data": v.data} for v in valid],
            "errors": [asdict(e) for e in errors],
        }
        cls._stage_path(tenant_id, token).write_text(
            json.dumps(payload),
            encoding="utf-8",
        )

    @classmethod
    def _read_stage(cls, tenant_id: int, token: str) -> dict:
        path = cls._stage_path(tenant_id, token)
        if not path.is_file():
            raise ImportError_(
                "stage_expired",
                "This import has expired or does not exist. " "Upload the file again.",
            )
        try:
            payload = json.loads(path.read_text("utf-8"))
        except Exception as exc:
            raise ImportError_(
                "stage_corrupt",
                str(exc),
            ) from exc

        created = payload.get("created_at")
        if created:
            try:
                age = (datetime.now(UTC) - datetime.fromisoformat(created)).total_seconds()
                if age > STAGE_TTL_SECONDS:
                    cls._drop_stage(tenant_id, token)
                    raise ImportError_("stage_expired")
            except ImportError_:
                raise
            except Exception:
                pass
        return payload

    @classmethod
    def _drop_stage(cls, tenant_id: int, token: str) -> None:
        with contextlib.suppress(Exception):
            cls._stage_path(tenant_id, token).unlink()
