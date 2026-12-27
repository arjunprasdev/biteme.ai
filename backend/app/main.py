import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import me, menu_scans, push, recommendations, voice
from app.core.config import get_settings
from app.core.errors import NotFound, ProviderError, ValidationProblem

logging.basicConfig(level=logging.INFO)
s = get_settings()
app = FastAPI(title="BiteMe.ai API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup():
    try:
        from app.workers.runner import recover_stale
        recover_stale()
    except Exception:  # noqa: BLE001
        logging.exception("stale-scan recovery skipped (DB not reachable?)")


@app.exception_handler(ProviderError)
def _prov(_: Request, e: ProviderError):
    return JSONResponse(status_code=502, content={"error": e.message, "code": e.service, "retryable": e.retryable})


@app.exception_handler(ValidationProblem)
def _val(_: Request, e: ValidationProblem):
    return JSONResponse(status_code=422, content={"error": str(e), "code": "validation", "retryable": False})


@app.exception_handler(NotFound)
def _nf(_: Request, e: NotFound):
    return JSONResponse(status_code=404, content={"error": "not found", "code": "not_found", "retryable": False})


@app.get("/health")
def health():
    out = {"ok": True, "app": s.app_name}
    try:
        from app.db.repos.foods import food_count
        out["foods"] = food_count()
    except Exception as e:  # noqa: BLE001
        out["db"] = f"unreachable: {type(e).__name__}"
    return out


for r in (me.router, menu_scans.router, recommendations.router, voice.router, push.router):
    app.include_router(r)
