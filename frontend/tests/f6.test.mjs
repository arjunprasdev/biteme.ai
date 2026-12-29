import test from "node:test";
import assert from "node:assert/strict";
import {
  errorText, evidenceLine, factLabel, groupFacts, normalizeFacts, undoFrom, validateFactText, withStatus,
} from "../src/lib/personal/memoryView.ts";
import { consentFrom, locationBody, normalizeLocation, placeLine, roundCoord, sourceLabel } from "../src/lib/personal/locationView.ts";
import { isVoiceId, readVoice, voiceCatalog, writeVoice, VOICE_KEY } from "../src/lib/personal/voicePrefs.ts";
import { cleanTurnText, freshEvents, keysToRefresh, turnBody, turnError } from "../src/lib/assistant/chat.ts";

// shapes exactly as backend _fact_out (app/actions/handlers/personal.py)
const fact = (o) => ({ id: "f1", kind: "stated", fact_key: "dislike:paneer", text: "I don't eat paneer", value: { food: "paneer" },
  confidence: 1.0, source: "ui", status: "active", evidence_count: 0, updated_at: "2026-12-29T00:00:00+00:00", ...o });

test("memory: normalizes GET /api/memory and PUT {fact} shapes, drops malformed rows", () => {
  const list = normalizeFacts({ facts: [fact(), { id: "x" }, null, fact({ id: "f2", fact_key: "note:likes it spicy", text: "likes it spicy" })] });
  assert.equal(list.length, 2);
  assert.equal(normalizeFacts({ fact: fact({ id: "f9" }) })[0].id, "f9");
  assert.equal(normalizeFacts({ result: {} }).length, 0);
});

test("memory: groups stated / notes / patterns / rejected / learned, server order kept", () => {
  const g = groupFacts(normalizeFacts({ facts: [
    fact({ id: "s1" }), fact({ id: "n1", fact_key: "note:x" }),
    fact({ id: "p1", kind: "inferred", fact_key: "pattern:evening:dal", evidence_count: 8 }),
    fact({ id: "p2", kind: "inferred", fact_key: "pattern:weekend:biryani", status: "rejected", evidence_count: 4 }),
    fact({ id: "i1", kind: "inferred", fact_key: "habit:late_dinner" }),
    fact({ id: "s2", fact_key: "allergy:peanut" }), fact({ id: "d1", status: "deleted" }),
  ] }));
  assert.deepEqual(g.stated.map((f) => f.id), ["s1", "s2"]);
  assert.deepEqual(g.notes.map((f) => f.id), ["n1"]);
  assert.deepEqual(g.patterns.map((f) => f.id), ["p1"]);
  assert.deepEqual(g.rejected.map((f) => f.id), ["p2"]);
  assert.deepEqual(g.learned.map((f) => f.id), ["i1"]);
});

test("memory: labels, evidence copy, validation, optimistic status", () => {
  assert.equal(factLabel("dislike:paneer"), "Avoid");
  assert.equal(factLabel("allergy:peanut"), "Allergy");
  assert.equal(factLabel("cuisine_pref:south"), "cuisine pref", "unknown prefixes shown as written");
  assert.equal(evidenceLine(fact({ evidence_count: 8 })), "Based on 8 logged meals");
  assert.equal(evidenceLine(fact({ evidence_count: 1 })), "Based on 1 logged meal");
  assert.equal(evidenceLine(fact({ evidence_count: 0 })), "No linked meals reported");
  assert.ok(validateFactText("   "));
  assert.ok(validateFactText("x".repeat(301)));
  assert.equal(validateFactText("I don't eat mushrooms"), null);
  const facts = normalizeFacts({ facts: [fact({ id: "p", kind: "inferred", fact_key: "pattern:a" })] });
  assert.equal(withStatus(facts, "p", "rejected")[0].status, "rejected");
  assert.equal(facts[0].status, "active", "input not mutated");
});

test("undo card: top-level (DELETE/remember) or nested in action (location); 10 s UI cap", () => {
  const now = 1_000_000;
  const far = new Date(now + 60_000).toISOString();
  const a = undoFrom({ name: "forget_preference", action_id: "A1", result: {}, undo: { card: "undo", action_id: "A1", label: "Forgot it", expires_at: far } }, now);
  assert.deepEqual(a, { action_id: "A1", label: "Forgot it", expires_at: now + 10_000 });
  const near = new Date(now + 4_000).toISOString();
  const b = undoFrom({ location: {}, action: { undo: { card: "undo", action_id: "L1", label: "Location updated", expires_at: near } } }, now);
  assert.equal(b.expires_at, now + 4_000);
  assert.equal(undoFrom({ location: {}, action: null }, now), null);
  assert.equal(errorText(new Error("one fact per edit")), "one fact per edit");
  assert.equal(errorText({ error: { code: "x", message: "memory not found" } }), "memory not found");
});

