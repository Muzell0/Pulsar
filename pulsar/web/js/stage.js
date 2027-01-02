// The player, big: on its own page (#/player) or over the whole screen (the F key, or the button at the right of the
// player bar). What fills it is yours to pick: the cover, a little world around it (players.js), something drawn
// from the music (scenes.js), an old player (gadgets.js), or the words in one of many styles (cinema.js).

import { $, $$, art, artists, clock, esc, openDialog, sizesOf } from "./ui.js";
import { current as lyricsOf, currentLine } from "./nowlyrics.js";
import { SCENES, bands, play } from "./scenes.js";
import { motion } from "./theme.js";
import * as aura from "./aura.js";
import { later } from "./later.js";
import * as store from "./store.js";

let el = null, idle, hear = () => ({}), again = () => {}, seek = () => {}, loud = () => {}, last = null, page = null;
let stopScene = null, gadget = null, words = null, wordsFor = "", looks = null, styles = null, gadgets = null;
export const heard = () => hear();
export const init = (ask, go, setVolume) => { hear = ask; seek = go; loud = setVolume; };

// ---------- what fills it ----------
const KEY = "pulsar.scene", WORDS = "cine:";
const isWords = (id) => id.startsWith(WORDS);
/** Every choice on one side, in order: [id, name]. */
const list = (side) => (side === "words" ? Object.entries(styles?.STYLES ?? {}).map(([k, s]) => [WORDS + k, s.name])
  : [["", "Cover"], ["big", "Big cover"], ...Object.entries(looks?.LOOKS ?? {}).map(([k, [n]]) => [k, n]), ...Object.entries(SCENES).map(([k, [n]]) => [k, n]), ...Object.entries(gadgets?.GADGETS ?? {}).map(([k, g]) => [k, g.name])]);
const kept = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
function scene() {
  const id = kept() ?? (page ? `${WORDS}beside` : "big");
  return list(isWords(id) ? "words" : "players").some(([x]) => x === id) ? id : "";
}
const load = async () => { [looks, styles, gadgets] = await Promise.all([looks ?? import("./players.js"), styles ?? import("./cinema.js"), gadgets ?? later("gadgets")]); };
function pick(id) {
  try { localStorage.setItem(KEY, id); localStorage.setItem(`${KEY}.${isWords(id) ? "words" : "players"}`, id); } catch {}
  show();
  if (last) draw(last);
}
const step = (by) => { const all = list(isWords(scene()) ? "words" : "players"), at = all.findIndex(([id]) => id === scene()); pick(all[(at + by + all.length) % all.length][0]); };
/** V: the next one. Shift+V: the one before. */
export const nextScene = (back = false) => step(back ? -1 : 1);

let next = [], nextFor = "";
/** What a look draws with: the song, its colors and the covers that come after it. */
function facts() {
  const h = hear(), a = aura.current(), t = last?.current;
  return { cover: a.cover, colors: a.colors, next, pos: h.pos, dur: h.dur, title: t?.title ?? "", artist: t ? artists(t) : "" };
}
const small = (url) => { const all = sizesOf(url); return all ? all[Math.min(1, all.length - 1)][0] : url; };
const upNext = (state, n) => [...new Set((state?.queue ?? []).slice((state?.index ?? 0) + 1).map((t) => t.cover).filter((c) => c && c !== state.current?.cover))].slice(0, n);
function loadNext(state) {
  const want = upNext(state, 7), key = want.join();
  if (key === nextFor) return;
  nextFor = key;
  Promise.all(want.map((u) => new Promise((ok) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => ok(null); i.src = art(small(u)); }))).then((all) => { if (nextFor === key) next = all.filter(Boolean); });
}

