// Pulsar from the couch: an Xbox, PlayStation or other controller (Settings > Browser button and Stream Deck says how).

import { $, $$, toast } from "./ui.js";
import { frames } from "./pace.js";

let ctx, end = null, was = [], held = { key: "", since: 0, last: 0 }, told = false;
export const init = (k) => {
  ctx = k;
  addEventListener("gamepadconnected", (e) => {
    if (!told) { told = true; toast(`${/dualsense|dualshock|054c|playstation/i.test(e.gamepad.id) ? "Cross" : "A"} picks, ${/dualsense|dualshock|054c|playstation/i.test(e.gamepad.id) ? "Circle" : "B"} goes back, the bumpers skip`); }
    document.documentElement.toggleAttribute("data-pad", true);
    end ??= frames(look, 60, { away: 2, game: 1 });
  });
  addEventListener("gamepaddisconnected", () => { if (![...navigator.getGamepads()].some(Boolean)) document.documentElement.removeAttribute("data-pad"); });
  addEventListener("pointermove", (e) => { if (e.movementX || e.movementY) document.documentElement.removeAttribute("data-pad"); }, { passive: true });
};

/** The best next thing in a direction. from and each of list: { x, y, w, h }. Returns its place in the list, or -1. */
export function nextIn(dir, from, list) {
  const [dx, dy] = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] }[dir];
  let best = -1, least = Infinity;
  list.forEach((r, i) => {
    // how far past the edge it is, and how far off to the side
    const ahead = dx ? (dx > 0 ? r.x - (from.x + from.w) : from.x - (r.x + r.w)) : dy > 0 ? r.y - (from.y + from.h) : from.y - (r.y + r.h);
    const mid = dx ? (r.x + r.w / 2 - from.x - from.w / 2) * dx : (r.y + r.h / 2 - from.y - from.h / 2) * dy;
    if (mid <= 2 || ahead < -Math.min(dx ? from.w : from.h, dx ? r.w : r.h) * 0.6) return;
    const aside = dx ? Math.max(0, r.y - (from.y + from.h), from.y - (r.y + r.h)) : Math.max(0, r.x - (from.x + from.w), from.x - (r.x + r.w));
    const off = dx ? Math.abs(r.y + r.h / 2 - from.y - from.h / 2) : Math.abs(r.x - from.x);
    const score = Math.max(0, ahead) + aside * 3 + off * 0.12;
    if (score < least) { least = score; best = i; }
  });
  return best;
}

const CAN = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select, textarea, [tabindex="0"]';
const area = () => $$("dialog[open]").at(-1) ?? $(".menu:not([hidden])") ?? ($(".stage.open, .stage:not([hidden])")?.offsetParent !== null ? $(".stage:not([hidden])") : null) ?? document.body;
const box = (el) => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
function move(dir) {
  document.documentElement.toggleAttribute("data-pad", true);
  const root = area(), all = $$(CAN, root).filter((el) => el.tabIndex >= 0 && el.offsetParent !== null && !el.closest("[inert], [hidden], .resizer") && !(el.closest(".row") && !el.classList.contains("row")));
  if (!all.length) return;
  const now = document.activeElement;
  if (!now || now === document.body || !root.contains(now) || !now.offsetParent) return focus(all.find((el) => el.closest("#main")) ?? all[0]);
  if (now.matches('input[type="range"]') && (dir === "left" || dir === "right")) { now[dir === "left" ? "stepDown" : "stepUp"](5); now.dispatchEvent(new Event("input", { bubbles: true })); return now.dispatchEvent(new Event("change", { bubbles: true })); }
  const others = all.filter((el) => el !== now && !now.contains(el)), i = nextIn(dir, box(now), others.map(box));
  if (i >= 0) focus(others[i]);
  else if (dir === "up" || dir === "down") $("#main")?.scrollBy({ top: dir === "up" ? -240 : 240, behavior: ctx.smooth() ? "smooth" : "auto" });
}
function focus(el) { el.focus({ preventScroll: true }); el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: ctx.smooth() ? "smooth" : "auto" }); }
function pickIt() {
  const el = document.activeElement;
  if (!el || el === document.body) return move("down");
  if (el.matches(".row, .card, [role='option']")) return el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  if (el.matches("select")) { el.selectedIndex = (el.selectedIndex + 1) % el.options.length; return el.dispatchEvent(new Event("change", { bubbles: true })); }
  el.click();
}
function back() {
  const d = $$("dialog[open]").at(-1);
  if (d) return d.close();
  const e = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
  if ($(".menu:not([hidden])") || ctx.fullscreen()) return (document.activeElement ?? document.body).dispatchEvent(e);
  if (location.hash && location.hash !== "#/home") history.back();
}
/** Your phone is the trackpad for this screen (js/pad.js). */
export function remote(m) {
  if (m.do === "ok") return pickIt();
  if (m.do === "back") return back();
  if (m.do === "home") { location.hash = "#/home"; return; }
  if (m.do === "search") return ctx.search();
  if (m.do === "full") return ctx.full();
  if (m.do === "scroll") return ($$("dialog[open]").at(-1) ?? $("#main"))?.scrollBy({ top: m.by, behavior: ctx.smooth() ? "smooth" : "auto" });
  if (m.do === "text" || m.do === "enter") {
    let el = document.activeElement;
    if (!el?.matches('input:not([type="range"]):not([type="checkbox"]), textarea')) { ctx.search(); return setTimeout(() => type(document.activeElement, m), 60); }
    return type(el, m);
  }
  move(m.do);
}
function type(el, m) {
  if (!el?.matches("input, textarea")) return;
  if (m.do === "enter") { el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true })); return el.form?.requestSubmit(); }
  el.value = m.text;
  el.dispatchEvent(new Event("input", { bubbles: true }));
}
const DO = { 0: () => pickIt(), 1: () => back(), 2: () => ctx.toggle(), 3: () => ctx.like(), 4: () => ctx.prev(), 5: () => ctx.next(), 6: () => ctx.seek(-10), 7: () => ctx.seek(10), 8: () => ctx.search(), 9: () => ctx.full() };

function look(now) {
  const pads = [...navigator.getGamepads()].filter((p) => p?.connected);
  if (!pads.length) { end?.(); end = null; return; }
  if (!document.hasFocus()) return;  // a game has the controller now
  const p = pads.reduce((a, b) => (b.timestamp > a.timestamp ? b : a)), down = p.buttons.map((b) => b.pressed || b.value > 0.6);
  for (const [i, fn] of Object.entries(DO)) if (down[i] && !was[i]) fn();
  was = down;
  const [x = 0, y = 0, rx = 0, ry = 0] = p.axes;
  const dir = down[12] || y < -0.6 ? "up" : down[13] || y > 0.6 ? "down" : down[14] || x < -0.6 ? "left" : down[15] || x > 0.6 ? "right" : "";
  if (dir !== held.key) { held = { key: dir, since: now, last: now }; if (dir) move(dir); }
  else if (dir && now - held.since > 380 && now - held.last > 95) { held.last = now; move(dir); }
  if (Math.abs(ry) > 0.2) (($$("dialog[open]").at(-1)) ?? $("#main"))?.scrollBy(0, ry * 22);
  if (Math.abs(rx) > 0.5) ctx.volume(rx * 0.006);
}
