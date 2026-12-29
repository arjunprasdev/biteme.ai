from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException

from app.core.auth import verify_token
from app.core.config import get_settings

SECRET = "test-only-supabase-jwt-secret-long-enough-32-bytes"
ISSUER = "https://project-ref.supabase.co/auth/v1"


def token(*, role="authenticated", issuer=ISSUER, sub=None, aud="authenticated"):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": aud,
            "iss": issuer,
            "role": role,
            "is_anonymous": True,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        SECRET,
        algorithm="HS256",
    )


@pytest.fixture
def supabase_jwt_settings(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project-ref.supabase.co")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.setenv("DEV_AUTH_BYPASS", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_authenticated_supabase_jwt_is_accepted(supabase_jwt_settings):
    user_id = str(uuid4())
    claims = jwt.decode(token(sub=user_id), SECRET, algorithms=["HS256"], options={"verify_aud": False})
    claims["is_anonymous"] = False
    signed = jwt.encode(claims, SECRET, algorithm="HS256")
    assert verify_token(signed) == user_id


def test_anonymous_supabase_jwt_is_rejected(supabase_jwt_settings):
    with pytest.raises(HTTPException) as exc:
        verify_token(token())
    assert exc.value.status_code == 401


def test_missing_supabase_url_is_reported_as_server_misconfiguration(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.setenv("DEV_AUTH_BYPASS", "false")
    get_settings.cache_clear()
    try:
        with pytest.raises(HTTPException) as exc:
            verify_token(token())
        assert exc.value.status_code == 503
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("claims", [
    {"issuer": "https://other-project.supabase.co/auth/v1"},
    {"aud": "anon"},
    {"role": "service_role"},
    {"sub": "not-a-uuid"},
])
def test_invalid_supabase_session_is_rejected(supabase_jwt_settings, claims):
    with pytest.raises(HTTPException) as exc:
        verify_token(token(**claims))
    assert exc.value.status_code == 401
