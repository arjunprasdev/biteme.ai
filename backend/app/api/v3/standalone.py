"""Standalone app for running/testing the B3 overlay without the v1 app:
    uvicorn --factory app.api.v3.standalone:create_app
Not for production: v1's main.py should call install_v3(app) instead."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.v3.runtime import V3Runtime, install_v3


def create_app(runtime: V3Runtime | None = None, *, configure_logs: bool = False) -> FastAPI:
    """`configure_logs=True` (or BITEME_LOG_CONFIGURE=1) installs the JSON log handler (app/core/obs.py)."""
    import os

    from app.core.obs import configure_logging
    if configure_logs or os.environ.get("BITEME_LOG_CONFIGURE") == "1":
        configure_logging()
    app = FastAPI(title="BiteMe v3 (standalone)")

    @app.get("/health")
    def health():
        from app.providers.resilience import breaker_states
        rt = getattr(app.state, "v3", None)
        sink = rt.services.get("usage_sink") if rt else None
        return {"ok": True, "providers": breaker_states(),
                "usage_sink": {"written": sink.written, "dropped": sink.dropped} if sink else None}

    install_v3(app, runtime, include_internal=True)
    return app
