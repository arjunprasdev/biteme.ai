"""Action Registry against Postgres: idempotency, undo, confirmation, follow-ups, goal, quiet hours."""
import uuid

import pytest
from psycopg.types.json import Jsonb

import app.api.v3.runtime  # noqa: F401
from app.actions.executor import ActionExecutor
from app.actions.registry import ActionError
from app.domain.contracts import DaySummaryCard, FollowupCard, LogDraftCard
from app.tasks.runner import TaskRunner
from tests.b3_support import FakeResolver


@pytest.fixture
def ex(factory):
    svc = {"resolver_factory": FakeResolver}
    runner = TaskRunner(factory, services=svc, lease_seconds=10, heartbeat_seconds=2)
    e = ActionExecutor(svc, undo_seconds=30)
    svc.update(runner=runner, executor=e)
    return e


def run(ex, factory, user, name, args=None, key=None, **kw):
    with factory() as c:
        return ex.execute(c, user_id=user, name=name, args=args or {}, idempotency_key=key, **kw)


def err(ex, factory, user, name, args=None, key=None, **kw) -> ActionError:
    with pytest.raises(ActionError) as e:
        run(ex, factory, user, name, args, key, **kw)
    return e.value


def q(factory, sql, *a):
    with factory() as c:
        return c.execute(sql, a).fetchall()


def draft(ex, factory, user, text="2 chapati, dal and rice 150g"):
    r = run(ex, factory, user, "draft_log", {"text": text})
    assert r["result"]["status"] == "succeeded", r
    LogDraftCard.model_validate(r["result"]["card"])
    return r["result"]["draft_id"]


def test_draft_then_confirm_is_idempotent(ex, factory, cuser):
    d = draft(ex, factory, cuser)
    r1 = run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k-1")
    r2 = run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k-1")
    assert not r1["replayed"] and r2["replayed"] and r1["action_id"] == r2["action_id"]
    assert r2["result"]["meal_id"] == r1["result"]["meal_id"] and r2["undo"]["action_id"] == r1["action_id"]
    meals = q(factory, "select id, source, action_id from public.meal_logs where user_id = %s", cuser)
    assert len(meals) == 1 and meals[0]["source"] == "manual" and str(meals[0]["action_id"]) == r1["action_id"]
    items = q(factory, "select name, provenance, servings, nutrition from public.meal_log_items where user_id = %s", cuser)
    assert sorted(i["name"] for i in items) == ["chapati", "dal", "rice"]
    assert all(i["provenance"] == "indb" and i["nutrition"]["sources"] for i in items)
    day = DaySummaryCard.model_validate(r1["result"]["day"])
    assert day.totals.kcal == 500
    assert len(q(factory, "select 1 from public.action_log where user_id = %s", cuser)) == 1
    # habit rebuild goes through the outbox (deduped)
    assert q(factory, "select payload from public.outbox where user_id = %s and kind = 'analytics'", cuser)


def test_same_key_different_args_conflicts(ex, factory, cuser):
    d1, d2 = draft(ex, factory, cuser), draft(ex, factory, cuser, "idli")
    run(ex, factory, cuser, "confirm_log", {"draft_id": d1}, key="k-2")
    assert err(ex, factory, cuser, "confirm_log", {"draft_id": d2}, key="k-2").code == "idempotency_conflict"


def test_same_draft_twice_with_new_key_is_rejected(ex, factory, cuser):
    d = draft(ex, factory, cuser)
    run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="a")
    e = err(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="b")
    assert e.code == "draft_already_logged"
    assert len(q(factory, "select 1 from public.action_log where user_id = %s", cuser)) == 1   # rolled back


def test_writes_require_key_and_reads_do_not_log(ex, factory, cuser):
    assert err(ex, factory, cuser, "delete_meal", {"meal_id": str(uuid.uuid4())}).code == "idempotency_key_required"
    run(ex, factory, cuser, "get_day", {})
    assert not q(factory, "select 1 from public.action_log where user_id = %s", cuser)
    assert err(ex, factory, cuser, "get_day", {"bogus": 1}).status == 422


