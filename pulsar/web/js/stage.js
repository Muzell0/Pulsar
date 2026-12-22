// Full screen (the F key, or the button at the right of the player bar): the cover big over
// its own colors, the line being sung, and what's next. Esc or F closes it.

import { $, art, artists, clock } from "./ui.js";
import { currentLine } from "./nowlyrics.js";

let el = null, idle;

const HTML = `
  <img class="stage-back" alt="" aria-hidden="true">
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
    const wake = () => { el.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => el.classList.add("idle"), 3500); };
    el.addEventListener("pointermove", wake);
    el.addEventListener("pointerdown", wake);
  }
  el.hidden = false;
  el.classList.remove("idle");
  // Phones and the desktop window may refuse real full screen; filling the window still works.
  document.documentElement.requestFullscreen?.().catch(() => {});
  redraw();
}

export function close() {
  if (!isOpen()) return;
  el.hidden = true;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
}
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) close(); });
