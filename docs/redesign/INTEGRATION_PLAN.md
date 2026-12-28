# Living Sage integration

Baseline d73b34b. The architecture's running v2 section supersedes its proposed routes. React 19, Router, TanStack Query, Vite/TypeScript, CSS, Framer Motion PWA. FastAPI → async psycopg repositories → Supabase Postgres (numbered SQL migrations, no ORM). Anonymous Supabase auth and bearer JWT. Sarvam REST powers Document AI, menu structuring, estimation, STT, translation and Bulbul. INDB importer loads recipes, aliases, ingredients and per-serving nutrients. Menu worker extracts text, matches names, estimates unmatched dishes, filters/ranks and persists an envelope. Client polls. Pytest uses fake repositories; frontend has a production build/type check.

## Actual API inventory
User JWT, /api prefix unless noted. Response errors have error.code/message.

|Method/path|Request → response|
|---|---|
|GET /me; PUT /me/profile|none / ProfileIn demographic, goal, language, allergy, quiet-hour fields → user_id,profile,goal,push_public_key|
|POST /menu-scans|multipart files/menu_text, restaurant_name, slot → scan_id,status|
|GET /menu-scans/{id}|scan → status,error,envelope|
|POST /home-recommendations; GET /recommendations/{id}|HomeRequest text/dishes/ingredients/quick/slot or saved session → Envelope|
|GET /intake/today|none → targets,consumed,remaining,current_slot,meals_by_slot,habit,pending_followups|
|POST /intake/parse|text → editable items,slot|
|POST /meals; DELETE /meals/{id}; GET /meals|MealLogIn → meal_id,today; id → ok; days 1–28 → confirmed meals with items|
|GET /habits; POST /habits/rebuild|none → stats,insights|
|GET /reminders/{id}|id → choices,answerable,status|
|POST /reminders/{id}/answer; POST /reminders/{id}/dismiss|slot,location,items → meal_id,today; skipped_meal → ok|
|POST /reminders/test/followup|dev only → reminder_id,due_in_sec|
|POST /voice/turn; POST /voice/text|multipart audio/language/want_audio or text → transcript,reply_text,card,audio_b64|
|GET /push/public-key; POST /push/subscribe; POST /push/unsubscribe; POST /push/test|public → key; endpoint+keys / endpoint → ok; none → sent,errors|
|POST /internal/dispatch|cron secret not JWT → dispatch result|

## Screen to endpoint matrix (baseline)
|States|Data and contract|Coverage|
|---|---|---|
|1–6 introduction, goal, diet, restrictions|me/profile display_name, demographics, goal_type,diet_pref,allergies|Supported except avoided foods/cuisines|
|7 routine|time-derived slot, no editable routine|Unsupported|
|8–9 language, summary|preferred_language, profile/goal|Supported|
|10–14 home|home-recommendations tiers/reasons; today.current_slot, consumed, habit|Supported; don't repeatedly POST on mount|
|15–19 capture and processing|menu-scans multipart, real polled status, 5 images or text|Supported|
|20 verify|scan stores raw text internally; no pre-ranking review|Additive|
|21–24 tiers, comparison, detail, order|Envelope.tiers,excluded,serving_desc,nutrition,reasons,tweaks|Supported except full ingredients|
|25–26 intention and confirmation|reminder/session ≠ meal; existing UI immediately writes intake|Fix, persist intent separately|
|27–33 kitchen|home-recommendations ingredients/text/quick → Envelope; confirm via meal/follow-up|Partial; no recipe editor|
|34–42 voice|voice/turn and text: transcript,actionable cards,TTS|Supported, no streaming partials|
|43–49 history and habits|meals?days, today and habits.stats/insights/evidence|Supported; no correction storage|
|50–52 feedback|reminders/answer,dismiss; habit correction needs additive storage|Partial|
|53–59 settings|me/profile, push, computed targets and quiet hours|Partial; manual targets unavailable|
|60 provenance|item provenance,confidence,food_id|Supported|
|61 privacy|read profile, delete individual meals; no account export/delete contract|Partial|
|62 recovery|API errors, scan status, retained drafts|Client work|