function show() {
  stopScene?.();
  gadget?.stop();
  words?.stop();
  stopScene = gadget = words = null;
  wordsFor = "";
  if (!el) return;
  const id = isOpen() ? scene() : "", canvas = $(".stage-canvas", el), box = $(".stage-gadget", el), cine = $(".cine", el);
  const look = looks?.LOOKS[id], old = gadgets?.GADGETS[id], drawn = !!(SCENES[id] || look);
  el.dataset.kind = isWords(id) ? "words" : drawn ? "scene" : old ? "gadget" : "";
  el.dataset.view = id;
  look ? (el.dataset.own = "") : delete el.dataset.own;
  canvas.hidden = !drawn;
  box.hidden = !old;
  cine.hidden = !isWords(id);
  if (SCENES[id]) stopScene = play(canvas, id, hear);
  if (look) stopScene = play(canvas, id, hear, () => { const one = look[1](); return (g, w, h, b, dt) => one(g, w, h, b, dt, facts()); });
  if (old) gadget = gadgets.open(box, id, hear);
  if (isWords(id)) words = styles.show(cine, id.slice(WORDS.length), hear, { seek, small, calm: motion() !== "full" });
  if (!isOpen()) return;
  window.dispatchEvent(new Event("pulsar:buttons"));
  const side = isWords(id) ? "words" : "players", all = list(side);
  $(".stage-pick span", el).textContent = all.find(([x]) => x === id)?.[1] ?? "Cover";
  $$("[data-side]", el).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.side === side)));
  $(".stage-dots div", el).innerHTML = all.map(([x, n]) => `<button type="button" data-view="${x}" aria-label="${esc(n)}" title="${esc(n)}"${x === id ? ' aria-current="true"' : ""}></button>`).join("");
}

// ---------- all of them at once ----------
export async function choose() {
  await load();
  const d = openDialog("stage-all", "stage-all"), now = scene();
  const tile = ([id, name], cls = "") => `<button type="button" class="view-tile ${cls}" data-view="${id}"${id === now ? ' aria-current="true"' : ""}>`;
  const wordTile = ([id, name]) => `${tile([id, name], "for-words")}<span class="view-pic cine-${id.slice(5)}"><b>${esc(styles.STYLES[id.slice(5)].sample ?? "la la")}</b></span><small>${esc(name)}</small></button>`;
  const lookTile = ([id, name]) => `${tile([id, name])}<span class="view-pic">${SCENES[id] || looks.LOOKS[id] ? `<canvas width="240" height="150" data-paint="${id}"></canvas>` : `<img alt="" src="${esc(last?.current?.cover ? art(small(last.current.cover)) : "")}"${last?.current?.cover ? "" : " hidden"}>${gadgets.GADGETS[id] ? '<i></i>' : ""}`}</span><small>${esc(name)}</small></button>`;
  const players = list("players"), old = players.filter(([id]) => gadgets.GADGETS[id]);
  d.innerHTML = `<div class="view-head"><h2>What fills the player</h2><button class="icon-btn" data-close aria-label="Close"><svg><use href="#i-x"/></svg></button></div>
    <h3>Lyrics</h3><div class="view-grid">${list("words").map(wordTile).join("")}</div>
    <h3>Players</h3><div class="view-grid">${players.filter(([id]) => !gadgets.GADGETS[id]).map(lookTile).join("")}</div>
    <h3>Old players</h3><div class="view-grid">${old.map(lookTile).join("")}</div>`;
  d.onclick = (e) => { const b = e.target.closest("[data-view]"); if (b) { d.close(); pick(b.dataset.view); } else if (e.target === d || e.target.closest("[data-close]")) d.close(); };
  d.showModal();
  $("[aria-current]", d)?.scrollIntoView({ block: "center" });
  // real pictures of each, a few moments in, one after the other so the list opens at once
  const level = new Float32Array(32), x = facts();
  for (const c of $$("canvas", d)) {
    await new Promise((ok) => setTimeout(ok));
    if (!d.open) return;
    const id = c.dataset.paint, one = (looks.LOOKS[id] ?? SCENES[id])[1](), g = c.getContext("2d");
    for (let i = 0; i < 45; i++) { bands(null, { loud: 0.7, pos: i / 15, bpm: 120 }, level); one(g, 240, 150, level, 1 / 15, SCENES[id] ? aura.current().colors[0].h : { ...x, pos: 60, dur: 200 }); }
  }
}

