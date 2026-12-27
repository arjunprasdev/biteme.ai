"""Verify Supabase access tokens.
New Supabase projects sign JWTs with asymmetric keys (JWKS); older ones use HS256 + JWT secret.
Both are supported."""
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings

_bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    id: str
    is_anonymous: bool


@lru_cache
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{get_settings().supabase_url}/auth/v1/.well-known/jwks.json",
                           cache_keys=True)


def decode_token(token: str) -> dict:
    s = get_settings()
    alg = jwt.get_unverified_header(token).get("alg", "")
    if alg.startswith("HS"):
        if not s.supabase_jwt_secret:
            raise jwt.InvalidTokenError("HS token but SUPABASE_JWT_SECRET not set")
        return jwt.decode(token, s.supabase_jwt_secret, algorithms=[alg], audience="authenticated")
    key = _jwks().get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=[alg], audience="authenticated")


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    if not cred:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    try:
        claims = decode_token(cred.credentials)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"invalid token: {e}") from e
    return CurrentUser(id=claims["sub"], is_anonymous=bool(claims.get("is_anonymous")))
