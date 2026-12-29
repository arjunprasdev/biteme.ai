// node --test tests/f1.test.mjs   (Node 22.18+ / 24: strips TypeScript types natively)
import test from "node:test";
import assert from "node:assert/strict";
import { consume, decodeFrame } from "../src/lib/runtime/sse.ts";

const event = { v: 1, task_id: "t1", seq: 1, type: "card", ts: "2026-12-29T00:00:00Z", data: { card: { card: "undo" } } };
const streamOf = (...chunks) =>
  new ReadableStream({ start(c) { for (const x of chunks) c.enqueue(x); c.close(); } });

test("ignores retry/comment frames and parses an envelope", () => {
  assert.equal(decodeFrame("retry: 1500"), null);
  assert.equal(decodeFrame(": ping"), null);
  assert.deepEqual(decodeFrame(`id: 1\nevent: card\ndata: ${JSON.stringify(event)}`), event);
});

test("reassembles frames split across chunks (incl. multi-byte UTF-8 and CRLF)", async () => {
  const e = { ...event, data: { text: "दाल ✓" } };
  const bytes = new TextEncoder().encode(`retry: 1500\r\n\r\nid: 1\r\ndata: ${JSON.stringify(e)}\r\n\r\n`);
  const got = [];
  await consume(streamOf(bytes.slice(0, 25), bytes.slice(25, 40), bytes.slice(40)), async (x) => { got.push(x); return true; });
  assert.deepEqual(got, [e]);
});

test("stops reading when the handler returns false", async () => {
  const enc = new TextEncoder();
  const frames = [1, 2, 3].map((seq) => `data: ${JSON.stringify({ ...event, seq })}\n\n`).join("");
  const got = [];
  await consume(streamOf(enc.encode(frames)), async (x) => { got.push(x.seq); return x.seq < 2; });
  assert.deepEqual(got, [1, 2]);
});

test("rejects invalid sequence numbers and versions", () => {
  assert.throws(() => decodeFrame(`data: ${JSON.stringify({ ...event, seq: 0 })}`));
  assert.throws(() => decodeFrame(`data: ${JSON.stringify({ ...event, v: 2 })}`));
});

test("missing data object becomes {}", () => {
  const { data: _omit, ...rest } = event;
  assert.deepEqual(decodeFrame(`data: ${JSON.stringify(rest)}`).data, {});
});
