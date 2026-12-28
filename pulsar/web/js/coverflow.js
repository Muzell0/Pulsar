// Cover Flow (#/coverflow): your albums as a wall you flick through. Drag, scroll, use the arrows or the slider.

import { api } from "./api.js";
import { $, coverHTML } from "./ui.js";
import { motion } from "./theme.js";
import { pull } from "./vinyl.js";

const SIDE = 7;      // covers drawn on each side
let last = -1;       // where you were, for coming back

/** Where a cover stands when it's `d` places from the middle. */
export function place(d) {
  const a = Math.abs(d), s = Math.sign(d), near = Math.min(1, a);
  return { x: s * (near * 0.62 + Math.max(0, a - 1) * 0.3), z: -near * 0.55, turn: -s * near * 62, dim: Math.min(0.75, a * 0.13) };
}

export async function page(main, alive, onLeave) {
  const { albums } = await api("/api/shelf");
  if (!alive()) return;
  if (!albums.length) { main.innerHTML = `<div class="page"><h1 class="page-title">Cover Flow</h1><p class="lede">Albums you have songs from show up here. Like a few songs and come back.</p></div>`; return; }
  albums.sort((a, b) => a.artists[0].localeCompare(b.artists[0]) || a.title.localeCompare(b.title));
  main.innerHTML = `<div class="page flow-page"><h1 class="page-title">Cover Flow</h1>
    <div class="flow-wall" tabindex="0" role="listbox" aria-label="Your albums"></div>
    <div class="flow-words" aria-live="polite"><b></b><span></span></div>
    <input type="range" class="flow-slide" min="0" max="${albums.length - 1}" step="0.01" aria-label="Go through your albums"></div>`;
  const wall = $(".flow-wall", main), slide = $(".flow-slide", main), up = new Map();
  let at = last < 0 ? Math.floor(albums.length / 2) : Math.min(last, albums.length - 1), to = at, frame = 0, said = -1;
  const clamp = (v) => Math.max(0, Math.min(albums.length - 1, v));

  const draw = () => {
    const mid = Math.round(at), size = wall.clientHeight * 0.62;
    for (const [i, el] of up) if (Math.abs(i - mid) > SIDE) { el.remove(); up.delete(i); }
    for (let i = Math.max(0, mid - SIDE); i <= Math.min(albums.length - 1, mid + SIDE); i++) {
      let el = up.get(i);
      if (!el) {
        el = document.createElement("div");
        el.className = "flow-cover"; el.dataset.i = i; el.setAttribute("role", "option");
        el.setAttribute("aria-label", `${albums[i].title} by ${albums[i].artists.join(", ")}`);
        el.innerHTML = coverHTML(albums[i].cover);
        wall.append(el); up.set(i, el);
      }
      const p = place(i - at);
      el.style.transform = `translate(-50%, -50%) translate3d(${p.x * size}px, 0, ${p.z * size}px) rotateY(${p.turn}deg)`;
      el.style.zIndex = 100 - Math.round(Math.abs(i - at) * 4);
      el.style.setProperty("--dim", p.dim);
      el.setAttribute("aria-selected", String(i === mid));
    }
    slide.value = at;
    slide.style.setProperty("--fill", `${(at / Math.max(1, albums.length - 1)) * 100}%`);
    if (mid !== said) { said = last = mid; $(".flow-words b", main).textContent = albums[mid].title; $(".flow-words span", main).textContent = albums[mid].artists.join(", "); }
  };
  const step = () => {
    at += (to - at) * 0.16;
    if (Math.abs(to - at) < 0.002) at = to;
    draw();
    frame = at === to ? 0 : requestAnimationFrame(step);
  };
  const go = (v) => { to = clamp(v); if (motion() === "none") at = to; if (!frame) frame = requestAnimationFrame(step); };

  let drag = null;
  wall.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, from: to, last: e.clientX, t: e.timeStamp, v: 0, moved: false }; });
  const move = (e) => {
    if (!drag) return;
    if (Math.abs(e.clientX - drag.x) > 6) drag.moved = true;
    drag.v = drag.v * 0.6 + ((e.clientX - drag.last) / Math.max(1, e.timeStamp - drag.t)) * 0.4;
    drag.last = e.clientX; drag.t = e.timeStamp;
    if (drag.moved) go(drag.from - (e.clientX - drag.x) / (wall.clientHeight * 0.2));
  };
  const drop = () => { if (!drag) return; if (drag.moved) go(Math.round(to - drag.v * 5)); setTimeout(() => (drag = null)); };
  addEventListener("pointermove", move); addEventListener("pointerup", drop); addEventListener("pointercancel", drop);
  wall.addEventListener("click", (e) => {
    const el = e.target.closest(".flow-cover");
    if (!el || drag?.moved) return;
    const i = Number(el.dataset.i);
    i === Math.round(at) ? pull(albums[i], el) : go(i);
  });
  let rest;
  wall.addEventListener("wheel", (e) => { e.preventDefault(); go(to + (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / 120); clearTimeout(rest); rest = setTimeout(() => go(Math.round(to)), 160); }, { passive: false });
  wall.addEventListener("keydown", (e) => {
    const by = { ArrowLeft: -1, ArrowRight: 1, PageUp: -10, PageDown: 10, Home: -1e9, End: 1e9 }[e.key];
    if (by) { e.preventDefault(); e.stopPropagation(); go(Math.round(to) + by); }
    if (e.key === "Enter") { e.stopPropagation(); pull(albums[Math.round(at)], up.get(Math.round(at))); }
    if (/^[a-z]$/i.test(e.key) && !e.ctrlKey && !e.metaKey) { const i = albums.findIndex((a) => a.artists[0].toLowerCase().startsWith(e.key.toLowerCase())); if (i >= 0) { e.stopPropagation(); go(i); } }
  });
  slide.addEventListener("input", () => go(Number(slide.value)));
  slide.addEventListener("change", () => go(Math.round(slide.value)));
  const size = new ResizeObserver(draw);
  size.observe(wall);
  onLeave(() => { cancelAnimationFrame(frame); size.disconnect(); removeEventListener("pointermove", move); removeEventListener("pointerup", drop); removeEventListener("pointercancel", drop); });
  draw();
  if (matchMedia("(pointer: fine)").matches) wall.focus({ preventScroll: true });
}
