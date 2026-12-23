// Full screen (the F key, or the button at the right of the player bar): the cover big over
// its own colors, the line being sung, and what's next. Esc or F closes it.

import { $, art, artists, clock, openMenu } from "./ui.js";
import { currentLine } from "./nowlyrics.js";
import { SCENES, play } from "./scenes.js";
import { GADGETS, open as openGadget } from "./gadgets.js";

let el = null, idle, hear = () => ({}), stopScene = null, gadget = null, last = null;
export const init = (ask) => { hear = ask; };

const KEY = "pulsar.scene";
const scene = () => { try { const s = localStorage.getItem(KEY); return SCENES[s] || GADGETS[s] ? s : ""; } catch { return ""; } };
/** The cover, something that moves with the music, or an old player. */
function pick(id) {
  try { localStorage.setItem(KEY, id); } catch {}
  show();
  if (last) draw(last);
}
function show() {
  stopScene?.();
  gadget?.stop();
  stopScene = gadget = null;
  const id = isOpen() ? scene() : "", canvas = $(".stage-canvas", el), box = $(".stage-gadget", el);
  el.dataset.kind = SCENES[id] ? "scene" : GADGETS[id] ? "gadget" : "";
  canvas.hidden = !SCENES[id];
  box.hidden = !GADGETS[id];
  if (SCENES[id]) stopScene = play(canvas, id, hear);
  if (GADGETS[id]) { gadget = openGadget(box, id, hear); }
  if (isOpen()) window.dispatchEvent(new Event("pulsar:buttons"));
  $(".stage-pick span", el).textContent = SCENES[id]?.[0] ?? GADGETS[id]?.name ?? "Cover";
}
const scenesMenu = () => {
  const now = scene(), row = (id, text) => ({ text, checked: id === now, run: () => pick(id) });
  return [row("", "Cover"), { label: "Moves with the music" }, ...Object.entries(SCENES).map(([k, [n]]) => row(k, n)), { label: "Old players" }, ...Object.entries(GADGETS).map(([k, g]) => row(k, g.name))];
};
/** Opens the menu of them. */
export const choose = () => setTimeout(() => isOpen() && $(".stage-pick", el).click(), 250);
/** V: the next one. */
export function nextScene() {
  const all = ["", ...Object.keys(SCENES), ...Object.keys(GADGETS)];
  pick(all[(all.indexOf(scene()) + 1) % all.length]);
}

const HTML = `
  <img class="stage-back" alt="" aria-hidden="true">
  <canvas class="stage-canvas" hidden aria-hidden="true"></canvas>
  <div class="stage-gadget" hidden></div>
  <button class="stage-pick" aria-haspopup="menu" title="What fills the screen (V)"><svg aria-hidden="true"><use href="#i-pulsar"/></svg><span>Cover</span></button>
  <button class="icon-btn stage-x" aria-label="Close full screen" title="Close (Esc)"><svg><use href="#i-x"/></svg></button>
  <div class="stage-song">
    <img class="stage-art" alt="">
    <div class="stage-text"><h2></h2><p class="stage-artist"></p><p class="stage-line" aria-live="off"></p></div>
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
  </div>`;

export const isOpen = () => !!el && !el.hidden;

export function draw(state) {
  if (!isOpen()) return;
  last = state;
  gadget?.draw(state);
  const t = state?.current, next = state?.queue?.[state.index + 1];
  for (const img of [$(".stage-back", el), $(".stage-art", el)]) {
    img.hidden = !t?.cover;
    if (t?.cover) img.src = art(t.cover);
  }
  $("h2", el).textContent = t?.title ?? "Nothing playing";
  $(".stage-artist", el).textContent = t ? artists(t) : "";
  $(".stage-next", el).textContent = next ? `Next: ${next.title} by ${artists(next)}` : "";
}

export function tick(pos, dur) {
  if (!isOpen()) return;
  gadget?.tick(pos, dur);
  const [a, b] = el.querySelectorAll(".stage-progress span");
  a.textContent = clock(pos);
  b.textContent = clock(dur);
  $(".stage-progress i", el).style.width = dur ? `${Math.min(100, (pos / dur) * 100)}%` : "0";
  const line = $(".stage-line", el), text = currentLine(pos);
  if (line.textContent !== text) line.textContent = text;
}

/** `redraw` fills it in from the player's state (main.js has that). */
export function toggle(redraw) {
  if (isOpen()) return close();
  if (!el) {
    el = document.createElement("div");
    el.className = "stage";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-label", "Full screen player");
    el.innerHTML = HTML;
    $(".app").append(el);
    $(".stage-x", el).addEventListener("click", close);
    $(".stage-pick", el).addEventListener("click", (e) => openMenu(e.currentTarget, scenesMenu()));
    const wake = () => { el.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => el.classList.add("idle"), 3500); };
    el.addEventListener("pointermove", wake);
    el.addEventListener("pointerdown", wake);
  }
  el.hidden = false;
  el.classList.remove("idle");
  // Phones and the desktop window may refuse real full screen; filling the window still works.
  document.documentElement.requestFullscreen?.().catch(() => {});
  show();
  redraw();
}

export function close() {
  if (!isOpen()) return;
  el.hidden = true;
  show();
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) close(); });
