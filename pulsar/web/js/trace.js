// What this window or phone notices about itself: errors, slow answers, songs that take long to start,
// sound that stops, the page freezing. It goes to Pulsar's own list (pulsar/trace.py, Settings > Debugging)
// and nowhere else. Out of reach, it waits here until Pulsar answers again.

import { clientId, deviceName, getToken, onAnswer, preview } from "./api.js";

const KEY = "pulsar.trace", MOST = 200, EVERY = 6000;
let list = (() => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } })();
let detail = false, sending = false, lastSaid = "", repeats = 0;
const born = performance.now();

export function note(kind, what, level = "info", data = {}) {
  if (level === "debug" && !detail) return;
  const said = `${kind}${what}`;
  if (said === lastSaid && ++repeats > 5) return;  // the same thing over and over is enough five times
  if (said !== lastSaid) { lastSaid = said; repeats = 0; }
  list.push({ kind, what: String(what).slice(0, 600), level, page: (location.hash.split("/")[1] || "home").slice(0, 30), ...data, when: Date.now() });
  if (list.length > MOST) list.splice(0, list.length - MOST);
  if (level === "error") setTimeout(send, 400);
}

const about = () => ({
  browser: navigator.userAgent, window: `${innerWidth}x${innerHeight} at ${devicePixelRatio}`, installed: matchMedia("(display-mode: standalone)").matches || !!navigator.standalone,
  secure: isSecureContext, online: navigator.onLine, language: navigator.language, zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  design: document.documentElement.dataset.design || "", theme: document.documentElement.dataset.theme || "", touch: navigator.maxTouchPoints,
  memory_mb: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1e6) : undefined, network: navigator.connection?.effectiveType,
});

export async function send(leaving = false) {
  if (sending || !list.length || preview) return;
  sending = true;
  const batch = list.splice(0, 100);
  for (const e of batch) if (Date.now() - e.when > 5000) e.late_s = Math.round((Date.now() - e.when) / 1000);
  try {
    const headers = { "Content-Type": "application/json", "X-Pulsar-Client": clientId };
    if (getToken()) headers["X-Pulsar-Token"] = getToken();
    const r = await fetch("/api/debug/from", { method: "POST", headers, keepalive: leaving === true, body: JSON.stringify({ name: deviceName, about: about(), events: batch }) });
    if (r.ok) detail = !!(await r.json()).detail;
    else if (r.status >= 500) list.unshift(...batch);
  } catch { list.unshift(...batch); }
  sending = false;
  try { list.length ? localStorage.setItem(KEY, JSON.stringify(list)) : localStorage.removeItem(KEY); } catch {}
}
export const setDetail = (on) => { detail = on; };

const where = (e) => (e?.stack ? String(e.stack).slice(0, 2500) : undefined);
addEventListener("error", (e) => {
  if (e.target && e.target !== window) {  // a file that wouldn't load
    const t = e.target, src = t.currentSrc || t.src || t.href || "";
    if (/^(IMG|LINK|SCRIPT)$/.test(t.tagName) && src) note("file", `${t.tagName.toLowerCase()} didn't load: ${new URL(src, location.href).host || "?"}`, t.tagName === "IMG" ? "debug" : "error", { file: t.tagName === "IMG" ? undefined : src.split("?")[0] });
    return;
  }
  if (/ResizeObserver loop/.test(e.message)) return;  // browsers say this when nothing's wrong
  note("page", `${e.message} at ${String(e.filename).split("/").pop()}:${e.lineno}`, "error", { stack: where(e.error) });
}, true);
addEventListener("unhandledrejection", (e) => note("page", `Not handled: ${e.reason?.message ?? e.reason}`, "error", { stack: where(e.reason) }));

onAnswer((method, path, status, ms, words) => {
  const p = path.split("?")[0].replace(/\/[^/]{12,}/g, "/…");
  if (!status) note("network", `No answer to ${method} ${p}`, "warn", { ms });
  else if (status >= 400) note("answer", `${method} ${p} said no (${status}): ${words}`, status >= 500 ? "error" : "info", { ms });
  else note("answer", `${method} ${p} took ${ms} ms`, ms > 3000 ? "warn" : ms > 1200 ? "info" : "debug", { ms });
});

// ---- sound ----
let asked = 0, song = null, waits = 0;
/** A song was asked for: the clock runs until it's heard. */
export function wanted(id) { if (id !== song) { song = id; asked = performance.now(); waits = 0; } }
export function watchAudio(el, isMain) {
  const at = () => ({ song, at: Math.round(el.currentTime), ready: el.readyState });
  el.addEventListener("playing", () => {
    if (!isMain() || !asked) return;
    const ms = Math.round(performance.now() - asked);
    asked = 0;
    if (ms < 60000) note("sound", `Sound after ${(ms / 1000).toFixed(1)} s`, ms > 8000 ? "warn" : "info", { ms, song });
  });
  el.addEventListener("waiting", () => { if (isMain() && !asked && el.currentTime > 1 && ++waits <= 3) note("sound", "The music ran dry and waited for more", "warn", at()); });
  el.addEventListener("stalled", () => { if (isMain() && !el.paused) note("sound", "The song stopped arriving", "info", at()); });
  el.addEventListener("error", () => { if (el.getAttribute("src")) note("sound", `The player gave up: ${["", "stopped", "network", "can't decode it", "format not supported"][el.error?.code ?? 0]}`, isMain() ? "error" : "info", { ...at(), words: el.error?.message }); });
}

// ---- the page itself ----
try {
  new PerformanceObserver((l) => l.getEntries().forEach((e) => e.duration > 250 && note("page", `The page froze for ${Math.round(e.duration)} ms`, e.duration > 1000 ? "warn" : "debug", { ms: Math.round(e.duration) }))).observe({ entryTypes: ["longtask"] });
} catch {}
addEventListener("online", () => note("network", "Back online"));
addEventListener("offline", () => note("network", "This device went offline", "warn"));
document.addEventListener("visibilitychange", () => { note("page", document.hidden ? "Put in the background" : "Opened again", "debug"); if (document.hidden) send(true); });
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("button, a[href]");
  if (b && detail) note("click", b.dataset.ctl || b.dataset.act || b.id || b.className?.toString().split(" ")[0] || b.tagName, "debug");
}, true);
addEventListener("hashchange", () => note("page", `Opened ${location.hash.split("/").slice(0, 2).join("/")}`, "debug"));
/** Called once the first page is up. */
export function ready() {
  const nav = performance.getEntriesByType("navigation")[0];
  note("page", `Pulsar opened in ${((performance.now()) / 1000).toFixed(1)} s`, performance.now() > 8000 ? "warn" : "info", { html_ms: Math.round(nav?.responseEnd ?? 0), code_ms: Math.round(born), ready_ms: Math.round(performance.now()) });
  setTimeout(send, 1500);
}
export const connection = (up) => note("network", up ? "Live updates connected" : "Lost the live updates", up ? "info" : "warn");
setInterval(send, EVERY);
addEventListener("pagehide", () => send(true));
