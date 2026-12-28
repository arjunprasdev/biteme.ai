import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let vite, Food, RecoCard;
before(async () => {
  vite = await createServer({
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true },
    appType: "custom",
  });
  Food = await vite.ssrLoadModule("/src/design-system/Food.tsx");
  ({ RecoCard } = await vite.ssrLoadModule("/src/components/Envelope.tsx"));
});
after(async () => {
  await vite?.close();
});
const render = (component, props) => renderToStaticMarkup(createElement(component, props));
test("token falls back to the dish initials without inventing nutrients", () => {
  const markup = render(Food.DishToken, { dish: { name: "Dal Tadka" } });
  assert.match(markup, /DT<\/text>/);
  assert.match(markup, /aria-label="Dal Tadka"/);
  assert.doesNotMatch(markup, /stroke-dasharray|NaN|<image/);
});
test("macro ring uses only available gram proportions", () => {
  const markup = render(Food.DishToken, { dish: { name: "Dal", nutrition: { protein_g: 10, carbs_g: 30 } } });
  assert.match(markup, /stroke-dasharray="25 75"/);
  assert.match(markup, /stroke-dasharray="75 25"/);
});
test("source mapping preserves every backend category and handles older unknowns", () => {
  for (const [source, label] of Object.entries({
    declared: "Restaurant-declared",
    indb: "INDB reference",
    demo: "Demo value",
    estimate: "AI estimate",
    user: "You entered",
    unknown: "Source unavailable",
  })) {
    assert.ok(render(Food.SourceBadge, { source }).includes(label));
  }
});
test("all recommendation tiers preserve the reason, provenance and details entry point", () => {
  for (const tier of ["best", "better", "good"]) {
    const markup = render(RecoCard, {
      item: {
        tier,
        name: "Dal",
        provenance: "estimate",
        reasons: ["Fits your goal"],
        nutrition: { kcal: 150, protein_g: 10 },
      },
      onOpen() {},
    });
    for (const text of [tier, "AI estimate", "Fits your goal", "Dish details"])
      assert.ok(markup.includes(text));
    assert.doesNotMatch(markup, /<img|Log meal/);
  }
});
