from psycopg.types.json import Jsonb

from app.db.pool import fetch_all, fetch_one, tx

FOOD_COLS = ("id, name, source, category, cuisine, region, state, veg, serving_desc, serving_g, kcal_100g, "
             "protein_100g, carbs_100g, fat_100g, fiber_100g, kcal_serving, protein_serving, carbs_serving, "
             "fat_serving, fiber_serving, attribution")


def exact_aliases(norms: list[str]) -> dict[str, str]:
    if not norms:
        return {}
    rows = fetch_all("select distinct on (alias_norm) alias_norm, food_id from food_aliases "
                     "where alias_norm = any(%(n)s) order by alias_norm, verified desc", {"n": norms})
    return {r["alias_norm"]: str(r["food_id"]) for r in rows}


def trigram_candidates(norm: str, limit: int = 5, min_sim: float = 0.35) -> list[dict]:
    return fetch_all(
        "select f.id, f.name, max(similarity(a.alias_norm, %(q)s)) sim from food_aliases a "
        "join foods f on f.id = a.food_id where a.alias_norm %% %(q)s "
        "group by f.id, f.name having max(similarity(a.alias_norm, %(q)s)) >= %(m)s "
        "order by sim desc limit %(l)s", {"q": norm, "l": limit, "m": min_sim})


def foods_by_ids(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    rows = fetch_all(f"select {FOOD_COLS} from foods where id = any(%(i)s::uuid[])", {"i": ids})
    return {str(r["id"]): r for r in rows}


def cache_get(norms: list[str]) -> dict[str, dict]:
    if not norms:
        return {}
    rows = fetch_all("select * from match_cache where name_norm = any(%(n)s)", {"n": norms})
    return {r["name_norm"]: r for r in rows}


def cache_put(norm: str, food_id: str | None, prob: float | None, estimate: dict | None) -> None:
    with tx() as c:
        c.execute("insert into match_cache (name_norm, food_id, probability, estimate) values "
                  "(%(n)s,%(f)s,%(p)s,%(e)s) on conflict (name_norm) do update set food_id=excluded.food_id, "
                  "probability=excluded.probability, estimate=excluded.estimate, updated_at=now()",
                  {"n": norm, "f": food_id, "p": prob, "e": Jsonb(estimate) if estimate else None})


def food_count() -> int:
    r = fetch_one("select count(*) n from foods")
    return int(r["n"]) if r else 0
