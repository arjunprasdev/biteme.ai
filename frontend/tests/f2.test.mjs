// node --test tests/f2.test.mjs — synthetic fixtures only (not real dish nutrition).
import test from "node:test";
import assert from "node:assert/strict";
import { applyUpgrades, metricText, PROVENANCE_LABELS, safeSourceUrl, sourceLabel } from "../src/lib/runtime/nutritionView.ts";

const provisional = { kcal: 300, protein_g: null, range: { kcal: [250, 350] }, provenance: "estimate", confidence: 0.4,
  status: "provisional", sources: [], resolution_id: 12 };
const final = { kcal: 325, protein_g: 9, provenance: "derived", confidence: 0.8, status: "final",
  sources: [{ title: "Fixture source" }], resolution_id: 12 };
const up = (nutrition, resolution_id = 12) => ({ type: "value.upgraded", data: { resolution_id, nutrition } });

test("provisional range; null is unknown, zero is zero", () => {
  assert.equal(metricText(provisional, "kcal"), "250–350");
  assert.equal(metricText(provisional, "protein_g"), "Not available");
  assert.equal(metricText({ ...final, protein_g: 0 }, "protein_g"), "0");
  assert.equal(metricText({ ...provisional, range: null }, "kcal"), "≈ 300");
});

test("upgrade applies only for the same resolution and replaces the whole object", () => {
  assert.equal(applyUpgrades(provisional, [up(final, 99)]), provisional);
  assert.equal(applyUpgrades(provisional, [up(final)]), final);
});

test("final values are never downgraded; invalid payloads ignored", () => {
  assert.equal(applyUpgrades(final, [up(provisional)]), final);
  assert.equal(applyUpgrades(provisional, [up({ ...final, sources: [] })]), provisional);
  assert.equal(applyUpgrades(provisional, [up({ ...final, protein_g: -1 })]), provisional);
  assert.equal(applyUpgrades(provisional, [up({ ...final, confidence: 2 })]), provisional);
  assert.equal(applyUpgrades(provisional, [up({ ...final, provenance: "made_up" })]), provisional);
  assert.equal(applyUpgrades({ ...provisional, resolution_id: null }, [up(final)]).status, "provisional");
});

test("chip label only while it matches the shown value", () => {
  const chip = { card: "source_chip", provenance: "derived", label: "Recipe-derived · Based on Bengaluru sources", sources: final.sources };
  assert.equal(sourceLabel(final, chip), chip.label);
  assert.equal(sourceLabel({ ...final, provenance: "indb" }, chip), "INDB reference");
  assert.equal(sourceLabel(final, { ...chip, sources: [{ title: "Other" }] }), "Recipe-derived");
});

test("safe links and full provenance vocabulary", () => {
  assert.equal(safeSourceUrl("javascript:alert(1)"), null);
  assert.equal(safeSourceUrl("https://user:pw@example.com"), null);
  assert.equal(safeSourceUrl("https://example.com/a"), "https://example.com/a");
  assert.deepEqual(Object.keys(PROVENANCE_LABELS).sort(),
    ["declared", "demo", "derived", "estimate", "indb", "usda", "user", "web_published"]);
});
