"""Recommendation service: context → engine → verifier → persist (reco_sessions / reco_items) → cards.

Used by the `recommend_meals` action, the `home_reco` task (progressive events), the assistant
orchestrator and the menu_review `rank` step (restaurant ranking v3).
"""
from __future__ import annotations

from typing import Any, Callable
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.contracts import Component, RecoItemCard, RecoListCard
from app.services.nutrition.resolver import NutritionResolver
from app.services.nutrition.rules import load_rules
from app.services import intake_v3 as intake
from app.services.personal import context_prefs
from app.services.personal.region import source_chip
from app.services.reco.constraints import ALLERGEN_DISCLAIMER
from app.services.reco.context import RecoContext, build_context
from app.services.reco.engine import Combo, RecoEngine, _prov, catalog_candidates, menu_candidates
from app.services.reco.verifier import verify

Emit = Callable[[str, dict], None]


class NoMenu(LookupError):
    pass


def _resolver(services: dict, conn, rules) -> NutritionResolver:
    f = services.get("resolver_factory")
    return f(conn) if f else NutritionResolver(conn, rules=rules)


def menu_items_for_scan(conn, user_id: UUID, scan_id: str) -> list[dict]:
    t = conn.execute(
        """select status, result, input from public.ai_tasks where user_id = %s and kind = 'menu_review'
              and input ->> 'scan_id' = %s order by created_at desc limit 1""", (user_id, str(scan_id))).fetchone()
    if t is None or t["status"] not in ("succeeded", "partially_succeeded") or not (t["result"] or {}).get("items"):
        raise NoMenu("menu review not finished")
    return t["result"]["items"]


def run(conn, user_id: UUID, *, context: str, anchor: str | None = None, slot: str | None = None,
        constraints: dict | None = None, services: dict | None = None, emit: Emit | None = None,
        menu_items: list[dict] | None = None, scan_id: str | None = None, persist: bool = True) -> dict:
    services = services or {}
    constraints = constraints or {}
    rules = load_rules(conn)
    ctx = build_context(conn, user_id, slot)
    if emit:
        emit("ack", {"text": f"Checking today's numbers — {ctx.chip()}"})
    menu = context == "restaurant"
    if menu:
        scan_id = scan_id or constraints.get("scan_id")
        if menu_items is None:
            if not scan_id:
                raise NoMenu("scan a menu first")
            menu_items = menu_items_for_scan(conn, user_id, scan_id)
        by, excluded = menu_candidates(menu_items, ctx)
    else:
        by, excluded = catalog_candidates(conn, ctx)
    fit = context_prefs.fit_factory(conn, user_id, intake.user_now(conn, user_id), context=context, likes=ctx.likes)
    eng = RecoEngine(conn, ctx, resolver=_resolver(services, conn, rules), rules=rules, context_fit=fit)
    res = eng.recommend(by, excluded, anchor=anchor, menu=menu)
    v = verify(res.combos, ctx, rules, anchor_requested=bool(anchor), critic=services.get("reco_critic"))
    for i, fl in v.flags.items():
        v.kept[i].tweaks.extend(f.split(": ", 1)[1] for f in fl[:1])
    sid = _persist(conn, user_id, ctx, context, anchor, constraints, v.kept, scan_id) if persist else None
    items = []
    for rank, (c, rid) in enumerate(zip(v.kept, sid["item_ids"] if sid else [None] * len(v.kept)), start=1):
        card = item_card(c, rank, rid, chip=source_chip(conn, c.nutrition, ctx.region_key))
        items.append(card)
        if emit:      # live, before the checkpoint commits: never expose ids that could still roll back
            emit("card", {"card": {**card, "reco_item_id": None}, "provisional": True})
    disclaimers = res.disclaimers + [ALLERGEN_DISCLAIMER]
    headline = _headline(ctx, anchor, res.anchor_status, menu)
    lst = RecoListCard(session_id=sid and sid["session_id"], kind=context, slot=ctx.slot, headline=headline,
                       items=[RecoItemCard.model_validate(i) for i in items],
                       excluded=res.excluded[:20], disclaimers=disclaimers).model_dump(mode="json")
    if sid:
        conn.execute("update public.reco_sessions set envelope = %s where id = %s", (Jsonb(lst), sid["session_id"]))
    return {"card": lst, "context": ctx.snapshot(), "anchor_status": res.anchor_status,
            "verifier": {"removed": v.removed, "flags": {str(k): f for k, f in v.flags.items()},
                         "rearranged": v.rearranged, "critic_used": v.critic_used}}


