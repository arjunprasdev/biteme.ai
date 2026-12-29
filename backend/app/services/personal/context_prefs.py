"""Context preferences (B8, v3.1 §7.2): deterministic habit builder extension + the ranker's context_fit.

Rebuild (per user, from confirmed, non-deleted meals of the last BITEME_PREF_WINDOW_DAYS):
  subjects per meal  = families of its items (foods.family) and food ids
  global share       p_s   = meals with s / all meals                   → row context_key='all'
  context share      raw   = meals with s in context c / meals in c
  shrinkage          smoothed = (n_cs + K·p_s) / (n_c + K)              K = BITEME_PREF_SHRINK_K (5)
  min support        n_cs ≥ BITEME_PREF_MIN_COUNT (3) across ≥ 2 ISO weeks; season keys only when the user
                     has logs in more than one season.
Patterns with lift = smoothed / p_s ≥ BITEME_PREF_MIN_LIFT (1.3) are published to user_memory as INFERRED
facts `pattern:<context_key>:family:<family>` (evidence = meal ids) — the Garden shows them and the user can
reject them (PUT /api/memory/{id} {status:'rejected'}). A rejected pattern is never re-asserted (MemoryRepo)
and never nudges ranking (ContextFit skips it).
"""
from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime
from typing import Any, Callable
from uuid import UUID

from psycopg.types.json import Jsonb

from app.db.repos.context import ContextRepo
from app.db.repos.memory import MemoryRepo

PHRASE = {
    "daypart=early_morning": "early in the morning", "daypart=morning": "in the morning", "daypart=midday": "at midday",
    "daypart=afternoon": "in the afternoon", "daypart=evening": "in the evening", "daypart=late_night": "late at night",
    "day_type=weekday": "on weekdays", "day_type=weekend": "on weekends", "day_type=festival": "on festival days",
    "season=summer": "in summer", "season=monsoon": "in the monsoon", "season=post_monsoon": "after the monsoon",
    "season=winter": "in winter", "channel=cooked": "when you cook at home", "channel=ordered": "when you order in",
    "channel=eat_out": "when you eat out", "channel=packaged": "from packaged food", "company=alone": "when eating alone",
    "company=family": "with family", "company=friends": "with friends", "company=guests": "with guests",
    "company=colleagues": "with colleagues", "is_travel=true": "when travelling",
}


def _env(name: str, default: str) -> float:
    return float(os.environ.get(name, default))


def _keys(m: dict) -> list[str]:
    out = [f"{f}={m[f]}" for f in ("daypart", "day_type", "season", "channel", "company") if m.get(f)]
    if m.get("is_travel"):
        out.append("is_travel=true")
    return out


def compute(meals: list[dict[str, Any]], *, k: float | None = None, min_count: int | None = None) -> list[dict]:
    """meals: [{id, local_date, daypart, day_type, season, channel, company, is_travel, families{}, foods{}}].
    Pure function (unit-tested). Returns preference_stats rows incl. lift + weeks (not stored) for patterns."""
    k = _env("BITEME_PREF_SHRINK_K", "5") if k is None else k
    min_count = int(_env("BITEME_PREF_MIN_COUNT", "3")) if min_count is None else min_count
    n_all = len(meals)
    if not n_all:
        return []
    seasons = {m["season"] for m in meals if m.get("season")}
    ctx_meals: dict[str, list[dict]] = defaultdict(list)
    subj_meals: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for m in meals:
        for key in _keys(m):
            if key.startswith("season=") and len(seasons) < 2:
                continue                                    # one season seen → no season pattern
            ctx_meals[key].append(m)
        for f in m["families"]:
            subj_meals[("family", f)].append(m)
        for fid in m["foods"]:
            subj_meals[("food", str(fid))].append(m)
    rows = []
    for (st, s), sm in subj_meals.items():
        p = len(sm) / n_all
        if len(sm) >= min_count:
            rows.append({"context_key": "all", "subject_type": st, "subject": s, "count": len(sm),
                         "smoothed_score": round(p, 4), "evidence_ids": [m["id"] for m in sm][-50:], "lift": 1.0})
        ids = {m["id"] for m in sm}
        for key, cm in ctx_meals.items():
            ev = [m for m in cm if m["id"] in ids]
            if len(ev) < min_count:
                continue
            weeks = {m["local_date"].isocalendar()[:2] for m in ev}
            if len(weeks) < 2:
                continue
            smoothed = (len(ev) + k * p) / (len(cm) + k)
            rows.append({"context_key": key, "subject_type": st, "subject": s, "count": len(ev),
                         "smoothed_score": round(smoothed, 4), "evidence_ids": [m["id"] for m in ev][-50:],
                         "lift": round(smoothed / p, 3) if p else 0.0, "n_context": len(cm)})
    return rows


def _load_meals(conn, user_id: UUID) -> list[dict]:
    days = int(_env("BITEME_PREF_WINDOW_DAYS", "180"))
    rows = conn.execute(
        """select m.id, m.local_date, m.daypart, m.day_type, m.season, m.channel, m.company, m.is_travel,
                  coalesce(array_agg(distinct f.family) filter (where f.family is not null
                           and coalesce(f.role, '') not in ('ingredient', 'condiment')), '{}') as families,
                  coalesce(array_agg(distinct i.food_id) filter (where i.food_id is not null), '{}') as foods
             from public.meal_logs m
             join public.meal_log_items i on i.meal_log_id = m.id
             left join public.foods f on f.id = i.food_id
            where m.user_id = %s and m.deleted_at is null and m.local_date > current_date - %s
            group by m.id order by m.local_date, m.eaten_at""", (user_id, days)).fetchall()
    return [{**r, "families": set(r["families"]), "foods": set(r["foods"])} for r in rows]


