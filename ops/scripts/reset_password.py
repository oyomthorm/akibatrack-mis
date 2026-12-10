"""
Force-reset a user's password.

Usage:
    python ops/scripts/reset_password.py <tenant-slug> <username> <new_password>

Example:
    python ops/scripts/reset_password.py kasese admin strong-password-1

Intended for dev and emergency use only. In production, use the
password reset email flow or the platform admin impersonation path.
"""
import os
import sys

# ---------------------------------------------------------------------------
# Make the repo root importable so `from app import ...` works when this
# script is run as `python ops/scripts/reset_password.py` from anywhere.
# ---------------------------------------------------------------------------
_REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..")
)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

# ---------------------------------------------------------------------------
# App imports (require the repo root on sys.path)
# ---------------------------------------------------------------------------
from sqlalchemy import text  # noqa: E402

from app import create_app  # noqa: E402
from app.core.security.passwords import hash_password  # noqa: E402
from app.core.tenancy.context import clear_tenant, set_tenant  # noqa: E402
from app.extensions import db  # noqa: E402
from app.platform.tenants.models import Tenant  # noqa: E402
from app.tenants.identity.models import User  # noqa: E402


def main():
    if len(sys.argv) != 4:
        print(
            "usage: python ops/scripts/reset_password.py "
            "<slug> <username> <new_password>"
        )
        sys.exit(1)

    slug, username, new_password = sys.argv[1], sys.argv[2], sys.argv[3]

    app = create_app("dev")
    with app.app_context():
        print(f"looking up tenant slug={slug!r}")
        t = Tenant.query.filter_by(slug=slug).first()
        if not t:
            print(f"tenant {slug!r} not found")
            sys.exit(1)

        print(f"found tenant id={t.id} name={t.name!r}")

        # Set both the contextvar (for SQLAlchemy filter) and the DB
        # session setting (for RLS).
        set_tenant(t)
        db.session.execute(
            text(f"SET LOCAL app.current_tenant = {int(t.id)}")
        )

        print(f"looking up user username={username!r} in tenant={t.id}")
        u = User.query.filter_by(tenant_id=t.id, username=username).first()
        if not u:
            print(f"user {username!r} not found in tenant {slug!r}")
            sys.exit(1)

        print(f"found user id={u.id} email={u.email!r} active={u.active}")

        u.password_hash = hash_password(new_password)
        u.active = True
        u.failed_logins = 0
        u.locked_until = None
        db.session.commit()

        print(f"reset password for {slug}/{username}")
        clear_tenant()


if __name__ == "__main__":
    main()
