"""Member numbering (ADR-0020).

Format: MBR-YYYY-NNNNNN, unique per tenant, sequence resets yearly.
"""

from __future__ import annotations

import re
from datetime import datetime

from app.extensions import db
from app.tenants.members.models import Member

PREFIX = "MBR"
PATTERN = re.compile(r"^MBR-(\d{4})-(\d{6})$")


class MemberNumberError(Exception):
    pass


class MemberNumberService:
    @classmethod
    def next(cls, tenant_id: int, year: int | None = None) -> str:
        """Return the next candidate member number.

        Not reserved. The unique constraint is the authoritative
        guard; the caller must retry on IntegrityError (ADR-0020 D5).
        """
        year = year or cls._tenant_year(tenant_id)
        prefix = f"{PREFIX}-{year}-"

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
            return f"{prefix}000001"

        m = PATTERN.match(last)
        if m is None:
            # A row exists but does not match the pattern. This can
            # only happen if a manual override was written with a
            # different shape; start the year at 000001 in that case.
            return f"{prefix}000001"

        n = int(m.group(2)) + 1
        if n > 999_999:
            raise MemberNumberError(
                f"member number sequence exhausted for tenant " f"{tenant_id} year {year}"
            )
        return f"{prefix}{n:06d}"

    @classmethod
    def _tenant_year(cls, tenant_id: int) -> int:
        """Year in the tenant's timezone (ADR-0020 D3)."""
        from app.platform.tenants.models import TenantConfig

        config = (
            db.session.query(TenantConfig).filter(TenantConfig.tenant_id == tenant_id).one_or_none()
        )
        tz_name = (config.timezone if config else None) or "Africa/Kampala"
        try:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo(tz_name)
        except Exception:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo("Africa/Kampala")
        return datetime.now(tz).year

    @classmethod
    def validate(cls, number: str) -> bool:
        """True if `number` matches the format and prefix."""
        if not number:
            return False
        return bool(PATTERN.match(number.strip().upper()))
