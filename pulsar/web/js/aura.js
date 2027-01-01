// The colors of the song that's playing, everywhere they're used: the whole app dressed in them (Customize >
// "The whole app in the cover's colors"), the big card on Home with its living ring, and the pictures the
// player looks (players.js) and the lyric styles (cinema.js) draw with.

import { frames } from "./pace.js";
import { $, art, artists, esc } from "./ui.js";
import { readable, tintOf } from "./tint.js";
import { colorsFor, colorsIn } from "./worlds.js";
import { bands } from "./scenes.js";
import { look, lookSwitch, luminance, motion, setLook, themeOf, wearSong, useFinish, FINISHES } from "./theme.js";
import * as store from "./store.js";

const PLAIN = [{ h: 252, s: 0.6, l: 0.6 }, { h: 190, s: 0.7, l: 0.6 }, { h: 320, s: 0.6, l: 0.6 }];
let ctx = { state: () => null, hear: () => ({}), stage: () => {}, surprise: () => {} };
let now = { id: null, cover: null, colors: PLAIN, found: null };
export const current = () => now;
export function init(c) { ctx = { ...ctx, ...c }; }

const picture = (src, cors) => new Promise((ok, no) => { const i = new Image(); if (cors) i.crossOrigin = "anonymous"; i.onload = () => ok(i); i.onerror = no; i.src = src; });
/** Three colors that go together out of what's in a cover: its own, then neighbors where it has fewer. */
export function three(found) {
  const by = [...found].sort((a, b) => b.s * (0.35 + Math.sqrt(b.share)) * (1 - Math.abs(b.l - 0.5)) - a.s * (0.35 + Math.sqrt(a.share)) * (1 - Math.abs(a.l - 0.5)));
  const far = (a, b) => Math.min(Math.abs(a.h - b.h), 360 - Math.abs(a.h - b.h)), first = by[0] ?? PLAIN[0];
  if (first.s < 0.14) return [{ h: 215, s: 0.12, l: 0.7 }, { h: 230, s: 0.18, l: 0.6 }, { h: 200, s: 0.1, l: 0.8 }];  // a black and white cover stays quiet
  const out = [{ ...first, s: Math.max(0.45, first.s) }];
  for (const c of by) if (out.length < 3 && c.s > 0.22 && c.share > 0.015 && out.every((o) => far(o, c) > 24)) out.push({ ...c, s: Math.max(0.45, c.s) });
  for (const turn of [38, -46]) if (out.length < 3) out.push({ h: (first.h + turn + 360) % 360, s: out[0].s, l: first.l });
  return out;
}
const seen = new Map();
/** The picture (one that can be drawn and read) and the colors of a song's cover. */
export function of(t) {
  const url = t?.cover;
  if (!url) return Promise.resolve({ cover: null, colors: PLAIN, found: null });
  if (seen.has(url)) return seen.get(url);
  const p = (async () => {
    const cover = await picture(art(url), /^https:/.test(url)).catch(() => picture(readable(art(url)))).catch(() => null);  // straight from where it lives, or through Pulsar
    if (!cover) return { cover: null, colors: PLAIN, found: null };
    const c = document.createElement("canvas"), g = c.getContext("2d", { willReadFrequently: true });
    c.width = c.height = 56;
    try { g.drawImage(cover, 0, 0, 56, 56); const found = colorsIn(g.getImageData(0, 0, 56, 56).data); return { cover, colors: three(found), found }; } catch { return { cover, colors: PLAIN, found: null }; }
  })();
  seen.set(url, p);
  if (seen.size > 8) seen.delete(seen.keys().next().value);  // pictures are big: only the last few stay
  return p;
}

/** A new song started. */
export async function follow(t) {
  const id = t?.id ?? null;
  if (id === now.id) return;
  now = { ...now, id };
  const got = await of(t);
  if (now.id !== id) return;
  now = { id, ...got };
  paint();
  drawCard();
}
function paint() {
  const root = document.documentElement;
  now.colors.forEach((c, i) => root.style.setProperty(`--c${i + 1}`, `hsl(${Math.round(c.h)} ${Math.round(Math.min(1, c.s * 1.1) * 100)}% 62%)`));
  const t = themeOf(), pale = t.mine ? luminance(t.colors.night) > 0.5 : !!t.light;
  wearSong(lookSwitch("flood") && now.found && !matchMedia("(prefers-contrast: more)").matches && !look().contrast ? colorsFor(now.found, pale ? "light" : "bold") : null);
}
addEventListener("pulsar:theme", () => { paint(); arrange(); });

