"""CSV export adapter for regulatory returns (ADR-0046 D7).

Reads Return.body (JSONB dict), looks up ReturnFieldMapping rows for
the definition, emits two-row CSV (header + values).

Mapping semantics:
- field_key matches Return.body keys
- export_label is the CSV column header
- export_order determines column order
- export_format filters: 'csv' and 'both' included; 'pdf' skipped
- tenant_id NULL = system-wide row; tenant_id = X = tenant override
- active = false = skipped

Fail-closed: any Return.body key without a mapping row raises
RegulatoryError("unmapped_field"). A silent drop of an unmapped body
field is unacceptable for a legal-liability artifact.
"""

import csv
import io

from sqlalchemy import or_

from app.tenants.regulatory.models import ReturnFieldMapping
from app.tenants.regulatory.service import RegulatoryError


def _priority(m):
    """Lower tuple wins: tenant-specific before system, csv before both."""
    return (
        0 if m.tenant_id is not None else 1,
        0 if m.export_format == "csv" else 1,
    )


def _effective_mappings(return_):
    """Pick one row per field_key, then sort by export_order."""
    rows = ReturnFieldMapping.query.filter(
        ReturnFieldMapping.definition_id == return_.definition_id,
        ReturnFieldMapping.active.is_(True),
        ReturnFieldMapping.export_format.in_(("csv", "both")),
        or_(
            ReturnFieldMapping.tenant_id.is_(None),
            ReturnFieldMapping.tenant_id == return_.tenant_id,
        ),
    ).all()

    by_field = {}
    for r in rows:
        existing = by_field.get(r.field_key)
        if existing is None or _priority(r) < _priority(existing):
            by_field[r.field_key] = r

    return sorted(by_field.values(), key=lambda m: m.export_order)


def export_csv(return_) -> str:
    """Return CSV text for a Return. Caller streams or saves it."""
    body = return_.body or {}
    if not isinstance(body, dict):
        raise RegulatoryError(
            "body_not_dict",
            f"Return {return_.id} body is {type(body).__name__}, not dict",
        )

    mappings = _effective_mappings(return_)
    if not mappings:
        raise RegulatoryError(
            "no_mappings",
            f"No CSV mappings for definition {return_.definition_id} "
            f"(tenant={return_.tenant_id})",
        )

    mapped_keys = {m.field_key for m in mappings}
    unmapped = set(body) - mapped_keys
    if unmapped:
        raise RegulatoryError(
            "unmapped_field",
            f"Return {return_.id} body keys not in mapping: " f"{sorted(unmapped)}",
        )

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([m.export_label for m in mappings])
    writer.writerow([body[m.field_key] for m in mappings])
    return buf.getvalue()
