// Words that float over other things (float.html): lyrics on the desktop (?as=lyrics), a line over the taskbar
// (?as=taskbar) and the box for a stream (?as=overlay). It watches what's playing without being a device.

import { on as karaoke, sing, stop } from "./karaoke.js";

const $ = (s) => document.querySelector(s), root = document.documentElement;
const ask = new URLSearchParams(location.search), as = ["lyrics", "taskbar", "overlay"].find((x) => x === ask.get("as")) ?? "lyrics";
const COLORS = ["#ffffff", "beam", "#ffd75e", "#ff8fb8", "#8fd3ff", "#9df5a8"];
let token = ask.get("token") || "", mine = { size: 1, color: 0 };
try {
  token ||= localStorage.getItem("pulsar.token") || "";
  mine = { ...mine, ...JSON.parse(localStorage.getItem(`pulsar.float.${as}`) || "{}") };
  if (as !== "overlay") {
    const look = JSON.parse(localStorage.getItem("pulsar.look.css") || "null");
    for (const k in look?.vars ?? {}) root.style.setProperty(k, look.vars[k]);
  }
} catch {}
const hex = (v) => /^[0-9a-f]{3,8}$/i.test(v ?? "") && `#${v}`;
// The box for a stream carries its look in its address: OBS has a browser of its own that never saw yours.
for (const [k, v] of [["--beam", hex(ask.get("beam"))], ["--night", hex(ask.get("back"))], ["--star", hex(ask.get("text"))], ["--corner", /^\d{1,2}$/.test(ask.get("corner") ?? "") && `${ask.get("corner")}px`], ["--font", /^[\w ]{1,40}$/.test(ask.get("font") ?? "") && `"${ask.get("font")}"`]]) if (v) root.style.setProperty(k, v);
document.body.dataset.as = as;
document.body.dataset.box = ["card", "bar", "words"].find((x) => x === ask.get("box")) ?? "card";
document.body.classList.toggle("no-words", ask.get("words") === "0");

function look() {
  root.style.setProperty("--size", mine.size);
  root.style.setProperty("--ink", COLORS[mine.color] === "beam" ? "var(--beam, #1ed760)" : COLORS[mine.color]);
  try { localStorage.setItem(`pulsar.float.${as}`, JSON.stringify(mine)); } catch {}
}
if (as !== "overlay") look();

const id = crypto.randomUUID?.() ?? String(Math.random());
const call = (path, body) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", ...(token ? { "X-Pulsar-Token": token } : {}) }, body: JSON.stringify(body ?? {}) }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
const art = (url) => (/^\/api\//.test(url) ? url + (token ? `${url.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}` : "") : url);

let s = null, at = 0, lines = [], song = null, now = -2;
const position = () => (s ? s.position + (s.playing ? ((performance.now() - at) / 1000) * (s.speed ?? 1) : 0) : 0);

function draw() {
  const t = s?.current;
  document.body.classList.toggle("playing", !!s?.playing);
  document.body.classList.toggle("nothing", !t || (as === "overlay" && !s.playing && ask.get("paused") !== "1"));
  $('[data-do="toggle"]').textContent = s?.playing ? "❚❚" : "▶";
  if (t?.id === song) return;
  song = t?.id;
  lines = [];
  now = -2;
  $("#title").textContent = t?.title ?? "";
  $("#artist").textContent = t?.artists?.join(", ") ?? "";
  $("#cover").hidden = !t?.cover;
  if (t?.cover) $("#cover").src = art(t.cover);
  $("main").animate?.([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 450, easing: "cubic-bezier(.2,.8,.2,1)" });
  if (t) call("/api/lyrics", t).then((r) => { if (song === t.id && r?.status === "synced") { lines = r.lines; now = -2; } });
  tick();
}
const put = (el, text) => { if (el.textContent !== text || el.dataset.sung) { stop(el); delete el.dataset.sung; el.textContent = text; } };
function tick() {
  const t = s?.current, pos = position() + 0.15, dur = t?.duration || 0;
  $("#fill").style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  let i = -1;
  while (i + 1 < lines.length && lines[i + 1].t <= pos) i += 1;
  const line = $("#line"), next = lines[i + 1];
  if (i !== now) {
    now = i;
    // before the first line, in a long gap, or without timed words: the song itself
    put(line, lines[i]?.text || (as === "overlay" ? "" : t ? `♪ ${t.title}` : "Pulsar"));
    put($("#after"), next?.text ?? (lines.length ? "" : t?.artists?.join(", ") ?? ""));
    line.animate?.([{ opacity: 0.2, transform: "translateY(35%)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: "ease-out" });
  }
  if (karaoke() && lines[i]?.text) { sing(line, lines[i], next, pos); line.dataset.sung = "1"; }
}
setInterval(tick, 120);

const q = new URLSearchParams({ client: id, name: { lyrics: "Lyrics on the desktop", taskbar: "Lyrics on the taskbar", overlay: "Stream overlay" }[as], watch: "1", ...(token ? { token } : {}) });
new EventSource(`/api/events?${q}`).onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.state) { s = m.state; at = performance.now(); draw(); }
  else if (m.type === "position" && s) { s.position = m.position; s.playing = m.playing; at = performance.now(); draw(); }
};
const DO = {
  smaller: () => { mine.size = Math.max(0.6, mine.size - 0.1); look(); },
  bigger: () => { mine.size = Math.min(2, mine.size + 0.1); look(); },
  color: () => { mine.color = (mine.color + 1) % COLORS.length; look(); },
  toggle: () => call("/api/player/toggle"),
  close: async () => { if (!(await call(`/api/pc/float/${as}`))) window.close(); },
};
document.addEventListener("click", (e) => DO[e.target.closest("[data-do]")?.dataset.do]?.());