def pattern_text(context_key: str, family: str, count: int) -> str:
    return f"You often have {family.replace('_', ' ')} {PHRASE.get(context_key, context_key)} ({count} meals)"


def rebuild(conn, user_id: UUID) -> dict:
    """Recompute preference_stats and sync inferred pattern facts. Caller owns the transaction."""
    rows = compute(_load_meals(conn, user_id))
    ContextRepo(conn).replace_preferences(user_id, rows)
    min_lift = _env("BITEME_PREF_MIN_LIFT", "1.3")
    want = {f"pattern:{r['context_key']}:family:{r['subject']}": r for r in rows
            if r["context_key"] != "all" and r["subject_type"] == "family" and r["lift"] >= min_lift}
    mem = MemoryRepo(conn)
    existing = {f["fact_key"]: f for f in mem.list_facts(user_id, "inferred") if f["fact_key"].startswith("pattern:")}
    published = 0
    for key, r in want.items():
        text = pattern_text(r["context_key"], r["subject"], r["count"])
        conf = round(min(0.95, 0.6 + 0.35 * min(1.0, (r["lift"] - 1.0))), 2)
        value = {"context_key": r["context_key"], "subject_type": "family", "subject": r["subject"],
                 "count": r["count"], "lift": r["lift"]}
        if key in existing:                                  # update in place (no churn of rows)
            conn.execute("""update public.user_memory set text = %s, value = %s, confidence = %s, evidence_ids = %s,
                                   updated_at = now() where id = %s""",
                         (text, Jsonb(value), conf, r["evidence_ids"], existing[key]["id"]))
        else:
            mem.upsert_fact(user_id, kind="inferred", fact_key=key, text=text, value=value, confidence=conf,
                            source="habit_builder", evidence_ids=r["evidence_ids"])   # never re-asserts a rejected one
        published += 1
    for key, f in existing.items():
        if key not in want:
            mem.set_fact_status(f["id"], user_id, "deleted")    # evidence no longer supports it
    return {"stats": len(rows), "patterns": published}


# ---------------------------------------------------------------- ranker feature
class ContextFit:
    """context_fit(combo) -> (0..1, evidence text). Uses stats for the CURRENT context keys only, skips patterns
    the user rejected, and adds stated likes as evidence. A feature with a small weight, never a filter."""

    def __init__(self, conn, user_id: UUID, context_keys: list[str], likes: list[dict] | None = None):
        self.keys = context_keys
        self.likes = likes or []
        min_count = int(_env("BITEME_PREF_MIN_COUNT", "3"))
        rows = conn.execute(
            """select context_key, subject_type, subject, count, smoothed_score from public.preference_stats
                where user_id = %s and (context_key = any(%s) or context_key = 'all') and count >= %s""",
            (user_id, context_keys, min_count)).fetchall()
        self.glob = {(r["subject_type"], r["subject"]): float(r["smoothed_score"]) for r in rows
                     if r["context_key"] == "all"}
        rejected = {r["fact_key"] for r in conn.execute(
            """select fact_key from public.user_memory where user_id = %s and kind = 'inferred'
                 and status = 'rejected' and fact_key like 'pattern:%%'""", (user_id,)).fetchall()}
        self.stats = [r for r in rows if r["context_key"] != "all"
                      and f"pattern:{r['context_key']}:{r['subject_type']}:{r['subject']}" not in rejected]
        self.rejected = rejected

    def __call__(self, combo) -> tuple[float, str | None]:
        best, ev = 0.0, None
        fams = {c.family for _, c in combo.components if c.family}
        foods = {str(c.food_id) for _, c in combo.components if c.food_id}
        for r in self.stats:
            subj = r["subject"]
            if (r["subject_type"] == "family" and subj in fams) or (r["subject_type"] == "food" and subj in foods):
                p = self.glob.get((r["subject_type"], subj))
                if not p:
                    continue
                lift = float(r["smoothed_score"]) / p
                f = max(0.0, min(1.0, (lift - 1.0) / 1.5))
                if f > best:
                    label = subj.replace("_", " ") if r["subject_type"] == "family" else next(
                        (c.name for _, c in combo.components if str(c.food_id) == subj), subj)
                    best, ev = f, pattern_text(r["context_key"], label, r["count"])
        names = " ".join(c.name.lower() for _, c in combo.components)
        for lk in self.likes:
            if any(w and w in names for w in lk["words"]) and 0.6 > best:
                best, ev = 0.6, f"you told us: {lk['text']}"
        return round(best, 3), ev


def keys_for_now(conn, user_id: UUID, now_local: datetime, *, context: str) -> list[str]:
    from app.services.personal.meal_context import current_keys
    return current_keys(conn, user_id, now_local, channel="eat_out" if context == "restaurant" else "cooked")


def fit_factory(conn, user_id: UUID, now_local: datetime, *, context: str, likes: list[dict]) -> Callable:
    return ContextFit(conn, user_id, keys_for_now(conn, user_id, now_local, context=context), likes)
