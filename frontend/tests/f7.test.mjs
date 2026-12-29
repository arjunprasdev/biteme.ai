// F7 — node --test tests/f7.test.mjs   (Node ≥ 22.18 for .ts imports, same as the F3–F6 suites)
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { nextAnnouncements, primeAnnouncer } from "../src/lib/a11y/announce.ts";
import { trapStep } from "../src/lib/a11y/focusTrap.ts";
import { contrast, readTokens } from "../src/lib/a11y/contrast.ts";
import { isAppPath } from "../src/lib/pwa/earlyDeepLink.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FE = path.resolve(HERE, "..");
const read = (p) => fs.readFileSync(path.join(FE, p), "utf8");
const ORIGIN = "https://app.biteme.ai";
const plain = (x) => JSON.parse(JSON.stringify(x));   // objects built inside the vm realm

function loadDeepLink() {
  const ctx = { URL, encodeURIComponent, isFinite, String };
  ctx.self = ctx;
  vm.runInNewContext(read("public/sw-deeplink.js"), ctx);
  return ctx.BiteMeDeepLink;
}

test("deep link: reminder → Today follow-up log sheet; action 'log' wins over a payload url", () => {
  const DL = loadDeepLink();
  assert.equal(DL.resolve({ reminder_id: "r-1" }, "", ORIGIN), "/today?log=r-1");
  assert.equal(DL.resolve({ reminder_id: "r-1", url: "/reco/abc" }, "log", ORIGIN), "/today?log=r-1");
  assert.equal(DL.resolve({ reminder_id: 42 }, "", ORIGIN), "/today?log=42");
  assert.equal(DL.resolve({ reminder_id: "a b&c" }, "log", ORIGIN), "/today?log=a%20b%26c");
  assert.equal(DL.resolve({ reminder_id: "r-1" }, "later", ORIGIN), null);
});

test("deep link: only same-origin app routes; everything else falls back to /today", () => {
  const DL = loadDeepLink();
  assert.equal(DL.resolve({ url: "/today?log=r9" }, "", ORIGIN), "/today?log=r9");
  assert.equal(DL.resolve({ url: `${ORIGIN}/reco/xyz` }, "", ORIGIN), "/reco/xyz");
  assert.equal(DL.resolve({ url: "/you" }, "", ORIGIN), "/you");
  for (const bad of ["https://evil.example/today", "//evil.example/today", "javascript:alert(1)", "/admin", "/api/me", "", 7])
    assert.equal(DL.resolve({ url: bad }, "", ORIGIN), "/today", String(bad));
  assert.equal(DL.resolve({ url: "https://evil.example/" , reminder_id: "r2" }, "", ORIGIN), "/today?log=r2");
  assert.equal(DL.resolve(null, "", ORIGIN), "/today");
});

function swHarness({ clients = [] } = {}) {
  const listeners = {}, opened = [], shown = [];
  const ctx = { URL, Response: { error: () => "err" }, console, location: new URL(ORIGIN + "/sw.js"), encodeURIComponent, isFinite, String, Promise };
  ctx.self = ctx;
  ctx.addEventListener = (t, f) => { listeners[t] = f; };
  ctx.importScripts = (p) => { assert.equal(p, "/sw-deeplink.js"); vm.runInContext(read("public/sw-deeplink.js"), ctx); };
  ctx.clients = { matchAll: async () => clients, openWindow: async (u) => { opened.push(u); }, claim: async () => {} };
  ctx.registration = { showNotification: async (title, opts) => { shown.push({ title, opts }); } };
  ctx.caches = { open: async () => ({ addAll: async () => {}, keys: async () => [], put: async () => {}, delete: async () => {} }), keys: async () => [], match: async () => null };
  vm.createContext(ctx);
  vm.runInContext(read("public/sw.js"), ctx);
  const fire = async (type, ev) => { let p; listeners[type]({ ...ev, waitUntil: (x) => { p = x; } }); await p; };
  return { listeners, opened, shown, fire };
}

test("service worker: push keeps reminder id; tap opens /today?log=<id> in a new window when none is open", async () => {
  const h = swHarness();
  await h.fire("push", { data: { json: () => ({ title: "Lunch?", body: "Log it", reminder_id: "r-7" }) } });
  assert.equal(h.shown.length, 1);
  assert.deepEqual(plain(h.shown[0].opts.data), { url: null, reminder_id: "r-7" });
  assert.equal(h.shown[0].opts.actions[0].action, "log");
  let closed = false;
  await h.fire("notificationclick", { action: "", notification: { data: h.shown[0].opts.data, close: () => { closed = true; } } });
  assert.ok(closed);
  assert.deepEqual(h.opened, ["/today?log=r-7"]);
});

