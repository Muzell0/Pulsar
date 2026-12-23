// Songs by how they sound: the mood picker, listening through a list, tuning the radio, and party playlists.

import { api, post } from "./api.js";
import { $, $$, esc, plural, toast, attempt, openDialog, coverHTML } from "./ui.js";
import * as store from "./store.js";

let ctx;  // { play, trackMenu }
export const init = (k) => { ctx = k; api("/api/party").then((r) => { party = r.lists; }).catch(() => {}); };

// ---------- listening ----------
let watching = null;
/** Pulsar works out how these songs sound, in the background. done() once it's through. */
export async function listen(tracks, done) {
  const r = await attempt(() => post("/api/sound/listen", { ids: tracks ? tracks.map((t) => t.id) : null }));
  if (!r) return;
  if (!r.running) return toast("Pulsar has listened to all of these it can. SoundCloud songs need a download first.");
  toast(`Listening to ${plural(r.total - r.done, "song")}, about ${Math.max(1, Math.round(((r.total - r.done) * 4) / 60))} min. You can keep using Pulsar.`);
  const here = location.hash;
  clearInterval(watching);
  watching = setInterval(async () => {
    const s = await api("/api/sound/listen").catch(() => null);
    if (!s || s.job?.running) return;
    clearInterval(watching);
    if (location.hash === here) done?.();
    toast("Pulsar listened to them all. Sort by, and Pick a mood, know them now.");
  }, 3000);
}

// ---------- parties ----------
let party = [];
export const partyRow = (href) => ({ text: "Mix it like a DJ", icon: "i-repeat", checked: party.includes(href), run: async () => {
  const on = !party.includes(href), r = await attempt(() => api("/api/party", { method: "PUT", body: { href, on } }));
  if (!r) return;
  party = r.lists;
  toast(on ? "Songs from here fade into each other with their beats lined up, when their tempos are close" : "Songs from here follow each other the usual way");
} });

// ---------- Tune the radio ----------
const KNOBS = [["new", "Artists you know", "New to you"], ["deep", "Hits", "Deep cuts"], ["loud", "Calm", "Loud"]];
export async function tuneRadio() {
  const now = await attempt(() => api("/api/sound/radio"));
  if (!now) return;
  const d = openDialog("radio-dialog", "radio-dialog");
  d.innerHTML = `<form method="dialog"><h2>Tune the radio</h2><p>For song radio, autoplay, smart shuffle and Recommended. In the middle, it's left to YouTube Music.</p>
    ${KNOBS.map(([k, a, b]) => `<div class="knob"><span>${a}</span><input type="range" data-k="${k}" min="-1" max="1" step="0.1" value="${now[k]}" aria-label="${a} to ${b.toLowerCase()}"><span>${b}</span></div>`).join("")}
    <p class="setting-sub">Calm and loud go by the songs of yours Pulsar has listened to, and by their artists for the rest.</p>
    <div class="dialog-actions"><button type="button" class="ghost" data-mid>All to the middle</button><button class="pill">Done</button></div></form>`;
  const all = $$("[data-k]", d), fill = (x) => x.style.setProperty("--fill", `${(Number(x.value) + 1) * 50}%`);
  const save = () => attempt(() => api("/api/sound/radio", { method: "PUT", body: Object.fromEntries(all.map((x) => [x.dataset.k, Number(x.value)])) }));
  all.forEach((x) => { fill(x); x.addEventListener("input", () => { if (Math.abs(x.value) < 0.15) x.value = 0; fill(x); }); x.addEventListener("change", save); });
  $("[data-mid]", d).addEventListener("click", () => { all.forEach((x) => { x.value = 0; fill(x); }); save(); });
  d.showModal();
}