def _headline(ctx: RecoContext, anchor, status, menu) -> str:
    where = "from this menu" if menu else "at home"
    if anchor and status == "shown":
        return f"{anchor.strip().capitalize()} first, then options {where} · {ctx.chip()}"
    return f"{ctx.slot.capitalize()} ideas {where} · {ctx.chip()}"


def item_card(c: Combo, rank: int, reco_item_id: str | None, chip: dict | None = None) -> dict:
    return RecoItemCard(
        reco_item_id=reco_item_id, title=c.title, tier=c.tier, rank=rank, is_anchor=c.is_anchor,
        components=[Component(name=x.name, role=r, food_id=x.food_id, nutrition=x.nutrition) for r, x in c.components],
        nutrition=c.nutrition, reasons=_reasons(c), tweaks=c.tweaks[:2], source_chip=chip).model_dump(mode="json")


def _reasons(c: Combo) -> list[str]:
    """Top 3, but a context/memory evidence line is never crowded out (it explains context_fit)."""
    r = c.reasons[:3]
    if c.context_evidence and c.context_evidence in c.reasons and c.context_evidence not in r:
        r = r[:2] + [c.context_evidence]
    return r


def _persist(conn, user_id, ctx: RecoContext, context, anchor, constraints, combos: list[Combo], scan_id) -> dict:
    s = conn.execute(
        """insert into public.reco_sessions (user_id, kind, scan_id, slot, input, context_snapshot)
           values (%s, %s, %s, %s, %s, %s) returning id""",
        (user_id, context, scan_id, ctx.slot, Jsonb({"anchor": anchor, "constraints": constraints}),
         Jsonb(ctx.snapshot()))).fetchone()["id"]
    if scan_id:
        conn.execute("update public.menu_scans set session_id = %s where id = %s and user_id = %s",
                     (s, scan_id, user_id))
    ids = []
    for rank, c in enumerate(combos, start=1):
        n = c.nutrition
        comps = [{"name": x.name, "role": r, "food_id": x.food_id, "nutrition": x.nutrition.model_dump(mode="json"),
                  **({"menu_item_id": x.menu_ref["menu_item_id"]} if (x.menu_ref or {}).get("menu_item_id") else {})}
                 for r, x in c.components]
        r = conn.execute(
            """insert into public.reco_items (session_id, user_id, tier, rank, name, food_id, menu_item_id, nutrition,
                                              provenance, confidence, serving_desc, reasons, tweaks, score, is_anchor,
                                              components, nutrition_range, sources)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (s, user_id, c.tier, rank, c.title, c.main.food_id, (c.main.menu_ref or {}).get("menu_item_id"),
             Jsonb(n.model_dump(mode="json")), _prov(n),
             round(n.confidence, 2), n.portion, _reasons(c), c.tweaks[:2], c.score, c.is_anchor, Jsonb(comps),
             Jsonb({k: list(v) for k, v in (n.range or {}).items()}) if n.range else None,
             Jsonb([x.model_dump(mode="json") for x in n.sources]))).fetchone()
        ids.append(str(r["id"]))
    return {"session_id": str(s), "item_ids": ids}


def menu_ranker(services: dict | None = None):
    """menu_review `rank` step (restaurant ranking v3). Returns the menu items plus the ranked card."""
    def rank(conn, user_id, items, inp) -> dict:
        out = run(conn, user_id, context="restaurant", slot=inp.get("slot"), services=services or {},
                  menu_items=items, scan_id=inp.get("scan_id"), anchor=inp.get("anchor"))
        return {"items": items, "ranked": True, "card": out["card"], "session_id": out["card"]["session_id"]}
    return rank
