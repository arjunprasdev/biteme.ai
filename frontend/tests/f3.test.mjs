import test from "node:test";
import assert from "node:assert/strict";
import { contextParts, currentStep, normalizeRecoList, stepCopy } from "../src/lib/runtime/recoView.ts";

const item = (title, rank, extra = {}) => ({ card: "reco_item", title, tier: "best", rank, is_anchor: false,
  components: [{ name: title, role: "main" }], nutrition: { kcal: 1, provenance: "demo", sources: [], confidence: 1, status: "final" },
  reasons: [], tweaks: [], ...extra });

test("normalizes every accepted shape and keeps server order", () => {
  const items = [item("Anchor", 1, { is_anchor: true }), item("B", 2), item("A", 3)];
  for (const x of [{ card: "reco_list", kind: "home", headline: "h", items }, { card: { items } }, { items }, items]) {
    assert.deepEqual(normalizeRecoList(x).items.map((i) => i.title), ["Anchor", "B", "A"]);
  }
  assert.equal(normalizeRecoList(null), null);
  assert.equal(normalizeRecoList({ foo: 1 }), null);
});

test("drops malformed items instead of repairing them", () => {
  assert.deepEqual(normalizeRecoList([item("ok", 1), { title: "no components" }, 5]).items.map((i) => i.title), ["ok"]);
});

test("context chip only shows present fields", () => {
  assert.deepEqual(contextParts({ slot: "dinner", region_key: "IN-KA-Bengaluru", remaining_kcal: 612.4 }),
    ["Dinner", "IN-KA-Bengaluru", "612 kcal left today"]);
  assert.deepEqual(contextParts({}), []);
  assert.deepEqual(contextParts("x"), []);
});

test("step copy bound to real events only", () => {
  assert.equal(currentStep([]), null);
  assert.equal(currentStep([{ type: "task.started", data: {} }]), null);
  assert.equal(currentStep([{ type: "step.started", data: { name: "rank" } }]), "rank");
  assert.equal(currentStep([{ type: "step.started", data: { name: "rank" } }, { type: "step.finished", data: { name: "rank" } }]), null);
  assert.equal(stepCopy("rank"), "Ranking for your goal");
  assert.equal(stepCopy("read_page_2"), "Reading the menu");
  assert.equal(stepCopy("brand_new_step"), "brand new step");
});
