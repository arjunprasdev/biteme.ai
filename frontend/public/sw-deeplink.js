/* BiteMe.ai F7 — notification → in-app URL. Loaded by sw.js (importScripts) and unit-tested in Node.
 * Rules: a reminder (reminder_id) opens Today's follow-up log sheet (/today?log=<id>); any other URL must be a
 * same-origin app route, otherwise /today. "later" opens nothing. */
(function (root) {
  var APP_PATHS = /^\/(?:|scan|cook|habits|today|me|you|onboarding|reco\/[^/?#]+)\/?$/;
  function safePath(raw, origin) {
    if (typeof raw !== "string" || !raw) return null;
    var u;
    try { u = new URL(raw, origin); } catch (e) { return null; }
    if (u.origin !== origin) return null;             // a push payload never opens another site
    if (!APP_PATHS.test(u.pathname)) return null;
    return u.pathname + u.search + u.hash;
  }
  function reminderId(d) {
    var id = d && d.reminder_id;
    if (typeof id === "number" && isFinite(id)) id = String(id);
    return typeof id === "string" && id.trim() ? id.trim() : null;
  }
  function logUrl(id) { return "/today?log=" + encodeURIComponent(id); }
  function resolve(data, action, origin) {
    if (action === "later") return null;
    var d = data && typeof data === "object" ? data : {};
    var id = reminderId(d);
    if (id && (action === "log" || !d.url)) return logUrl(id);
    return safePath(d.url, origin) || (id ? logUrl(id) : "/today");
  }
  root.BiteMeDeepLink = { APP_PATHS: APP_PATHS, safePath: safePath, reminderId: reminderId, resolve: resolve };
})(typeof self !== "undefined" ? self : globalThis);
