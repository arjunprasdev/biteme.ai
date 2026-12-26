"""Supabase JWT verification.

Frontend signs in (anonymous sign-in for the hackathon) and sends `Authorization: Bearer <access_token>`.
We verify with the project's JWKS (asymmetric signing keys) or, if configured, the legacy HS256 secret.
"""
from __future__ import annotations
import uuid
from functools import lru_cache

import jwt
from fastapi import Header, HTTPException

from .config import get_settings


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    s = get_settings()
    return jwt.PyJWKClient(f"{s.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json", cache_keys=True)


def verify_token(token: str) -> str:
    s = get_settings()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") == "HS256":
            if not s.supabase_jwt_secret:
                raise HTTPException(401, "HS256 token but SUPABASE_JWT_SECRET not set")
            claims = jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated")
        else:
            key = _jwks_client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256", "ES256"], audience="authenticated")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"Invalid token: {e}") from e
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(401, "Token has no subject")
    return sub


async def current_user_id(
    authorization: str | None = Header(default=None),
    x_dev_user: str | None = Header(default=None),
) -> str:
    s = get_settings()
    if s.dev_auth_bypass and x_dev_user:
        try:
            return str(uuid.UUID(x_dev_user))
        except ValueError:
            raise HTTPException(401, "X-Dev-User must be a UUID") from None
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    return verify_token(authorization.split(" ", 1)[1])
