import test from "node:test";
import assert from "node:assert/strict";
import {
  initialLounge, liveUndo, mascotState, parseServerText, pathForScreen, reduceLounge, turnText, voiceWsUrl,
} from "../src/lib/voice/protocol.ts";
import { Downsampler, Vad, levelFromRms, parseWav, pcm16ToFloat32, rms16 } from "../src/lib/voice/audio.ts";

const ev = (type, data = {}, task_id = null, seq = null) => ({ v: 1, task_id, seq, type, data });
const run = (events, s = initialLounge()) => events.reduce((a, e) => reduceLounge(a, e, 1_000), s);

test("parses envelopes, ignores pong and garbage", () => {
  assert.equal(parseServerText('{"type":"pong"}'), null);
  assert.equal(parseServerText("nope"), null);
  const e = parseServerText('{"v":1,"task_id":null,"seq":null,"type":"voice.ready","data":{"language":"hi-IN"}}');
  assert.equal(e.type, "voice.ready");
  assert.equal(run([e]).language, "hi-IN");
});

test("turn lifecycle: captions → ack → steps (thinking) → text → tts (speaking) → done", () => {
  let s = run([ev("voice.ready", { stt: true, tts: true }), ev("caption.partial", { text: "what should" })]);
  assert.equal(s.userPartial, "what should");
  assert.equal(mascotState(s, true), "listening");
  s = run([ev("caption.final", { text: "what should I eat", lang: "en-IN" }), ev("ack", { text: "On it." }, "T1", 1)], s);
  assert.equal(s.userPartial, "");
  assert.equal(s.turns[0].task_id, "T1");
  assert.equal(mascotState(s, true), "listening", "no step event yet → not 'thinking'");
  s = run([ev("step.started", { step_no: 2, name: "model_1" }, "T1", 2)], s);
  assert.equal(mascotState(s, true), "thinking");
  s = run([ev("text.delta", { text: "Try dal ", step_no: 2 }, "T1", 3), ev("text.delta", { text: "and rice.", step_no: 2 }, "T1", 4)], s);
  assert.equal(turnText(s.turns[0]), "Try dal and rice.");
  s = run([ev("tts.start", { utterance_id: "u1", text: "Try dal and rice." }, "T1")], s);
  assert.equal(mascotState(s, false), "speaking");
  s = run([ev("task.finished", { status: "succeeded" }, "T1", 5), ev("tts.end", { utterance_id: "u1", interrupted: false }, "T1")], s);
  assert.equal(s.speaking, null);
  assert.equal(s.turns[0].status, "done");
  assert.equal(mascotState(s, false), "idle");
});

test("step re-run replaces that step's text (B4 rule)", () => {
  const s = run([ev("caption.final", { text: "hi" }), ev("text.delta", { text: "old", step_no: 2 }, "T"),
    ev("step.started", { step_no: 2, name: "model_1" }, "T"), ev("text.delta", { text: "new", step_no: 2 }, "T")]);
  assert.equal(turnText(s.turns[0]), "new");
});

test("barge-in: tts.end interrupted marks the turn interrupted and clears speaking", () => {
  const s = run([ev("caption.final", { text: "x" }), ev("tts.start", { utterance_id: "u" }, "T"), ev("tts.end", { utterance_id: "u", interrupted: true }, "T")]);
  assert.equal(s.speaking, null);
  assert.equal(s.turns[0].status, "interrupted");
});

test("cards follow their turn; checkpointed card replaces provisional of the same type", () => {
  const s = run([ev("caption.final", { text: "a" }), ev("ack", {}, "A"), ev("caption.final", { text: "b" }), ev("ack", {}, "B"),
    ev("card", { card: { card: "reco_item", title: "p" }, provisional: true }, "B"),
    ev("card", { card: { card: "reco_list", items: [] } }, "A"),
    ev("card", { card: { card: "reco_item", title: "final" } }, "B")]);
  assert.deepEqual(s.turns[0].cards.map((c) => c.card.card), ["reco_list"]);
  assert.deepEqual(s.turns[1].cards.map((c) => c.card.title), ["final"]);
});

