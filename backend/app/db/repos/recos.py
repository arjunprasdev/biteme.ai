from psycopg.types.json import Jsonb

from app.db.pool import fetch_all, fetch_one, tx


def create_session(user_id: str, kind: str, channel: str, scan_id: str | None, request: dict | None,
                   context: dict, slot: str, relative_best: bool, items: list[dict]) -> str:
    with tx() as c:
        sid = c.execute(
            "insert into recommendation_sessions (user_id, kind, channel, menu_scan_id, request, context_snapshot, "
            "meal_slot, relative_best) values (%(u)s,%(k)s,%(ch)s,%(s)s,%(r)s,%(c)s,%(sl)s,%(rb)s) returning id",
            {"u": user_id, "k": kind, "ch": channel, "s": scan_id, "r": Jsonb(request) if request else None,
             "c": Jsonb(context), "sl": slot, "rb": relative_best}).fetchone()["id"]
        for it in items:
            c.execute(
                "insert into recommendation_items (session_id, menu_item_id, food_id, name, bucket, rank, score, "
                "score_breakdown, nutrition, adjustments, reason, excluded_reason) values (%(s)s,%(mi)s,%(f)s,"
                "%(n)s,%(b)s,%(r)s,%(sc)s,%(bd)s,%(nu)s,%(ad)s,%(re)s,%(ex)s)",
                {"s": sid, "mi": it.get("menu_item_id"), "f": it.get("food_id"), "n": it["name"],
                 "b": it["bucket"], "r": it["rank"], "sc": it["score"], "bd": Jsonb(it["breakdown"]),
                 "nu": Jsonb(it["nutrition"]), "ad": it.get("adjustments", []), "re": it.get("reason"),
                 "ex": it.get("excluded_reason")})
    return str(sid)


def get_session(user_id: str, sid: str) -> dict | None:
    return fetch_one("select r.*, s.restaurant_name from recommendation_sessions r left join menu_scans s "
                     "on s.id = r.menu_scan_id where r.id=%(s)s and r.user_id=%(u)s", {"s": sid, "u": user_id})


def get_items(sid: str) -> list[dict]:
    return fetch_all("select ri.*, mi.name_raw, mi.description, mi.price, mi.veg from recommendation_items ri "
                     "left join menu_items mi on mi.id = ri.menu_item_id where ri.session_id=%(s)s "
                     "order by ri.rank", {"s": sid})


def latest_session(user_id: str) -> dict | None:
    return fetch_one("select id from recommendation_sessions where user_id=%(u)s order by created_at desc limit 1",
                     {"u": user_id})
