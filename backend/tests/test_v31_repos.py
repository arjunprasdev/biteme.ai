"""Integration tests for the v3.1 repositories against a real Postgres migrated with 001-008.

Skipped unless TEST_DATABASE_URL points at a THROWAWAY database (rows are written to auth.users). Prepare one with:
  python -m scripts.check_migrations --database-url "$TEST_DATABASE_URL" [--plain-postgres]
"""
import asyncio
import os
import uuid
from datetime import date

import pytest
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.errors import Conflict
from app.db.repos.actions import ActionLogRepo
from app.db.repos.context import ContextRepo
from app.db.repos.food_graph import FoodGraphRepo, resolution_key
from app.db.repos.memory import MemoryRepo
from app.db.repos.outbox import OutboxRepo
from app.db.repos.tasks import TasksRepo

DB_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB_URL, reason="set TEST_DATABASE_URL to a throwaway database migrated 001-008")


def run_db(test):
    """Run `test(pool, user_id)` with a fresh auth user, then delete the user (cascades its rows)."""
    async def go():
        pool = AsyncConnectionPool(DB_URL, min_size=1, max_size=6, open=False,
                                   kwargs={"row_factory": dict_row, "prepare_threshold": None})
        await pool.open()
        user_id = str(uuid.uuid4())
        try:
            async with pool.connection() as c:
                await c.execute("insert into auth.users (id) values (%s)", (user_id,))
            await test(pool, user_id)
        finally:
            async with pool.connection() as c:
                await c.execute("delete from auth.users where id=%s", (user_id,))
            await pool.close()
    asyncio.run(go())


def test_tasks_claim_checkpoint_skip_and_gapless_events():
    async def t(pool, user):
        tasks = TasksRepo(pool)
        key = f"menu-{uuid.uuid4()}"
        a = await tasks.create(user, "menu_review", {"pages": 2}, idempotency_key=key)
        again = await tasks.create(user, "menu_review", {"pages": 2}, idempotency_key=key)
        assert a["created"] and not again["created"] and again["id"] == a["id"]
        with pytest.raises(Conflict):
            await tasks.create(None, "menu_review", {}, idempotency_key=key)
        b = await tasks.create(user, "home_reco", {})

        first, second = await asyncio.gather(tasks.claim("w1", kinds=["menu_review", "home_reco"]),
                                             tasks.claim("w2", kinds=["menu_review", "home_reco"]))
        assert {first[0]["id"], second[0]["id"]} == {a["id"], b["id"]}  # SKIP LOCKED: no double claim

        assert (await tasks.start_step(a["id"], 0, "extract_page", input_hash="h1"))["status"] == "running"
        await tasks.checkpoint(a["id"], 0, {"items": 12}, external_ref="docai-job-1")
        assert await tasks.start_step(a["id"], 0, "extract_page", input_hash="h1") is None   # succeeded: skip
        assert (await tasks.get(a["id"], user_id=user))["cursor"] == 1
        assert (await tasks.start_step(a["id"], 0, "extract_page", input_hash="h2"))["attempts"] == 2

        await asyncio.gather(*(tasks.append_event(a["id"], "step.finished", {"i": i}) for i in range(20)))
        events = await tasks.events_since(a["id"], 0, user_id=user)
        assert [e["seq"] for e in events] == list(range(1, 21))
        assert [e["seq"] for e in await tasks.events_since(a["id"], 15)] == [16, 17, 18, 19, 20]

        retry = await tasks.fail(b["id"], {"code": "upstream"}, retry_in_seconds=30)
        assert retry["status"] == "queued" and retry["available_at"] > retry["updated_at"]
        assert (await tasks.complete(a["id"], {"ok": True}))["status"] == "succeeded"
        assert [x["id"] for x in await tasks.active_for_user(user)] == [b["id"]]
    run_db(t)


def test_outbox_commits_with_the_action_and_dies_after_max_attempts():
    async def t(pool, user):
        outbox, actions = OutboxRepo(pool), ActionLogRepo(pool)
        dedupe = f"push-{uuid.uuid4()}"
        with pytest.raises(RuntimeError):
            async with actions.transaction() as c:
                await actions.record(user, "confirm_log", risk="reversible_write", channel="ui", args={},
                                     idempotency_key="k-rollback", undo_payload={"delete_meal": "m1"}, conn=c)
                await outbox.enqueue("push", {"title": "Logged"}, user_id=user, dedupe_key=dedupe, conn=c)
                raise RuntimeError("action failed")
        assert await actions.by_key(user, "k-rollback") is None
        oid = await outbox.enqueue("push", {"title": "Logged"}, user_id=user, dedupe_key=dedupe)
        assert oid and await outbox.enqueue("push", {}, user_id=user, dedupe_key=dedupe) is None

        for attempt in range(1, 3):
            claimed = [r for r in await outbox.claim(limit=50, kinds=["push"]) if r["id"] == oid]
            assert claimed and claimed[0]["attempts"] == attempt
            row = await outbox.mark_failed(oid, "410 gone", retry_in_seconds=0, max_attempts=2)
        assert row["status"] == "dead"
    run_db(t)


