// Swipe a song to queue it, on touch screens (like Spotify mobile):
// swipe right to add it to the end of the queue, swipe left to like it (or what you picked in
// Settings > Playback > Touch).
// Only touch does this; a mouse never swipes. Up-and-down still scrolls the page.

// ---- what this device's fingers do (Settings > Playback > Touch) ----
const KEY = "pulsar.touch";
export const SWIPE_CHOICES = ["queue", "next", "like", "off"];
export const HOLD = { preview: "Plays a bit of it", off: "Moves it, or opens its menu" };

export function loadTouch() {
  let s = {};
  try { s = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch {}
  const side = (v, or) => (SWIPE_CHOICES.includes(v) ? v : or);
  return { right: side(s.right, "queue"), left: side(s.left, "like"), buzz: s.buzz !== false, reach: !!s.reach, hold: s.hold in HOLD ? s.hold : "preview" };
}
export function saveTouch(changes) {
  const s = { ...loadTouch(), ...changes };
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch {}
  return s;
}

/** A tap you can feel. Android only: iPhones don't let web apps vibrate. */
export function buzz(ms = 8) {
  if (loadTouch().buzz) try { navigator.vibrate?.(ms); } catch {}
}

export const SWIPES = {
  queue: { label: "Add to queue", icon: "i-plus" },
  next: { label: "Play next", icon: "i-next" },
  like: { label: "Like", icon: "i-heart" },
  off: { label: "", icon: "i-x" },
};
const ARM_SHARE = 0.28;  // how far across the row (a share of its width) counts as a swipe
const ARM_MIN_PX = 72;
const MAX_SHARE = 0.45;  // past this the row slides slower, like it's on a rubber band
const SLOP_PX = 10;      // movement before we decide between swiping and scrolling
const EDGE_PX = 18;      // touches this close to the screen's edge belong to the system's back gesture

// Which action a finished swipe of dx pixels does (null: not far enough).
export function swipeAction(dx, width) {
  const need = Math.max(ARM_MIN_PX, (Number(width) || 0) * ARM_SHARE);
  const sides = loadTouch(), act = dx >= need ? sides.right : dx <= -need ? sides.left : null;
  return act === "off" ? null : act;
}

// How far the row moves for a finger that moved dx pixels.
export function dragOffset(dx, width) {
  const max = Math.max(ARM_MIN_PX, (Number(width) || 0) * MAX_SHARE);
  const a = Math.abs(dx);
  return Math.sign(dx) * (a <= max ? a : max + (a - max) * 0.25);
}

// Swiping ("x"), scrolling ("y"), or too early to tell (null).
export function decideAxis(dx, dy) {
  if (Math.abs(dx) < SLOP_PX && Math.abs(dy) < SLOP_PX) return null;
  return Math.abs(dx) > Math.abs(dy) * 1.2 ? "x" : "y";
}

// Makes the rows of `list` swipeable. onSwipe(row, "queue" | "next" | "like") runs when a swipe lands.
export function enableSwipe(list, { rows = ".row", onSwipe }) {
  let g = null;          // the swipe in progress
  let swallowUntil = 0;  // a swipe isn't also a tap on the song

  const reset = (row) => {
    row.classList.remove("swiping");
    row.classList.add("swipe-back");
    row.style.transform = "";
    setTimeout(() => row.classList.remove("swipe-back"), 220);
  };
  const cancel = () => {
    if (!g) return;
    if (g.axis === "x") reset(g.row);
    g.hint?.remove();
    g = null;
  };

  list.addEventListener("touchstart", (e) => {
    cancel();
    if (e.touches.length !== 1) return;
    const row = e.target.closest?.(rows);
    if (!row || !list.contains(row) || e.target.closest("button, a, input")) return;
    const t = e.touches[0];
    if (t.clientX < EDGE_PX || t.clientX > window.innerWidth - EDGE_PX) return;
    g = { row, x: t.clientX, y: t.clientY, axis: null, dx: 0, width: row.offsetWidth, hint: null, armed: null };
  }, { passive: true });

  list.addEventListener("touchmove", (e) => {
    if (!g) return;
    if (e.touches.length !== 1) return cancel();
    const t = e.touches[0];
    const dx = t.clientX - g.x, dy = t.clientY - g.y;
    if (!g.axis) {
      g.axis = decideAxis(dx, dy);
      if (!g.axis) return;
      if (g.axis === "y" || loadTouch()[dx > 0 ? "right" : "left"] === "off") { g = null; return; } // it's a scroll: leave it alone
      g.row.classList.add("swiping");
      g.hint = hintFor(list);
    }
    e.preventDefault(); // swiping sideways: the page stays put
    g.dx = dx;
    draw(g);
  }, { passive: false });

  list.addEventListener("touchend", () => {
    if (!g) return;
    const { row, axis, dx, width, hint } = g;
    g = null;
    if (axis !== "x") return;
    swallowUntil = Date.now() + 500;
    reset(row);
    hint?.remove();
    const action = swipeAction(dx, width);
    if (action) onSwipe(row, action);
  });
  list.addEventListener("touchcancel", cancel);

  list.addEventListener("click", (e) => {
    if (Date.now() < swallowUntil) { e.stopPropagation(); e.preventDefault(); }
  }, true);
}

function hintFor(list) {
  const el = document.createElement("div");
  el.className = "swipe-hint";
  el.setAttribute("aria-hidden", "true");
  el.innerHTML = `<svg><use href="#i-plus"/></svg><span></span>`;
  list.append(el);
  return el;
}

function draw(g) {
  const { row, hint, dx, width } = g;
  const off = dragOffset(dx, width);
  row.style.transform = `translateX(${off}px)`;
  const kind = loadTouch()[dx >= 0 ? "right" : "left"];
  const armed = swipeAction(dx, width);
  hint.dataset.side = dx >= 0 ? "left" : "right";
  hint.classList.toggle("armed", !!armed);
  hint.style.top = `${row.offsetTop}px`;
  hint.style.height = `${row.offsetHeight}px`;
  hint.style.left = `${dx >= 0 ? row.offsetLeft : row.offsetLeft + width + off}px`;
  hint.style.width = `${Math.abs(off)}px`;
  hint.querySelector("use").setAttribute("href", `#${SWIPES[kind].icon}`);
  hint.querySelector("span").textContent = SWIPES[kind].label;
  if (armed && armed !== g.armed) buzz(); // a small tick where phones allow it
  g.armed = armed;
}
