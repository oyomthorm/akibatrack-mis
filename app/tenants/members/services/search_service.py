"""Member search (Phase 2 Part 7).

Auto-detects the search field from the query:

  - ``MBR-YYYY`` prefix   → member number, prefix match
  - ``CM`` / ``CF`` + 12  → NIN, exact blind-index lookup
  - digits only (9-12)    → phone, exact blind-index lookup
  - anything else         → name, word-by-word substring match

NIN and phone lookups never reveal the plaintext. The query is
normalized exactly as the write path normalizes it, then hashed with
the per-tenant key (ADR-0006). Two different tenants cannot
correlate their members.

The detection function is pure and unit-tested in
``tests/unit/test_search_detection.py``. The rest is a thin layer
over SQLAlchemy, tested in
``tests/integration/test_member_search.py``.
"""

from __future__ import annotations

import re

from flask import g
from sqlalchemy import and_, func

from app.tenants.members.models import MEMBER_STATUSES, Member
from app.tenants.members.services.member_service import (
    _blind_index,
    _normalize_phone,
)

#: NIN format (ADR-0021 §D2, L1). Two-letter prefix, 12 characters.
NIN_PATTERN = re.compile(r"^(CM|CF)[A-Z0-9]{10}[A-Z0-9]{2}$")

#: Member-number prefix (ADR-0020 §D1). ``MBR-YYYY``.
MEMBER_NO_PREFIX = re.compile(r"^MBR-\d{4}", re.IGNORECASE)

#: Characters permitted in a phone-number query in addition to digits.
PHONE_SEPARATORS = set("+- ()")


class SearchError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class SearchService:
    # ------------------------------------------------------------------
    # Detection (pure)
    # ------------------------------------------------------------------

    @staticmethod
    def detect_field(q: str) -> str:
        """Return the search field implied by the query.

        Returns one of ``"member_no"``, ``"nin"``, ``"phone"``,
        ``"name"``. Empty or whitespace-only input returns ``"name"``;
        callers should treat empty as "no query".

        The rules are intentionally forgiving. False positives on
        short strings are harmless: a search for a name that happens
        to look like a phone will simply match no rows under the
        phone strategy, which the caller sees as a zero-result
        search.
        """
        s = (q or "").strip()
        if not s:
            return "name"

        if MEMBER_NO_PREFIX.match(s):
            return "member_no"

        upper = s.upper().replace(" ", "")
        if NIN_PATTERN.match(upper):
            return "nin"

        # Phone: only digits, spaces, and the usual separators.
        non_digit_nonsep = [c for c in s if not c.isdigit() and c not in PHONE_SEPARATORS]
        digits = "".join(c for c in s if c.isdigit())
        if not non_digit_nonsep and 9 <= len(digits) <= 12:
            return "phone"

        return "name"

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    @classmethod
    def search(
        cls,
        q: str | None = None,
        status: str | None = None,
        page: int = 1,
        per_page: int = 25,
    ) -> tuple[list[Member], int, str | None]:
        """Return ``(rows, total, detected_field)``.

        ``detected_field`` is ``None`` when ``q`` is empty. RLS scopes
        the query automatically; the caller does not add a tenant
        filter.
        """
        try:
            page = max(1, int(page))
            per_page = max(1, min(200, int(per_page)))
        except (TypeError, ValueError):
            page, per_page = 1, 25

        q = (q or "").strip()

        base = Member.query.filter(Member.deleted_at.is_(None))
        if status and status in MEMBER_STATUSES:
            base = base.filter(Member.status == status)

        if not q:
            total = base.count()
            rows = (
                base.order_by(Member.member_no).offset((page - 1) * per_page).limit(per_page).all()
            )
            return rows, total, None

        field = cls.detect_field(q)
        stmt = cls._apply_field(base, q, field)

        total = stmt.count()
        rows = stmt.offset((page - 1) * per_page).limit(per_page).all()
        return rows, total, field

    # ------------------------------------------------------------------
    # Per-field strategies
    # ------------------------------------------------------------------

    @classmethod
    def _apply_field(cls, base, q: str, field: str):
        if field == "member_no":
            prefix = q.strip().upper()
            return base.filter(Member.member_no.like(f"{prefix}%")).order_by(Member.member_no)

        if field == "nin":
            h = _blind_index(q, cls._tenant_id())
            return base.filter(Member.nin_hash == h).order_by(Member.member_no)

        if field == "phone":
            norm = _normalize_phone(q)
            h = _blind_index(norm, cls._tenant_id())
            return base.filter(Member.phone_hash == h).order_by(Member.member_no)

        # Name: every whitespace-separated word must match somewhere
        # in the lowercased full name. Order-independent: "nakato
        # jane" matches "Jane Nakato".
        q_lower = q.lower()
        words = [w for w in q_lower.split() if w]
        if not words:
            return base.order_by(Member.member_no)

        full_name_expr = func.lower(
            func.concat(
                func.coalesce(Member.first_name, ""),
                " ",
                func.coalesce(Member.middle_name, ""),
                " ",
                func.coalesce(Member.last_name, ""),
            )
        )
        clauses = [full_name_expr.like(f"%{w}%") for w in words]
        return base.filter(and_(*clauses)).order_by(
            Member.last_name.asc(),
            Member.first_name.asc(),
            Member.member_no.asc(),
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _tenant_id() -> int:
        """Resolve the tenant id from the request or the contextvar.

        The HTTP path sets ``g.tenant`` in ``before_request``. The
        service and test paths set the tenancy contextvar via
        ``set_tenant``. Either is authoritative — the contextvar is
        what ``TenantMixin`` and the RLS listener read.
        """
        if getattr(g, "tenant", None):
            return int(g.tenant.id)

        from app.core.tenancy.context import get_tenant_id

        tid = get_tenant_id()
        if tid is None:
            raise SearchError("no_tenant")
        return int(tid)