def test_action_log_idempotency_undo_once_and_risk_policy():
    async def t(pool, user):
        actions = ActionLogRepo(pool)
        first = await actions.record(user, "confirm_log", risk="reversible_write", channel="voice", args={"d": 1},
                                     idempotency_key="k1", undo_payload={"delete_meal": "m1"})
        assert await actions.record(user, "confirm_log", risk="reversible_write", channel="voice", args={"d": 1},
                                    idempotency_key="k1", undo_payload={"delete_meal": "m1"}) is None
        later = await actions.record(user, "update_goal", risk="reversible_write", channel="ui", args={},
                                     idempotency_key="k2", undo_payload={"goal": "maintain"})
        assert (await actions.claim_undo(user))["id"] == later["id"]                   # "undo that" = latest
        assert (await actions.claim_undo(user, first["id"]))["undo_payload"] == {"delete_meal": "m1"}
        assert await actions.claim_undo(user, first["id"]) is None                     # never twice
        expired = await actions.record(user, "set_quiet_hours", risk="reversible_write", channel="ui", args={},
                                       idempotency_key="k3", undo_payload={"q": 1}, undo_window_seconds=0)
        assert await actions.claim_undo(user, expired["id"]) is None
        with pytest.raises(ValueError):
            await actions.record(user, "delete_history", risk="confirm_write", channel="ui", args={},
                                 idempotency_key="k4", undo_payload={"x": 1})
        with pytest.raises(ValueError):
            await actions.record(user, "confirm_log", risk="reversible_write", channel="ui", args={},
                                 idempotency_key="k5")
    run_db(t)


def test_memory_write_policy_and_working_memory():
    async def t(pool, user):
        memory = MemoryRepo(pool)
        await memory.remember(user, fact_key="dislike:mushroom", text="Doesn't eat mushrooms", source="voice")
        assert await memory.remember(user, fact_key="dislike:mushroom", text="Likes mushrooms?", source="habit_builder",
                                     kind="inferred", confidence=0.6) is None
        inferred = await memory.remember(user, fact_key="routine:late_dinner", text="Late dinners", kind="inferred",
                                         source="habit_builder", confidence=0.7, evidence_ids=[str(uuid.uuid4())])
        assert await memory.reject_memory(user, inferred["id"])
        assert await memory.remember(user, fact_key="routine:late_dinner", text="Late dinners", kind="inferred",
                                     source="habit_builder") is None
        stated = await memory.remember(user, fact_key="routine:late_dinner", text="I eat dinner at 10 pm", source="ui")
        assert stated["kind"] == "stated"
        assert await memory.delete_memory(user, stated["id"])
        assert [m["text"] for m in await memory.list_memory(user)] == ["Doesn't eat mushrooms"]

        conv = await memory.open_conversation(user, "voice")
        saved = await memory.save_turn(user, conv["id"], {"referents": ["dal tadka"]}, summary="asked for dinner")
        assert saved["turn_count"] == 1 and (await memory.current_conversation(user, "voice"))["id"] == conv["id"]
        await memory.log_interaction(user, "user", "utterance", {"text": "hi"}, conversation_id=conv["id"])
        await memory.log_interaction(user, "assistant", "reply", {"text": "hello"}, conversation_id=conv["id"])
        assert [i["role"] for i in await memory.interactions(user, conversation_id=conv["id"])] == ["user", "assistant"]
    run_db(t)


