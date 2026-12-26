from psycopg.types.json import Jsonb

from app.db.pool import fetch_one, tx


def get_or_create(user_id: str, sid: str | None) -> dict:
    if sid:
        row = fetch_one("select * from voice_sessions where id=%(s)s and user_id=%(u)s", {"s": sid, "u": user_id})
        if row:
            return row
    with tx() as c:
        return c.execute("insert into voice_sessions (user_id) values (%(u)s) returning *", {"u": user_id}).fetchone()


def save(sid: str, state: str, language: str | None, history: list, reco_id: str | None) -> None:
    with tx() as c:
        c.execute("update voice_sessions set state=%(st)s, language_code=coalesce(%(l)s, language_code), "
                  "history=%(h)s, recommendation_session_id=coalesce(%(r)s, recommendation_session_id), "
                  "updated_at=now() where id=%(s)s",
                  {"st": state, "l": language, "h": Jsonb(history[-10:]), "r": reco_id, "s": sid})
