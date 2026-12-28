"""Fail fast when the database migrations do not match the active repository SQL."""
from __future__ import annotations

from app.db.pool import DatabasePool

REQUIRED_COLUMNS = {
    "profiles": {
        "user_id", "display_name", "sex", "birth_year", "height_cm", "weight_kg", "activity_level", "diet_pref",
        "allergies", "conditions", "region_state", "preferred_language", "timezone", "quiet_start", "quiet_end",
        "onboarded_at", "updated_at", "avoided_foods", "cuisines", "meal_times", "history_consent",
    },
    "goals": {"id", "user_id", "type", "targets", "active", "started_at", "ended_at"},
    "foods": {
        "id", "source", "source_code", "name", "name_norm", "aliases", "category", "region_states", "diet", "tags",
        "serving_g", "serving_desc", "kcal_100", "protein_100", "carbs_100", "fat_100", "fibre_100", "sugar_100",
        "sodium_100", "sfa_100", "kcal_serving", "protein_serving", "carbs_serving", "fat_serving",
        "fibre_serving", "sugar_serving", "sodium_serving", "sfa_serving", "dataset_source", "source_url",
        "nutrients_per_100g", "nutrients_per_serving", "attribution",
    },
    "food_ingredients": {
        "id", "food_id", "ingredient", "ingredient_norm", "source_food_code", "amount", "unit", "grams",
    },
    "menu_scans": {"id", "user_id", "status", "image_paths", "raw_text", "restaurant_name", "slot", "error",
                   "session_id", "created_at", "completed_at"},
    "menu_items": {"id", "scan_id", "user_id", "name", "section", "price", "description", "declared", "food_id",
                   "match_score", "nutrition", "provenance"},
    "reco_sessions": {"id", "user_id", "kind", "scan_id", "slot", "input", "context_snapshot", "envelope",
                      "language", "created_at"},
    "reco_items": {"id", "session_id", "user_id", "tier", "rank", "name", "food_id", "menu_item_id", "nutrition",
                   "provenance", "confidence", "serving_desc", "reasons", "tweaks", "score"},
    "push_subscriptions": {"id", "user_id", "endpoint", "p256dh", "auth", "user_agent", "created_at",
                           "last_success_at", "failed_count"},
    "habit_events": {"id", "user_id", "type", "payload", "created_at"},
    "meal_logs": {"id", "user_id", "eaten_at", "local_date", "slot", "location", "source", "reco_session_id",
                  "reminder_id", "note", "created_at", "deleted_at"},
    "meal_log_items": {"id", "meal_log_id", "user_id", "name", "food_id", "reco_item_id", "servings", "quantity_g",
                       "nutrition", "tags", "provenance", "confidence"},
    "habit_profiles": {"user_id", "stats", "insights", "feedback", "version", "computed_at"},
    "reminders": {"id", "user_id", "kind", "reco_session_id", "due_at", "expires_at", "status", "attempts",
                  "channel", "payload", "sent_at", "answered_at", "last_error", "created_at"},
}


async def verify_schema(pool: DatabasePool) -> None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select table_name, column_name from information_schema.columns "
            "where table_schema = 'public'"
        )
        found: dict[str, set[str]] = {}
        for row in await cur.fetchall():
            found.setdefault(row["table_name"], set()).add(row["column_name"])

    missing = [
        f"public.{table}.{column}"
        for table, columns in REQUIRED_COLUMNS.items()
        for column in sorted(columns - found.get(table, set()))
    ]
    if missing:
        raise RuntimeError(
            "Database schema does not match the active backend. Missing: "
            + ", ".join(missing)
            + ". Apply Supabase migrations 001_core.sql through 005_habit_feedback.sql."
        )