def test_food_graph_sources_recipes_and_resolution_upgrades():
    async def t(pool, user):
        graph = FoodGraphRepo(pool)
        assert {(await graph.source_by_code(c))["url"] for c in ("usda_fndds", "usda_branded")} == {
            "https://fdc.nal.usda.gov/"}                                                 # 007 seed fix
        url = f"https://example.org/{uuid.uuid4()}"
        s1 = await graph.upsert_web_source(url, title="Recipe A")
        s2 = await graph.upsert_web_source(url, publisher="Example")
        assert s1["id"] == s2["id"] and s2["title"] == "Recipe A"

        paneer = await graph.upsert_ingredient("Paneer", f"paneer {uuid.uuid4().hex[:6]}", aliases=["cottage cheese"])
        again = await graph.upsert_ingredient("Paneer", paneer["name_norm"], aliases=["panir"])
        assert set(again["aliases"]) == {"cottage cheese", "panir"}
        async with pool.connection() as c:
            food = await (await c.execute(
                "insert into foods (source, name, name_norm) values ('demo', 'Paneer tikka', %s) returning id",
                (f"paneer tikka {uuid.uuid4().hex[:6]}",))).fetchone()
        line = {"ingredient_id": paneer["id"], "raw_name": "paneer", "grams_raw": 150}
        v1 = await graph.create_recipe(food["id"], "derived", [line], source_ids=[s1["id"]])
        v2 = await graph.create_recipe(food["id"], "derived", [{**line, "grams_raw": 160}])
        active = await graph.active_recipe(food["id"])
        assert (v1["version"], v2["version"], active["id"]) == (1, 2, v2["id"])
        assert float(active["ingredients"][0]["grams_raw"]) == 160

        key = resolution_key("paneer tikka", "1 plate", region_key="IN-KA-Bengaluru")
        prov = await graph.put_resolution(key, {"dish": "paneer tikka"}, provenance="estimate", nutrition={"kcal": 400},
                                          confidence=0.4, status="provisional")
        final = await graph.put_resolution(key, {"dish": "paneer tikka"}, provenance="derived", nutrition={"kcal": 360},
                                           confidence=0.8, recipe_id=v2["id"], sources=[{"source_id": s1["id"]}])
        assert final["id"] == prov["id"] and final["status"] == "final"
        assert await graph.put_resolution(key, {}, provenance="estimate", nutrition={"kcal": 1}, confidence=0.1,
                                          status="provisional") is None                # never downgraded
        assert (await graph.get_resolution(key))["nutrition"] == {"kcal": 360}
        async with pool.connection() as c:
            await c.execute("delete from foods where id=%s", (food["id"],))
            await c.execute("delete from nutrient_sources where id=%s", (s1["id"],))
            await c.execute("delete from ingredients where id=%s", (paneer["id"],))
            await c.execute("delete from nutrition_resolutions where key_hash=%s", (key,))
    run_db(t)


def test_embeddings_need_pgvector():
    async def has_pgvector() -> bool:
        async with await AsyncConnection.connect(DB_URL) as c:
            return await (await c.execute("select 1 from pg_extension where extname='vector'")).fetchone() is not None
    if not asyncio.run(has_pgvector()):
        pytest.skip("pgvector not installed in this database")

    async def t(pool, user):
        graph = FoodGraphRepo(pool)
        await graph.upsert_embedding("food", "t-1", "test-model", "dal", [1.0, 0.0, 0.0])
        await graph.upsert_embedding("food", "t-2", "test-model", "cake", [0.0, 1.0, 0.0])
        assert [r["entity_id"] for r in await graph.nearest("food", "test-model", [0.9, 0.1, 0.0], limit=2)] == [
            "t-1", "t-2"]
        async with pool.connection() as c:
            await c.execute("delete from food_embeddings where model='test-model'")
    run_db(t)


def test_context_location_rounding_preferences_and_home_picks():
    async def t(pool, user):
        ctx = ContextRepo(pool)
        loc = await ctx.set_location(user, region_key="IN-KA-Bengaluru", source="gps", city="Bengaluru",
                                     lat=12.971599, lon=77.594566)
        assert (float(loc["lat_round"]), float(loc["lon_round"])) == (12.97, 77.59)
        await ctx.replace_preference_stats(user, [{"context_key": "daypart=late_night", "subject_type": "family",
                                                   "subject": "sweets", "count": 4, "smoothed_score": 0.62}])
        assert [s["subject"] for s in await ctx.preference_stats(user, ["daypart=late_night"])] == ["sweets"]
        assert await ctx.replace_preference_stats(user, []) == 0 and await ctx.preference_stats(user) == []
        await ctx.put_home_picks(user, date(2026, 12, 29), "dinner", context_hash="h", picks={"items": [1]})
        assert (await ctx.get_home_picks(user, date(2026, 12, 29), "dinner"))["picks"] == {"items": [1]}
        assert await ctx.invalidate_home_picks(user) == 1
    run_db(t)
