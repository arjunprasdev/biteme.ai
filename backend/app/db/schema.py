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
        # 007
        "role", "family", "cuisine", "course", "source_id", "confidence", "version", "updated_at",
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
    # ---------- v3.1: 006_v3_runtime ----------
    "ai_tasks": {"id", "user_id", "kind", "status", "input", "cursor", "result", "error", "idempotency_key",
                 "parent_task_id", "attempts", "max_attempts", "available_at", "lease_until", "locked_by", "created_at",
                 "updated_at", "finished_at", "expires_at"},
    "ai_task_steps": {"task_id", "step_no", "user_id", "name", "status", "input_hash", "output", "error", "attempts",
                      "external_ref", "started_at", "finished_at"},
    "ai_task_events": {"id", "task_id", "user_id", "seq", "type", "data", "created_at"},
    "outbox": {"id", "user_id", "task_id", "kind", "payload", "dedupe_key", "status", "attempts", "available_at",
               "sent_at", "last_error", "created_at"},
    "action_log": {"id", "user_id", "action", "risk", "channel", "args", "result", "idempotency_key", "undo_payload",
                   "undo_expires_at", "undone_at", "task_id", "created_at"},
    "conversation_state": {"id", "user_id", "channel", "language", "working", "summary", "turn_count", "last_turn_at",
                           "expires_at", "created_at"},
    "interaction_log": {"id", "user_id", "conversation_id", "task_id", "role", "kind", "content", "created_at"},
    "user_memory": {"id", "user_id", "kind", "fact_key", "value", "text", "confidence", "source", "evidence_ids",
                    "status", "created_at", "updated_at"},
    # ---------- v3.1: 007_food_graph ----------
    "nutrient_sources": {"id", "kind", "code", "publisher", "title", "url", "licence", "licence_status", "attribution",
                         "region_key", "retrieved_at"},
    "ingredients": {"id", "canonical_name", "name_norm", "aliases", "food_group", "allergen_classes", "diet_flags"},
    "ingredient_nutrients": {"ingredient_id", "source_id", "source_code", "per_100g", "retention_profile"},
    "recipes": {"id", "food_id", "origin", "servings", "serving_g", "cooked_weight_g", "method_tags", "confidence",
                "version", "status", "source_ids", "created_by_task", "created_at"},
    "recipe_ingredients": {"id", "recipe_id", "ingredient_id", "raw_name", "grams_raw", "mapping_confidence",
                           "food_ingredient_id"},
    "products": {"id", "brand", "name", "name_norm", "barcode", "serving_desc", "serving_g", "per_serving", "per_100g",
                 "source_id", "source_code", "region_key"},
    "nutrition_resolutions": {"id", "key_hash", "query", "food_id", "product_id", "recipe_id", "provenance",
                              "nutrition", "nutrition_range", "provenance_chain", "sources", "confidence", "status",
                              "upgrade_task_id", "expires_at", "created_at", "updated_at"},
    "food_embeddings": {"entity_type", "entity_id", "model", "dims", "content", "embedding", "created_at"},
    "trusted_domains": {"domain", "category", "region_key", "active"},
    "nutrition_rules": {"key", "version", "value", "active"},
    "meal_templates": {"id", "name", "slots", "cuisine", "slot_of_day", "region_states"},
    # ---------- v3.1: 008_context_personalisation ----------
    "user_locations": {"user_id", "city", "state", "country", "region_key", "lat_round", "lon_round", "source",
                       "updated_at"},
    "preference_stats": {"user_id", "context_key", "subject_type", "subject", "count", "smoothed_score",
                         "evidence_ids", "computed_at"},
    "home_picks_cache": {"user_id", "local_date", "slot", "context_hash", "picks", "computed_at", "expires_at"},
    "eval_runs": {"id", "suite", "model", "prompt_version", "agent_version", "metrics", "passed", "notes", "created_at"},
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
            + ". Apply Supabase migrations 001_core.sql through 008_context_personalisation.sql (in order)."
        )
