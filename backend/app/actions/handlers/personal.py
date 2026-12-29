"""B8 actions: remember_preference, forget_preference, set_location, recall, my_patterns."""
from __future__ import annotations

import re
from datetime import timedelta
from uuid import UUID

from psycopg.types.json import Jsonb

from app.actions.handlers.misc import ForgetArgs, PatternsArgs, RecallArgs, RememberArgs, SetLocationArgs
from app.actions.registry import ActionError, ActionResult, NotFound, action, inverse
from app.db.repos.context import ContextRepo
from app.db.repos.memory import MemoryRepo
from app.services import intake_v3 as intake
from app.services.nutrition.text import norm
from app.services.personal import location, places
from app.services.personal.context_prefs import PHRASE
from app.services.personal.memory import parse_fact


def _fact_out(f: dict) -> dict:
    return {"id": str(f["id"]), "kind": f["kind"], "fact_key": f["fact_key"], "text": f["text"],
            "value": f["value"], "confidence": float(f["confidence"]), "source": f["source"], "status": f["status"],
            "evidence_count": len(f.get("evidence_ids") or []),
            "updated_at": f["updated_at"].isoformat() if f.get("updated_at") else None}


def _touch(ctx) -> None:
    ContextRepo(ctx.conn).invalidate_home_picks(ctx.user_id)        # memory changes what we recommend


# ---------------------------------------------------------------- memory
@action("remember_preference", RememberArgs)
def remember_preference(ctx, a: RememberArgs) -> ActionResult:
    mem = MemoryRepo(ctx.conn)
    saved, undo = [], []
    for pf in parse_fact(a.fact):
        new, prev = mem.upsert_fact(ctx.user_id, kind="stated", fact_key=pf.fact_key, text=pf.text, value=pf.value,
                                    confidence=1.0, source=ctx.channel)
        saved.append(_fact_out(new))
        undo.append({"id": str(new["id"]), "prev_id": str(prev["id"]) if prev else None})
    _touch(ctx)
    return ActionResult({"facts": saved}, undo_payload={"facts": undo},
                        label="Remembered" if len(saved) == 1 else f"Remembered {len(saved)} things")


@inverse("remember_preference")
def _undo_remember(ctx, p: dict, row: dict) -> dict:
    mem = MemoryRepo(ctx.conn)
    for f in p["facts"]:
        mem.set_fact_status(UUID(f["id"]), ctx.user_id, "deleted")
        if f.get("prev_id"):
            mem.set_fact_status(UUID(f["prev_id"]), ctx.user_id, "active")
    _touch(ctx)
    return {"removed": [f["id"] for f in p["facts"]], "restored": [f["prev_id"] for f in p["facts"] if f.get("prev_id")]}


@action("forget_preference", ForgetArgs)
def forget_preference(ctx, a: ForgetArgs) -> ActionResult:
    mem = MemoryRepo(ctx.conn)
    f = mem.get_fact(a.memory_id, ctx.user_id)
    if f is None or f["status"] != "active":
        raise NotFound("memory not found")
    mem.set_fact_status(a.memory_id, ctx.user_id, "deleted")
    _touch(ctx)
    return ActionResult({"forgotten": _fact_out({**f, "status": "deleted"})},
                        undo_payload={"id": str(a.memory_id)}, label="Forgot it")


@inverse("forget_preference")
def _undo_forget(ctx, p: dict, row: dict) -> dict:
    r = MemoryRepo(ctx.conn).set_fact_status(UUID(p["id"]), ctx.user_id, "active")
    _touch(ctx)
    return {"restored": p["id"], "ok": r is not None}


# ---------------------------------------------------------------- location
def _jsonable(row: dict | None) -> dict | None:
    if not row:
        return None
    return {k: (float(v) if k in ("lat_round", "lon_round") and v is not None else v)
            for k, v in row.items() if k in ("city", "state", "country", "region_key", "lat_round", "lon_round", "source")}


@action("set_location", SetLocationArgs)
def set_location(ctx, a: SetLocationArgs) -> ActionResult:
    repo = ContextRepo(ctx.conn)
    prof = ctx.conn.execute("""select location_consent, home_city, home_country, region_state from public.profiles
                               where user_id = %s for update""", (ctx.user_id,)).fetchone()
    if prof is None:
        raise NotFound("profile not found")
    prev_loc = _jsonable(repo.get_location(ctx.user_id))
    repo.set_consent(ctx.user_id, a.consent)
    if a.city:
        c = places.find_city(a.city)
        if c:
            ctx.conn.execute("""update public.profiles set home_city = %s, home_country = %s, region_state = %s,
                                updated_at = now() where user_id = %s""", (c["city"], c["country"], c["state"], ctx.user_id))
        else:
            ctx.conn.execute("update public.profiles set home_city = %s, updated_at = now() where user_id = %s",
                             (a.city.strip(), ctx.user_id))
    loc = location.refresh(ctx.conn, ctx.user_id)
    repo.invalidate_home_picks(ctx.user_id)
    return ActionResult({"location": loc, "consent": a.consent},
                        undo_payload={"profile": {k: prof[k] for k in ("location_consent", "home_city", "home_country",
                                                                         "region_state")},
                                      "location": prev_loc},
                        label="Location updated")