test("service worker: tap with the app open focuses it and posts open-url (no new window); 'later' does nothing", async () => {
  const posted = [];
  const client = { url: ORIGIN + "/", focused: false, focus: async () => {}, postMessage: (m) => posted.push(m) };
  const other = { url: "https://elsewhere.example/", focus: async () => { throw new Error("no"); }, postMessage: () => assert.fail("cross-origin client") };
  const h = swHarness({ clients: [other, client] });
  await h.fire("notificationclick", { action: "log", notification: { data: { reminder_id: "r-8" }, close() {} } });
  assert.deepEqual(plain(posted), [{ type: "open-url", url: "/today?log=r-8" }]);
  assert.deepEqual(h.opened, []);
  await h.fire("notificationclick", { action: "later", notification: { data: { reminder_id: "r-8" }, close() {} } }).catch(() => {});
  assert.equal(posted.length, 1);
});

test("service worker: /you is an app route for the offline shell; cache version moved past v1", () => {
  const DL = loadDeepLink();
  for (const p of ["/", "/you", "/today", "/reco/abc", "/habits/"]) assert.ok(DL.APP_PATHS.test(p), p);
  for (const p of ["/api/me", "/assets/x.js", "/reco/"]) assert.ok(!DL.APP_PATHS.test(p), p);
  assert.doesNotMatch(read("public/sw.js"), /biteme-living-sage-v1/);
});

test("early deep link only accepts in-app paths", () => {
  assert.ok(isAppPath("/today?log=1"));
  for (const bad of ["//evil.example", "https://x", "today", "/\\evil", null]) assert.ok(!isAppPath(bad), String(bad));
});

const T = (key, status, text = "", o = {}) => ({ key, status, text, error: null, cards: 0, ...o });

test("announcer: history is not re-read; a finished reply is announced once", () => {
  let st = primeAnnouncer([T(1, "done", "old reply")]);
  let r = nextAnnouncements(st, [T(1, "done", "old reply"), T(2, "thinking", "Par")], false);
  assert.deepEqual(r.messages, []);
  r = nextAnnouncements(r.state, [T(1, "done", "old reply"), T(2, "thinking", "Paneer tikka fits")], false);
  assert.deepEqual(r.messages, []);
  r = nextAnnouncements(r.state, [T(1, "done", "old reply"), T(2, "done", "Paneer tikka fits")], false);
  assert.deepEqual(r.messages, ["BiteMe.ai: Paneer tikka fits"]);
  r = nextAnnouncements(r.state, [T(1, "done", "old reply"), T(2, "done", "Paneer tikka fits")], false);
  assert.deepEqual(r.messages, []);
});

test("announcer: spoken voice replies are skipped, typed ones and card-only replies are announced, failures left to role=alert", () => {
  let st = primeAnnouncer([]);
  let r = nextAnnouncements(st, [T(1, "speaking", "Hi")], true);
  r = nextAnnouncements(r.state, [T(1, "done", "Hi"), T(2, "done", "", { cards: 2 }), T(3, "failed", "", { error: "x" })], true);
  assert.deepEqual(r.messages, ["BiteMe.ai replied with 2 cards."]);
  r = nextAnnouncements(primeAnnouncer([]), [T(4, "speaking", "Yo", { typed: true })], true);
  r = nextAnnouncements(r.state, [T(4, "done", "Yo", { typed: true })], true);
  assert.deepEqual(r.messages, ["BiteMe.ai: Yo"]);
  const long = nextAnnouncements(primeAnnouncer([]), [T(5, "done", "a".repeat(900))], false).messages[0];
  assert.ok(long.length <= 400 && long.endsWith("…"));
});

test("focus trap: wraps at both ends, empty dialog focuses the container", () => {
  assert.equal(trapStep(3, 2, false), 0);
  assert.equal(trapStep(3, 0, true), 2);
  assert.equal(trapStep(3, 1, false), null);
  assert.equal(trapStep(3, -1, false), 0);
  assert.equal(trapStep(3, -1, true), 2);
  assert.equal(trapStep(0, -1, false), -1);
});

// Snapshot of design-system/tokens.css (v1, part_29) — used only when the real file is not next to the tests.
const TOKENS_SNAPSHOT = `:root{--forest:#244735;--forest-deep:#17301f;--sage:#b8d5af;--sage-soft:#e3eedd;--ivory:#f8f7f0;--pearl:#fff;
--apricot:#f1b489;--apricot-deep:#d9874f;--estimate:#78500b;--verified:#305640;--danger:#973f36;--bg:var(--ivory);--bg-2:#eeeee2;
--surface:var(--pearl);--sand:#e9e8da;--line:#d5dacd;--clay:var(--forest);--clay-deep:var(--forest-deep);--clay-soft:var(--sage-soft);
--peach:var(--apricot);--peach-soft:#faebd7;--ink:var(--forest-deep);--ink-2:#455748;--muted:#576859;--best:var(--forest);--better:#83632c;
--good:#70584a;--best-soft:var(--sage-soft);--better-soft:#f8edd5;--good-soft:#f5e8dd;--info-soft:var(--sage-soft);--focus-soft:var(--peach-soft);
--win-soft:var(--sage-soft);--radius:20px;--radius-sm:12px;--radius-lg:28px;--pill:999px;--shadow:x;--shadow-lg:x;--floating:x;--font:x;--display:x;
--safe-b:x}:root{--aurora-mint:#ddf3ea;--aurora-lavender:#e6e0f7;--aurora-sky:#dbe9ff;--voice-deep:#485a83;--blush:#cf846d;--scrim:x}`;
const tokensCss = () => { try { return read("src/design-system/tokens.css"); } catch { return TOKENS_SNAPSHOT; } };
const F_CSS = ["src/components/voice/voice.css", "src/components/personal/personal.css", "src/components/menu/menu.css",
  "src/components/reco/reco.css", "src/styles/f7.css"];