// ---------- Home: what's playing, big ----------
let card = null, stop = null, level = new Float32Array(32);
export const wanted = () => lookSwitch("banner");
/** Puts it at the top of Home. */
export function home(page, hello) {
  stop?.();
  card = stop = null;
  if (!page) return;
  const el = document.createElement("section");
  el.className = "aura-card";
  el.setAttribute("aria-label", "Playing now");
  el.innerHTML = `<canvas class="aura-lights" aria-hidden="true"></canvas><canvas class="aura-ring" aria-hidden="true"></canvas>
    <div class="aura-words"><h1></h1><h2></h2><p></p><div class="aura-buttons">
      <button class="aura-play" data-ctl="play"><svg aria-hidden="true"><use href="#i-play"/></svg><span>Play</span></button>
      <button class="aura-btn" data-aura="page"><svg aria-hidden="true"><use href="#i-full"/></svg>Open it</button>
      <button class="aura-btn" data-aura="surprise"><svg aria-hidden="true"><use href="#i-dice"/></svg>Surprise me</button>
      <button class="aura-btn round" data-aura="like" aria-label="Like"><svg aria-hidden="true"><use href="#i-heart"/></svg></button></div></div>`;
  $("h1", el).textContent = hello;
  el.onclick = (e) => { const b = e.target.closest("[data-aura]")?.dataset.aura; if (b === "page") location.hash = "#/player"; if (b === "surprise") ctx.surprise(); if (b === "like") store.toggleLike(ctx.state()?.current); };
  page.prepend(el);
  card = el;
  arrange();
  dispatchEvent(new Event("pulsar:buttons"));
}
function arrange() {
  if (!card?.isConnected) { stop?.(); stop = null; return; }
  const on = wanted() && !!ctx.state()?.current;
  card.hidden = !on;
  card.parentElement.classList.toggle("has-aura", on);
  if (!on) { stop?.(); stop = null; return; }
  drawCard();
  stop ??= run(card);
}
export function drawCard() {
  if (!card?.isConnected) return;
  const s = ctx.state(), t = s?.current;
  if (!t !== card.hidden) return arrange();
  if (!t || card.hidden) return;
  $("h2", card).textContent = t.title;
  $("p", card).textContent = artists(t);
  $(".aura-play span", card).textContent = s.playing ? "Pause" : "Play";
  const like = $("[data-aura=like]", card), liked = store.liked.has(t.id);
  like.setAttribute("aria-pressed", String(liked));
  like.setAttribute("aria-label", liked ? "Liked" : "Like");
}
/** Draws the lights and the ring while the card can be seen, 30 times a second at most. */
function run(el) {
  let on = true, inView = true, last = 0, still = 0, tools = null, owed = 0, turn = 0;
  const watch = new IntersectionObserver(([e]) => { inView = e.isIntersecting; });
  watch.observe(el);
  import("./players.js").then((m) => { tools = { ring: m.ring(), lights: m.curtains() }; });
  const step = (at) => {
    if (!on) return;
    if (!el.isConnected) { stop?.(); stop = null; return; }
    if (!tools || !inView || document.hidden) return;
    const dt = Math.min(0.06, (at - last) / 1000), heard = ctx.hear(), move = motion() === "full";
    last = at;
    if (!move || !heard.playing) { if (still > 40 && still++ % 30) return; still++; } else still = 0;  // paused: it settles, then hardly costs anything
    bands(move ? heard.bins : null, move ? heard : { playing: false }, level);
    const x = { cover: now.cover, colors: now.colors, pos: heard.pos, dur: heard.dur, next: [] };
    const paintOn = (c, k, f) => { const w = Math.round(c.clientWidth * k), h = Math.round(c.clientHeight * k); if (!w || !h) return; if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } const g = c.getContext("2d"); g.clearRect(0, 0, w, h); f(g, w, h); };
    owed += heard.playing && move ? dt : move ? dt * 0.3 : 0;
    if (turn++ % 2 === 0) {  // soft and slow: half as often looks the same
      const since = owed;
      owed = 0;
      paintOn($(".aura-lights", el), 0.4, (g, w, h) => tools.lights(g, 0, -h * 0.05, w, h * 1.15, level, since, now.colors, 0.95));
    }
    paintOn($(".aura-ring", el), Math.min(1.5, devicePixelRatio || 1), (g, w, h) => tools.ring(g, w / 2, h / 2, Math.min(w, h) * 0.315, level, dt, x, !move));
  };
  const end = frames(step, 30, { away: 12 });
  return () => { on = false; end(); watch.disconnect(); };
}

/** Once, after the update that brought it: there's a new look to try. */
export function offer(toast) {
  try {
    if (localStorage.getItem("pulsar.nebula.told") || !localStorage.getItem("pulsar.look")) return;
    localStorage.setItem("pulsar.nebula.told", "1");
  } catch { return; }
  const before = look(), f = FINISHES.find((x) => x.id === "nebula");
  toast("New look: Nebula. The whole app takes on each cover's colors", { action: "Try it", run: () => { useFinish(f); toast("You're wearing Nebula. More in Settings, Customize", { action: "Go back", run: () => setLook(before) }); } });
}
