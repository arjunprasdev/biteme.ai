"""Every enum-like `check (<column> in (...))` in supabase/migrations must equal its Literal in app.domain.models.

Later migrations override earlier ones (006 widens v1's provenance lists), so the last definition per column wins.
Every check list must be mapped below: adding a constraint without a matching enum fails this test."""
import re
from pathlib import Path
from typing import get_args

from app.domain import models as m

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
CHECK = re.compile(r"check\s*\(\s*(\w+)\s+in\s*[\s']*\(([^)]*)\)", re.I)
TABLE = re.compile(r"(?:create\s+table\s+if\s+not\s+exists|alter\s+table)\s+public\.(\w+)", re.I)
LOOP_TABLES = re.compile(r"foreach\s+\w+\s+in\s+array\s+array\[([^\]]*)\]", re.I)

EXPECTED = {
    # 001-005 (v1)
    ("profiles", "sex"): m.Sex, ("profiles", "activity_level"): m.ActivityLevel, ("profiles", "diet_pref"): m.DietPref,
    ("goals", "type"): m.GoalType, ("foods", "source"): m.FoodSource, ("foods", "diet"): m.DietPref,
    ("menu_scans", "status"): m.MenuScanStatus, ("menu_items", "provenance"): m.Provenance,
    ("reco_sessions", "kind"): m.RecoKind, ("reco_items", "tier"): m.Tier, ("reco_items", "provenance"): m.Provenance,
    ("meal_logs", "slot"): m.Slot, ("meal_logs", "location"): m.MealLocation, ("meal_logs", "source"): m.MealLogSource,
    ("meal_log_items", "provenance"): m.Provenance, ("reminders", "kind"): m.ReminderKind,
    ("reminders", "status"): m.ReminderStatus,
    # 006 runtime
    ("ai_tasks", "kind"): m.TaskKind, ("ai_tasks", "status"): m.TaskStatus, ("ai_task_steps", "status"): m.StepStatus,
    ("outbox", "kind"): m.OutboxKind, ("outbox", "status"): m.OutboxStatus, ("action_log", "risk"): m.ActionRisk,
    ("action_log", "channel"): m.ActionChannel, ("conversation_state", "channel"): m.ConversationChannel,
    ("interaction_log", "role"): m.InteractionRole, ("user_memory", "kind"): m.MemoryKind,
    ("user_memory", "status"): m.MemoryStatus,
    # 007 food graph
    ("nutrient_sources", "kind"): m.SourceKind, ("nutrient_sources", "licence_status"): m.LicenceStatus,
    ("foods", "role"): m.DishRole, ("recipes", "origin"): m.RecipeOrigin, ("recipes", "status"): m.RecipeStatus,
    ("nutrition_resolutions", "provenance"): m.Provenance, ("nutrition_resolutions", "status"): m.ResolutionStatus,
    ("menu_items", "veg_flag"): m.VegFlag, ("food_embeddings", "entity_type"): m.EmbeddingEntity,
    ("trusted_domains", "category"): m.TrustedDomainCategory,
    # 008 context
    ("profiles", "location_consent"): m.LocationConsent, ("user_locations", "source"): m.LocationSource,
    ("meal_logs", "daypart"): m.Daypart, ("meal_logs", "day_type"): m.DayType, ("meal_logs", "season"): m.Season,
    ("meal_logs", "channel"): m.MealChannel, ("meal_logs", "company"): m.MealCompany,
    ("preference_stats", "subject_type"): m.PreferenceSubject, ("home_picks_cache", "slot"): m.Slot,
}


def statements(sql: str) -> list[str]:
    """Split on `;` outside $$-quoted bodies (DO blocks, functions)."""
    sql = re.sub(r"--[^\n]*", "", sql)
    out: list[str] = []
    buf: list[str] = []
    inside = False
    for i, part in enumerate(sql.split("$$")):
        if i:
            buf.append("$$")
            inside = not inside
        if inside:
            buf.append(part)
            continue
        pieces = part.split(";")
        buf.append(pieces[0])
        for piece in pieces[1:]:
            out.append("".join(buf))
            buf = [piece]
    out.append("".join(buf))
    return [s for s in out if s.strip()]


def db_check_lists() -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql")):
        for stmt in statements(path.read_text(encoding="utf-8")):
            text = stmt.replace("''", "'")  # checks built with format() inside DO blocks
            checks = CHECK.findall(text)
            if not checks:
                continue
            loop = LOOP_TABLES.search(text)
            tables = re.findall(r"'(\w+)'", loop.group(1)) if loop else [TABLE.search(text).group(1)]
            for table in tables:
                for column, values in checks:
                    found[(table, column)] = re.findall(r"'([^']*)'", values)
    return found


def test_every_db_check_list_has_a_matching_domain_enum():
    found = db_check_lists()
    assert set(found) == set(EXPECTED), {"unmapped in test": sorted(set(found) - set(EXPECTED)),
                                         "missing in SQL": sorted(set(EXPECTED) - set(found))}
    drift = {f"{t}.{c}": {"db": sorted(found[(t, c)]), "enum": sorted(get_args(lit))}
             for (t, c), lit in EXPECTED.items() if sorted(found[(t, c)]) != sorted(get_args(lit))}
    assert not drift, drift
    assert all(len(v) == len(set(v)) for v in found.values())


def test_api_models_use_the_widened_vocabularies():
    assert "assistant" in get_args(m.MealLogSource)
    assert m.MealLogIn.model_fields["source"].annotation == m.MealLogSource
    assert {"usda", "web_published", "derived"} <= set(get_args(m.Provenance))
    assert m.MealItemIn(name="x", nutrition=m.Nutrition(), provenance="web_published").provenance == "web_published"