// ---------- the mood picker ----------
const words = (x, y) => {
  const how = y > 0.75 ? "wild" : y > 0.55 ? "lively" : y > 0.35 ? "easygoing" : "calm", what = x > 0.75 ? "happy" : x > 0.55 ? "bright" : x > 0.35 ? "bittersweet" : "sad";
  return `${how[0].toUpperCase()}${how.slice(1)} and ${what}`;
};
export async function page(main, alive) {
  const d = await api("/api/sound/map");
  if (!alive()) return;
  const left = d.songs - d.heard;
  main.innerHTML = `<div class="page mood-page"><h1 class="page-title">Pick a mood</h1>
    ${d.dots.length < 5 ? `<p class="empty" style="padding-left:0">Pulsar has to listen to your songs first, to know which ones are calm and which ones are happy. It takes a few seconds a song and it's done once.</p>`
      : `<p>Point at how you feel. These are your own songs.</p>`}
    ${d.can && left > 0 ? `<div class="settings-row mood-listen"><button class="${d.dots.length < 5 ? "pill" : "ghost small"}" data-listen>${d.job?.running ? "Stop listening" : `Listen to ${d.heard ? "the other " : ""}${plural(left, "song")}`}</button><span data-how></span></div>`
      : !d.can ? `<p class="setting-sub">Listening needs ffmpeg, which isn't on this PC. <a href="#/settings">Settings</a> says how to get it.</p>` : ""}
    ${d.dots.length >= 5 ? `<div class="mood-pad" tabindex="0" role="application" aria-label="Mood. Arrow keys move, Enter plays."><canvas></canvas>
      <span class="t">Wild</span><span class="b">Calm</span><span class="l">Sad</span><span class="r">Happy</span><i class="mood-spot" hidden></i></div>
      <div class="mood-now" hidden><b></b><button class="pill" data-play>Play</button></div><ol class="mood-list"></ol>` : ""}</div>`;
  const b = $("[data-listen]", main);
  let timer = null;
  const progress = async () => {
    if (!alive()) return clearInterval(timer);
    const s = await api("/api/sound/listen").catch(() => null);
    if (!s?.job?.running || !alive()) { clearInterval(timer); if (alive()) page(main, alive); return; }
    $("[data-how]", main).textContent = `${s.job.done} of ${s.job.total}`;
    b.textContent = "Stop listening";
  };
  if (d.job?.running) { progress(); timer = setInterval(progress, 2500); }
  b?.addEventListener("click", async () => {
    if (timer) { await attempt(() => api("/api/sound/listen", { method: "DELETE" })); return; }
    if (await attempt(() => post("/api/sound/listen", {}))) { progress(); timer = setInterval(progress, 2500); }
  });
  const pad = $(".mood-pad", main);
  if (!pad) return;

  const canvas = $("canvas", pad), spot = $(".mood-spot", pad), box = $(".mood-now", main), list = $(".mood-list", main);
  let at = null, tracks = [], asked = 0;
  const color = (x, y, a) => `hsl(${Math.round(255 - x * 210 - (1 - Math.abs(x - 0.5) * 2) * 10)} ${Math.round(45 + y * 45)}% ${Math.round(48 + y * 14)}% / ${a})`;
  const draw = () => {
    const w = pad.clientWidth, h = pad.clientHeight, k = devicePixelRatio || 1, g = canvas.getContext("2d");
    canvas.width = w * k; canvas.height = h * k; g.scale(k, k);
    for (const [x, y] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      const f = g.createRadialGradient(x * w, (1 - y) * h, 0, x * w, (1 - y) * h, Math.hypot(w, h) * 0.62);
      f.addColorStop(0, color(x, y, 0.5)); f.addColorStop(1, color(x, y, 0));
      g.fillStyle = f; g.fillRect(0, 0, w, h);
    }
    for (const p of d.dots) {
      const near = at && Math.hypot(p.x - at[0], p.y - at[1]) < 0.16;
      g.fillStyle = near ? "#fff" : "rgba(255,255,255,.5)";
      g.beginPath(); g.arc(14 + p.x * (w - 28), 14 + (1 - p.y) * (h - 28), near ? 4 : 2.6, 0, 7); g.fill();
    }
  };
  const show = async () => {
    const n = ++asked, r = await attempt(() => api(`/api/sound/mood?x=${at[0].toFixed(3)}&y=${at[1].toFixed(3)}`));
    if (!r || n !== asked || !alive()) return;
    tracks = store.absorb(r.tracks);
    list.innerHTML = tracks.slice(0, 8).map((t, i) => `<li><button data-i="${i}">${coverHTML(t.cover)}<span><b>${esc(t.title)}</b><small>${esc((t.artists ?? []).join(", "))}</small></span></button></li>`).join("");
  };
  const move = (x, y) => {
    at = [Math.max(0, Math.min(1, x)), Math.max(0, Math.min(1, y))];
    spot.hidden = box.hidden = false;
    Object.assign(spot.style, { left: `calc(14px + ${at[0]} * (100% - 28px))`, top: `calc(14px + ${1 - at[1]} * (100% - 28px))`, "--c": color(at[0], at[1], 1) });
    $("b", box).textContent = words(...at);
    draw();
  };
  const from = (e) => { const r = pad.getBoundingClientRect(), z = r.width / pad.clientWidth; move((e.clientX - r.left - 14 * z) / (r.width - 28 * z), 1 - (e.clientY - r.top - 14 * z) / (r.height - 28 * z)); };
  pad.addEventListener("pointerdown", (e) => {
    pad.setPointerCapture(e.pointerId);
    from(e);
    pad.addEventListener("pointermove", from);
    const end = () => { pad.removeEventListener("pointermove", from); show(); };
    pad.addEventListener("pointerup", end, { once: true });
    pad.addEventListener("pointercancel", end, { once: true });
  });
  const play = (i = 0) => tracks.length && ctx.play(tracks, i, { source: null }, words(...at));
  pad.addEventListener("keydown", (e) => {
    const by = { ArrowUp: [0, 0.05], ArrowDown: [0, -0.05], ArrowLeft: [-0.05, 0], ArrowRight: [0.05, 0] }[e.key];
    if (e.key === "Enter" && at) { e.preventDefault(); return play(); }
    if (!by) return;
    e.preventDefault();
    e.stopPropagation();
    const [x, y] = at ?? [0.5, 0.5];
    move(x + by[0], y + by[1]);
    clearTimeout(pad.later);
    pad.later = setTimeout(show, 300);
  });
  $("[data-play]", main).addEventListener("click", () => play());
  list.addEventListener("click", (e) => { const i = e.target.closest("[data-i]")?.dataset.i; if (i) play(Number(i)); });
  new ResizeObserver(() => pad.isConnected && draw()).observe(pad);
}