test("location: body has only accepted keys, coords rounded to 2 dp, invalid coords dropped", () => {
  assert.deepEqual(locationBody({}), {});
  assert.deepEqual(locationBody({ consent: "gps", lat: 12.97194, lon: 77.59369 }), { consent: "gps", lat: 12.97, lon: 77.59 });
  assert.deepEqual(locationBody({ consent: "ip_only", lat: 200, lon: 1 }), { consent: "ip_only" });
  assert.deepEqual(locationBody({ city: "  Bengaluru  " }), { city: "Bengaluru" });
  assert.equal(locationBody({ city: "x".repeat(100) }).city.length, 80);
  assert.equal(roundCoord(-121.8863), -121.89);
});

test("location: place line uses only resolved fields; consent precedence; source copy", () => {
  assert.equal(placeLine(normalizeLocation({ location: { city: "Bengaluru", state: "KA", country: "IN", region_key: "IN-KA-Bengaluru", source: "gps" } })), "Bengaluru, KA");
  assert.equal(placeLine(normalizeLocation({ result: { location: { state: "CA", country: "US", region_key: "US-CA" } } })), "CA, US");
  assert.equal(placeLine(normalizeLocation({ location: { region_key: "IN" } })), "IN");
  assert.equal(placeLine(normalizeLocation({ location: null })), "Not set");
  assert.equal(consentFrom(undefined, "bogus", "ip_only", "gps"), "ip_only");
  assert.equal(consentFrom(null, undefined), null, "never asked");
  assert.equal(sourceLabel("ip"), "from your network (IP)");
});

test("voice: catalogue = documented IDs + Automatic; signature only from env; storage guarded", () => {
  const ids = voiceCatalog({}).map((v) => v.id);
  assert.deepEqual(ids, [null, "simran_en_customer", "aparna_hi_customer", "sreejith_ml_customer", "ipsita_or_customer"]);
  assert.equal(voiceCatalog({ VITE_SIGNATURE_VOICE_ID: "bad id" })[0].id, null, "invalid env id ignored");
  const sig = voiceCatalog({ VITE_SIGNATURE_VOICE_ID: "biteme_en_signature", VITE_SIGNATURE_VOICE_LABEL: "Bitey" })[0];
  assert.deepEqual([sig.id, sig.label], ["biteme_en_signature", "Bitey"]);
  const m = new Map();
  const kv = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
  assert.equal(writeVoice(kv, "aparna_hi_customer"), "aparna_hi_customer");
  assert.equal(readVoice(kv), "aparna_hi_customer");
  assert.equal(writeVoice(kv, "<script>"), "aparna_hi_customer", "invalid id refused, previous kept");
  assert.equal(writeVoice(kv, null), null);
  assert.equal(m.has(VOICE_KEY), false);
  m.set(VOICE_KEY, "garbage value");
  assert.equal(readVoice(kv), null);
  assert.equal(isVoiceId("ipsita_or_customer"), true);
});

test("assistant: dedupe by (task, seq) across SSE replays; seq-less events pass", () => {
  const e = (seq, type = "text.delta", task_id = "T") => ({ task_id, seq, type, data: {} });
  let r = freshEvents([e(1), e(2), e(3)], {});
  assert.equal(r.fresh.length, 3);
  r = freshEvents([e(1), e(2), e(3), e(4)], r.seen);                   // reconnect replays from 1
  assert.deepEqual(r.fresh.map((x) => x.seq), [4]);
  r = freshEvents([e(1, "x", "U"), e(null, "voice.error", null)], r.seen);
  assert.equal(r.fresh.length, 2);
  assert.deepEqual(r.seen, { T: 4, U: 1 });
});

test("assistant: request body, error copy, cache keys from written tools", () => {
  assert.deepEqual(turnBody("  what   should I eat  ", "hi-IN", "c1"), { text: "what should I eat", stream: false, language: "hi-IN", conversation_id: "c1" });
  assert.deepEqual(turnBody("hi", "auto", null), { text: "hi", stream: false, language: "en-IN" });
  assert.equal(cleanTurnText("a".repeat(1200)).length, 1000);
  assert.equal(turnError({ status: 429, retryAfterSeconds: 12 }), "Too many messages — try again in 12 s.");
  assert.equal(turnError(new Error("boom")), "boom");
  const keys = keysToRefresh([
    { task_id: "T", seq: 3, type: "tool.finished", data: { name: "remember_preference" } },
    { task_id: "T", seq: 4, type: "tool.finished", data: { name: "recommend_meals" } },
    { task_id: "T", seq: 5, type: "tool.finished", data: { tool: "forget_preference" } },
  ]);
  assert.deepEqual(keys, [["v3", "memory"], ["v3", "home-picks"]]);
});
