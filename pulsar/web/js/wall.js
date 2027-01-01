// Lyrics across a whole screen: a TV, a second monitor, or this one (wall.html). It watches what's
// playing (?watch) without being one of your devices.

import { on as karaoke, sing, stop } from "./karaoke.js";
import { frames } from "./pace.js";

const $ = (s) => document.querySelector(s);
let token = "", spell = false, to = "";
try { token = localStorage.getItem("pulsar.token") || ""; spell = localStorage.getItem("pulsar.spelling") === "1"; to = localStorage.getItem("pulsar.translate") || ""; } catch {}
const id = crypto.randomUUID?.() ?? String(Math.random());
const head = { "Content-Type": "application/json", ...(token ? { "X-Pulsar-Token": token } : {}) };
const call = (path, body) => fetch(path, { method: "POST", headers: head, body: JSON.stringify(body ?? {}) }).then((r) => r.json()).catch(() => null);
const art = (url) => (/^\/api\//.test(url) ? url + (token ? `${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}` : "") : url);

let s = null, at = 0, lines = [], song = null, now = -2;
const position = () => (s ? s.position + (s.playing ? ((performance.now() - at) / 1000) * (s.speed ?? 1) : 0) : 0);
const words = $("#words");
const big = (text) => { words.replaceChildren(Object.assign(document.createElement("p"), { className: "big", textContent: text })); };

async function load(t) {
  song = t?.id;
  lines = [];
  now = -2;
  $("#title").textContent = t?.title ?? "Nothing playing";
  $("#artist").textContent = t?.artists?.join(", ") ?? "";
  document.title = t ? `${t.title}, lyrics` : "Pulsar lyrics";
  $("#cover").hidden = !t?.cover;
  if (t?.cover) $("#cover").src = art(t.cover);
  light(t?.cover ? art(t.cover) : null);
  big(t ? t.title : "Play something");
  if (!t) return;
  const r = await call("/api/lyrics", t);
  if (song !== t.id || r?.status !== "synced") return;  // no timed words: the title stays up
  const found = r.lines.filter((l, i, all) => l.text || (all[i + 1]?.t ?? 1e9) - l.t > 4);  // short gaps aren't worth a blank screen
  const spelled = spell ? (await call("/api/lyrics/spelling", { lines: found.map((l) => l.text) }))?.lines ?? [] : [];
  const meant = to ? (await call("/api/lyrics/translate", { lines: found.map((l) => l.text), to }))?.lines ?? [] : [];
  if (song !== t.id) return;
  lines = found;
  words.replaceChildren(...lines.map((l, i) => {
    const p = Object.assign(document.createElement("p"), { textContent: l.text || "♪" });
    if (spelled[i]) p.append(Object.assign(document.createElement("small"), { textContent: spelled[i] }));
    if (meant[i]) p.append(Object.assign(document.createElement("small"), { textContent: meant[i] }));
    return p;
  }));
  if (lines[0]?.t > 3) words.prepend(Object.assign(document.createElement("p"), { textContent: t.title })), lines = [{ t: 0, text: t.title }, ...lines];
  place();
}

function place() {
  const rows = [...words.children], pos = position() + 0.2;
  if (!lines.length) return;
  let i = -1;
  while (i + 1 < lines.length && lines[i + 1].t <= pos) i += 1;
  if (karaoke() && i >= 0 && lines[i].text) sing(rows[i], lines[i], lines[i + 1], pos);
  if (i === now) return;
  if (rows[now]) stop(rows[now]);
  now = i;
  const mid = Math.max(0, i), gap = innerHeight * 0.05;
  rows.forEach((p, k) => {
    p.className = k === i ? "now" : Math.abs(k - mid) === 1 ? "near" : "";
    p.toggleAttribute("hidden", Math.abs(k - mid) > 3);
  });
  let y = -rows[mid].offsetHeight / 2;
  rows[mid].style.setProperty("--y", y);
  for (let k = mid + 1, b = y + rows[mid].offsetHeight + gap; k < Math.min(rows.length, mid + 4); k++) { rows[k].style.setProperty("--y", b); b += rows[k].offsetHeight + gap; }
  for (let k = mid - 1, b = y - gap; k >= Math.max(0, mid - 3); k--) { b -= rows[k].offsetHeight; rows[k].style.setProperty("--y", b); b -= gap; }
}
setInterval(place, 150);
addEventListener("resize", () => { now = -2; place(); });

// ---- the light behind the words: three soft pieces of the cover, slowly turning ----
// [middle x and y, size, seconds one way, strength], sizes as parts of the screen
const BLOBS = [[0.2, 0.25, 1, 46, 0.85], [0.8, 0.8, 1, 61, 0.85], [0.52, 0.5, 0.72, 77, 0.6]];
const TINY = 8, SOFT = 48;
const still = matchMedia("(prefers-reduced-motion: reduce)");
let soft = null, drew = null;
/** The cover as a soft round patch of its colors, made once a song. */
async function light(url) {
  drew = url;
  const img = new Image();
  if (url) { img.src = url; await img.decode().catch(() => {}); }
  if (drew !== url) return;
  soft = null;
  if (img.naturalWidth) {
    const pad = (n) => Object.assign(document.createElement("canvas"), { width: n, height: n }), few = pad(TINY), g0 = few.getContext("2d");
    g0.imageSmoothingQuality = "high";
    g0.drawImage(img, 0, 0, TINY, TINY);
    soft = pad(SOFT);
    const g = soft.getContext("2d"), edge = g.createRadialGradient(SOFT / 2, SOFT / 2, 0, SOFT / 2, SOFT / 2, SOFT / 2);
    g.imageSmoothingQuality = "high";
    g.drawImage(few, 0, 0, SOFT, SOFT);
    edge.addColorStop(0.35, "#000");
    edge.addColorStop(1, "transparent");
    g.globalCompositeOperation = "destination-in";
    g.fillStyle = edge;
    g.fillRect(0, 0, SOFT, SOFT);
  }
  paint(performance.now());
}
function paint(now) {
  const c = $(".blobs"), g = c.getContext("2d"), w = c.width, h = c.height;
  g.clearRect(0, 0, w, h);
  if (!soft) return;
  BLOBS.forEach(([x, y, size, long, strong], i) => {
    const p = (now / 1000 / long + i * 0.3) % 2, t = p > 1 ? 2 - p : p, k = t * t * (3 - 2 * t), s = w * size * (1 + 0.25 * k);
    g.save();
    g.globalAlpha = strong;
    g.translate(w * (x + 0.12 * (i % 2 ? -k : k)), h * (y + 0.1 * (i % 2 ? -k : k)));
    g.rotate(k * 0.9);
    g.drawImage(soft, -s / 2, -s / 2, s, s);
    g.restore();
  });
}
// six times a second is as smooth as it needs to be, and it waits while a game is on
frames((now) => { if (soft && !still.matches && !document.hidden) paint(now); }, 6, { away: 6, game: 0 });
const busy = (on) => document.documentElement.toggleAttribute("data-gaming", !!on);
const here = ["127.0.0.1", "localhost"].includes(location.hostname);  // a TV doesn't have to hold back for the PC
if (here) fetch("/api/pc/watch", { headers: head }).then((r) => r.json()).then((r) => busy(r.gaming)).catch(() => {});

const q = new URLSearchParams({ client: id, name: "Lyrics on a screen", watch: "1", ...(token ? { token } : {}) });
new EventSource(`/api/events?${q}`).onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.state) { s = m.state; at = performance.now(); if (s.current?.id !== song || (!s.current && now === -2)) load(s.current); }
  else if (m.type === "position" && s) { s.position = m.position; s.playing = m.playing; at = performance.now(); }
  else if (m.type === "gaming" && here) busy(m.on);
};

// ---- the buttons hide while nobody moves the mouse, and the screen stays awake ----
let idle;
const awake = () => { document.body.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => document.body.classList.add("idle"), 3000); };
for (const ev of ["pointermove", "pointerdown", "keydown"]) addEventListener(ev, awake);
awake();
const stay = () => document.visibilityState === "visible" && navigator.wakeLock?.request("screen").catch(() => {});
stay();
document.addEventListener("visibilitychange", stay);
const full = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.().catch(() => {}));
const close = () => {
  if (window.pywebview) return call("/api/pc/wall");  // the app's own window: it closes it
  window.close();
  setTimeout(() => (history.length > 1 ? history.back() : (location.href = "./")), 200);  // not a window of its own
};
document.addEventListener("click", (e) => { const d = e.target.closest("[data-do]")?.dataset.do; if (d === "full") full(); if (d === "close") close(); });
document.addEventListener("dblclick", full);
document.addEventListener("keydown", (e) => {
  if (e.key === "f" || e.key === "F") full();
  else if (e.key === "Escape" && !document.fullscreenElement) close();
  else if (e.key === " ") { e.preventDefault(); call("/api/player/toggle"); }
});
