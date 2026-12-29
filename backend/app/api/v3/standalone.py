"""Standalone app for running/testing the B3 overlay without the v1 app:
    uvicorn --factory app.api.v3.standalone:create_app
Not for production: v1's main.py should call install_v3(app) instead."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.v3.runtime import V3Runtime, install_v3


def create_app(runtime: V3Runtime | None = None) -> FastAPI:
    app = FastAPI(title="BiteMe v3 (B3 standalone)")

    @app.get("/health")
    def health():
        from app.providers.resilience import breaker_states
        return {"ok": True, "providers": breaker_states()}

    install_v3(app, runtime, include_internal=True)
    return app
