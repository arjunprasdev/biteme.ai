"""In-memory implementations of every repository, mirroring the SQL semantics the services rely on."""
from __future__ import annotations

import csv
import uuid
from datetime import datetime
from pathlib import Path

from rapidfuzz import fuzz

from app.db.repos import Repos
from app.services.nutrition.text import normalise

ROOT = Path(__file__).resolve().parents[1]


def _id() -> str:
    return str(uuid.uuid4())


class FakeUsers:
    def __init__(self):
        self.profiles, self.goals, self.subs, self.events = {}, {}, [], []

    async def get_profile(self, uid):
        p = self.profiles.get(uid)
        return dict(p, onboarded=True) if p else None

    async def upsert_profile(self, uid, data, *, mark_onboarded):
        p = self.profiles.setdefault(uid, {"user_id": uid, "diet_pref": "veg", "timezone": "Asia/Kolkata",
                                           "preferred_language": "en-IN", "quiet_start": "22:00", "quiet_end": "07:30",
                                           "allergies": [], "conditions": []})
        p.update(data)
        return await self.get_profile(uid)

    async def get_active_goal(self, uid):
        return self.goals.get(uid)

    async def set_goal(self, uid, t, targets):
        self.goals[uid] = {"id": _id(), "type": t, "targets": targets, "started_at": datetime.now()}
        return self.goals[uid]

    async def list_push_subs(self, uid):
        return [s for s in self.subs if s["user_id"] == uid]

    async def add_push_sub(self, uid, endpoint, p256dh, auth, ua):
        self.subs = [s for s in self.subs if s["endpoint"] != endpoint]
        self.subs.append({"user_id": uid, "endpoint": endpoint, "p256dh": p256dh, "auth": auth})

    async def delete_push_sub(self, endpoint, user_id=None):
        self.subs = [s for s in self.subs if s["endpoint"] != endpoint or (user_id and s["user_id"] != user_id)]

    async def mark_push(self, endpoint, ok):
        pass

    async def add_event(self, uid, t, payload=None):
        self.events.append({"user_id": uid, "type": t, "payload": payload or {}, "created_at": datetime.now()})

    async def list_events(self, uid, since):
        return [e for e in self.events if e["user_id"] == uid]


class FakeFoods:
    def __init__(self):
        self.rows = []
        self.ingredients: dict[int, list[str]] = {}
        for i, r in enumerate(csv.DictReader(open(ROOT / "data" / "demo_foods.csv", encoding="utf-8"))):
            row = {"id": i + 1, "source": "demo", "source_code": f"demo-{i}", "name": r["name"],
                   "name_norm": normalise(r["name"]), "aliases": [normalise(a) for a in r["aliases"].split("|") if a],
                   "category": r["category"], "region_states": [], "diet": r["diet"], "tags": r["tags"].split(),
                   "serving_g": float(r["serving_g"]), "serving_desc": r["serving_desc"]}
            for k in ("kcal_100", "protein_100", "carbs_100", "fat_100", "fibre_100", "sugar_100", "sodium_100", "sfa_100"):
                row[k] = float(r[k])
            self.rows.append(row)

    async def recipe_ingredients(self, food_id):
        return [{"ingredient": name, "grams": None} for name in self.ingredients.get(food_id, [])]

    async def for_discovery(self, limit=100):
        return self.rows[:limit]

    async def search(self, q, limit=5):
        scored = []
        for r in self.rows:
            sim = fuzz.ratio(q, r["name_norm"]) / 100
            if q in r["aliases"]:
                sim = 1.0
            if sim > 0.3:
                scored.append(dict(r, sim=sim))
        return sorted(scored, key=lambda x: -x["sim"])[:limit]

    async def by_ids(self, ids):
        return [r for r in self.rows if r["id"] in ids]

    async def by_category(self, category, *, exclude_ids, limit=12, region_state=None):
        return [r for r in self.rows if r["category"] == category and r["id"] not in exclude_ids][:limit]

    async def by_tokens(self, tokens, limit=20):
        return [
            r for r in self.rows
            if any(t in text for t in tokens
                   for text in (r["name_norm"], *r["aliases"], *self.ingredients.get(r["id"], [])))
        ][:limit]


class FakeMenus:
    def __init__(self):
        self.scans, self.items = {}, []

    async def create_scan(self, uid, **kw):
        sid = _id()
        self.scans[sid] = {"id": sid, "user_id": uid, "status": "queued", **kw}
        return sid

    async def update_scan(self, sid, **f):
        self.scans[sid].update(f)

    async def get_scan(self, uid, sid):
        s = self.scans.get(sid)
        return s if s and s["user_id"] == uid else None

    async def add_items(self, uid, sid, items):
        ids = []
        for it in items:
            i = _id()
            self.items.append({"id": i, "scan_id": sid, **it})
            ids.append(i)
        return ids


class FakeRecos:
    def __init__(self):
        self.sessions, self.items = {}, []

    async def create_session(self, uid, *, kind, slot, input_, context, language, scan_id, items):
        sid = _id()
        self.sessions[sid] = {"id": sid, "user_id": uid, "kind": kind, "slot": slot, "envelope": None}
        ids = []
        for it in items:
            i = _id()
            self.items.append({**it, "id": i, "session_id": sid, "user_id": uid})
            ids.append(i)
        return sid, ids

    async def save_envelope(self, sid, env):
        self.sessions[sid]["envelope"] = env

    async def get_session(self, uid, sid):
        s = self.sessions.get(sid)
        return s if s and s["user_id"] == uid else None

    async def get_items(self, uid, sid):
        return [i for i in self.items if i["session_id"] == sid and i["user_id"] == uid]


