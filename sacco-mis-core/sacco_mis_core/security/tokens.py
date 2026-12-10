"""JWT issuance and revocation (Phase C extraction, s147).

The redis client is injected by the caller so this module has no
direct dependency on the monorepo redis singleton. Package signature:
issue_tokens(user, tenant, redis_client) and revoke_jti(jti,
redis_client, ttl_seconds).

Note on timedelta: timedelta(days=30).seconds returns the component
seconds field which is zero for a 30-day delta. Passing that to Redis
SETEX raises invalid expire time, so total_seconds() is used.
"""

import uuid
from datetime import timedelta

from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
)


def issue_tokens(user, tenant, redis_client):
    jti = str(uuid.uuid4())
    claims = {
        "tenant_id": tenant.id if tenant else None,
        "role": user.role.name if user.role else None,
        "jti": jti,
        "ver": user.token_version or 0,
    }
    access = create_access_token(identity=str(user.id), additional_claims=claims)
    refresh = create_refresh_token(identity=str(user.id), additional_claims=claims)
    redis_client.raw().setex(
        f"rt:{jti}",
        int(timedelta(days=30).total_seconds()),
        str(user.id),
    )
    return {"access_token": access, "refresh_token": refresh, "expires_in": 900}


def revoke_jti(jti, redis_client, ttl_seconds=3600):
    redis_client.raw().setex(f"revoked:{jti}", ttl_seconds, "1")


__all__ = ["issue_tokens", "revoke_jti"]
