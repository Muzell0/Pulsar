// What this window or phone notices about itself: errors, slow answers, songs that take long to start,
// sound that stops, the page freezing. It goes to Pulsar's own list (pulsar/trace.py, Settings > Debugging)
// and nowhere else. Out of reach, it waits here until Pulsar answers again. The small things (a page opened, a
// button pressed) only stay in this window's memory, and are sent along when something goes wrong right after.

import { clientId, deviceName, getToken, onAnswer, preview } from "./api.js";

const KEY = "pulsar.trace", MOST = 200, EVERY = 6000, BEFORE = 90000, STEPS = 200;
let list = (() => { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch { return []; } })();
let just = [], detail = false, sending = false, lastSaid = "", repeats = 0;
const born = performance.now();

export function note(kind, what, level = "info", data = {}) {
  const e = { kind, what: String(what).slice(0, 600), level, page: (location.hash.split("/")[1] || "home").slice(0, 30), ...data, when: Date.now() };
  if (level === "debug" && !detail) { just.push(e); if (just.length > STEPS) just.shift(); return; }
  const said = `${kind}${what}`;
  if (said === lastSaid && ++repeats > 5) return;  // the same thing over and over is enough five times
  if (said !== lastSaid) { lastSaid = said; repeats = 0; }
  if (level === "error" || kind === "freeze") keep();
  list.push(e);
  if (list.length > MOST) list.splice(0, list.length - MOST);
  if (level === "error") setTimeout(send, 400);
}
/** Something went wrong, here or on the PC: what this window did in the last minute and a half belongs to it. */
export function keep() {
  const since = Date.now() - BEFORE;
  list.push(...just.filter((e) => e.when > since));
  just = [];
}

const about = () => ({
  browser: navigator.userAgent, window: `${innerWidth}x${innerHeight} at ${devicePixelRatio}`, installed: matchMedia("(display-mode: standalone)").matches || !!navigator.standalone,
  secure: isSecureContext, online: navigator.onLine, language: navigator.language, zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  design: document.documentElement.dataset.design || "", theme: document.documentElement.dataset.theme || "", touch: navigator.maxTouchPoints,
  memory_mb: memory(), memory_every_5_min: sizes.length > 1 ? sizes.slice(-12).join(" ") : undefined, network: navigator.connection?.effectiveType,
});

