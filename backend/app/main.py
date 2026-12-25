from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import core, debug
from app.core.config import get_settings
from app.core.errors import ProviderError, ValidationProblem
from app.services import store

settings = get_settings()
app = FastAPI(title="Table-side food companion API")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup():
    store.init()


@app.exception_handler(ProviderError)
def _provider_error(_: Request, e: ProviderError):
    return JSONResponse(status_code=502, content={"error": e.message, "service": e.service,
                                                  "retryable": e.retryable})


@app.exception_handler(ValidationProblem)
def _validation(_: Request, e: ValidationProblem):
    return JSONResponse(status_code=422, content={"error": str(e)})


@app.get("/health")
def health():
    return {"ok": True}


app.include_router(core.router)
if settings.enable_debug_routes:
    app.include_router(debug.router)