const HTML = `
  <img class="stage-back" alt="" aria-hidden="true">
  <canvas class="stage-canvas" hidden aria-hidden="true"></canvas>
  <div class="stage-dim" aria-hidden="true"></div>
  <div class="stage-gadget" hidden></div>
  <div class="cine" hidden></div>
  <div class="stage-top">
    <div class="stage-side" role="group" aria-label="What fills the screen"><button type="button" data-side="players" aria-pressed="true">Player</button><button type="button" data-side="words" aria-pressed="false">Lyrics</button></div>
    <button class="stage-pick" aria-haspopup="dialog" title="All of them (V is the next one)"><svg aria-hidden="true"><use href="#i-pulsar"/></svg><span>Cover</span></button>
  </div>
  <div class="stage-vol"><button class="icon-btn" aria-label="Mute" title="Mute"><svg><use href="#i-volume"/></svg></button><input type="range" min="0" max="1" step="0.01" aria-label="Volume"></div>
  <button class="icon-btn stage-big" aria-label="Fill the screen" title="Fill the screen (F)"><svg><use href="#i-full"/></svg></button>
  <button class="icon-btn stage-x" aria-label="Close full screen" title="Close (Esc)"><svg><use href="#i-x"/></svg></button>
  <div class="stage-song">
    <img class="stage-art" alt="">
    <div class="stage-text"><h2></h2><p class="stage-artist"></p><button class="icon-btn stage-like" aria-label="Like" aria-pressed="false"><svg><use href="#i-heart"/></svg></button><p class="stage-line" aria-live="off"></p></div>
  </div>
  <div class="stage-foot">
    <div class="stage-progress"><span></span><div><i></i></div><span></span></div>
    <div class="buttons">
      <button class="icon-btn" data-ctl="shuffle" aria-label="Shuffle"><svg><use href="#i-shuffle"/></svg></button>
      <button class="icon-btn" data-ctl="prev" aria-label="Previous"><svg><use href="#i-prev"/></svg></button>
      <button class="play-btn" data-ctl="play" aria-label="Play"><svg><use href="#i-play"/></svg></button>
      <button class="icon-btn" data-ctl="next" aria-label="Next"><svg><use href="#i-next"/></svg></button>
      <button class="icon-btn" data-ctl="repeat" aria-label="Repeat" data-mode="off"><svg><use href="#i-repeat"/></svg><i class="one">1</i></button>
    </div>
    <p class="stage-next"></p>
  </div>
  <div class="stage-dots"><button class="icon-btn" data-step="-1" aria-label="The one before" title="The one before (Shift+V)"><svg><use href="#i-chev-left"/></svg></button><div></div><button class="icon-btn" data-step="1" aria-label="The next one" title="The next one (V)"><svg><use href="#i-chev-right"/></svg></button></div>`;

export const isOpen = () => !!el && !el.hidden && el.isConnected;
/** Over everything, not just on its page. */
export const isFull = () => isOpen() && !el.classList.contains("docked");

export function draw(state) {
  last = state;
  if (!isOpen()) return;
  gadget?.draw(state);
  loadNext(state);
  const t = state?.current, after = state?.queue?.[state.index + 1];
  for (const img of [$(".stage-back", el), $(".stage-art", el)]) {
    img.hidden = !t?.cover;
    if (t?.cover && img.dataset.of !== t.cover) { img.dataset.of = t.cover; img.src = art(t.cover); }
  }
  $("h2", el).textContent = t?.title ?? "Nothing playing";
  $(".stage-artist", el).textContent = t ? artists(t) : "";
  $(".stage-next", el).textContent = after ? `Next: ${after.title} by ${artists(after)}` : "";
  $(".stage-like", el).hidden = !t;
  $(".stage-like", el).setAttribute("aria-pressed", String(!!t && store.liked.has(t.id)));
  sing();
}
/** Gives the lyric style its words, once they're there. */
function sing() {
  if (!words) return;
  const t = last?.current, got = t ? lyricsOf(t.id) : { status: "none" }, key = `${t?.id}:${got ? got.status : "?"}`;
  if (key === wordsFor) return;
  wordsFor = key;
  words.song(t, got?.status === "synced" ? got.lines : null, upNext(last, 12));
  $(".cine", el).dataset.note = !t || !got || got.status === "synced" ? "" : got.status === "instrumental" ? "An instrumental, so there's nothing to sing" : got.status === "plain" ? "These lyrics have no timing, so the words can't follow the song" : "No lyrics for this one yet";
}