export async function send(leaving = false) {
  if (sending || !list.length || preview) return;
  sending = true;
  const batch = list.splice(0, 100);
  try {
    const headers = { "Content-Type": "application/json", "X-Pulsar-Client": clientId };
    if (getToken()) headers["X-Pulsar-Token"] = getToken();
    const r = await fetch("/api/debug/from", { method: "POST", headers, keepalive: leaving === true, body: JSON.stringify({ name: deviceName, about: about(), now: Date.now(), events: batch }) });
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
const GAVE_UP = { 1: "it was told to stop", 2: "the connection broke while the song came in", 3: "the song arrived damaged", 4: "the song didn't come, or this browser can't play that kind" };
let asked = 0, song = null, waits = 0;
/** A song was asked for: the clock runs until it's heard. */
export function wanted(id) { if (id !== song) { song = id; asked = performance.now(); waits = 0; } }
export function watchAudio(el, isMain) {
  const at = () => ({ song, seconds_in: Math.round(el.currentTime), ready: el.readyState });
  el.addEventListener("playing", () => {
    if (!isMain() || !asked) return;
    const ms = Math.round(performance.now() - asked);
    asked = 0;
    if (ms < 60000) note("sound", `Sound after ${(ms / 1000).toFixed(1)} s`, ms > 8000 ? "warn" : "info", { ms, song });
  });
  el.addEventListener("waiting", () => { if (isMain() && !asked && el.currentTime > 1 && ++waits <= 3) note("sound", "The music ran dry and waited for more", "warn", at()); });
  el.addEventListener("stalled", () => { if (isMain() && !el.paused) note("sound", "The song stopped arriving", "info", at()); });
  el.addEventListener("error", () => { if (el.getAttribute("src")) note("sound", `The player gave up: ${GAVE_UP[el.error?.code] ?? "it didn't say why"}`, isMain() ? "error" : "info", { ...at(), words: el.error?.message }); });
}

// ---- the page itself ----
/** What's on screen, for when it froze: which page is in every line already. */
const screen = () => ({ open: [...document.querySelectorAll("dialog[open]")].map((d) => d.id || d.className).join(", "), parts: document.getElementsByTagName("*").length });
const secs = (n) => `${(n / 1000).toFixed(1)} s`;
let busy = { ms: 0, times: 0, worst: 0 };
function stood(ms) {
  busy = { ms: busy.ms + ms, times: busy.times + 1, worst: Math.max(busy.worst, ms) };
  if (ms > 1000) note("freeze", `The page froze for ${secs(ms)}`, "warn", { ms: Math.round(ms), ...screen() });
}
const sees = (type, options, fn) => {
  if (!globalThis.PerformanceObserver?.supportedEntryTypes?.includes(type)) return false;
  new PerformanceObserver((l) => l.getEntries().forEach(fn)).observe({ type, ...options });
  return true;
};
if (!sees("longtask", {}, (e) => stood(e.duration))) {  // Safari and Firefox don't say: a clock that comes late does
  let was = performance.now(), shown = false;
  setInterval(() => { const now = performance.now(), late = now - was - 2000; was = now; if (shown && !document.hidden && late > 300) stood(late); shown = !document.hidden; }, 2000);
}
let answeredTap = 0;
sees("event", { durationThreshold: 304 }, (e) => {
  if (!e.interactionId || e.interactionId === answeredTap) return;
  answeredTap = e.interactionId;
  note("page", `A ${/^key/.test(e.name) ? "key" : "tap"} took ${secs(e.duration)} to show`, e.duration > 1000 ? "info" : "debug", { ms: Math.round(e.duration) });
});
setInterval(() => {  // one line a minute, however many there were
  if (busy.ms > 300) note("page", `The page was busy for ${secs(busy.ms)} of the last minute`, busy.ms > 5000 ? "info" : "debug", { times: busy.times, longest_ms: Math.round(busy.worst) });
  busy = { ms: 0, times: 0, worst: 0 };
}, 60000);

const sizes = [];
function memory() { return performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1e6) : undefined; }  // only Chrome, Edge and Pulsar's own window say
/** An hour of sizes (MB) that only go up: something isn't let go of. */
export const grows = (mb) => mb.length >= 12 && mb.slice(-12).every((n, i, l) => !i || n > l[i - 1] * 0.97) && mb.at(-1) > mb.at(-12) * 1.5 && mb.at(-1) - mb.at(-12) > 80;
setInterval(() => {
  const mb = memory();
  if (!mb) return;
  sizes.push(mb);
  if (sizes.length > 48) sizes.shift();
  if (grows(sizes)) { note("page", `This window keeps needing more memory: ${sizes.at(-12)} MB an hour ago, ${mb} MB now`, "warn", screen()); sizes.length = 0; }
}, 5 * 60000);

addEventListener("online", () => note("network", "Back online"));
addEventListener("offline", () => note("network", "This device went offline", "warn"));
document.addEventListener("visibilitychange", () => { note("page", document.hidden ? "Put in the background" : "Opened again", "debug"); if (document.hidden) send(true); });
/** A button by the name it has in the code: what it says can be a song or a friend. */
function nameOf(b) {
  const d = b.dataset, own = d.ctl || d.act || b.id || Object.keys(d).find((k) => !["i", "id", "n"].includes(k)) || b.className?.toString().split(" ")[0] || b.tagName.toLowerCase();
  const to = b.getAttribute("href")?.match(/^#\/[\w-]*/)?.[0], within = b.parentElement?.closest("[id]")?.id;
  return `${own}${to ? ` to ${to}` : ""}${within ? ` in ${within}` : ""}`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("button, a[href], input, select, summary");
  if (b) note("click", `Pressed ${nameOf(b)}`, "debug");
}, true);
addEventListener("hashchange", () => note("page", `Opened ${location.hash.split("/").slice(0, 2).join("/")}`, "debug"));
navigator.serviceWorker?.addEventListener("message", (e) => e.data?.trace && note("page", `Keeping Pulsar on this device: ${e.data.trace}`, "error", { stack: e.data.stack }));  // sw.js
/** Called once the first page is up. */
export function ready() {
  const nav = performance.getEntriesByType("navigation")[0];
  note("page", `Pulsar opened in ${((performance.now()) / 1000).toFixed(1)} s`, performance.now() > 8000 ? "warn" : "info", { html_ms: Math.round(nav?.responseEnd ?? 0), code_ms: Math.round(born), ready_ms: Math.round(performance.now()) });
  setTimeout(send, 1500);
}
let gone = 0;
export function connection(up) {
  if (!up) {
    if (!gone) note("network", "Lost the live updates from your PC", "warn");
    gone ||= Date.now();
  } else if (gone) {
    const s = Math.round((Date.now() - gone) / 1000);
    gone = 0;
    note("network", `Live updates are back after ${s < 90 ? `${s} s` : `${Math.round(s / 60)} min`}`, "info", { seconds: s });
  }
}
setInterval(send, EVERY);
addEventListener("pagehide", () => send(true));
