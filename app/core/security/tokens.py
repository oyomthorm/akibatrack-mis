"""JWT issuance and revocation. Wraps sacco_mis_core.security.tokens.

s147 extraction. The package functions take redis_client as an
argument; this shim provides the monorepo redis singleton. Existing
caller signatures issue_tokens(user, tenant) and
revoke_jti(jti, ttl_seconds) are preserved via these wrappers.

revoke_all stays inline here; it mutates user.token_version and
commits via db.session which the package does not own.
"""

from sacco_mis_core.security.tokens import (
    issue_tokens as _issue_tokens_pkg,
    revoke_jti as _revoke_jti_pkg,
)

from ...redis_client import redis_client


def issue_tokens(user, tenant):
    return _issue_tokens_pkg(user, tenant, redis_client)


def revoke_jti(jti: str, ttl_seconds: int = 3600):
    return _revoke_jti_pkg(jti, redis_client, ttl_seconds)


def revoke_all(user):
    user.token_version = (user.token_version or 0) + 1
    from ...extensions import db

    db.session.commit()
    for key in redis_client.raw().scan_iter("rt:*"):
        if redis_client.raw().get(key) == str(user.id):
            redis_client.raw().delete(key)


__all__ = ["issue_tokens", "revoke_all", "revoke_jti"]
