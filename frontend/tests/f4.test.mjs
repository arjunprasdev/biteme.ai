import test from "node:test";
import assert from "node:assert/strict";
import {
  applyRetries, editableFields, editItem, latestReviewCard, menuStepCopy, mergePageItems, pageOfStep, pageTiles,
  reviewPhase, verifiableItems,
} from "../src/lib/runtime/menuView.ts";

const ev = (type, data = {}) => ({ type, data });
const card = (pages, items = [], extra = {}) => ({ card: "menu_items_review", scan_id: "s", pages, items, ...extra });
const it = (page_no, name, extra = {}) => ({ page_no, name, menu_item_id: `${page_no}-${name}`, low_confidence_fields: [], ...extra });

test("a failed page shows failed while the others continue (B5 card sequence)", () => {
  const events = [
    ev("step.started", { name: "prepare_pages" }),
    ev("step.started", { name: "extract_page_1" }),
    ev("card", { card: card([{ page_no: 1, status: "done" }, { page_no: 2, status: "pending" }, { page_no: 3, status: "pending" }], [it(1, "Idli")]), provisional: true }),
    ev("step.started", { name: "extract_page_2" }),
    ev("step.failed", { name: "extract_page_2", error: { code: "x", message: "blurry", retryable: false } }),
    ev("step.started", { name: "extract_page_3" }),
  ];
  const t = pageTiles(3, events, latestReviewCard(events));
  assert.deepEqual(t.map((x) => x.state), ["done", "failed", "reading"]);
  assert.equal(t[1].error, "blurry");
  assert.equal(reviewPhase(events), "reading");
});

test("card page status is authoritative; local retry overrides it; no signal stays waiting", () => {
  const c = card([{ page_no: 1, status: "done" }, { page_no: 2, status: "failed", error: "timeout" }, { page_no: 3, status: "not_menu" }]);
  assert.deepEqual(pageTiles(4, [], c).map((x) => x.state), ["done", "failed", "not_menu", "waiting"]);
  const t = pageTiles(4, [], c, { 2: { state: "reading" } });
  assert.equal(t[1].state, "reading");
  assert.equal(t[1].error, null);
  assert.deepEqual(pageTiles(2, [], null).map((x) => x.state), ["waiting", "waiting"]);
});

test("latest review card wins, including draft-saved waiting_user", () => {
  const events = [
    ev("card", { card: card([{ page_no: 1, status: "done" }], [it(1, "A")]) }),
    ev("waiting_user", { reason: "review_menu_items", card: card([{ page_no: 1, status: "done" }], [it(1, "A")]) }),
    ev("waiting_user", { reason: "review_menu_items", draft_saved: true, card: card([{ page_no: 1, status: "done" }], [it(1, "A edited")]) }),
  ];
  assert.equal(latestReviewCard(events).items[0].name, "A edited");
  assert.equal(reviewPhase(events), "waiting");
  assert.equal(latestReviewCard([ev("card", { card: { card: "reco_list", items: [] } })]), null);
});

test("phase after verify: resumed → finished / failed", () => {
  const w = [ev("step.started", { name: "review" }), ev("waiting_user", { reason: "review_menu_items" })];
  assert.equal(reviewPhase([...w, ev("step.finished", { name: "review" }), ev("step.started", { name: "match" })]), "resumed");
  assert.equal(reviewPhase([...w, ev("step.started", { name: "rank" }), ev("task.finished", { status: "partially_succeeded" })]), "finished");
  assert.equal(reviewPhase([...w, ev("task.failed", { error: { code: "cancelled" } })]), "failed");
  assert.equal(reviewPhase([]), "reading");
});

test("retry merge replaces only that page, renumbers, marks new rows, keeps page order", () => {
  const items = [it(1, "A"), it(2, "old"), it(3, "C")];
  const merged = mergePageItems(items, 2, [it(1, "B1"), it(1, "B2")]);
  assert.deepEqual(merged.map((i) => `${i.page_no}:${i.name}`), ["1:A", "2:B1", "2:B2", "3:C"]);
  assert.ok(merged.filter((i) => i.page_no === 2).every((i) => i.menu_item_id === null));
  assert.deepEqual(mergePageItems([it(1, "A")], 3, [it(1, "Z")]).map((i) => i.page_no), [1, 3]);
  assert.deepEqual(applyRetries([it(1, "A"), it(2, "x")], { 2: [it(1, "y")] }).map((i) => i.name), ["A", "y"]);
});

test("one-tap edit clears the flag; numbers are validated; unknown keys round-trip", () => {
  const item = it(1, "Paneer tikka", { price: 260, declared_kcal: null, low_confidence_fields: ["price", "declared_kcal"], source_location: { x: 1 } });
  const a = editItem(item, "price", "280");
  assert.equal(a.price, 280);
  assert.deepEqual(a.low_confidence_fields, ["declared_kcal"]);
  assert.deepEqual(a.source_location, { x: 1 });
  assert.equal(editItem(item, "declared_kcal", "-5").declared_kcal, null);
  assert.equal(editItem(item, "declared_kcal", "abc").declared_kcal, null);
  assert.equal(editItem(item, "declared_kcal", "").declared_kcal, null);
  assert.equal(editItem(item, "section", "  ").section, null);
  assert.equal(item.price, 260, "input not mutated");
});

test("editable fields: present keys + flagged fields; never invents absent fields", () => {
  assert.deepEqual(editableFields(it(1, "X")), ["name"]);
  assert.deepEqual(editableFields(it(1, "X", { price: 10, veg_flag: "veg" })), ["name", "price", "veg_flag"]);
  assert.deepEqual(editableFields(it(1, "X", { low_confidence_fields: ["declared_kcal", "portion"] })), ["name", "declared_kcal", "portion"]);
});

test("verify payload drops unnamed items and caps at 150", () => {
  assert.deepEqual(verifiableItems([it(1, "A"), it(1, "  ")]).map((i) => i.name), ["A"]);
  assert.equal(verifiableItems(Array.from({ length: 200 }, (_, i) => it(1, `d${i}`))).length, 150);
});

test("step copy from real names only", () => {
  assert.equal(pageOfStep("extract_page_12"), 12);
  assert.equal(pageOfStep("rank"), null);
  assert.equal(menuStepCopy("extract_page_2"), "Reading page 2");
  assert.equal(menuStepCopy("match"), "Finding nutrition sources");
  assert.equal(menuStepCopy("brand_new"), "brand new");
});
