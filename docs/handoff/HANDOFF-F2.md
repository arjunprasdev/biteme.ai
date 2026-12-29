# HANDOFF-F2
## Summary (≤10 lines)
Nutrition provenance UI and upgrade-in-place, delivered with F1 as one corrected overlay. Supersedes the earlier F2 drop.
Fixes in this revision: `MealComboCard` no longer receives a string-literal `source_chip` type; the sources sheet uses a native `<dialog>` instead of importing `Sheet` from `components/ui` (export unverified); framer-motion animation replaced by CSS (keyed pulse + shimmer, reduced-motion aware); `applyUpgrades` keeps the last valid upgrade.
Components are ready for F3 screens; no existing screen is rewired yet.

## Files added / changed (path — purpose)
- frontend/src/lib/runtime/nutritionView.ts — provenance labels, metric formatting, safe links, chip label rule, upgrade reducer.
- frontend/src/components/NutritionProvenance.tsx — `SourceChip`, `NutritionPanel`.
- frontend/src/components/MealComboCard.tsx — server combo card with reference ingredients.
- frontend/src/components/ResearchNutrition.tsx — observes the B6 research task.
- frontend/src/components/nutrition-provenance.css — fixed-size metric grid, shimmer, pulse, dialog.
- frontend/tests/f2.test.mjs — reducer/format/label tests.
- docs/handoff/HANDOFF-F2.md — this file. Contract text in docs/contracts/F1-F2.md (§15).

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §15: `NutritionPanel({nutrition, events?, chip?, refining?})`, `SourceChip({nutrition, chip?})`, `applyUpgrades(initial, events)`, `metricText(n, key)`, `sourceLabel(n, chip?)`, `ResearchNutrition({nutrition, chip?, upgrade?})`, `MealComboCard({item, events?, references?, refining?, onChoose?, choosing?})`. Event consumed: `value.upgraded {resolution_id, nutrition}`. No routes added.

## DB changes (migrations applied, new columns used)
None.

## Env vars added
None.

## Decisions made + reason
Server numbers, order, tiers, anchors and sources are authoritative; null is never shown as 0; ranges only from the server; place wording only from the backend chip while it matches the shown value; whole-object replacement so numbers and sources never mix; no client recomputation of combo totals.

## Deviations from ARCHITECTURE-v3.1 (and why)
- Pulse + fade instead of numeric count-up (simpler, no layout shift risk; browser-verified stability still pending).
- Reference ingredients are passed in by the caller; F3 chooses the source (legacy `/foods/{id}/reference` or v3 explain_dish).
- Licence status of INDB/USDA sources is not shown (still `pending` per HANDOFF-B2); attribution text from the server is shown.

## Tests: what ran, results (honest); what could not run
`node --test tests/f2.test.mjs` (5 tests, part of the 10 passing with F1). Strict type-check with shims (see HANDOFF-F1). Fixtures are synthetic. Not run: React rendering, dialog behaviour, animations, screen readers, real B6 upgrades.

## Open issues / TODO for later phases
F3: mount `MealComboCard`/`ResearchNutrition` on Home/Cook/Eat Out and fetch reference ingredients; verify keyboard/focus return of the dialog, 320 px grid and reduced motion; confirm the B6 `upgrade` payload shape on a live run.

## How to run / verify this phase
Same steps as HANDOFF-F1. Then render `NutritionPanel` with a provisional value (range + shimmer), feed a matching `value.upgraded` (one pulse, chip and sources switch), a different `resolution_id` (no change) and a final value (never downgraded).
