// Car mode: the cover, the song's name and buttons big enough to hit without looking. No lists, nothing
// to read. The screen stays on while it's open.

import { $, art, artists } from "./ui.js";
import * as store from "./store.js";
import { surprise } from "./find.js";

let el = null, awake = null;
export const isOpen = () => !!el && !el.hidden;

export function draw(s) {
  if (!isOpen()) return;
  const t = s?.current, img = $("img", el);
  img.hidden = !t?.cover;
  if (t?.cover) img.src = art(t.cover);
  $("h2", el).textContent = t?.title ?? "Nothing playing";
  $("p", el).textContent = t ? artists(t) : "";
  const go = $(".play-btn", el);
  $("use", go).setAttribute("href", s?.playing ? "#i-pause" : "#i-play");
  go.setAttribute("aria-label", s?.playing ? "Pause" : "Play");
  const on = t && store.liked.has(t.id), like = $("[data-car-like]", el);
  like.classList.toggle("on", !!on);
  like.setAttribute("aria-pressed", String(!!on));
}

const stay = async () => { awake = await navigator.wakeLock?.request("screen").catch(() => null) ?? null; };
document.addEventListener("visibilitychange", () => { if (isOpen() && document.visibilityState === "visible") stay(); });

export function open(state) {
  if (!el) {
    el = Object.assign(document.createElement("div"), { className: "car" });
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-label", "Car mode");
    el.innerHTML = `<div class="car-top"><button data-car-close>Close</button></div>
      <div class="car-song"><img alt=""><div><h2></h2><p></p></div></div>
      <div class="car-buttons"><button data-ctl="prev" aria-label="Previous"><svg><use href="#i-prev"/></svg></button>
        <button class="play-btn" data-ctl="play" aria-label="Play"><svg><use href="#i-play"/></svg></button>
        <button data-ctl="next" aria-label="Next"><svg><use href="#i-next"/></svg></button></div>
      <div class="car-more"><button data-car-like aria-label="Like this song"><svg><use href="#i-heart"/></svg></button>
        <button data-car-surprise aria-label="Surprise me"><svg><use href="#i-dice"/></svg></button></div>`;
    $(".app").append(el);
    $("[data-car-close]", el).addEventListener("click", close);
    $("[data-car-like]", el).addEventListener("click", () => { const t = state()?.current; if (t) store.toggleLike(t); });
    $("[data-car-surprise]", el).addEventListener("click", surprise);
    el.addEventListener("keydown", (e) => e.key === "Escape" && close());
  }
  el.hidden = false;
  stay();
  draw(state());
  $(".play-btn", el).focus();
}
export function close() {
  if (!isOpen()) return;
  el.hidden = true;
  awake?.release?.();
  awake = null;
}
