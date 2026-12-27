from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import habits, intake, internal, menu, profile, push, recos, reminders, voice
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import new_request_id, setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.db.pool import close_pool, open_pool
    from app.db.repos import build_repos
    from app.db.schema import verify_schema
    from app.providers.sarvam import get_sarvam
    from app.workers.scheduler import Scheduler

    setup_logging()
    pool = await open_pool()
    try:
        await verify_schema(pool)
    except Exception:
        await close_pool()
        raise
    app.state.repos = build_repos(pool)
    sched = None
    if get_settings().scheduler_enabled:
        sched = Scheduler(app.state.repos)
        sched.start()
    yield
    if sched:
        await sched.stop()
    await get_sarvam().aclose()
    await close_pool()


def create_app(*, with_lifespan: bool = True) -> FastAPI:
    s = get_settings()
    app = FastAPI(title="BiteMe.ai API", version="0.2.0", lifespan=lifespan if with_lifespan else None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    register_error_handlers(app)

    @app.middleware("http")
    async def rid(request: Request, call_next):
        r = new_request_id()
        resp = await call_next(request)
        resp.headers["x-request-id"] = r
        return resp

    @app.get("/health")
    async def health():
        return {"ok": True, "version": "0.2.0"}

    for r in (profile.router, menu.router, recos.router, intake.router, reminders.router, habits.router,
              voice.router, push.router, internal.router):
        app.include_router(r, prefix="/api" if r is not internal.router else "")
    return app


app = create_app()