def test_undo_log_once_and_restore_cancelled_followup(ex, factory, cuser):
    with factory() as c:                     # an unchosen follow-up from 1 h ago gets cancelled by a standalone log
        rid = c.execute("""insert into public.reminders (user_id, kind, due_at, expires_at, created_at)
                           values (%s, 'meal_followup', now() + interval '1 hour', now() + interval '1 day',
                                   now() - interval '1 hour') returning id""", (cuser,)).fetchone()["id"]
    d = draft(ex, factory, cuser)
    r = run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k")
    assert r["result"]["cancelled_followups"] == [str(rid)]
    u = run(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="u1")
    assert u["result"]["day"]["totals"]["kcal"] == 0 and u["result"]["restored_followups"] == 1
    assert q(factory, "select status from public.reminders where id = %s", rid)[0]["status"] == "scheduled"
    assert q(factory, "select deleted_at from public.meal_logs where user_id = %s", cuser)[0]["deleted_at"]
    assert err(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="u2").code == "undo_unavailable"
    # same undo key replays instead of failing (double tap)
    assert run(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="u1")["replayed"]
    # the draft can be logged again after undo
    run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k-again")


def test_undo_expired(ex, factory, cuser):
    d = draft(ex, factory, cuser)
    r = run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k")
    with factory() as c:
        c.execute("update public.action_log set undo_expires_at = now() - interval '1 s' where id = %s",
                  (r["action_id"],))
    e = err(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="u")
    assert e.code == "undo_unavailable" and e.details["reason"] == "undo window expired"


def test_voice_undo_that_uses_last_undoable(ex, factory, cuser):
    d = draft(ex, factory, cuser)
    run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k", channel="voice")
    assert q(factory, "select source from public.meal_logs where user_id = %s", cuser)[0]["source"] == "voice"
    run(ex, factory, cuser, "undo", {}, key="u", channel="voice")
    assert q(factory, "select deleted_at from public.meal_logs where user_id = %s", cuser)[0]["deleted_at"]


def test_delete_meal_and_undo(ex, factory, cuser):
    d = draft(ex, factory, cuser, "idli")
    meal = run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k")["result"]["meal_id"]
    r = run(ex, factory, cuser, "delete_meal", {"meal_id": meal}, key="del")
    assert r["result"]["day"]["totals"]["kcal"] == 0
    assert err(ex, factory, cuser, "delete_meal", {"meal_id": meal}, key="del2").status == 404
    run(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="u")
    assert run(ex, factory, cuser, "get_day", {})["result"]["card"]["totals"]["kcal"] == 120


def test_goal_change_and_undo(ex, factory, cuser):
    with factory() as c:
        g0 = c.execute("""insert into public.goals (user_id, type, targets) values (%s, 'maintain', %s) returning id""",
                       (cuser, Jsonb({"kcal": 2000, "protein_g": 60}))).fetchone()["id"]
    r = run(ex, factory, cuser, "update_goal", {"type": "lose_weight", "targets": {"kcal": 1700}}, key="g")
    assert r["result"]["targets"] == {"kcal": 1700, "protein_g": 60} and r["undo"]
    act = q(factory, "select id, type from public.goals where user_id = %s and active", cuser)
    assert len(act) == 1 and act[0]["type"] == "lose_weight"
    run(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="gu")
    act = q(factory, "select id, targets from public.goals where user_id = %s and active", cuser)
    assert len(act) == 1 and act[0]["id"] == g0 and act[0]["targets"]["kcal"] == 2000
    # no-op change: nothing to undo
    r = run(ex, factory, cuser, "update_goal", {"targets": {"kcal": 2000}}, key="g2")
    assert r["result"]["changed"] is False and r["undo"] is None


def test_quiet_hours_and_undo(ex, factory, cuser):
    r = run(ex, factory, cuser, "set_quiet_hours", {"start": "23:00", "end": "06:00"}, key="q")
    assert r["result"]["quiet_hours"] == {"start": "23:00", "end": "06:00"}
    run(ex, factory, cuser, "undo", {"action_id": r["action_id"]}, key="qu")
    p = q(factory, "select quiet_start, quiet_end from public.profiles where user_id = %s", cuser)[0]
    assert (p["quiet_start"].strftime("%H:%M"), p["quiet_end"].strftime("%H:%M")) == ("22:00", "07:30")


def _reco(factory, user):
    with factory() as c:
        s = c.execute("insert into public.reco_sessions (user_id, kind, slot) values (%s, 'home', 'dinner') returning id",
                      (user,)).fetchone()["id"]
        i = c.execute("""insert into public.reco_items (session_id, user_id, tier, rank, name, nutrition, provenance)
                         values (%s, %s, 'best', 1, 'Dal tadka', %s, 'indb') returning id""",
                      (s, user, Jsonb({"kcal": 180}))).fetchone()["id"]
    return s, i


