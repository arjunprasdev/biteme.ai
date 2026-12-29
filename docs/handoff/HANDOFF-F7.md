# HANDOFF — F7 (final UX/a11y pass, bundle split, PWA checks, push deep links, brand consistency)

Prerequisite: F1–F6 applied (`docs/handoff/HANDOFF-F6.md`, `<AssistantPanel />` and the `/you` route in App.tsx).

## Apply
```bash
unzip -o BiteMe-F7.zip -d <repo-root>
python scripts/apply_f7.py --check   # lists what will change; stops (writes nothing) if an anchor is missing
python scripts/apply_f7.py
cd frontend && npm run typecheck && npm run test:f7 && npm run build && npm run release:check
```

## What changed
**New**
- `public/sw-deeplink.js` — notification → URL rules (same-origin app routes only; reminder → `/today?log=<id>`).
- `src/lib/pwa/earlyDeepLink.ts` — applies an `open-url` message to history while the tab is still on the splash.
- `src/lib/a11y/announce.ts` (pure + polite region), `focusTrap.ts` (pure), `contrast.ts` (WCAG maths), `hooks.ts`
  (`useTurnAnnouncer`, `useFocusTrap`).
- `src/lib/voice/openLounge.ts` — `openVoiceLounge()` / `biteme:voice-open`.
- `src/features/v3/LoungeView.tsx` (lounge UI, lazy) and `AssistantView.tsx` (chat panel, lazy).
- `src/styles/f7.css` — `.f7-sr`, one focus ring for v3 surfaces, app-wide reduced-motion guard.
- `scripts/f7_release_check.mjs` (frontend) — initial-load sizes + manifest/icon/sw/meta checks after a build.
- `tests/f7.test.mjs` — 15 tests.

**Replaced (overlay files)**
- `public/sw.js` — full replacement of the v1 worker (same caching/push structure; see CONTRACTS §20.2).
- `features/v3/VoiceLounge.tsx` (host only), `AssistantPanel.tsx` (launcher only), `V3Route.tsx` (lazy surfaces).
- `components/{voice,personal,menu,reco}/*.css` — tokens only, no literal colours; menu.css no longer styles every
  `button:focus-visible` in the app (it was an unscoped global rule).
- F6 personal components + `lib/personal/*` + `PersonalV3.tsx` — "BiteMe" → "BiteMe.ai" in visible strings only.

**Edited by apply_f7.py** — App.tsx (lazy `/you`, one voice entry), main.tsx (f7.css + earlyDeepLink),
vite.config.ts (vendor chunks, 500 KB warning), index.html (description, mobile-web-app-capable), manifest (`id`,
`lang`), package.json (`test:f7`, `release:check`), deletes `components/voice/BlobMascot.tsx` if unused, CONTRACTS §20.

## Decisions + reasons
1. **Deep-link target = the follow-up log sheet.** v1 TodayPage opens `FollowupSheet` from `?log=<id>` and the v1
   worker already offered a "Log meal" action for `reminder_id` pushes, so the worker now always builds
   `/today?log=<id>` for reminders (also with the flag on: V3Route renders TodayV3 above the classic Today, which
   still owns the sheet). The manual `LogSheet` has no URL parameter and is not a push target.
2. **Push URLs are allow-listed.** The v1 worker opened `data.url` unchecked; a payload can now only open a
   same-origin app route.
3. **Streamed replies are announced once.** Logs are `aria-live="off"`; a single polite region reads a reply when the
   turn finishes. Spoken lounge replies are not re-read (the user heard them); errors keep `role="alert"`.
4. **One voice entry point, one mascot.** F5 added a second floating voice button next to the nav mic and its own
   blob mascot. With the flag on the nav mic opens the lounge, and the lounge uses the brand `Mascot`
   (driven by the same real mic/TTS levels). If you prefer the F5 blob, restore `BlobMascot.tsx` from the F5 zip and
   swap the two `<Mascot …/>` lines in LoungeView — nothing else depends on it.
5. **Living Sage tokens everywhere.** F4–F6 CSS had drifted to a brown/peach palette; all v3 CSS now reads
   `tokens.css` (forest/sage/ivory + the aurora tokens already defined for voice).
6. **Focus ring = `--forest`.** `--apricot-deep` measures 2.6:1 on ivory, below the 3:1 needed for a focus indicator.
7. **Reduced motion is global.** framer-motion already follows `MotionConfig reducedMotion="user"`; `f7.css` adds the
   CSS side (shimmer, aurora, pulses) for v1 and v3 alike.
8. **Lighthouse "PWA pass" replaced by checks.** Lighthouse removed its PWA category in v12 (2024); installability is
   now checked in DevTools → Application. `release:check` asserts the manifest/icon/sw/meta basics in `dist/`.

## Verified here (and not)
- `node --test tests/f7.test.mjs` → 15/15 pass; F3–F6 suites → 34/34 pass after the overlay (Node 24).
- Strict `tsc` (noUnusedLocals/Parameters) over the F3–F7 sources with local React/runtime shims → 0 errors.
- The service worker was executed in a Node `vm` sandbox with fake `clients`/`registration`: push → notification data,
  tap → new window, tap with an open tab → focus + `open-url`, cross-origin tab ignored.
- `apply_f7.py` on a fixture built from the v1 App.tsx/main.tsx/vite.config/index.html/manifest/package.json with
  F3–F6 applied: `--check`, apply, re-run = "nothing (already applied)". `manualChunks` exercised with POSIX/Windows ids.
- `release:check` run against a synthetic `dist/` (pass, and budget failure path).
- **Not done:** no real `npm run build`, no bundle numbers, no Lighthouse, no browser/screen-reader/keyboard run,
  no real push. Your checkout and the backend push sender were not available.

## Manual QA (please run)
1. `npm run build && npm run release:check` — note initial JS gzip; optionally re-run with `--max-initial-js-gz-kb=<n>`.
2. `npm run preview`, then Lighthouse (mobile): `npx lighthouse http://localhost:4173 --only-categories=performance,accessibility,best-practices,seo --form-factor=mobile --view`.
3. DevTools → Application → Manifest (no installability errors) and Service workers (`biteme-living-sage-v2` active).
4. Push: DevTools → Application → Service workers → Push with `{"title":"Lunch?","body":"Log it","reminder_id":"<real id>"}`;
   tap → Today with the follow-up sheet open; with the app closed → new window at `/today?log=<id>`.
5. Keyboard only: nav mic → lounge (focus inside, Tab wraps, Esc minimises, focus returns); Ask → message box focused,
   Esc closes, focus back on Ask.
6. Screen reader (TalkBack/VoiceOver): send a typed message — the reply is read once, not word by word.
7. OS "reduce motion" on: no aurora drift, no shimmer pulse, page transitions without slide.

## Open issues
- Backend push payload not inspected; the worker reads `title, body, tag, url, reminder_id` as v1 did.
- "Later" only closes the notification (no snooze endpoint known).
- The lounge ignores the `useVoice().open(ctx)` context string (F5 had no context field).
- Contrast test covers F3–F6 CSS against `tokens.css`; v1 `global.css` combinations were not re-audited.
- Still on the first paint: framer-motion (MotionConfig in main.tsx), HomePage, Envelope, nine Noto font stylesheets
  (unicode-range limits actual font downloads). Not changed in F7.
