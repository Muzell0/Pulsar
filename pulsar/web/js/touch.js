// How Pulsar feels under a finger: which way a swipe does what, small vibrations, and holding a
// song to hear a bit of it. Each device has its own choices (Settings > Playback > Touch).

import { $, $$, esc, toast, artists } from "./ui.js";
import { streamUrl } from "./api.js";
import { SWIPE_CHOICES, HOLD, loadTouch, saveTouch, buzz } from "./swipe.js";

export { SWIPE_CHOICES };
const HOLD_MS = 420, MOVED_PX = 12, PREVIEW_MAX = 30;
const TASTE_MS = 5000, TASTES = 4;  // of an album or playlist: this long of each of a few songs

// The buttons that change something answer with a small tick.
globalThis.document?.addEventListener?.("click", (e) => {
  if (e.target.closest?.("[data-ctl], .like, .big-play, #np-like, #bar-like, .switch input, .chip")) buzz();
}, true);

globalThis.document?.addEventListener?.("change", (e) => { if (e.target.matches?.('input[type="range"]')) buzz(); }, true);  // letting go of a slider

// ---------- hold a song, an album or a playlist to hear it ----------
let audio = null, stopTimer = null, turn = 0, playing = false, duck = () => {};
/** main.js gives the way to turn the music down while a preview plays. */
export const init = (k) => { duck = k.duck; };

/** t: a song, or { title, tracks }: something with songs in it, and how to get them. */
async function startPreview(t) {
  const mine = ++turn, here = () => playing && mine === turn;
  playing = true;
  buzz(14);
  if (!t.tracks) {
    stopTimer = setTimeout(stopPreview, PREVIEW_MAX * 1000);
    toast(`${t.title}, ${artists(t)}. Let go to stop.`);
    return hear(t);
  }
  toast(`A bit of ${t.title}. Let go to stop.`);
  const songs = taste((await t.tracks().catch(() => null)) ?? []);
  if (!here()) return;
  if (!songs.length) { stopPreview(); return toast(`There's nothing to hear in ${t.title} yet. Open it once first.`); }
  const next = (i) => {
    if (!here()) return;
    if (i >= songs.length) return stopPreview();
    stopTimer = setTimeout(next, TASTE_MS, i + 1);
    hear(songs[i]);
  };
  next(0);
}
/** A few songs from all through a list. */
export function taste(tracks) {
  const can = tracks.filter((t) => t?.id && !t.blocked), n = Math.min(TASTES, can.length);
  return Array.from({ length: n }, (_, i) => can[Math.floor((i * can.length) / n)]);
}
function hear(t) {
  audio ??= new Audio();
  audio.src = streamUrl(t.id);
  // The middle of a song says more about it than its first seconds.
  const at = t.duration ? Math.min(t.duration * 0.35, 75) : 0;
  audio.addEventListener("loadedmetadata", () => { if (at && audio.seekable.length && audio.seekable.end(0) >= at) audio.currentTime = at; }, { once: true });
  duck(true);
  audio.play().catch((e) => {
    if (e.name !== "NotAllowedError") return;
    stopPreview();
    toast("Your phone wants a tap first. Hold the song once more.");
  });
}
function stopPreview() {
  if (!playing) return;
  playing = false;
  clearTimeout(stopTimer);
  audio?.pause();
  audio?.removeAttribute("src");
  duck(false);
}