def test_choose_answer_dismiss_followups_with_undo(ex, factory, cuser):
    s, i = _reco(factory, cuser)
    ch = run(ex, factory, cuser, "choose_dish", {"session_id": str(s), "reco_item_id": str(i)}, key="c")
    FollowupCard.model_validate(ch["result"]["reminder"])
    rid = ch["result"]["reminder"]["reminder_id"]
    lst = run(ex, factory, cuser, "list_followups")["result"]["followups"]
    assert [f["reminder_id"] for f in lst] == [rid] and lst[0]["chosen"]["name"] == "Dal tadka"
    # answer with the chosen reco item: v1 reco nutrition has no sources -> re-resolved by name (never trusted blindly)
    a = run(ex, factory, cuser, "answer_followup", {"reminder_id": rid, "items": [{"name": "Dal tadka",
                                                                                   "reco_item_id": str(i)}]}, key="a")
    m = q(factory, "select source, reminder_id, slot from public.meal_logs where id = %s", a["result"]["meal_id"])[0]
    assert m["source"] == "followup" and str(m["reminder_id"]) == rid and m["slot"] == "dinner"
    assert q(factory, "select status from public.reminders where id = %s", rid)[0]["status"] == "answered"
    assert err(ex, factory, cuser, "dismiss_followup", {"reminder_id": rid}, key="d0").code == "followup_closed"
    run(ex, factory, cuser, "undo", {"action_id": a["action_id"]}, key="au")
    assert q(factory, "select status from public.reminders where id = %s", rid)[0]["status"] == "scheduled"
    dm = run(ex, factory, cuser, "dismiss_followup", {"reminder_id": rid}, key="d")
    run(ex, factory, cuser, "undo", {"action_id": dm["action_id"]}, key="du")
    assert q(factory, "select status from public.reminders where id = %s", rid)[0]["status"] == "scheduled"
    # undo the choice: the reminder it created is cancelled
    run(ex, factory, cuser, "undo", {"action_id": ch["action_id"]}, key="cu")
    assert q(factory, "select status from public.reminders where id = %s", rid)[0]["status"] == "cancelled"


def test_confirm_write_needs_confirmation(ex, factory, cuser):
    d = draft(ex, factory, cuser, "idli")
    run(ex, factory, cuser, "confirm_log", {"draft_id": d}, key="k")
    e = err(ex, factory, cuser, "delete_history", {}, key="h")
    assert e.code == "needs_confirmation" and "entire meal history" in e.message
    assert q(factory, "select count(*) n from public.meal_logs where user_id = %s", cuser)[0]["n"] == 1
    r = run(ex, factory, cuser, "delete_history", {}, key="h", confirmed=True)
    assert r["result"]["deleted_meals"] == 1 and r["undo"] is None


def test_deferred_actions_answer_501_without_logging(ex, factory, cuser):
    # B8 implemented recall/my_patterns/remember/forget/set_location; only B9's account wipe is still deferred
    e = err(ex, factory, cuser, "delete_account_data", {}, key="m", confirmed=True)
    assert e.status == 501 and e.details["phase"] == "B9"
    assert not q(factory, "select 1 from public.action_log where user_id = %s", cuser)


def test_draft_log_validation(ex, factory, cuser):
    r = run(ex, factory, cuser, "draft_log", {"text": " , "})
    assert r["result"]["status"] == "failed" and r["result"]["error"]["code"] == "nothing_to_log"


def test_real_resolver_output_fits_meal_log_items(conn, user):
    """B2 resolver (estimate rung, rules seeded) -> item -> meal_log_items CHECK constraints accept it."""
    from scripts.seed_rules import seed
    from app.actions.handlers.common import item_from_resolution
    from app.services import intake_v3 as intake
    from app.services.nutrition.resolver import NutritionResolver
    seed(conn)
    res = NutritionResolver(conn).resolve("teriyaki noodles", "1 plate")
    it = item_from_resolution("teriyaki noodles", res)
    m = intake.create_meal(conn, user, slot="dinner", local_date=intake.user_now(conn, user).date(), items=[it],
                           source="manual")
    assert m["items"][0]["provenance"] == res.nutrition.provenance
    assert intake.day_summary(conn, user, m["local_date"])["totals"]["kcal"] == round(res.nutrition.kcal, 1)
