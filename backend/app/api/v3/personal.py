"""B8 routes: PUT /api/me/location · GET /api/memory · PUT/DELETE /api/memory/{memory_id} · GET /api/home-picks."""
from __future__ import annotations

import os
import time
import uuid
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.v3.actions import _run
from app.api.v3.deps import current_user_id, runtime
from app.db.repos.memory import MemoryRepo
from app.domain.vocab import LocationConsent, Slot
from app.services import intake_v3 as intake
from app.services.personal import home_picks, location
from app.services.personal.memory import parse_fact

router = APIRouter(tags=["personal"])


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def client_ip(request: Request) -> str | None:
    """X-Forwarded-For only when BITEME_TRUST_PROXY=1 (behind our own proxy); else the socket peer."""
    if os.environ.get("BITEME_TRUST_PROXY") == "1":
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else None


# ---------------------------------------------------------------- location
class LocationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: LocationConsent | None = None
    city: str | None = Field(default=None, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


@router.put("/api/me/location")
def put_location(request: Request, body: LocationBody = Body(default_factory=LocationBody),
                 idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                 x_action_channel: str = Header(default="ui"), user=Depends(current_user_id), rt=Depends(runtime)):
    """App open: `{}` (or `{lat, lon}` with GPS consent) refreshes the location (GPS → IP → profile).
    Changing consent/city runs the undoable `set_location` action first (response carries its undo card)."""
    act = None
    if body.consent is not None or body.city:
        with rt.factory() as c:
            cur = c.execute("select location_consent from public.profiles where user_id = %s", (user,)).fetchone()
        consent = body.consent or ((cur or {}).get("location_consent")) or "none"
        act = _run(rt, user, "set_location", {"consent": consent, **({"city": body.city} if body.city else {})},
                   idempotency_key or f"loc:{uuid.uuid4()}", x_action_channel, False)
        if isinstance(act, JSONResponse):
            return act
    gps = (body.lat, body.lon) if body.lat is not None and body.lon is not None else None
    with rt.factory() as c:
        loc = location.refresh(c, user, gps=gps, ip=client_ip(request), ip_geo=rt.services.get("ip_geo"))
        changed = c.execute("""select (updated_at > now() - interval '2 seconds') as changed from public.user_locations
                               where user_id = %s""", (user,)).fetchone()
        if changed and changed["changed"]:
            from app.db.repos.context import ContextRepo
            ContextRepo(c).invalidate_home_picks(user)
    return {"location": loc, "action": act}


# ---------------------------------------------------------------- memory
def _fact(f: dict) -> dict:
    from app.actions.handlers.personal import _fact_out
    return _fact_out(f)


@router.get("/api/memory")
def list_memory(include: Literal["active", "all"] = "active", user=Depends(current_user_id), rt=Depends(runtime)):
    """Active facts (stated + inferred patterns). include=all also returns rejected inferences (Garden 'not me')."""
    with rt.factory() as c:
        rows = c.execute(
            """select * from public.user_memory where user_id = %s
                  and (status = 'active' or (%s and status = 'rejected')) order by kind desc, updated_at desc""",
            (user, include == "all")).fetchall()
    return {"facts": [_fact(r) for r in rows]}


class MemoryEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, min_length=1, max_length=300)
    status: Literal["active", "rejected"] | None = None


@router.put("/api/memory/{memory_id}")
def edit_memory(memory_id: UUID, body: MemoryEdit, user=Depends(current_user_id), rt=Depends(runtime)):
    """Correct a STATED fact (text re-parsed; one fact per edit) or reject/accept an INFERRED pattern."""
    with rt.factory() as c:
        mem = MemoryRepo(c)
        f = mem.get_fact(memory_id, user)
        if f is None or f["status"] == "deleted":
            return _error(404, "not_found", "memory not found")
        out = f
        if body.status is not None:
            if f["kind"] != "inferred":
                return _error(422, "invalid", "only inferred patterns can be rejected; use DELETE to forget a fact")
            out = mem.set_fact_status(memory_id, user, body.status)
            if out is None:
                return _error(409, "conflict", "another active fact has the same key")
        if body.text is not None:
            if f["kind"] != "stated":
                return _error(422, "invalid", "inferred patterns cannot be edited, only rejected")
            parsed = parse_fact(body.text)
            if len(parsed) != 1:
                return _error(422, "invalid", "one fact per edit")
            pf = parsed[0]
            if pf.fact_key == f["fact_key"]:
                from psycopg.types.json import Jsonb
                out = c.execute("""update public.user_memory set text = %s, value = %s, updated_at = now()
                                    where id = %s returning *""", (pf.text, Jsonb(pf.value), memory_id)).fetchone()
            else:
                mem.set_fact_status(memory_id, user, "deleted")
                out, _ = mem.upsert_fact(user, kind="stated", fact_key=pf.fact_key, text=pf.text, value=pf.value,
                                         source="ui")
        from app.db.repos.context import ContextRepo
        ContextRepo(c).invalidate_home_picks(user)
        return {"fact": _fact(out)}


@router.delete("/api/memory/{memory_id}")
def delete_memory(memory_id: UUID, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                  x_action_channel: str = Header(default="ui"), user=Depends(current_user_id), rt=Depends(runtime)):
    """= action forget_preference (undoable; the response carries the undo card)."""
    return _run(rt, user, "forget_preference", {"memory_id": str(memory_id)},
                idempotency_key or f"forget:{memory_id}:{uuid.uuid4()}", x_action_channel, False)


# ---------------------------------------------------------------- home picks
@router.get("/api/home-picks")
def get_home_picks(slot: Slot | None = None, user=Depends(current_user_id), rt=Depends(runtime)):
    t0 = time.perf_counter()
    with rt.factory() as c:
        now = intake.user_now(c, user)
        d, s = now.date(), (slot.value if slot else intake.default_slot(now))
        row = home_picks.read(c, user, d, s)
        if row and row["fresh"]:
            out = {"status": "fresh", "slot": s, "local_date": d.isoformat(), "picks": row["picks"],
                   "computed_at": row["computed_at"].isoformat(), "context_hash": row["context_hash"]}
            nxt = home_picks.NEXT_SLOT.get(s)
            out["served_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            if nxt and home_picks.read(c, user, d, nxt) is None:       # anticipate the slot change
                home_picks.schedule(c, user, d, nxt, "next_slot")
            return out
        task = home_picks.schedule(c, user, d, s, "app_open" if row is None else "stale")
        return {"status": "stale" if row else "missing", "slot": s, "local_date": d.isoformat(),
                "picks": row["picks"] if row else None, **task,
                "served_ms": round((time.perf_counter() - t0) * 1000, 2)}
