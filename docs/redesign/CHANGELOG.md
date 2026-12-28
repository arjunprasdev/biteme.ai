# Living Sage redesign

## What changed

The mobile PWA now opens with the Living Bite and a resumable, editable profile journey. Home ranks actual food references for the current meal slot without writing a meal, session or reminder on page load. Eat Out supports camera, gallery, five-page review and reordering, typed menus, dish correction before ranking, comparisons, portion details, matched-recipe ingredients and supported preparation tips. Cook at home uses the existing craving/pantry service.

An explicit choice is saved to the reminder payload. It remains visible from Home before it is due. Only confirmation records intake; a partial serving scales nutrients, another dish can be entered, and a skipped meal can be dismissed. Confirming a reminder locks it and writes its log in one transaction. In-app and push links to daily nutrition remain valid.

Voice keeps the existing Sarvam upload/transcribe/respond route, editable transcript and quantity cards, real playback, microphone level, retry and typed recovery. Habit Garden shows the amount of evidence, links patterns to confirmed meals, and persists corrections separately from recomputed statistics. Rejected patterns no longer supply ranking nudges. Me supports preferences, goals, manual nutrition targets, quiet hours and device notifications.

The [design system](../design-system.md) replaces the clay/WebGL presentation. Static brand assets, local fonts, tier cards and responsive decorative art replace emoji navigation and unverified dish imagery. Most feature routes load on demand. Production does not automatically fall back to fixture data.

## Backend and deployment

See the [integration plan](INTEGRATION_PLAN.md) for the route map and screen matrix. All existing route paths remain. Additions cover read-only Home preview, Home intent, reminder selection, pre-ranking menu review, verified-menu ranking, matched recipe lookup, target adjustments and habit feedback. Source, confidence, serving and tier semantics remain those of the existing engine.

Apply [migration 005](../../supabase/migrations/005_habit_feedback.sql) after 001–004, **before deploying the new backend**. It adds feedback JSON, optional personal preferences, routine and consent to existing tables without dropping or rewriting meal history. No production migration or deployment was performed. Old profiles retain default slot boundaries until they supply meal times. Legacy insight rows acquire evidence IDs when rebuilt. A no-op migration rerun and defaults on an old row were verified using temporary PostgreSQL tables.

## Deferred and limits

- No restaurant search/booking, delivery, payments, new nutrition database, live speech streaming, or generic chatbot. Native camera framing uses a guidance step and the platform camera rather than a custom live camera overlay.
- Ingredient lists describe a **matched recipe**, not a verified restaurant preparation. Kitchen suggests adjustments; it does not claim to recalculate an unverified recipe after ingredient substitution.
- Privacy supports viewing preferences/history and removing individual meals. Full account deletion, storage purge and account-wide export need a separate backend lifecycle; they are not simulated.
- The kitchen and restaurant have finished decorative WebP renders. Supporting garden, empty/error, processing and lounge slots use vector artwork or the SVG companion, not final raster scenes.
- No claim of full WCAG certification, hardware camera validation or tested push delivery on every device. A live credentialed INDB lookup and Sarvam smoke check is not a live deployed end-to-end test. See [verification](VERIFICATION.md).
