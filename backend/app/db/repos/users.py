from psycopg.types.json import Jsonb

from app.db.pool import fetch_all, fetch_one, tx

PROFILE_COLS = ("display_name", "language_code", "timezone", "diet", "allergies", "dislikes", "sex",
                "birth_year", "height_cm", "weight_kg", "activity_level")


def ensure_profile(user_id: str) -> dict:
    with tx() as c:
        c.execute("insert into profiles (id) values (%(id)s) on conflict (id) do nothing", {"id": user_id})
        return c.execute("select * from profiles where id = %(id)s", {"id": user_id}).fetchone()


def update_profile(user_id: str, fields: dict) -> dict:
    sets = {k: v for k, v in fields.items() if k in PROFILE_COLS and v is not None}
    onboarded = fields.get("onboarded")
    assignments = [f"{k} = %({k})s" for k in sets] + ["updated_at = now()"]
    if onboarded:
        assignments.append("onboarded_at = coalesce(onboarded_at, now())")
    with tx() as c:
        return c.execute(f"update profiles set {', '.join(assignments)} where id = %(id)s returning *",
                         {**sets, "id": user_id}).fetchone()


def active_goal(user_id: str) -> dict | None:
    return fetch_one("select * from goals where user_id=%(u)s and status='active'", {"u": user_id})


def create_goal(user_id: str, gtype: str, t: dict) -> dict:
    with tx() as c:
        c.execute("update goals set status='completed', end_date=current_date "
                  "where user_id=%(u)s and status='active'", {"u": user_id})
        return c.execute(
            "insert into goals (user_id, type, target_kcal, target_protein_g, target_carbs_g, target_fat_g, "
            "target_fiber_g) values (%(u)s,%(t)s,%(k)s,%(p)s,%(c)s,%(f)s,%(fi)s) returning *",
            {"u": user_id, "t": gtype, "k": t["kcal"], "p": t["protein_g"], "c": t["carbs_g"],
             "f": t["fat_g"], "fi": t.get("fiber_g", 30)}).fetchone()


def add_consent(user_id: str, kind: str, granted: bool) -> None:
    with tx() as c:
        c.execute("insert into consents (user_id, kind, granted) values (%(u)s,%(k)s,%(g)s)",
                  {"u": user_id, "k": kind, "g": granted})


def today_totals(user_id: str) -> dict:
    row = fetch_one(
        "select coalesce(d.kcal,0) kcal, coalesce(d.protein_g,0) protein_g, coalesce(d.carbs_g,0) carbs_g, "
        "coalesce(d.fat_g,0) fat_g, coalesce(d.fiber_g,0) fiber_g, coalesce(d.meals,0) meals "
        "from profiles p left join daily_intake d on d.user_id = p.id "
        "and d.day = (now() at time zone p.timezone)::date where p.id = %(u)s", {"u": user_id})
    return {k: float(v) for k, v in (row or {}).items()}


def habit_stats(user_id: str) -> dict | None:
    row = fetch_one("select stats from habit_profiles where user_id=%(u)s", {"u": user_id})
    return row["stats"] if row else None


def add_event(user_id: str, etype: str, payload: dict) -> None:
    with tx() as c:
        c.execute("insert into habit_events (user_id, type, payload) values (%(u)s,%(t)s,%(p)s)",
                  {"u": user_id, "t": etype, "p": Jsonb(payload)})


def push_subscriptions(user_id: str) -> list[dict]:
    return fetch_all("select * from push_subscriptions where user_id=%(u)s", {"u": user_id})


def save_push_subscription(user_id: str, endpoint: str, p256dh: str, auth: str, ua: str | None) -> None:
    with tx() as c:
        c.execute("insert into push_subscriptions (user_id, endpoint, p256dh, auth, user_agent) "
                  "values (%(u)s,%(e)s,%(p)s,%(a)s,%(ua)s) on conflict (endpoint) do update set "
                  "user_id=excluded.user_id, p256dh=excluded.p256dh, auth=excluded.auth",
                  {"u": user_id, "e": endpoint, "p": p256dh, "a": auth, "ua": ua})


def delete_push_subscription(endpoint: str) -> None:
    with tx() as c:
        c.execute("delete from push_subscriptions where endpoint=%(e)s", {"e": endpoint})