## Conflicts and decisions
Use server tiers as returned. Preserve restaurant-declared, demo and user provenance alongside INDB and AI; never relabel. No external nutrition sources or dish photography. Keep upload→response voice, not simulated live transcripts. Keep existing reminders and notification URLs. Only confirmed consumption belongs in intake. Store feedback independently of regenerated habits. No restaurant search, made-up ingredients, medical score or production fixtures. Preserve existing migrations and public APIs.

Additional public route: GET /health → ok, version. The internal dispatcher does not have the /api prefix. New API: GET /api/home-preview → read-only Envelope; POST /api/home-choice {food_id} → ok; PUT /api/reminders/{rid}/choice {item_id} → ok. POST /api/menu-review accepts files/menu_text → editable MenuReview.items; POST /api/verified-menu accepts items + restaurant_name → Envelope. PUT /api/habits/{insight_id}/feedback {accurate} → ok. Recommendation tiers are groups of three from the server's sorted eligible candidates; tiers without enough dishes are absent from the UI.

## Implementation updates

- States 5–9 now store explicit cuisine and avoided-food lists, optional meal times, and consent. Declared times adjust the meal slot; avoided dish names are excluded server-side. Blank timings use the original defaults. Cuisine preferences inform Sarvam’s cooking suggestions, not verified dish origin.
- State 23 optionally loads GET /api/foods/{food_id}/reference → matched recipe name, serving grams and ingredient rows. Not a guarantee about a restaurant preparation.
- State 55 uses PUT /api/me/targets with energy, protein, carbs, fat and fibre; returns the updated Targets record. The active goal retains the existing nutritional safety floor. State 57 uses the existing subscribe/unsubscribe endpoints.
- Habit evidence includes meal_ids when recomputed; feedback is independent of the derived insight set. Pending selection is stored on the existing reminder, never as a meal. New profile/feedback fields are additive in migration 005.

## Final router inventory (generated from FastAPI OpenAPI)

Unannotated responses in the legacy routers are described above. Body model names refer to the running API’s /docs schema. Every /api route uses a user JWT except the public push key.

|Method and path|Input fields|Success response|
|---|---|---|
|GET /health|—|200 —|
|GET /api/me|—|200 —|
|PUT /api/me/profile|display_name, sex, birth_year, height_cm, weight_kg, activity_level, diet_pref, allergies, history_consent, avoided_foods, cuisines, meal_times, conditions, region_state, preferred_language, timezone, quiet_start, quiet_end, goal_type, complete_onboarding|200 —|
|PUT /api/me/targets|kcal, protein_g, carbs_g, fat_g, fibre_g|200 Targets|
|POST /api/menu-scans|files, menu_text, restaurant_name, slot|202 —|
|GET /api/menu-scans/{scan_id}|scan_id|200 —|
|POST /api/menu-review|files, menu_text|200 MenuReview|
|POST /api/verified-menu|items, restaurant_name|200 Envelope|
|POST /api/home-recommendations|text, dishes, ingredients, slot, quick|200 —|
|GET /api/recommendations/{session_id}|session_id|200 —|
|GET /api/home-preview|—|200 Envelope|
|POST /api/home-choice|food_id|200 Saved|
|GET /api/foods/{food_id}/reference|food_id|200 RecipeReference|
|GET /api/intake/today|—|200 —|
|POST /api/intake/parse|text|200 —|
|POST /api/meals|slot, eaten_at, location, source, reco_session_id, reminder_id, note, items|201 —|
|GET /api/meals|days|200 —|
|DELETE /api/meals/{meal_id}|meal_id|200 —|
|PUT /api/reminders/{rid}/choice|rid, item_id|200 Saved|
|GET /api/reminders/{rid}|rid|200 —|
|POST /api/reminders/{rid}/answer|rid, slot, location, items|200 —|
|POST /api/reminders/{rid}/dismiss|rid, skipped_meal|200 —|
|POST /api/reminders/test/followup|—|200 —|
|GET /api/habits|—|200 —|
|POST /api/habits/rebuild|—|200 —|
|PUT /api/habits/{insight_id}/feedback|insight_id, accurate|200 FeedbackSaved|
|POST /api/voice/turn|audio, language, want_audio|200 —|
|POST /api/voice/text|text|200 —|
|GET /api/push/public-key|—|200 —|
|POST /api/push/subscribe|user-agent, endpoint, keys|200 —|
|POST /api/push/unsubscribe|endpoint|200 —|
|POST /api/push/test|—|200 —|
|POST /internal/dispatch|x-cron-secret|200 —|