@inverse("set_location")
def _undo_set_location(ctx, p: dict, row: dict) -> dict:
    pr = p["profile"]
    ctx.conn.execute("""update public.profiles set location_consent = %s, home_city = %s, home_country = %s,
                        region_state = %s, updated_at = now() where user_id = %s""",
                     (pr["location_consent"], pr["home_city"], pr["home_country"] or "IN", pr["region_state"],
                      ctx.user_id))
    ctx.conn.execute("delete from public.user_locations where user_id = %s", (ctx.user_id,))
    lp = p.get("location")
    if lp:
        ctx.conn.execute("""insert into public.user_locations (user_id, city, state, country, region_key, lat_round,
                                                               lon_round, source) values (%s,%s,%s,%s,%s,%s,%s,%s)""",
                         (ctx.user_id, lp["city"], lp["state"], lp["country"], lp["region_key"], lp["lat_round"],
                          lp["lon_round"], lp["source"]))
    ContextRepo(ctx.conn).invalidate_home_picks(ctx.user_id)
    return {"restored": True, "location": lp}


# ---------------------------------------------------------------- recall / my_patterns (read)
_WHEN = {"today": 0, "yesterday": 1}
_PLACE = re.compile(r"\b(?:in|at|from|during|when i was in)\s+(?P<p>[a-z][a-z ]+?)(?:\s+(?:last|this|on|yesterday|today)\b|$)")
_STOP = {"what", "did", "i", "eat", "ate", "have", "had", "my", "the", "a", "an", "in", "at", "on", "last", "this",
         "week", "month", "when", "was", "were", "for", "show", "me", "meals", "meal", "food", "where", "do", "you",
         "remember", "trip", "yesterday", "today", "from", "during"}


@action("recall", RecallArgs)
def recall(ctx, a: RecallArgs) -> ActionResult:
    """Deterministic episodic search: place ('in Goa'), time ('yesterday', 'last week', 'last month'), slot and
    dish words over the user's confirmed meals. No model involved."""
    q = norm(a.query)
    today = intake.user_now(ctx.conn, ctx.user_id).date()
    start, end = today - timedelta(days=365), today
    for w, back in _WHEN.items():
        if re.search(rf"\b{w}\b", q):
            start = end = today - timedelta(days=back)
    if "last week" in q:
        start, end = today - timedelta(days=7), today
    elif "last month" in q:
        start, end = today - timedelta(days=31), today
    place_rx = None
    m = _PLACE.search(q)
    if m:
        name = m.group("p").strip()
        st = next(((cc, code) for cc, tbl in places.data()["states"].items() for code, full in tbl.items()
                   if norm(full) == name), None)                       # full state names only ('goa', 'karnataka')
        c = places.find_city(name)
        if st:
            place_rx = f"{st[0]}-{st[1]}%"
        elif c:
            place_rx = f"{c['country']}-{c['state']}-{c['city']}%"
    slot = next((s for s in ("breakfast", "lunch", "snack", "dinner") if s in q), None)
    words = [w for w in q.split() if w not in _STOP and len(w) > 2 and (not m or w not in m.group("p").split())
             and w not in ("breakfast", "lunch", "snack", "dinner")]
    rows = ctx.conn.execute(
        """select m.id, m.local_date, m.slot, m.place_region_key, m.is_travel, array_agg(i.name order by i.name) as items
             from public.meal_logs m join public.meal_log_items i on i.meal_log_id = m.id
            where m.user_id = %(u)s and m.deleted_at is null and m.local_date between %(s)s and %(e)s
              and (%(p)s::text is null or m.place_region_key like %(p)s)
              and (%(slot)s::text is null or m.slot = %(slot)s)
            group by m.id having (%(nw)s or bool_or(lower(i.name) ~ %(rx)s))
            order by m.local_date desc, m.eaten_at desc limit 20""",
        {"u": ctx.user_id, "s": start, "e": end, "p": place_rx, "slot": slot, "nw": not words,
         "rx": "|".join(re.escape(w) for w in words) or "x^"}).fetchall()
    meals = [{"meal_id": str(r["id"]), "local_date": r["local_date"].isoformat(), "slot": r["slot"],
              "items": r["items"], "place": places.label(r["place_region_key"]), "travel": r["is_travel"]} for r in rows]
    return ActionResult({"query": a.query, "filters": {"from": start.isoformat(), "to": end.isoformat(),
                                                       "place": place_rx and place_rx.rstrip("%"), "slot": slot,
                                                       "words": words},
                         "meals": meals, "count": len(meals)})


@action("my_patterns", PatternsArgs)
def my_patterns(ctx, a: PatternsArgs) -> ActionResult:
    facts = [f for f in MemoryRepo(ctx.conn).list_facts(ctx.user_id, "inferred") if f["fact_key"].startswith("pattern:")]
    if a.context:
        c = norm(a.context)
        facts = [f for f in facts if c in norm(f["text"]) or c in norm((f["value"] or {}).get("context_key", ""))
                 or c in norm(PHRASE.get((f["value"] or {}).get("context_key", ""), ""))]
    facts.sort(key=lambda f: -float(f["confidence"]))
    return ActionResult({"patterns": [_fact_out(f) for f in facts[:20]], "context": a.context})