// ---------- volume: the same one as in the player bar ----------
let level = 1, before = 0.5, fixed = false;
/** value: 0 to 1. cant: this device doesn't let a web app change it (iPhones). */
export function volume(value, cant = false) {
  const moved = Math.abs(value - level) > 0.001;
  level = value;
  fixed = cant;
  if (value > 0) before = value;
  if (isOpen()) drawVolume(moved);
}
function drawVolume(moved = false) {
  const box = $(".stage-vol", el), input = $("input", box), mute = $("button", box), say = level > 0 ? "Mute" : "Sound on";
  box.hidden = fixed;
  input.value = level;
  input.style.setProperty("--fill", level ? `calc(6px + (100% - 12px) * ${Number(level).toFixed(4)})` : "0%");
  box.classList.toggle("is-off", !level);
  mute.setAttribute("aria-label", say);
  mute.title = say;
  if (moved) wake();  // changed with the keyboard or another device: show it
}

export function tick(pos, dur) {
  if (!isOpen()) return;
  gadget?.tick(pos, dur);
  sing();
  const [a, b] = el.querySelectorAll(".stage-progress span");
  a.textContent = clock(pos);
  b.textContent = clock(dur);
  $(".stage-progress i", el).style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  const line = $(".stage-line", el), text = currentLine(pos);
  if (line.textContent !== text) line.textContent = text;
}

// ---------- from the small cover to the big one, and back ----------
const seen = (x) => { const r = x?.getBoundingClientRect(); return r?.width && r.bottom > 0 && r.top < innerHeight && x.checkVisibility?.({ opacityProperty: true, visibilityProperty: true }) !== false ? r : null; };
const smallCover = () => seen($("#np-art")) ?? seen($("#bar-art"));
const EASE = "cubic-bezier(.2, .8, .2, 1)";
/** How to draw `from` so that it sits exactly where `to` is. zoom: the page's own (Settings > Text size). */
export const landOn = (from, to, zoom = 1) => `translate(${(to.left - from.left) / zoom}px, ${(to.top - from.top) / zoom}px) scale(${to.width / from.width})`;
function grow(from) {
  const pic = $(".stage-art", el), to = from && seen(pic);
  if (!to || motion() !== "full") return;
  const t = { duration: 520, easing: EASE };
  pic.animate([{ transformOrigin: "0 0", transform: landOn(to, from, el.currentCSSZoom) }, { transformOrigin: "0 0", transform: "none" }], t);
  el.animate([{ backgroundColor: "transparent" }, {}], t);
  for (const x of el.querySelectorAll(".stage-back, .stage-top, .stage-vol, .stage-x, .stage-text, .stage-foot, .stage-dots")) x.animate([{ opacity: 0 }, {}], t);
}
/** A copy of the cover flies back while the page is already there again. */
async function shrink(pic, was, windowed) {
  if (!was || motion() !== "full" || !smallCover()) return;
  const z = document.documentElement.currentCSSZoom ?? 1, back = document.createElement("div"), fly = pic.cloneNode();
  back.className = "stage-away";
  Object.assign(fly.style, { left: `${was.left / z}px`, top: `${was.top / z}px`, width: `${was.width / z}px` });
  back.append(fly);
  document.body.append(back);
  const t = { duration: 380, easing: EASE, fill: "forwards" };
  back.style.backgroundColor = "#000";
  await windowed;  // the small cover is only in its place once the window is
  const to = smallCover();
  if (!to) return back.remove();
  back.animate([{ backgroundColor: "#000" }, { backgroundColor: "transparent" }], t);
  fly.animate([{ transform: "none" }, { transform: landOn(was, to, z) }], t).finished.catch(() => {}).then(() => back.remove());
}