class FakeMeals:
    def __init__(self):
        self.meals = []

    async def create(self, uid, *, eaten_at, local_date, slot, location, source, reco_session_id, reminder_id, note, items):
        if reminder_id and not await self.reminders.set_status(uid, reminder_id, "answered"):
            from app.core.errors import AppError
            raise AppError("This follow-up is no longer open.", status=409)
        mid = _id()
        self.meals.append({"id": mid, "user_id": uid, "eaten_at": eaten_at, "local_date": local_date, "slot": slot,
                           "location": location, "source": source, "reco_session_id": reco_session_id, "note": note,
                           "deleted": False, "items": [dict(i, id=_id()) for i in items]})
        return mid

    async def list_range(self, uid, a, b):
        out = [dict(m) for m in self.meals if m["user_id"] == uid and not m["deleted"] and a <= m["local_date"] <= b]
        return sorted(out, key=lambda m: m["eaten_at"], reverse=True)

    async def soft_delete(self, uid, mid):
        for m in self.meals:
            if m["id"] == mid and m["user_id"] == uid and not m["deleted"]:
                m["deleted"] = True
                return True
        return False


class FakeReminders:
    def __init__(self):
        self.rows = {}

    async def create(self, uid, *, kind, reco_session_id, due_at, expires_at, payload):
        rid = _id()
        self.rows[rid] = {"id": rid, "user_id": uid, "kind": kind, "reco_session_id": reco_session_id, "due_at": due_at,
                          "expires_at": expires_at, "status": "scheduled", "attempts": 0, "channel": None,
                          "payload": payload, "sent_at": None, "answered_at": None, "created_at": datetime.now().astimezone()}
        return dict(self.rows[rid])

    async def claim_due(self, now, limit=50):
        out = []
        for r in sorted(self.rows.values(), key=lambda r: r["due_at"]):
            if r["status"] == "scheduled" and r["due_at"] <= now < r["expires_at"]:
                r["status"] = "sending"
                r["attempts"] += 1
                out.append(dict(r))
        return out[:limit]

    async def release_stuck(self, older):
        return 0

    async def mark_sent(self, rid, channel, error=None):
        self.rows[rid].update(status="sent", channel=channel)

    async def mark_failed(self, rid, error):
        r = self.rows[rid]
        r["status"] = "failed" if r["attempts"] >= 3 else "scheduled"

    async def expire(self, now):
        out = []
        for r in self.rows.values():
            if r["status"] in ("scheduled", "sent") and r["expires_at"] <= now:
                r["status"] = "expired"
                out.append({"id": r["id"], "user_id": r["user_id"], "kind": r["kind"]})
        return out

    async def get(self, uid, rid):
        r = self.rows.get(rid)
        return dict(r) if r and r["user_id"] == uid else None

    async def pending_for_user(self, uid, now):
        return [dict(r) for r in self.rows.values() if r["user_id"] == uid and r["expires_at"] > now and
                (r["status"] == "sent" or (r["status"] == "scheduled" and r["due_at"] <= now))]

    async def upcoming_for_user(self, uid, now):
        return sorted([dict(r) for r in self.rows.values() if r["user_id"] == uid and r["status"] == "scheduled"
                       and r["due_at"] > now], key=lambda r: r["due_at"])

    async def choose(self, uid, rid, item_id):
        r = self.rows.get(rid)
        if not r or r["user_id"] != uid or r["status"] not in ("scheduled", "sending", "sent"):
            return False
        choices = await self.recos.get_items(uid, r["reco_session_id"])
        item = next((i for i in choices if i["id"] == item_id), None)
        if not item:
            return False
        r["payload"].update(chosen_id=item_id, chosen_name=item["name"])
        return True

    async def set_status(self, uid, rid, status):
        r = self.rows.get(rid)
        if r and r["user_id"] == uid and r["status"] in ("scheduled", "sending", "sent"):
            r["status"] = status
            return True
        return False

    async def cancel_open_followups(self, uid, *, created_after):
        n = 0
        for r in self.rows.values():
            if r["user_id"] == uid and r["status"] == "scheduled" and not r["payload"].get("chosen_id") and r["created_at"] >= created_after:
                r["status"] = "cancelled"
                n += 1
        return n

    async def reschedule(self, uid, rid, due):
        self.rows[rid]["due_at"] = due


class FakeHabits:
    def __init__(self):
        self.rows = {}

    async def get(self, uid):
        return self.rows.get(uid)

    async def upsert(self, uid, stats, insights):
        self.rows[uid] = {**self.rows.get(uid, {}), "stats": stats, "insights": insights, "computed_at": datetime.now()}


    async def feedback(self, uid, insight_id, accurate):
        h = self.rows.get(uid)
        if not h or not any(i["id"] == insight_id for i in h["insights"]):
            return False
        h.setdefault("feedback", {})[insight_id] = accurate
        return True


def fake_repos() -> Repos:
    repos = Repos(users=FakeUsers(), foods=FakeFoods(), menus=FakeMenus(), recos=FakeRecos(), meals=FakeMeals(),
                 reminders=FakeReminders(), habits=FakeHabits())
    repos.reminders.recos = repos.recos
    repos.meals.reminders = repos.reminders
    return repos