/** Hold one of `rows` inside `root`: trackOf(row) starts playing until you let go. */
export function enableHold(root, rows, trackOf) {
  let hold = null, swallow = 0;
  const cancel = () => { if (hold) clearTimeout(hold.timer); hold = null; stopPreview(); };
  root.addEventListener("touchstart", (e) => {
    cancel();
    if (loadTouch().hold !== "preview" || e.touches.length !== 1) return;
    const row = e.target.closest?.(rows);
    if (!row || e.target.closest("button, a, input")) return;
    const t = trackOf(row);
    if (!t) return;
    const drag = row.draggable;
    row.draggable = false;  // otherwise Android picks the row up instead
    hold = { x: e.touches[0].clientX, y: e.touches[0].clientY, timer: setTimeout(() => { hold.on = true; startPreview(t); }, HOLD_MS) };
    const done = () => { row.draggable = drag; };
    for (const ev of ["touchend", "touchcancel"]) row.addEventListener(ev, done, { once: true });
  }, { passive: true });
  root.addEventListener("touchmove", (e) => {
    if (!hold || hold.on) return;
    if (Math.hypot(e.touches[0].clientX - hold.x, e.touches[0].clientY - hold.y) > MOVED_PX) cancel();
  }, { passive: true });
  for (const ev of ["touchend", "touchcancel"]) root.addEventListener(ev, () => {
    if (hold?.on) {
      swallow = Date.now() + 500;  // letting go isn't a tap on the song
      audio?.load();               // the finger lifting is the "tap" an iPhone wants before it plays
    }
    cancel();
  });
  root.addEventListener("click", (e) => { if (Date.now() < swallow) { e.stopPropagation(); e.preventDefault(); } }, true);
  root.addEventListener("contextmenu", (e) => { if (hold) { e.stopPropagation(); e.preventDefault(); } }, true);
}

// ---------- double-tap a side of the cover to jump ----------
export const JUMP = 10;
export function enableDoubleTap(el, jump) {
  let last = null, from = null;
  el.addEventListener("touchstart", (e) => { from = e.touches.length === 1 && !e.target.closest("button, a") ? [e.touches[0].clientX, e.touches[0].clientY] : null; }, { passive: true });
  el.addEventListener("touchend", (e) => {
    const t = e.changedTouches[0];
    if (!from || Math.hypot(t.clientX - from[0], t.clientY - from[1]) > MOVED_PX) { last = null; return; }
    const box = el.getBoundingClientRect(), side = t.clientX < box.left + box.width / 2 ? -1 : 1, now = Date.now();
    if (last?.side === side && now - last.at < 320) {
      buzz();
      jump(side * JUMP);
      last.total = (last.total || 0) + JUMP;
      last.at = now;  // keep tapping to go on jumping
      const show = document.createElement("span");
      show.className = "jumped";
      show.dataset.side = side < 0 ? "left" : "right";
      show.textContent = `${side < 0 ? "−" : "+"}${last.total} s`;
      $$(".jumped", el).forEach((x) => x.remove());
      el.append(show);
      setTimeout(() => show.remove(), 700);
    } else last = { side, at: now };
  });
}

// ---------- Settings ----------
export function settingsHTML(names) {
  const s = loadTouch();
  const pick = (id, label, now, options) => `<label>${label} <select data-touch="${id}">${options.map(([v, l]) => `<option value="${v}"${v === now ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
  const swipes = SWIPE_CHOICES.map((k) => [k, names[k]]);
  return `<section class="block" id="touch-block"><h2>Touch</h2>
    <p>What a finger does on this device's songs.</p>
    <div class="alarm-grid">${pick("right", "Swipe a song right", s.right, swipes)}${pick("left", "Swipe a song left", s.left, swipes)}
      ${pick("hold", "Hold a song", s.hold, Object.entries(HOLD))}</div>
    <p class="setting-sub">Double-tap the left or right side of the cover to jump ${JUMP} seconds.</p>
    <label class="switch"><input type="checkbox" data-touch="buzz" ${s.buzz ? "checked" : ""}>Small vibrations when you tap (Android; iPhones don't let web apps do it)</label>
    <label class="switch"><input type="checkbox" data-touch="reach" ${s.reach ? "checked" : ""}>One-hand mode</label>
    <p class="setting-sub">For phones. Pages start lower, search sits at the bottom, and windows open near your thumb.</p></section>`;
}
const reach = () => document.documentElement.toggleAttribute("data-reach", loadTouch().reach);
if (globalThis.document?.documentElement?.toggleAttribute) reach();
export const wireSettings = (main) => $$("[data-touch]", main).forEach((x) => x.addEventListener("change", () => {
  saveTouch({ [x.dataset.touch]: x.type === "checkbox" ? x.checked : x.value });
  reach();
  toast("Saved for this device");
}));
