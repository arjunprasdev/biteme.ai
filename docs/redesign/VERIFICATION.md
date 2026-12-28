# Verification: Living Sage

All checks below ran against this worktree. Production was not deployed, and no public database schema was changed.

|Location|Command|Result|
|---|---|---|
|backend|python -m pytest -q|36 passed, 2 dependency deprecation warnings, with MIGRATION_TEST_DATABASE_URL set. Without it the PostgreSQL migration test skips.|
|backend|python -m ruff check app tests|Passed.|
|backend|python -m mypy --ignore-missing-imports app|Passed, 62 source files; mypy notes that untyped scheduler method bodies are not checked.|
|backend|python -m compileall -q app scripts|Passed. There is no separate compiled backend release target.|
|frontend|npm run lint|Passed.|
|frontend|npm run typecheck|Passed.|
|frontend|npm run test:unit|4 passed: dish initials, proportional token ring, five provenance labels plus unknown fallback, and all three recommendation card tiers.|
|frontend|npm run build|Passed. Initial JS 722.81 kB / **220.13 kB gzip**; CSS 36.52 kB / 10.73 kB gzip. Cook, scanner, voice, profile, habits and daily nutrition are separate lazy chunks.|
|frontend|npm run test:mobile|1 multipart journey passed, 390×844 in Microsoft Edge via Playwright. TEST_PYTHON pointed to the existing backend interpreter; PW_CHANNEL was msedge.|
|worktree|git diff --check|Passed.|

## What the mobile journey verified

The browser used the real React screens, HTTP client, FastAPI routes, ranking, matching, logging and habit services. Repositories, Supabase sign-in and speech/menu providers were test fixtures; no production account or external provider was mutated by browser tests.

- First visit → welcome → partial profile survives refresh → summary, consent → Home with a real service-ranked pick.
- Camera guidance and gallery review; two image inputs can be reordered and removed. Offline menu submission preserves typed input. Reconnect → review extracted names → Best/Better/Good → compare two options → details.
- Choosing a recommendation leaves the meal list empty. Home shows pending confirmation. Confirming 0.5 serving writes one half-serving log. Separate backend coverage checks repeat confirmation returns 409.
- Kitchen pantry selection returns meal suggestions. Voice permission denial is recoverable. A simulated microphone sends recorded audio to the FastAPI route with a fixture transcript; the editable meal card requires confirmation before logging.
- Habit feedback persists after refresh. Backend tests additionally check rejection survives a rebuild and removes the nudge from subsequent context.
- Profile, daily nutrition and other principal surfaces were captured in [15 mobile screenshots](screenshots/).

## Database and live services

The upgrade test creates temporary tables, inserts a pre-upgrade row, redirects the migration's two table names to pg_temp, runs its SQL twice and verifies defaults and retained data before rolling back. The numbered SQL workflow has no downgrade runner. This is not a claim that migration 005 has been applied in a hosted environment.

The existing smoke script's main(None, None) ran with the local configuration. The first Windows invocation did not complete cleanly (database poll/console encoding); the repeat used UTF-8 output and asyncio.WindowsSelectorEventLoopPolicy. **Passed:** live DB foods count and trigram search, Sarvam chat, English→Tamil translation, Hindi TTS, and STT on the returned audio. This was a read-only database smoke, not a live user-journey test.

## Not verified

Physical phone camera permissions/framing, OS push delivery, live Document AI on a photographed restaurant menu, every supported language/voice combination, full assistive-technology conformance, and production deployment were not tested. For supported versus deferred product states, see the [changelog](CHANGELOG.md).