test("undo card → chip limited to the 10 s UI window; confirm card from waiting_user; new caption clears confirm", () => {
  let s = run([ev("caption.final", { text: "log it" }),
    ev("card", { card: { card: "undo", action_id: "act1", label: "Logged dinner", expires_at: new Date(1_000 + 30_000).toISOString() } }, "T")]);
  assert.equal(s.turns[0].cards.length, 0);
  assert.equal(s.undo[0].expires_at, 11_000);
  assert.equal(liveUndo(s, 10_999).length, 1);
  assert.equal(liveUndo(s, 11_000).length, 0);
  s = run([ev("waiting_user", { reason: "needs_confirmation", card: { card: "confirm", task_id: "T2", action: "delete_history", prompt: "Delete all history?" } }, "T2")], s);
  assert.equal(s.confirm.prompt, "Delete all history?");
  s = run([ev("caption.final", { text: "yes" })], s);
  assert.equal(s.confirm, null);
});

test("errors: cancelled task is 'interrupted' without a message; stt_unavailable switches to text", () => {
  let s = run([ev("caption.final", { text: "x" }), ev("task.failed", { error: { code: "cancelled" } }, "T")]);
  assert.equal(s.turns[0].status, "interrupted");
  assert.equal(s.turns[0].error, null);
  s = run([ev("voice.error", { code: "stt_unavailable", message: "Speech recognition is not configured" })], s);
  assert.equal(s.stt, false);
});

test("ui.navigate screens map to app routes; unknown screens are ignored", () => {
  assert.equal(pathForScreen("camera"), "/scan");
  assert.equal(pathForScreen("today", { log: "r 1" }), "/today?log=r%201");
  assert.equal(pathForScreen("Cook"), "/cook");
  assert.equal(pathForScreen("garden"), null);
  assert.equal(pathForScreen(undefined), null);
});

test("WS url: explicit, api base, or origin; scheme mapped; token in query", () => {
  assert.equal(voiceWsUrl({ origin: "https://app.biteme.ai", token: "a b" }), "wss://app.biteme.ai/api/voice/stream?access_token=a%20b");
  assert.equal(voiceWsUrl({ apiBase: "http://localhost:8000/api", origin: "x", token: "t" }), "ws://localhost:8000/api/voice/stream?access_token=t");
  assert.equal(voiceWsUrl({ explicit: "wss://v.example/ws?x=1", origin: "x", token: "t" }), "wss://v.example/ws?x=1&access_token=t");
});

function wav(samples, rate = 22050, dataSize) {
  const b = new ArrayBuffer(44 + samples.length * 2); const v = new DataView(b);
  const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, dataSize ?? samples.length * 2, true);
  samples.forEach((x, i) => v.setInt16(44 + i * 2, x, true));
  return new Uint8Array(b);
}

test("WAV parsing incl. streaming header (size 0xFFFFFFFF) and PCM conversion", () => {
  const a = parseWav(wav([0, 16384, -32768]));
  assert.deepEqual([a.sampleRate, a.channels, a.bits, a.dataOffset, a.dataLength], [22050, 1, 16, 44, 6]);
  const f = pcm16ToFloat32(wav([0, 16384, -32768]), a.dataOffset, a.dataLength);
  assert.deepEqual(Array.from(f), [0, 0.5, -1]);
  assert.equal(parseWav(wav([1, 2], 24000, 0xffffffff)).dataLength, 4);
  assert.equal(parseWav(new Uint8Array([1, 2, 3])), null);
});

test("downsampler 48k → 16k keeps length ratio across blocks; RMS/level sane", () => {
  const d = new Downsampler(48000, 16000);
  let n = 0;
  for (let k = 0; k < 10; k++) n += d.process(new Float32Array(2048).fill(0.5)).length;
  assert.ok(Math.abs(n - (20480 / 3)) <= 2, `got ${n}`);
  assert.equal(rms16(new Int16Array([3, -3, 3, -3])), 3);
  assert.equal(levelFromRms(0), 0);
  assert.ok(levelFromRms(3000) > levelFromRms(300));
});

test("VAD: needs more loud frames and a higher threshold while the assistant plays (barge-in)", () => {
  const v = new Vad();
  assert.equal(v.push(800, 40, true), null);
  assert.equal(v.push(800, 40, true), null, "800 is below the playback threshold");
  for (let i = 0; i < 3; i++) assert.equal(v.push(2000, 40, true), null);
  assert.equal(v.push(2000, 40, true), "speech_start");
  for (let i = 0; i < 17; i++) assert.equal(v.push(10, 40, false), null);
  assert.equal(v.push(10, 40, false), "speech_end");
  const w = new Vad();
  w.push(600, 40, false);
  assert.equal(w.push(600, 40, false), "speech_start", "normal threshold when nothing plays");
});
