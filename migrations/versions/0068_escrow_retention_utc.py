"""Escrow retention floor: UTC-based date extraction.

Phase 10.7 / debt [78]/[79].

Prior constraint: (sealed_at + INTERVAL '10 years')::date. The ::date
cast on a timestamptz truncates in the database session's timezone.
At KLA 00:00-03:00, sealed_at.utc is still "yesterday", but the cast
returns "tomorrow" because the session TZ (KLA, UTC+3) has rolled over.

Concrete failure: sealed_at=2026-11-06 22:42:51 UTC (KLA 2026-11-07
01:42). Application computes retain_until = sealed_at.date()+3650d =
2036-11-06. Constraint evaluates (sealed_at+10y)::date in KLA = 2036-11-07.
2036-11-06 >= 2036-11-07 -> FALSE -> CheckViolation.

Fix: extract UTC date explicitly. Self-referential, session-TZ
independent. Application and constraint now agree on the same value
regardless of when the INSERT happens.

Safety of upgrade on live DB: the new constraint is strictly weaker
(accepts one additional day). Any existing row that satisfied the old
constraint satisfies the new one; no rows need migration.

DANGER of downgrade on live DB: rows with retain_until =
(sealed_at UTC date) + 3650d will violate the old constraint if
sealed_at.utc hour is 21:00-23:59. Downgrade should be preceded by
a manual audit.

Revision ID: 0068_escrow_retention_utc
Revises: 0067_ml_applies_to
"""
from alembic import op

revision = "0068_escrow_retention_utc"
down_revision = "0067_ml_applies_to"
branch_labels = None
depends_on = None


_TABLE = "member_pii_escrow"
_CONSTRAINT = "ck_member_pii_escrow_retention_floor"

_OLD_CHECK = "retain_until >= (sealed_at + INTERVAL '10 years')::date"
_NEW_CHECK = (
    "retain_until >= "
    "((sealed_at + INTERVAL '10 years') AT TIME ZONE 'UTC')::date"
)


def upgrade():
    op.drop_constraint(_CONSTRAINT, _TABLE, type_="check")
    op.create_check_constraint(_CONSTRAINT, _TABLE, _NEW_CHECK)


def downgrade():
    op.drop_constraint(_CONSTRAINT, _TABLE, type_="check")
    op.create_check_constraint(_CONSTRAINT, _TABLE, _OLD_CHECK)