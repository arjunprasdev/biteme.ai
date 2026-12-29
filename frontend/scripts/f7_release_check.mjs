// F7 release check — run from frontend/ after `npm run build`:
//   node scripts/f7_release_check.mjs [--max-initial-js-gz-kb=N]
// Reports what the first page load downloads (entry + modulepreload JS, CSS; raw and gzip) and the largest chunks,
// then checks the installability/PWA basics that Lighthouse no longer scores (its PWA category was removed in v12).
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const dist = path.resolve("dist");
const fail = [];
const kb = (n) => (n / 1024).toFixed(1);
if (!fs.existsSync(path.join(dist, "index.html"))) { console.error("dist/index.html not found — run `npm run build` first."); process.exit(2); }
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const size = (rel) => { const b = fs.readFileSync(path.join(dist, rel.replace(/^\//, ""))); return { raw: b.length, gz: zlib.gzipSync(b).length }; };

// 1. Initial load
const initial = new Set();
for (const m of html.matchAll(/<script[^>]+type="module"[^>]+src="([^"]+)"/g)) initial.add(m[1]);
for (const m of html.matchAll(/<link[^>]+rel="(?:modulepreload|stylesheet)"[^>]+href="([^"]+)"/g)) initial.add(m[1]);
let js = { raw: 0, gz: 0 }, css = { raw: 0, gz: 0 };
console.log("Initial load (from dist/index.html):");
for (const f of initial) {
  const s = size(f); const t = f.endsWith(".css") ? css : js; t.raw += s.raw; t.gz += s.gz;
  console.log(`  ${f.padEnd(52)} ${kb(s.raw).padStart(8)} KB  gzip ${kb(s.gz).padStart(7)} KB`);
}
console.log(`  JS total ${kb(js.raw)} KB (gzip ${kb(js.gz)} KB) · CSS total ${kb(css.raw)} KB (gzip ${kb(css.gz)} KB)`);
const budget = Number((process.argv.find((a) => a.startsWith("--max-initial-js-gz-kb=")) || "").split("=")[1]);
if (Number.isFinite(budget) && budget > 0 && js.gz / 1024 > budget) fail.push(`initial JS gzip ${kb(js.gz)} KB > budget ${budget} KB`);

// 2. Largest chunks (lazy ones included)
const assets = fs.existsSync(path.join(dist, "assets")) ? fs.readdirSync(path.join(dist, "assets")).filter((f) => /\.(js|css)$/.test(f)) : [];
const rows = assets.map((f) => ({ f, ...size(`assets/${f}`) })).sort((a, b) => b.gz - a.gz).slice(0, 15);
console.log("\nLargest chunks:");
for (const r of rows) console.log(`  ${("assets/" + r.f).padEnd(52)} ${kb(r.raw).padStart(8)} KB  gzip ${kb(r.gz).padStart(7)} KB${initial.has("/assets/" + r.f) ? "  (initial)" : ""}`);

// 3. Installability / PWA basics
const check = (ok, msg) => { if (!ok) fail.push(msg); console.log(`  ${ok ? "ok  " : "FAIL"} ${msg}`); };
console.log("\nPWA / document checks:");
let mf = {};
try { mf = JSON.parse(fs.readFileSync(path.join(dist, "manifest.webmanifest"), "utf8")); } catch { /* reported below */ }
check(!!(mf.name || mf.short_name), "manifest has name/short_name");
check(mf.name === "BiteMe.ai", "manifest name is BiteMe.ai");
check(!!mf.start_url && !!mf.id, "manifest has start_url and id");
check(["standalone", "fullscreen", "minimal-ui", "window-controls-overlay"].includes(mf.display), "manifest display is installable");
check(mf.prefer_related_applications !== true, "prefer_related_applications is not true");
for (const want of ["192x192", "512x512"]) {
  const icon = (mf.icons || []).find((i) => String(i.sizes).split(" ").includes(want));
  check(!!icon && fs.existsSync(path.join(dist, icon.src.replace(/^\//, ""))), `icon ${want} listed and present in dist`);
}
check((mf.icons || []).some((i) => /maskable/.test(i.purpose || "")), "a maskable icon is listed");
check(fs.existsSync(path.join(dist, "sw.js")) && /importScripts\("\/sw-deeplink\.js"\)/.test(fs.readFileSync(path.join(dist, "sw.js"), "utf8")), "sw.js (F7) present");
check(fs.existsSync(path.join(dist, "sw-deeplink.js")), "sw-deeplink.js present");
check(/<html[^>]+lang="/.test(html), "<html lang> set");
check(/name="viewport"/.test(html) && /name="theme-color"/.test(html), "viewport + theme-color meta");
check(/name="description"/.test(html), "meta description");
check(/<title>[^<]*BiteMe\.ai/.test(html), "title says BiteMe.ai");
check(/rel="manifest"/.test(html), "manifest linked");

if (fail.length) { console.error(`\n${fail.length} check(s) failed:\n - ${fail.join("\n - ")}`); process.exit(1); }
console.log("\nAll F7 release checks passed. Still run Lighthouse (performance, accessibility, best practices) and DevTools → Application → Manifest/Service workers on a phone-sized viewport.");
