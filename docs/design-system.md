# Living Sage

BiteMe.ai starts with a food decision. Give one next pick visual priority, explain why, and keep totals secondary. A selection is not a meal log.

## Foundations

[Tokens](../frontend/src/design-system/tokens.css) define forest (#244735), deep forest (#17301F), sage (#B8D5AF), soft sage (#E3EEDD), ivory (#F8F7F0), pearl (#FFFFFF), apricot (#F1B489) and deep apricot (#D9874F). Use forest or deep forest for text on pale accents. Dark amber is for estimates; deep red is for errors. The light mint–lavender Aurora belongs to Voice. Depth ranges from a fine border and top highlight to a soft ambient shadow and a floating shadow on navigation/sheets. Use 4px spacing increments; preferred corner radii are 12, 20, 28px and pill.

Headings use self-hosted Plus Jakarta Sans. Inter supports body/UI. [Font faces](../frontend/src/design-system/fonts.css) use unicode-range to fetch the Noto Sans subset for the script present. English is the interface language; names, transcripts and translations retain their original script. [English copy](../frontend/src/i18n/en.ts) supplies shared screen labels.

## Components and imagery

- [Food primitives](../frontend/src/design-system/Food.tsx): a Dish Token uses the initial(s) of the actual dish and proportional rings for available macro **grams**, not calories or a health score. Missing macros leave a neutral ring. Screen readers receive the dish name.
- SourceBadge preserves restaurant-declared, INDB, demo, AI estimate and user-entered provenance. No label upgrades a low-confidence estimate to a reference.
- [Recommendations](../frontend/src/components/Envelope.tsx) reuse the same server envelope for restaurant, kitchen, home options and voice. Show relative tiers only when the server returns them. Keep exclusions separate and explain why.
- Shared buttons, choice chips, bottom sheets, steppers, skeletons, nutrition bars and the SVG companion keep interaction consistent. Sheets support Escape, focus containment and return focus. Use live regions for ongoing operations.
- **Never illustrate a specific dish with an unverified food image.** Even an INDB match is not a photograph of the restaurant’s dish. Decorative architecture and garden art has empty alt text. User menu photographs appear only for checking pages. See the [art inventory](../frontend/public/illustrations/README.md).
- Motion is short and local: press feedback, route fades, a shared token between the card and detail sheet, plus listening/speaking responses driven by real audio level. Respect reduced motion; no canvas/WebGL scene is required.