let wake = () => {};
function build() {
  if (el) return;
  el = document.createElement("div");
  el.className = "stage";
  el.innerHTML = HTML;
  $(".stage-x", el).addEventListener("click", close);
  $(".stage-pick", el).addEventListener("click", choose);
  $(".stage-big", el).addEventListener("click", () => toggle(again));
  $(".stage-vol input", el).addEventListener("input", (e) => loud(Number(e.target.value)));
  $(".stage-vol button", el).addEventListener("click", () => loud(level > 0 ? 0 : before));
  $(".stage-like", el).addEventListener("click", () => store.toggleLike(last?.current));
  $(".stage-progress div", el).addEventListener("click", (e) => { const r = e.currentTarget.getBoundingClientRect(), dur = last?.current?.duration; if (dur) seek(((e.clientX - r.left) / r.width) * dur); });
  el.addEventListener("click", (e) => {
    const by = e.target.closest("[data-step]"), dot = e.target.closest(".stage-dots [data-view]"), side = e.target.closest("[data-side]")?.dataset.side;
    if (by) step(Number(by.dataset.step));
    if (dot) pick(dot.dataset.view);
    if (alone && !e.target.closest("button, input, .stage-progress, .stage-dots, .stage-gadget, .cine")) close();
    if (side) { let was = null; try { was = localStorage.getItem(`${KEY}.${side}`); } catch {} pick(list(side).some(([x]) => x === was) ? was : side === "words" ? `${WORDS}beside` : ""); }
  });
  store.onChange((what) => { if (what === "likes" && isOpen()) $(".stage-like", el).setAttribute("aria-pressed", String(!!last?.current && store.liked.has(last.current.id))); });
  wake = () => { el.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => el.classList.add("idle"), 3500); };
  el.addEventListener("pointermove", wake);
  el.addEventListener("pointerdown", wake);
}
let hid = false;  // the panel at the right says the same things, so the page takes its place
function wide(on) {
  const c = $(".app").classList;
  if (on && !c.contains("np-off")) { hid = true; c.add("np-off"); }
  if (!on && hid) { hid = false; c.remove("np-off"); }
}
function place(full) {
  build();
  el.classList.toggle("docked", !full);
  full ? el.setAttribute("role", "dialog") : el.removeAttribute("role");
  el.setAttribute("aria-label", full ? "Full screen player" : "Player");
  (full ? $(".app") : page).append(el);
  wide(!!page);
  el.hidden = false;
  drawVolume();
  wake();
}
/** The page #/player: the same player, inside the window. `redraw` fills it in from the player's state. */
export async function dock(box, redraw) {
  await load();
  if (!box.isConnected) return;
  page = box;
  again = redraw;
  if (!isFull()) place(false);
  show();
  redraw();
}
/** You left the page. */
export function undock() {
  page = null;
  wide(false);
  if (el && !isFull()) { el.hidden = true; show(); el.remove(); }
}

let alone = false, opening = false;  // alone: it opened by itself, so a click anywhere goes back
/** Over the whole screen, or back. byItself: nobody asked, so it only fills the window. */
export async function toggle(redraw, byItself = false) {
  if (isFull()) return close();
  if (opening) return;
  opening = true;
  again = redraw;
  // Phones and the desktop window may refuse real full screen; filling the window still works.
  const filled = byItself ? null : document.documentElement.requestFullscreen?.().catch(() => {});
  await Promise.all([load(), Promise.race([filled, new Promise((ok) => setTimeout(ok, 400))])]);  // the window has its size before anything moves
  const from = smallCover();
  opening = false;
  alone = byItself;
  place(true);
  show();
  redraw();
  grow(from);
}

export function close() {
  if (!isFull()) return;
  const windowed = document.fullscreenElement && document.exitFullscreen().catch(() => {});
  const pic = $(".stage-art", el), was = seen(pic);
  alone = false;
  if (page?.isConnected) { place(false); show(); return again(); }
  el.hidden = true;
  show();
  shrink(pic, was, windowed);
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) close(); });
addEventListener("pulsar:theme", () => { if (words) { show(); if (last) draw(last); } });  // more or less movement