test("contrast: every text / focus pair used by the F3–F6 CSS meets WCAG AA", () => {
  const t = readTokens(tokensCss());
  const text = [["ink", ["bg", "surface", "sage-soft", "peach-soft", "bg-2", "better-soft", "aurora-mint", "aurora-lavender", "aurora-sky"]],
    ["muted", ["bg", "surface", "sage-soft", "bg-2", "aurora-mint", "aurora-lavender", "aurora-sky"]],
    ["ink-2", ["bg-2"]], ["forest", ["sage-soft", "surface", "bg"]], ["pearl", ["forest", "danger"]],
    ["danger", ["bg", "surface"]], ["verified", ["bg", "surface"]], ["estimate", ["better-soft"]], ["voice-deep", ["aurora-lavender"]],
    ["best", ["best-soft"]]];
  for (const [fg, bgs] of text) for (const bg of bgs) {
    const c = contrast(t[fg], t[bg]);
    assert.ok(c >= 4.5, `--${fg} on --${bg} = ${c.toFixed(2)} (< 4.5)`);
  }
  for (const bg of ["bg", "surface", "sage-soft", "bg-2"]) assert.ok(contrast(t.forest, t[bg]) >= 3, `focus ring on --${bg}`);
  assert.ok(contrast(t.better, t["better-soft"]) >= 3, "low-confidence field border");
  assert.ok(contrast(t["apricot-deep"], t.bg) < 3, "apricot-deep must stay decorative (fails 3:1 as a ring)");
});

test("brand tokens: F3–F6 CSS has no hard-coded colours and only uses tokens that exist", () => {
  const names = new Set([...tokensCss().matchAll(/--([a-z0-9-]+)\s*:/gi)].map((m) => m[1]));
  for (const f of F_CSS) {
    const css = read(f).replace(/\/\*[\s\S]*?\*\//g, "");
    assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b|rgba?\(/i, `${f} has a literal colour`);
    for (const m of css.matchAll(/var\(--([a-z0-9-]+)/gi)) assert.ok(names.has(m[1]), `${f}: --${m[1]} is not in tokens.css`);
    assert.doesNotMatch(css, /^button:focus-visible/m, `${f}: unscoped global focus rule`);
  }
});

test("motion: global reduced-motion guard exists; F CSS animations are guarded too", () => {
  assert.match(read("src/styles/f7.css"), /@media \(prefers-reduced-motion: reduce\)[\s\S]*animation-duration: 0\.01ms !important/);
  for (const f of F_CSS.slice(0, 4)) {
    const css = read(f);
    if (/animation:/.test(css)) assert.match(css, /prefers-reduced-motion/, f);
  }
});

test("streamed content: chat logs are aria-live=off, the announcer reads finished replies", () => {
  const lounge = read("src/features/v3/LoungeView.tsx"), chat = read("src/features/v3/AssistantView.tsx");
  assert.match(lounge, /className="vl-turns" role="log" aria-live="off"/);
  assert.match(chat, /className="as-log" role="log" aria-live="off"/);
  assert.doesNotMatch(lounge, /<span aria-live="polite">\{s\.speaking/);
  assert.match(lounge, /useTurnAnnouncer\(/);
  assert.match(chat, /useTurnAnnouncer\(/);
  assert.match(lounge, /useFocusTrap\(dialog, open && !mini, \{ modal: true \}\)/);
});

test("bundle: v3 surfaces, lounge and chat panel are lazy chunks", () => {
  const route = read("src/features/v3/V3Route.tsx");
  for (const c of ["CookV3", "HomePicksV3", "MenuScanV3", "TodayV3"]) {
    assert.doesNotMatch(route, new RegExp(`^import ${c}\\b`, "m"));
    assert.match(route, new RegExp(`const ${c} = lazy\\(\\(\\) => import\\("\\./${c}"\\)\\)`));
  }
  assert.match(read("src/features/v3/VoiceLounge.tsx"), /lazy\(\(\) => import\("\.\/LoungeView"\)\)/);
  assert.match(read("src/features/v3/AssistantPanel.tsx"), /lazy\(\(\) => import\("\.\/AssistantView"\)\)/);
});

test("brand name: user-facing F5/F6 strings say BiteMe.ai", () => {
  const files = ["src/features/v3/LoungeView.tsx", "src/features/v3/AssistantView.tsx", "src/features/v3/AssistantPanel.tsx",
    "src/features/v3/PersonalV3.tsx", "src/components/personal/MemoryPanel.tsx", "src/components/personal/LocationPanel.tsx",
    "src/components/personal/GardenPatterns.tsx", "src/components/personal/VoicePicker.tsx"];
  for (const f of files) assert.doesNotMatch(read(f), /\bBiteMe(?!\.ai)\b/, f);
});
