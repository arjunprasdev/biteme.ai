"""Matching ladder (ARCHITECTURE.md §5.2):
declared kcal -> exact alias -> trigram -> Prism choice (+none) -> 105B estimate. Results cached."""
import logging

from app.db.repos import foods
from app.domain.models import Nutrition
from app.providers import decisions, llm
from app.services.knowledge.normalize import norm

log = logging.getLogger(__name__)
ACCEPT_P = 0.6
SPREAD = 0.15  # restaurant portions vary: show ±15% around reference values


def food_nutrition(f: dict) -> Nutrition:
    """Per-serving values when INDB provides them, else per 100 g scaled to serving_g (default 250 g)."""
    if f.get("kcal_serving"):
        k, p, c, fa, fi = (f.get(x) for x in ("kcal_serving", "protein_serving", "carbs_serving",
                                              "fat_serving", "fiber_serving"))
    else:
        g = float(f.get("serving_g") or 250) / 100
        k, p, c, fa, fi = (float(f[x]) * g if f.get(x) is not None else None
                           for x in ("kcal_100g", "protein_100g", "carbs_100g", "fat_100g", "fiber_100g"))
    k = float(k or 0)
    tier = "reference" if f.get("source") == "indb" else "estimated"
    return Nutrition(kcal_low=int(k * (1 - SPREAD)), kcal_high=int(k * (1 + SPREAD)),
                     protein_g=_r(p), carbs_g=_r(c), fat_g=_r(fa), fiber_g=_r(fi), tier=tier,
                     source_ref=str(f["id"]), serving_desc=f.get("serving_desc"))


def _r(v):
    return round(float(v), 1) if v is not None else None


def _declared(item: dict) -> Nutrition | None:
    k = item.get("declared_kcal")
    if isinstance(k, (int, float)) and 20 <= k <= 3000:
        return Nutrition(kcal_low=int(k * 0.9), kcal_high=int(k * 1.1), tier="declared",
                         source_ref="menu", serving_desc=item.get("declared_serving"))
    return None


def match_items(items: list[dict]) -> list[dict]:
    """items: dicts with name_raw/name_en/description/cooking_method/declared_kcal.
    Adds name_norm, matched_food_id, match_probability, nutrition (dict)."""
    for it in items:
        it["name_norm"] = norm(it.get("name_en") or it["name_raw"])
        it["_alt_norm"] = norm(it["name_raw"])

    cache = foods.cache_get([it["name_norm"] for it in items])
    exact = foods.exact_aliases(list({n for it in items for n in (it["name_norm"], it["_alt_norm"])}))

    pending_choice: list[tuple[dict, list[dict]]] = []
    for it in items:
        d = _declared(it)
        if d:
            it["nutrition"] = d
            continue
        c = cache.get(it["name_norm"])
        if c and c["food_id"]:
            it["matched_food_id"], it["match_probability"] = str(c["food_id"]), float(c["probability"] or 1)
            continue
        if c and c.get("estimate"):
            it["nutrition"] = Nutrition(**c["estimate"])
            continue
        fid = exact.get(it["name_norm"]) or exact.get(it["_alt_norm"])
        if fid:
            it["matched_food_id"], it["match_probability"] = fid, 1.0
            continue
        cands = foods.trigram_candidates(it["name_norm"])
        if cands:
            pending_choice.append((it, cands))

    _prism_choose(pending_choice)

    fmap = foods.foods_by_ids(list({it["matched_food_id"] for it in items if it.get("matched_food_id")}))
    for it in items:
        if it.get("nutrition"):
            continue
        f = fmap.get(it.get("matched_food_id") or "")
        if f:
            it["nutrition"] = food_nutrition(f)
            foods.cache_put(it["name_norm"], it["matched_food_id"], it.get("match_probability"), None)

    _estimate([it for it in items if not it.get("nutrition")])

    for it in items:
        it.pop("_alt_norm", None)
        if isinstance(it["nutrition"], Nutrition):
            it["nutrition"] = it["nutrition"].model_dump()
    return items


def _prism_choose(pending: list[tuple[dict, list[dict]]]) -> None:
    if not pending:
        return
    state = {"task": "Match restaurant menu items to reference Indian recipes.",
             "items": {f"m{i}": {"name": it.get("name_en") or it["name_raw"], "original": it["name_raw"],
                                 "description": it.get("description"), "cooking": it.get("cooking_method")}
                       for i, (it, _) in enumerate(pending)}}
    qs = {}
    for i, (it, cands) in enumerate(pending):
        opts = {f"c{j}": c["name"] for j, c in enumerate(cands)}
        opts["none"] = "None of these is the same dish"
        qs[f"m{i}"] = decisions.choice(f"Which reference recipe is the same dish as menu item m{i}?", opts)
    try:
        ans = decisions.decide(state, qs)
    except Exception as e:  # noqa: BLE001
        log.warning("prism match failed, using top trigram >= 0.6: %s", e)
        ans = {}
    for i, (it, cands) in enumerate(pending):
        a = ans.get(f"m{i}")
        if a:
            pick = a.get("choice")
            p = float((a.get("probabilities") or {}).get(pick, a.get("confidence") or 0))
            if pick and pick != "none" and p >= ACCEPT_P:
                it["matched_food_id"], it["match_probability"] = str(cands[int(pick[1:])]["id"]), round(p, 3)
            else:
                foods.cache_put(it["name_norm"], None, round(p, 3), None)
        elif float(cands[0]["sim"]) >= 0.6:
            it["matched_food_id"], it["match_probability"] = str(cands[0]["id"]), round(float(cands[0]["sim"]), 3)


def _estimate(items: list[dict]) -> None:
    if not items:
        return
    payload = [{"id": i, "name": it.get("name_en") or it["name_raw"], "description": it.get("description"),
                "cooking": it.get("cooking_method")} for i, it in enumerate(items)]
    try:
        data = llm.chat_json(
            "You estimate nutrition for ONE standard Indian restaurant serving of each dish. Be conservative and "
            "realistic about restaurant oil/butter. Return {\"items\":[{\"id\":int,\"kcal_low\":int,\"kcal_high\":int,"
            "\"protein_g\":number,\"carbs_g\":number,\"fat_g\":number,\"fiber_g\":number}]}",
            str(payload), temperature=0, max_tokens=2500)
        by_id = {int(d["id"]): d for d in data.get("items", [])}
    except Exception as e:  # noqa: BLE001
        log.warning("estimate failed: %s", e)
        by_id = {}
    for i, it in enumerate(items):
        d = by_id.get(i)
        if d and d.get("kcal_high"):
            n = Nutrition(kcal_low=int(d["kcal_low"]), kcal_high=int(d["kcal_high"]),
                          protein_g=d.get("protein_g"), carbs_g=d.get("carbs_g"), fat_g=d.get("fat_g"),
                          fiber_g=d.get("fiber_g"), tier="estimated", source_ref="llm")
            foods.cache_put(it["name_norm"], None, None, n.model_dump())
        else:
            n = Nutrition(kcal_low=300, kcal_high=700, tier="estimated", source_ref="unknown")
        it["nutrition"] = n
