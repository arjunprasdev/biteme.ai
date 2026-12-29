"""Supabase JWT verification.

Frontend signs in with a configured Supabase identity provider and sends `Authorization: Bearer <access_token>`.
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
        algorithm = header.get("alg")
        issuer = f"{s.supabase_url.rstrip('/')}/auth/v1"
        if not s.supabase_url:
            raise HTTPException(503, "SUPABASE_URL is not configured for token verification")
        if algorithm == "HS256":
            if not s.supabase_jwt_secret:
                raise HTTPException(503, "SUPABASE_JWT_SECRET is required to verify this project's HS256 tokens")
            claims = jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated",
                                issuer=issuer)
        elif algorithm in ("RS256", "ES256"):
            key = _jwks_client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=[algorithm], audience="authenticated", issuer=issuer)
        else:
            raise HTTPException(401, "Unsupported Supabase token signing algorithm")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"Invalid token: {e}") from e
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(401, "Token has no subject")
    if claims.get("role") != "authenticated":
        raise HTTPException(401, "Token is not an authenticated user session")
    if claims.get("is_anonymous") is True:
        raise HTTPException(401, "Anonymous sessions are no longer supported; sign in to continue")
    try:
        return str(uuid.UUID(sub))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(401, "Token subject is not a valid Supabase user ID") from None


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
