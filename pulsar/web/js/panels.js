// Drag the gaps between Your Library, the page and Now playing to resize them,
// like Spotify. Drag Your Library narrow enough and it snaps to icons only.
// Double-click a handle (or press Enter on it) to reset. Remembered per device.

import { $, $$, zoom } from "./ui.js";

const KEY = "pulsar.panels";
const LIB = { min: 240, max: 560, snap: 180, mini: 76 };
const NP = { min: 260, max: 560 };
const MAIN_MIN = 420;

const app = $(".app");
let saved = {};
try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch {}

const persist = () => { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch {} };
const px = (name) => parseFloat(getComputedStyle(app).getPropertyValue(name)) || 0;
const libWidth = () => $(".lib").getBoundingClientRect().width / zoom();
const npWidth = () => (app.classList.contains("np-off") ? 0 : $(".np").getBoundingClientRect().width / zoom());
const gaps = () => 4 * (px("--gap") || 8);

function apply() {
  app.classList.toggle("lib-mini", !!saved.mini);
  saved.mini ? app.style.setProperty("--lib-w", `${LIB.mini}px`)
    : saved.lib ? app.style.setProperty("--lib-w", `${saved.lib}px`) : app.style.removeProperty("--lib-w");
  requestAnimationFrame(() => { for (const h of $$("[data-resize]")) h.setAttribute("aria-valuenow", String(Math.round(h.dataset.resize === "lib" ? libWidth() : npWidth()))); });
  saved.np ? app.style.setProperty("--np-w", `${saved.np}px`) : app.style.removeProperty("--np-w");
  window.dispatchEvent(new Event("pulsar:panels"));
}

/** Your own layout can put a panel on the other side: then its handle pulls the other way. */
const flipped = (which) => (app.dataset[`${which}At`] ?? "") === (which === "lib" ? "right" : "left");
let widthBeforeDrag = null;  // so collapsing and reopening returns to the width you had

function setLib(raw) {
  if (raw < LIB.snap) {
    saved.mini = true;
    if (widthBeforeDrag) saved.lib = widthBeforeDrag;
  }
  else {
    saved.mini = false;
    const room = innerWidth / zoom() - npWidth() - gaps() - MAIN_MIN;
    saved.lib = Math.round(Math.max(LIB.min, Math.min(LIB.max, room, raw)));
  }
  apply();
}

function setNp(raw) {
  const room = innerWidth / zoom() - libWidth() - gaps() - MAIN_MIN;
  saved.np = Math.round(Math.max(NP.min, Math.min(NP.max, room, raw)));
  apply();
}

function reset(which) {
  if (which === "lib") { delete saved.lib; delete saved.mini; } else delete saved.np;
  apply();
  persist();
}

for (const handle of $$("[data-resize]")) {
  const which = handle.dataset.resize;
  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    handle.classList.add("dragging");
    document.body.classList.add("resizing");
    const startX = e.clientX;
    const start = which === "lib" ? (saved.mini ? LIB.mini : libWidth()) : npWidth();
    widthBeforeDrag = which === "lib" && !saved.mini ? Math.round(start) : (saved.lib ?? null);
    const move = (ev) => {
      const dx = (ev.clientX - startX) / zoom();
      (which === "lib") !== flipped(which) ? (which === "lib" ? setLib(start + dx) : setNp(start + dx)) : (which === "lib" ? setLib(start - dx) : setNp(start - dx));
    };
    const up = () => {
      handle.classList.remove("dragging");
      document.body.classList.remove("resizing");
      handle.removeEventListener("pointermove", move);
      persist();
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up, { once: true });
    handle.addEventListener("pointercancel", up, { once: true });
  });
  handle.addEventListener("dblclick", () => reset(which));
  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 64 : 16;
    if (e.key === "Enter") return reset(which);
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const dir = (e.key === "ArrowRight" ? 1 : -1) * (flipped(which) ? -1 : 1);
    if (which === "lib") setLib((saved.mini ? LIB.mini : libWidth()) + dir * step);
    else setNp(npWidth() - dir * step);
    persist();
  });
}

// Icons-only library: clicking the library icon opens it back up (like Spotify).
$(".lib-title")?.addEventListener("click", (e) => {
  if (!app.classList.contains("lib-mini") || matchMedia("(max-width: 1060px)").matches) return;
  e.preventDefault();
  saved.mini = false;
  apply();
  persist();
});

// Designs with a menu button (YouTube Music): it switches between the wide menu and icons.
$("#btn-guide")?.addEventListener("click", () => {
  saved.mini = !saved.mini;
  apply();
  persist();
});

export const libIsMini = () => app.classList.contains("lib-mini");
apply();
